#!/usr/bin/env python3
"""VPigeonBot - Telegram 私聊转发机器人。

陌生人给机器人发消息 -> 转发给主人 -> 主人回复那条转发消息 ->
机器人把主人的回复转回给陌生人。主人可用 /block 屏蔽骚扰者。

配置全部走环境变量（见 .env.example），不要把 Token 写进代码。
默认 polling 模式：不需要域名、证书和 Nginx，开箱即用。
"""

import logging
import os
import sqlite3
import sys
import time
from collections import defaultdict, deque
from contextlib import closing

from telegram import Update
from telegram.ext import (
    Application,
    CallbackContext,
    CommandHandler,
    MessageHandler,
    filters,
)

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger(__name__)

DB_FILE = os.environ.get("DB_FILE", "VPigeonBot.db")

# 防刷：每个陌生人每分钟最多转发这么多条，超出的丢弃。
RATE_LIMIT_COUNT = 10
RATE_LIMIT_WINDOW = 60  # 秒


def load_config() -> dict:
    """读取并校验环境变量配置，缺失时给出人话报错并退出。"""
    token = os.environ.get("BOT_TOKEN", "").strip()
    owner_raw = os.environ.get("OWNER_ID", "").strip()
    mode = os.environ.get("MODE", "polling").strip().lower()

    problems = []
    if not token:
        problems.append("BOT_TOKEN 没填（从 @BotFather 获取）")
    if not owner_raw.isdigit():
        problems.append("OWNER_ID 没填或不是纯数字（从 @userinfobot 获取）")
    if mode not in ("polling", "webhook"):
        problems.append("MODE 只能填 polling 或 webhook")

    config = {
        "token": token,
        "owner_id": int(owner_raw) if owner_raw.isdigit() else 0,
        "mode": mode,
    }

    if mode == "webhook":
        config["webhook_url"] = os.environ.get("WEBHOOK_URL", "").strip()
        config["webhook_secret"] = os.environ.get("WEBHOOK_SECRET", "").strip()
        config["listen_host"] = os.environ.get("LISTEN_HOST", "127.0.0.1")
        config["port"] = int(os.environ.get("PORT", "8443"))
        config["cert"] = os.environ.get("SSL_CERT", "").strip() or None
        config["key"] = os.environ.get("SSL_KEY", "").strip() or None
        if not config["webhook_url"].startswith("https://"):
            problems.append("webhook 模式下 WEBHOOK_URL 必须以 https:// 开头")
        if len(config["webhook_secret"]) < 16:
            problems.append(
                "webhook 模式下 WEBHOOK_SECRET 至少 16 位"
                "（可用 openssl rand -hex 32 生成），防止别人伪造消息"
            )

    if problems:
        print("配置有问题，机器人没有启动：", file=sys.stderr)
        for problem in problems:
            print(f"  - {problem}", file=sys.stderr)
        print("请对照 .env.example 检查你的 .env 文件。", file=sys.stderr)
        raise SystemExit(1)
    return config


CONFIG = load_config()
OWNER_ID = CONFIG["owner_id"]


# ---------------------------------------------------------------- 数据库

def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_FILE)
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def init_db() -> None:
    with closing(_connect()) as conn:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS mappings "
            "(message_id INTEGER PRIMARY KEY, original_chat_id INTEGER)"
        )
        conn.execute(
            "CREATE TABLE IF NOT EXISTS blocked (user_id INTEGER PRIMARY KEY)"
        )
        conn.commit()


def get_mapping(message_id: int) -> int | None:
    with closing(_connect()) as conn:
        row = conn.execute(
            "SELECT original_chat_id FROM mappings WHERE message_id = ?",
            (message_id,),
        ).fetchone()
    return row[0] if row else None


def insert_mapping(message_id: int, original_chat_id: int) -> None:
    with closing(_connect()) as conn:
        conn.execute(
            "INSERT OR REPLACE INTO mappings (message_id, original_chat_id) "
            "VALUES (?, ?)",
            (message_id, original_chat_id),
        )
        conn.commit()


def is_blocked(user_id: int) -> bool:
    with closing(_connect()) as conn:
        row = conn.execute(
            "SELECT 1 FROM blocked WHERE user_id = ?", (user_id,)
        ).fetchone()
    return row is not None


def get_blocked() -> set:
    with closing(_connect()) as conn:
        rows = conn.execute("SELECT user_id FROM blocked").fetchall()
    return {row[0] for row in rows}


def insert_blocked(user_id: int) -> None:
    with closing(_connect()) as conn:
        conn.execute(
            "INSERT OR IGNORE INTO blocked (user_id) VALUES (?)", (user_id,)
        )
        conn.commit()


def remove_blocked(user_id: int) -> None:
    with closing(_connect()) as conn:
        conn.execute("DELETE FROM blocked WHERE user_id = ?", (user_id,))
        conn.commit()


# ---------------------------------------------------------------- 防刷

class RateLimiter:
    """滑动窗口限流：window 秒内最多 count 条。"""

    def __init__(self, count: int, window: float):
        self.count = count
        self.window = window
        self.hits: dict[int, deque] = defaultdict(deque)

    def allow(self, user_id: int, now: float | None = None) -> bool:
        now = time.monotonic() if now is None else now
        queue = self.hits[user_id]
        while queue and queue[0] <= now - self.window:
            queue.popleft()
        if len(queue) >= self.count:
            return False
        queue.append(now)
        return True


rate_limiter = RateLimiter(RATE_LIMIT_COUNT, RATE_LIMIT_WINDOW)


def is_owner(update: Update) -> bool:
    user = update.effective_user
    return user is not None and user.id == OWNER_ID


OWNER_HELP = (
    "欢迎主人！\n"
    "陌生人发来的消息会转发到这里，你直接回复那条消息，"
    "我就会转回给对方。\n"
    "命令：/block <user_id> 屏蔽，/unblock <user_id> 解除，"
    "/listblocked 查看屏蔽列表。"
)


# ---------------------------------------------------------------- 命令

async def start(update: Update, context: CallbackContext) -> None:
    if is_owner(update):
        await update.message.reply_text(OWNER_HELP)
    else:
        await update.message.reply_text(
            "Welcome! Send me a message and I will pass it on. "
            "Thank you for your patience."
        )


async def help_command(update: Update, context: CallbackContext) -> None:
    if is_owner(update):
        await update.message.reply_text(OWNER_HELP)
    else:
        await update.message.reply_text("You can contact me through this bot.")


async def block(update: Update, context: CallbackContext) -> None:
    if not is_owner(update):
        return  # 非主人静默忽略，不暴露管理功能
    if not context.args or not context.args[0].isdigit():
        await update.message.reply_text("用法: /block <user_id>（纯数字）")
        return
    user_id = int(context.args[0])
    insert_blocked(user_id)
    await update.message.reply_text(f"已屏蔽用户 {user_id}")


async def unblock(update: Update, context: CallbackContext) -> None:
    if not is_owner(update):
        return
    if not context.args or not context.args[0].isdigit():
        await update.message.reply_text("用法: /unblock <user_id>（纯数字）")
        return
    user_id = int(context.args[0])
    remove_blocked(user_id)
    await update.message.reply_text(f"已解除屏蔽用户 {user_id}")


async def listblocked(update: Update, context: CallbackContext) -> None:
    if not is_owner(update):
        return
    blocked = get_blocked()
    if not blocked:
        await update.message.reply_text("没有屏蔽用户")
    else:
        text = "屏蔽用户列表:\n" + "\n".join(str(uid) for uid in sorted(blocked))
        await update.message.reply_text(text)


# ---------------------------------------------------------------- 转发

async def message_handler(update: Update, context: CallbackContext) -> None:
    message = update.message
    if message is None or message.from_user is None:
        return
    # 只处理私聊；群聊消息一律忽略，避免逻辑混乱。
    if message.chat.type != "private":
        return

    if is_owner(update):
        await _handle_owner_reply(update, context)
    else:
        await _handle_stranger_message(update, context)


async def _handle_owner_reply(update: Update, context: CallbackContext) -> None:
    message = update.message
    if not message.reply_to_message:
        await message.reply_text(
            "请直接在要回复的那条转发消息上点“回复”，我会转给来源者。"
        )
        return
    original_chat_id = get_mapping(message.reply_to_message.message_id)
    if original_chat_id is None:
        await message.reply_text(
            "找不到原用户。请确认你回复的是我转发过来的消息（来源说明或内容本身都可以）。"
        )
        return
    try:
        # copy_message 能原样复制文字、图片、语音、视频、文件、贴纸、
        # 动图、位置等所有类型，不用逐个类型处理，也不会超长。
        await context.bot.copy_message(
            chat_id=original_chat_id,
            from_chat_id=message.chat.id,
            message_id=message.message_id,
        )
        await message.reply_text("已转发给消息来源者！")
    except Exception as exc:  # noqa: BLE001 - 要把失败原因告诉主人
        logger.error("主人回复转发失败: %s", exc)
        await message.reply_text(f"转发失败: {exc}")


async def _handle_stranger_message(update: Update, context: CallbackContext) -> None:
    message = update.message
    user = message.from_user

    if is_blocked(user.id):
        logger.info("忽略屏蔽用户 %s 的消息", user.id)
        return
    if not rate_limiter.allow(user.id):
        logger.info("用户 %s 发送太频繁，已限流", user.id)
        return

    username = f"@{user.username}" if user.username else "无用户名"
    info = f"来自 {username} (ID: {user.id}, 姓名: {user.first_name or '未知'})"
    try:
        info_msg = await context.bot.send_message(OWNER_ID, text=info)
        copied = await context.bot.copy_message(
            chat_id=OWNER_ID,
            from_chat_id=message.chat.id,
            message_id=message.message_id,
        )
        # 来源说明和内容两条都记映射，主人回复任意一条都能找到人。
        insert_mapping(info_msg.message_id, message.chat.id)
        insert_mapping(copied.message_id, message.chat.id)
        logger.info("转发成功: 用户 %s -> 主人", user.id)
    except Exception as exc:  # noqa: BLE001
        logger.error("陌生人消息转发失败 (用户 %s): %s", user.id, exc)
        await message.reply_text(
            "Sorry, your message could not be delivered. Please try again later."
        )


async def error_handler(update: object, context: CallbackContext) -> None:
    logger.error("处理更新时出错: %s", context.error)


# ---------------------------------------------------------------- 启动

def main() -> None:
    init_db()
    application = Application.builder().token(CONFIG["token"]).build()

    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("help", help_command))
    application.add_handler(CommandHandler("block", block))
    application.add_handler(CommandHandler("unblock", unblock))
    application.add_handler(CommandHandler("listblocked", listblocked))
    # 只处理新消息，忽略编辑、频道帖子等其它更新。
    application.add_handler(
        MessageHandler(
            filters.UpdateType.MESSAGE & ~filters.COMMAND, message_handler
        )
    )
    application.add_error_handler(error_handler)

    if CONFIG["mode"] == "webhook":
        # secret_token 是关键：Telegram 每次推送都会带上它，
        # 没有它的人伪造不了更新。千万不要去掉。
        application.run_webhook(
            listen=CONFIG["listen_host"],
            port=CONFIG["port"],
            url_path="/webhook",
            webhook_url=CONFIG["webhook_url"],
            secret_token=CONFIG["webhook_secret"],
            cert=CONFIG["cert"],
            key=CONFIG["key"],
        )
    else:
        # polling：机器人主动去 Telegram 拉消息，不需要域名和证书。
        application.run_polling()


if __name__ == "__main__":
    main()

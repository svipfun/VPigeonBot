# VPigeonBot — Telegram 私聊转发机器人

陌生人给机器人发消息 → 机器人转发给你 → 你回复那条消息 → 机器人转回给对方。
对方看不到你的真实账号，你可以安心回复，也可以用 `/block` 屏蔽骚扰者。

支持文字、图片、语音、视频、文件、贴纸、动图、位置等所有消息类型。

**照着下面做，10 分钟能跑起来。不需要域名，不需要证书。**

---

## 第 0 步：准备三样东西

1. **机器人 Token**：在 Telegram 找 [@BotFather](https://t.me/BotFather)，发 `/newbot`，按提示起名字，最后它会给你一串 Token（形如 `123456789:AAE...`）。**这串东西等于机器人密码，不要发给任何人。**
2. **你自己的数字 ID**：找 [@userinfobot](https://t.me/userinfobot)，发任意消息，它会回你的 ID（纯数字）。
3. **一台能一直开机的电脑或服务器**（家里电脑、VPS 都行），装了 Python 3.10 或更高版本。查版本：

```bash
python3 --version
```

## 第 1 步：下载代码

```bash
git clone https://github.com/svipfun/VPigeonBot.git
cd VPigeonBot
```

没有 git 的话，在 GitHub 页面点绿色 **Code** 按钮 → **Download ZIP**，解压后进入文件夹也一样。

## 第 2 步：安装依赖

```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

Windows 用户第二行换成：`venv\Scripts\activate`

## 第 3 步：填写配置

```bash
cp .env.example .env
nano .env
```

只需要填前两项：

```ini
BOT_TOKEN=把你的Token粘贴到这里
OWNER_ID=把你的数字ID填到这里
MODE=polling
```

保存退出（nano 里按 `Ctrl+O` 回车，再 `Ctrl+X`）。然后把 `.env` 权限收紧，防止别人看到：

```bash
chmod 600 .env
set -a; source .env; set +a
```

> `.env` 里有你的 Token。不要把它发给别人，也不要提交到 GitHub（`.gitignore` 已经帮你挡住了）。

## 第 4 步：启动

```bash
python3 VPigeonBot.py
```

看到日志正常滚动、没有报错，就是跑起来了。这个窗口要一直开着，关掉机器人就停了（长期运行看下一步）。

## 第 5 步：测试

1. 用**另一个账号**（或请朋友）给你的机器人发 `/start`，再随便发一句话
2. 你的账号应该收到两条：一条来源说明，一条对方的消息内容
3. 在那条消息上点**回复**，打字发送
4. 对方应该收到你的回复 —— 成功！

## 第 6 步：长期运行（Linux 服务器，推荐）

用 systemd 让机器人开机自启、崩溃自动重启。先确认你代码的实际路径（下面假设在 `/opt/VPigeonBot`，按你的改）：

```bash
sudo tee /etc/systemd/system/vpigeonbot.service > /dev/null <<'EOF'
[Unit]
Description=VPigeonBot Telegram forwarding bot
After=network-online.target

[Service]
WorkingDirectory=/opt/VPigeonBot
EnvironmentFile=/opt/VPigeonBot/.env
ExecStart=/opt/VPigeonBot/venv/bin/python3 VPigeonBot.py
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF

sudo systemctl daemon-reload
sudo systemctl enable --now vpigeonbot
sudo systemctl status vpigeonbot
```

看日志：`journalctl -u vpigeonbot -f`

> 小提示：别用 root 账号长期跑。建个普通用户，把代码目录给它，服务里加一行 `User=你的用户名` 更安全。

---

## 主人命令

| 命令 | 作用 |
|---|---|
| `/block <user_id>` | 屏蔽某人（ID 在来源说明里能看到） |
| `/unblock <user_id>` | 解除屏蔽 |
| `/listblocked` | 查看屏蔽列表 |

防刷保护内置：每个陌生人每分钟最多转发 10 条，超出的自动丢弃。

## 常见问题

**启动就报错退出？**
报错信息会直接告诉你哪项没填好，对照 `.env.example` 检查 `.env`。最常见的是 Token 粘贴时多了空格、OWNER_ID 填成了用户名而不是数字。

**机器人不回消息？**
- 确认程序还在运行、日志没有报错
- 同一个机器人**只能跑一个实例**。如果你在两个地方同时启动，会互相抢消息。先停掉多余的那个
- 之前用过 webhook 模式的话，polling 会被顶掉。浏览器打开 `https://api.telegram.org/bot<你的Token>/deleteWebhook` 清掉再启动

**主人回复了，对方没收到？**
确认你是**回复**（长按/右键选 Reply）那条转发消息，而不是直接发新消息。回复来源说明或内容本身都可以。

**Token 泄漏了怎么办？**
立刻找 @BotFather 发 `/revoke` 作废旧 Token，拿到新的填回 `.env` 重启。旧的作废后立刻失效。

**怎么更新到新版本？**
```bash
git pull
source venv/bin/activate
pip install -r requirements.txt
sudo systemctl restart vpigeonbot
```
更新出问题想回退：`git log --oneline` 看历史，`git checkout <旧版本号>` 切回去。

---

## 进阶：webhook 模式（可选）

polling 模式机器人主动拉消息，简单但有几秒延迟。webhook 是 Telegram 主动推送，实时，但需要**域名 + HTTPS**。

1. 域名解析到服务器，装 Nginx 并配好 HTTPS 证书（certbot 免费）
2. Nginx 把 `https://你的域名/webhook` 反代到 `http://127.0.0.1:8443/webhook`
3. 生成随机密钥：`openssl rand -hex 32`
4. `.env` 改成：

```ini
MODE=webhook
WEBHOOK_URL=https://你的域名/webhook
WEBHOOK_SECRET=上一步生成的随机密钥
LISTEN_HOST=127.0.0.1
PORT=8443
```

5. 重启机器人。浏览器打开 `https://api.telegram.org/bot<你的Token>/getWebhookInfo`，看到 `"url"` 是你的地址、没有 `last_error_message` 就是成功

⚠️ `WEBHOOK_SECRET` 千万不能省：没有它，任何人都能伪造 Telegram 消息冒充你给机器人下命令。

---

## 安全须知

- Token 只放在 `.env` 里，权限 `600`，不进代码、不进 Git、不发聊天
- 屏蔽名单和消息映射存在本地 `VPigeonBot.db`，别把这个文件发给别人
- 机器人只处理私聊，群聊消息一律忽略

## 许可证

GPL-3.0，见 [LICENSE](LICENSE)。

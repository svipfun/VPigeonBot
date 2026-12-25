"""基础单元测试：限流、主人判断、数据库。

运行：python -m pytest tests/ -q
不需要真实 Token：导入前先塞一个假的 telegram 模块和假配置。
"""

import os
import sys
import types

# 在导入 VPigeonBot 之前准备假环境
os.environ.setdefault("BOT_TOKEN", "123456:fake-token-for-tests")
os.environ.setdefault("OWNER_ID", "10001")
os.environ.setdefault("DB_FILE", ":memory:")

telegram = types.ModuleType("telegram")
telegram.Update = object
sys.modules.setdefault("telegram", telegram)

ext = types.ModuleType("telegram.ext")
for name in ("Application", "CallbackContext", "CommandHandler",
             "MessageHandler", "filters"):
    setattr(ext, name, object)
sys.modules.setdefault("telegram.ext", ext)

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import VPigeonBot as bot  # noqa: E402


def test_rate_limiter_blocks_after_limit():
    limiter = bot.RateLimiter(count=3, window=60)
    assert limiter.allow(1, now=0)
    assert limiter.allow(1, now=1)
    assert limiter.allow(1, now=2)
    assert not limiter.allow(1, now=3)      # 第 4 条被限流
    assert limiter.allow(2, now=3)          # 其他用户不受影响
    assert limiter.allow(1, now=61)         # 窗口过后恢复


def test_is_owner():
    class FakeUser:
        def __init__(self, uid):
            self.id = uid

    class FakeUpdate:
        def __init__(self, uid):
            self.effective_user = FakeUser(uid)

    assert bot.is_owner(FakeUpdate(10001))
    assert not bot.is_owner(FakeUpdate(99999))

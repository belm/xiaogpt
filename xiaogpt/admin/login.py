"""Renew Xiaomi credentials interactively, without exposing them to the browser."""

import asyncio
import logging
import os
import tempfile
from getpass import getpass
from pathlib import Path

from xiaogpt.config import Config
from xiaogpt.xiaogpt import MiGPT


async def renew():
    logging.disable(logging.CRITICAL)
    cfg = Config(**Config.read_from_file("xiao_config.yaml"))
    cfg.account = getpass("小米账号 › ").strip()
    cfg.password = getpass("小米密码 › ")
    if not cfg.account or not cfg.password:
        raise SystemExit("已取消。")
    with tempfile.TemporaryDirectory(dir=Path.home()) as tmp:
        speaker = MiGPT(cfg)
        speaker.mi_token_home = Path(tmp) / "session"
        try:
            await speaker.init_all_data()
            if not speaker.device_id or not speaker.mi_token_home.is_file():
                raise SystemExit("找不到配置的音箱，保留原有登录信息。")
            os.replace(speaker.mi_token_home, Path.home() / ".mi.token")
        finally:
            await speaker.close()


if __name__ == "__main__":
    os.umask(0o077)
    try:
        asyncio.run(renew())
    except KeyboardInterrupt:
        raise SystemExit("已取消。") from None
    except Exception as exc:
        raise SystemExit(
            f"登录未成功（{type(exc).__name__}），保留原有登录信息。"
        ) from None

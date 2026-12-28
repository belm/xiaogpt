import argparse
import asyncio
import logging
import os
import signal
import sys
from pathlib import Path

from aiohttp import web

from .runtime import Runtime
from .server import create_app
from .settings import Settings
from .store import Store
from .tailnet import TAILNET_KEY, Tailnet


async def serve(runtime, port, tailscale_user):
    app = create_app(runtime)
    if tailscale_user:
        network = app[TAILNET_KEY] = Tailnet(tailscale_user)
    runner = web.AppRunner(app, access_log=None, shutdown_timeout=8)
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stop.set)
    await runner.setup()
    try:
        await web.TCPSite(runner, "127.0.0.1", port).start()
        if not tailscale_user:
            await stop.wait()
            return
        previous = ""
        while not stop.is_set():
            await network.refresh(runner, port)
            if network.host != previous:
                runtime.store.event(
                    f"Tailscale 已监听 {network.host}:{port}"
                    if network.host
                    else "Tailscale 暂不可用，仅本机可访问，将自动重试"
                )
                previous = network.host
            try:
                await asyncio.wait_for(stop.wait(), 30 if network.host else 10)
            except TimeoutError:
                pass
    finally:
        await runner.cleanup()


def main():
    from keyring.backends.macOS import Keyring

    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--home", type=Path, default=Path.home() / "Library/Application Support/XiaoGPT"
    )
    parser.add_argument("--port", type=int, default=17321)
    parser.add_argument("--tailscale-user", type=int)
    args = parser.parse_args()
    os.umask(0o077)
    # Don't duplicate transcripts or remote error bodies in service logs.
    logging.getLogger("miservice").disabled = True
    settings = Settings(args.home / "xiao_config.yaml", Keyring())
    store = Store(args.home / "console.sqlite3")
    runtime = Runtime(settings, store, native_notifications=sys.platform == "darwin")
    asyncio.run(serve(runtime, args.port, args.tailscale_user))


if __name__ == "__main__":
    main()

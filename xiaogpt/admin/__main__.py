import argparse
import logging
import os
from pathlib import Path

from aiohttp import web

from .runtime import Runtime
from .server import create_app
from .settings import Settings
from .store import Store


def main():
    from keyring.backends.macOS import Keyring

    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--home", type=Path, default=Path.home() / "Library/Application Support/XiaoGPT"
    )
    parser.add_argument("--port", type=int, default=17321)
    args = parser.parse_args()
    os.umask(0o077)
    # Don't duplicate transcripts or remote error bodies in service logs.
    logging.getLogger("miservice").disabled = True
    settings = Settings(args.home / "xiao_config.yaml", Keyring())
    store = Store(args.home / "console.sqlite3")
    web.run_app(
        create_app(Runtime(settings, store)),
        host="127.0.0.1",
        port=args.port,
        access_log=None,
        print=None,
        shutdown_timeout=8,
    )


if __name__ == "__main__":
    main()

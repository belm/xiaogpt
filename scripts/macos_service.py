"""Install the per-user LaunchAgent without requiring root or an open Terminal."""

import argparse
import os
import plistlib
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HOME = Path.home()
APP = HOME / "Library/Application Support/XiaoGPT"
LABEL = "local.xiaogpt.console"
PLIST = HOME / "Library/LaunchAgents" / (LABEL + ".plist")
DOMAIN = "gui/" + str(os.getuid())
TARGET = DOMAIN + "/" + LABEL
UV = HOME / ".local/bin/uv"
PYTHON = APP / "venv/bin/python"
PORT = 17321


def loaded():
    return (
        subprocess.run(["launchctl", "print", TARGET], capture_output=True).returncode
        == 0
    )


def stop():
    if loaded():
        subprocess.run(["launchctl", "bootout", TARGET], check=True)
        for _ in range(50):
            if not loaded():
                break
            time.sleep(0.1)


def prepare():
    APP.mkdir(mode=0o700, parents=True, exist_ok=True)
    APP.chmod(0o700)
    if not PYTHON.exists():
        subprocess.run(
            [
                UV,
                "venv",
                "--offline",
                "--python",
                "/opt/homebrew/bin/python3",
                APP / "venv",
            ],
            check=True,
        )
    subprocess.run(
        [
            UV,
            "pip",
            "install",
            "--offline",
            "--quiet",
            "--python",
            PYTHON,
            "-r",
            ROOT / "requirements.txt",
            "keyring==25.7.0",
        ],
        check=True,
    )
    shutil.copytree(
        ROOT / "xiaogpt",
        APP / "xiaogpt",
        dirs_exist_ok=True,
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.log"),
    )
    config = APP / "xiao_config.yaml"
    if not config.exists():
        shutil.copyfile(ROOT / config.name, config)
    config.chmod(0o600)
    subprocess.run(
        [PYTHON, "-B", "-m", "xiaogpt.admin", "--help"],
        cwd=APP,
        check=True,
        stdout=subprocess.DEVNULL,
    )
    plist = {
        "Label": LABEL,
        "ProgramArguments": [
            str(PYTHON),
            "-B",
            "-u",
            "-m",
            "xiaogpt.admin",
            "--port",
            str(PORT),
        ],
        "WorkingDirectory": str(APP),
        "EnvironmentVariables": {
            "HOME": str(HOME),
            "PATH": "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin",
            "NO_PROXY": "localhost,127.0.0.1",
            "no_proxy": "localhost,127.0.0.1",
        },
        "RunAtLoad": True,
        "KeepAlive": True,
        "ThrottleInterval": 10,
        "Umask": 0o077,
        "ExitTimeOut": 15,
        "StandardOutPath": "/dev/null",
        "StandardErrorPath": str(APP / "service-error.log"),
    }
    PLIST.parent.mkdir(exist_ok=True)
    PLIST.write_bytes(plistlib.dumps(plist))
    PLIST.chmod(0o600)
    subprocess.run(["plutil", "-lint", PLIST], check=True)


def start():
    if not loaded():
        subprocess.run(["launchctl", "enable", TARGET], check=True)
        subprocess.run(["launchctl", "bootstrap", DOMAIN, PLIST], check=True)
    print(f"XiaoGPT  http://127.0.0.1:{PORT}")


def main():
    if sys.platform != "darwin" or os.getuid() == 0:
        raise SystemExit("请在 Mac 当前用户账号下运行，无需 sudo。")
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "action", choices=["install", "prepare", "start", "stop", "status", "uninstall"]
    )
    action = parser.parse_args().action
    if action in ("install", "prepare"):
        prepare()
    if action in ("install", "stop", "uninstall"):
        stop()
    if action == "uninstall":
        PLIST.unlink(missing_ok=True)
        print("已卸载启动项。配置、对话记录和钥匙串条目均已保留。")
    if action in ("install", "start"):
        start()
    if action == "status":
        print("已加载" if loaded() else "未加载")


if __name__ == "__main__":
    main()

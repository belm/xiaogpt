"""Install the per-user LaunchAgent without requiring root or an open Terminal."""

import argparse
import json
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


def tailscale_args(enable):
    if enable is None and PLIST.exists():
        args = plistlib.loads(PLIST.read_bytes())["ProgramArguments"]
        if "--tailscale-user" in args:
            return [
                "--tailscale-user",
                str(int(args[args.index("--tailscale-user") + 1])),
            ]
    if not enable:
        return []
    try:
        output = subprocess.run(
            ["tailscale", "status", "--json"],
            capture_output=True,
            timeout=5,
            check=True,
        )
        status = json.loads(output.stdout)
        node = status["Self"]
        if (
            status["BackendState"] == "Running"
            and not node.get("Tags")
            and int(node["UserID"]) > 0
        ):
            return ["--tailscale-user", str(int(node["UserID"]))]
    except (OSError, subprocess.SubprocessError, KeyError, TypeError, ValueError):
        pass
    raise SystemExit("请先启动 Tailscale，并用个人账号登录后重试。")


def prepare(tailscale=None, semantic=False):
    network = tailscale_args(tailscale)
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
    if semantic:
        subprocess.run(
            [
                UV,
                "pip",
                "install",
                "--only-binary",
                ":all:",
                "--python",
                PYTHON,
                "onnxruntime==1.32.0",
                "tokenizers==1.0.1",
            ],
            check=True,
        )
        subprocess.run(
            [PYTHON, "-B", ROOT / "xiaogpt/admin/semantic.py"], cwd=APP, check=True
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
            *network,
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
        "action",
        choices=[
            "install",
            "prepare",
            "start",
            "stop",
            "status",
            "uninstall",
            "reset-password",
        ],
    )
    parser.add_argument("--tailscale", action=argparse.BooleanOptionalAction)
    parser.add_argument(
        "--semantic", action="store_true", help="安装本机中文语义检索组件和模型"
    )
    args = parser.parse_args()
    action = args.action
    if args.semantic and action not in ("install", "prepare"):
        parser.error("--semantic 仅用于 install 或 prepare")
    if args.tailscale is not None and action not in ("install", "prepare"):
        parser.error(
            "请使用 install --tailscale 或 install --no-tailscale 切换监听地址"
        )
    if action == "reset-password":
        subprocess.run(
            [PYTHON, "-B", "-m", "xiaogpt.admin.account"], cwd=APP, check=True
        )
        return
    if action in ("install", "prepare"):
        prepare(args.tailscale, args.semantic)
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

#!/bin/zsh
set -eu
cd "${0:A:h}"
umask 077
if [[ -f "$HOME/Library/LaunchAgents/local.xiaogpt.console.plist" ]]; then
    if [[ "${1:-}" == "--login" ]]; then
        exec ./重新登录小米.command
    fi
    /opt/homebrew/bin/python3 -B scripts/macos_service.py start
    for attempt in {1..40}; do
        if /usr/bin/curl --silent --fail --noproxy '*' --max-time 1 http://127.0.0.1:17321/ >/dev/null; then
            exec /usr/bin/open http://127.0.0.1:17321/
        fi
        sleep 0.25
    done
    echo "服务尚未就绪，请查看 ~/Library/Application Support/XiaoGPT/service-error.log"
    exit 1
fi
exec "$HOME/.local/bin/uv" run --offline --no-project --isolated --python /opt/homebrew/bin/python3 --with-requirements requirements.txt --with keyring python -B -u -c '
import logging, os, sys
from getpass import getpass
from pathlib import Path
from keyring.backends.macOS import Keyring
import yaml
from xiaogpt.admin.tailnet import bypass_model_proxy

with open("xiao_config.yaml") as f:
    config = yaml.safe_load(f)
ring = Keyring()
key_envs = set()

def load_key(profile, env):
    bypass_model_proxy(profile["api_base"])
    if env in key_envs:
        sys.exit("请为每个模型指定独立的密钥环境变量，重复项为 " + env)
    secret = ring.get_password("xiaomi-sound.llm", profile["api_base"])
    if not secret:
        sys.exit("钥匙串中没有 " + profile["model"] + " 对应的密钥。")
    os.environ[env] = secret
    key_envs.add(env)

load_key(config, "OPENAI_API_KEY")
for profile in config.get("keyword_models", {}).values():
    load_key(profile, profile["api_key_env"])
token = Path(os.environ.get("XIAOGPT_MI_TOKEN_PATH", Path.home() / ".mi.token"))
if not token.is_file() or "--login" in sys.argv:
    if "--login" in sys.argv:
        sys.argv.remove("--login")
    print("XiaoGPT · OH2P · 小米登录。凭据输入时隐藏，登录会话由 MiService 缓存。")
    os.environ["MI_USER"] = getpass("小米账号 › ").strip()
    os.environ["MI_PASS"] = getpass("小米密码 › ")
    if not os.environ["MI_USER"] or not os.environ["MI_PASS"]:
        sys.exit("已取消。")

from xiaogpt.cli import main
for name in ("MI_USER", "MI_PASS"):
    os.environ.pop(name, None)
logging.getLogger("miservice").disabled = True
try:
    main()
except KeyboardInterrupt:
    print("XiaoGPT 已停止。")
except Exception as exc:
    import re
    match = re.search(r"code[^0-9-]{1,6}(-?\d{1,8})\b",str(exc))
    code = f" 错误码 {match[1]}" if match else ""
    sys.exit(f"XiaoGPT 运行失败（{type(exc).__name__}）{code}。已隐藏详细响应。")
' --config xiao_config.yaml "$@"

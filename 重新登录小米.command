#!/bin/zsh
set -eu
umask 077
app="$HOME/Library/Application Support/XiaoGPT"
if [[ ! -e "$app/venv/bin/python" ]]; then
    echo "请先安装 XiaoGPT 后台服务。"
    exit 1
fi
cd "$app"
./venv/bin/python -B -m xiaogpt.admin.login
if launchctl print "gui/$(id -u)/local.xiaogpt.console" >/dev/null 2>&1; then
    launchctl kickstart -k "gui/$(id -u)/local.xiaogpt.console"
fi
echo "已更新小米登录凭据。"

# 在终端运行 XiaoGPT

[返回首页](../README.md) · [安装 Mac 管理后台](../README.md#快速接入)

适合想直接运行 Python 脚本或调试音箱连接的用户。命令行进程在前台运行，按 `Ctrl+C` 退出。它使用独立的临时会话，不提供网页、后台共享记忆和日程管理。同一台音箱只保留一个监听进程。

## 安装和配置

在仓库根目录使用 Python 3.12–3.14。以下示例适用于 macOS 或 Linux。

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python xiaogpt.py --help
```

为避免覆盖常驻服务的初始配置，把命令行配置放在仓库外。这里复用 [精简模板](macos.example.yaml)，它已包含兼容接口、同音触发和小米播报配置。

```bash
mkdir -p "$HOME/.config/xiaogpt"
cp -n docs/macos.example.yaml "$HOME/.config/xiaogpt/cli.yaml"
chmod 600 "$HOME/.config/xiaogpt/cli.yaml"
```

用文本编辑器打开 `~/.config/xiaogpt/cli.yaml`，按实际情况替换以下字段。

| 字段 | 含义 |
| --- | --- |
| `hardware`、`mi_did` | 音箱型号和带引号的数字设备编号。虚拟环境中可运行 `python -m miservice mina` [查找设备](guide.md#查找音箱和修改生效配置) |
| `api_base` | 兼容接口的基础地址，如 `https://api.example.com/v1`，需替换 |
| `model` | 使用 `provider:model` 格式。调用兼容接口时保留 `openai:`，替换其后的模型 ID |
| `api_format` | 根据接口选 `chat` 或 `responses` |
| `keyword`、`keyword_match` | 例如 `["小弟"]` 和 `pinyin`。`exact` 为精确匹配，`auto` 对重叠词自动启用同音匹配 |

## 登录和启动

可以通过环境变量 `MI_USER`、`MI_PASS` 和 `OPENAI_API_KEY` 传入小米账号、密码和上述兼容接口的密钥。不要将真实凭据放进仓库或直接写在命令行参数中。

在 zsh 或 Bash 中可用以下方式临时输入，输入时屏幕不显示字符。已有可用的小米登录缓存时，前两项可以直接回车。

```bash
(
  umask 077
  printf '小米账号 › '
  read -rs MI_USER
  printf '\n小米密码 › '
  read -rs MI_PASS
  printf '\n模型密钥 › '
  read -rs OPENAI_API_KEY
  printf '\n'
  export MI_USER MI_PASS OPENAI_API_KEY
  python xiaogpt.py --config "$HOME/.config/xiaogpt/cli.yaml"
)
```

登录会话默认缓存在 `~/.mi.token`。看到程序开始监听后，先唤醒小爱音箱，再说「小弟，月亮为什么会变圆？」。如果密钥只保存在 Mac 后台的钥匙串中，直接运行这个 Python 入口时仍需提供密钥。

更多参数、语音合成选项和 `keyword_models` 多助手示例见 [完整命令行模板](../xiao_config.yaml.example) 与 [配置定义](../xiaogpt/config.py)。如用完整模板配合环境变量登录，请删去模板里空的 `account`、`password` 两行，避免覆盖环境变量。

## 容器入口

本仓库的 [Dockerfile](../Dockerfile) 运行 `pdm run xiaogpt.py`，接收相同的命令行参数。容器把登录会话保存在 `/config/.mi.token`，可挂载独立的私有目录到 `/config`，再传入 `--config /config/cli.yaml`。镜像中声明的 `9527` 端口不提供 Mac 管理后台。

默认 `tts: mi` 使用小米播报。改用第三方语音合成时，音箱需要从容器拉取音频。将 `XIAOGPT_HOSTNAME` 设为音箱可访问的宿主机局域网地址，并把 `9527` 映射到宿主机的同一端口。请限制音频端口的访问范围。

Dockerfile 会把构建目录复制进镜像。构建时请仅使用干净的已跟踪源码，例如在仓库根目录执行 `git archive HEAD | docker build -t xiaogpt-cli -`，将真实配置和登录文件留在镜像之外。

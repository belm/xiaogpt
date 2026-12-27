# xiaogpt

[![PyPI](https://img.shields.io/pypi/v/xiaogpt?style=flat-square)](https://pypi.org/project/xiaogpt)
[![Docker Image Version (latest by date)](https://img.shields.io/docker/v/yihong0618/xiaogpt?color=%23086DCD&label=docker%20image)](https://hub.docker.com/r/yihong0618/xiaogpt)

<https://user-images.githubusercontent.com/15976103/226803357-72f87a41-a15b-409e-94f5-e2d262eecd53.mp4>

Play ChatGPT and other LLM with Xiaomi AI Speaker

![image](https://user-images.githubusercontent.com/15976103/220028375-c193a859-48a1-4270-95b6-ef540e54a621.png)
![image](https://user-images.githubusercontent.com/15976103/226802344-9c71f543-b73c-4a47-8703-4c200c434dec.png)

## macOS 本机管理后台

在已安装服务的 Mac 上，双击 `启动小爱.command` 或打开 [XiaoGPT 管理后台](http://127.0.0.1:17321/)。同一台音箱只需一个监听进程。关闭浏览器和终端后服务仍会运行，登录 macOS 时自动启动，异常退出后由 launchd 重新拉起。退出登录或电脑休眠期间无法监听。

- **运行概览** 显示最近一次成功获取小米会话的时间，支持暂停和恢复监听。暂停状态在重启后保留。
- **语音助手** 可以管理触发词、模型、兼容接口、密钥和提示词。可先测试连接，再保存配置。相同接口地址共用一个 macOS 钥匙串条目，编辑时密钥留空即可沿用。保存变更后监听器会重新连接。
- **对话记录** 可按来源和助手筛选，支持搜索问答及逐条删除。默认在本机保留 30 天，只记录启用后交给模型的语音提问和后台文字对话。模型请求会发送到对应的接口。
- **共享记忆** 多个助手可以共用长期偏好和最近几轮对话。「共享设置」中可以选择参与的助手，开启从新增对话自动整理记忆。
- **服务设置** 可以调整 AI 回答音量、音箱参数和记录保留时间。缩短期限会清理超期记录，选择“不再记录”会保留现有记录并暂停自动清理。
- **运行日志** 可查看连接、重试和配置变更。小米登录过期时，双击 `重新登录小米.command` 并在终端完成验证。

后台默认仅监听 `127.0.0.1:17321`，没有单独的网页登录密码，请在受信任的 Mac 上使用。生效的配置和记录分别位于 `~/Library/Application Support/XiaoGPT/` 下的 `xiao_config.yaml` 和 `console.sqlite3`。首次安装从项目目录复制配置，以后更新代码会保留后台配置和记录。

本机安装脚本使用 `/opt/homebrew/bin/python3` 和 `~/.local/bin/uv` 的离线依赖缓存。安装前准备好项目配置及小米登录会话，并停止原有的前台监听脚本。首次安装或更新依赖时可先联网运行第一条命令，已有缓存时直接执行 `install`。

```bash
~/.local/bin/uv run --no-project --isolated --python /opt/homebrew/bin/python3 --with-requirements requirements.txt --with keyring==25.7.0 python -c "import pypinyin"
python3 scripts/macos_service.py install    # 安装或更新并启动
python3 scripts/macos_service.py status     # 查看启动项是否已加载
python3 scripts/macos_service.py stop       # 暂停整个服务，直到再次启动或登录
python3 scripts/macos_service.py start      # 启动服务
python3 scripts/macos_service.py uninstall  # 移除启动项，保留配置、记录和密钥
```

### 让不同助手接着聊

打开 [共享记忆](http://127.0.0.1:17321/#memory) → **共享设置**，勾选需要共享的助手，选择最近 3、5 或 10 轮，也可以只共享长期记忆。保存后即可使用。新助手和换了接口地址的助手需重新勾选。

假设两位助手的触发词分别是「小弟」和「小欧」，可以这样说。

1. 「小爱同学，小弟，记住我喜欢清淡的菜。」听到确认后，这条偏好会保存在本机。
2. 「小爱同学，小欧，推荐一道晚餐。」小欧会收到同一条偏好。
3. 「小爱同学，小弟，刚才那道菜怎么做？」小弟会看到小欧的回答。
4. 「小爱同学，小欧，清空上下文。」清空当前入口的近期对话，保留长期记忆。

**长期记忆** 在音箱和后台通用，服务重启后仍会保留。说「记住」「帮我记一下」可以立即保存，也可在对话详情中点击「提取记忆」。单条最多 200 字，共 30 条、合计 2000 字。手动保存或编辑过的条目受保护。手动修改或删除记忆会清空近期上下文。

**最近上下文** 只在运行内存里保留同一入口的成功问答，语音和后台文字各自独立。在同一个后台对话窗口切换参与共享的助手可以接着聊。另开「新对话」并提问会重置后台上下文。闲置 30 分钟或服务重启后重新开始。每轮最多保留问题前 600 字、回答前 1200 字。在共享记忆页可以查看和清空这两组上下文。

**隐私** 记忆指令由本机处理，不请求模型，也不单独写入对话记录。之后每次向参与共享的助手提问，当前模型接口都会收到全部长期记忆和相应的近期上下文。请只选择信任的接口，避免写入密码、密钥等敏感信息。已授权的后台设备可以管理这些记忆。对话记录保留期限与长期记忆独立，关闭记录或删除历史不会删除长期记忆。要停止共享，可取消全部勾选。独立运行的命令行脚本仍使用各自的临时会话。

### 自动整理长期记忆

在 **共享记忆 → 共享设置** 打开 **自动整理长期记忆**，并在服务设置中保留对话记录。此开关默认关闭。开启后直接和任一参与共享的助手聊天即可。所有人共用一份长期记忆。

在 **共享记忆 → 记忆分析模型 → 配置模型** 选择 **统一使用独立模型**。可以从某位助手快速填入，再按需修改模型 ID、接口地址和格式。点击 **测试分析** 会用虚构的样例检查接口能否返回约定的 JSON，不读取真实对话或记忆。保存后立即生效，不会中断音箱监听或改变助手的回答模型。

密钥留空可沿用相同地址的已保存密钥。新填的密钥单独存入 macOS 钥匙串，不会覆盖助手密钥。分析模型的 ID、接口和格式独立保存，以后更改语音助手配置不会改变这些值。切换分析方式或接口地址会取消原先排队的整理任务，保留原始记录和已保存的记忆。

- **交给谁整理** 使用独立模型时，每批会将所有参与共享的助手收到的新增用户发言按时间顺序合并，连同已有长期记忆发给该接口。独立模型不可用时不会改发给其他模型。未配置时，默认由各助手分别整理，切换助手时会分开调用。
- **什么时候整理** 只处理开启后成功完成的新对话。停聊 15 分钟、累计 5 轮、最早一轮等待 30 分钟，满足任一条件就触发后台处理。服务每 15 秒检查一次，没有待处理的对话就不请求模型。重启后会继续处理未完成的任务。
- **如何判断** 每批都对照已有长期记忆，提取用户明确表达的稳定事实和习惯。例如「今晚不喝茶」通常不会改变偏好，「我已经戒茶了」可以更新此前自动提炼的喝茶习惯。模型可能判断有误，在共享记忆页可以查看和纠正。容量不足时依次淘汰最早更新的自动条目，手动条目不会被自动覆盖或淘汰。
- **数据和费用** 整理会产生额外的模型请求，可能收费。不会回扫开启前的记录，也不会把助手回答当作学习材料。常见凭据、明确要求本轮不要记忆的发言会跳过自动整理，仍按普通对话的设置处理。整理失败会在 1 分钟、5 分钟后各重试一次，连续失败会跳过该批并记录异常。
- **如何停止** 关闭自动整理或对话记录会取消待处理任务。取消共享某个助手会取消它的待处理任务。删除对话会取消该条任务。删除长期记忆时会取消所有待整理任务，避免旧内容被重新提炼。以上操作均不会删除其他已保存的长期记忆。

### 查看记忆分析日志

打开 **共享记忆 → 分析日志**。共享记忆页预览最近 3 次，本机最多保留最近 100 次。日志从升级后的下一批自动整理开始记录，不补录历史，也不包含「测试分析」。

点开一条日志，可以看到完成时间、模型、耗时、处理轮数和已有记忆数，以及新增的记忆、更新前后的内容和因容量限制淘汰的条数。记忆没有变化也会记录。每次重试单独列出，失败时显示原因和计划重试时间。

展开 **本批用户发言** 可以回看原话。「引用匹配」表示发言中含有本次写入记忆所引用的原文片段。同一片段出现在多轮时，每轮都会标记。「未引用」只表示没有匹配到这些片段。

分析日志不保存模型的原始回复。发言从原对话中读取，删除对话或记录到期时会一并移除关联批次。手动改写或删除记忆时会清除日志中该条记忆的变更内容。**清空分析日志** 会保留原对话、长期记忆和待整理任务。**运行日志** 只显示整理概况，不展示发言和记忆正文。

### 调整 AI 回答音量

打开 **服务设置 → AI 回答音量**，选择 **自定义**，拖动滑块或用加减按钮微调，然后点击 **保存设置**。所有助手共用这个音量。只改音量时，下次提问生效，当前对话会保留。

- **跟随音箱** 是默认选项，提示和回答都沿用音箱当前音量。
- **1% 到 100%** 会临时调整音箱的整体音量，覆盖等待提示和整段回答。播完后恢复原音量。若检测到你中途手动调了音量，则保留你的调整。读取原音量失败时沿用当前音量，调节或恢复失败会写入运行日志。
- **0%** 跳过 AI 提示和语音播报，仍会请求模型并按对话记录设置保存回答。小爱自身的语音由“打断小爱原生回答”单独控制。

### 触发词听错了字怎么办

先说“小爱同学”唤醒音箱，再说“小欧小欧，为什么会下雨？”。XiaoGPT 在本机检查小米返回的文字开头。默认情况下，像“小欧小欧”“小弟小弟”这样连续重复两次、每次至少两个汉字的触发词按拼音匹配，忽略声调、空格和常见停顿。其他触发词（如“请”“帮我”）默认按文字匹配。

- “小鸥，小欧”“晓欧小哦”“小 O 小 O”都能选中小欧。“小迪小弟”“小 D 小 D”都能选中小弟。
- 只说一次、把两个名字混在一起、在句子中间提到名字或没有接着提问，都不会触发上述两位助手。开启持续对话后，后续提问仍遵循持续对话设置。
- 在 **语音助手 → 触发词测试** 输入小爱识别出的文字，可以查看选中的助手和去掉触发词后的问题。测试只使用已保存的配置，不调用模型、不播报、不写入对话记录。
- 在 **编辑助手** 中可以切换自动、同音或精确匹配。遇到读音也不同的固定错词，比如“小奥小奥”，可把完整写法加入别名，多个别名用逗号分隔。别名按文字匹配，保存时会检查是否与其他助手冲突。

### 使用 Tailscale 访问

在 Mac 上登录 Tailscale，确认终端可以运行 `tailscale ip -4`，再执行 `python3 scripts/macos_service.py install --tailscale`。用同一 Tailscale 账号下的个人设备打开 `http://<Mac 的 Tailscale IPv4>:17321/`。运行日志中也会显示当前地址。获得访问权限的设备可以查看对话和修改配置。

服务只监听本机回环地址和该账号在这台 Mac 上的 Tailscale IPv4。它每 30 秒更新一次个人设备列表，排除带标签的节点和其他账号。断开连接或切换账号后，服务会在下次检查时关闭远程入口，保留本机入口。重新连上原账号后会自动恢复。普通 `install` 会沿用此设置，执行 `python3 scripts/macos_service.py install --no-tailscale` 可恢复为仅本机访问。

## 支持的 AI 类型

LLM 调用统一由 [Republic](https://getrepublic.org) 完成，支持 [Republic 的所有 provider](https://getrepublic.org/providers/)，包括：

- 内置 provider：OpenAI、Anthropic、Google Gemini、DeepSeek、Moonshot（Kimi）、智谱 GLM（`zai`）、OpenRouter、Ollama 等
- xiaogpt 额外注册的 provider：豆包（`doubao`，火山方舟）
- OpenAI 兼容服务：通义千问、Groq、PPIO 派欧云、接口AI 等

## 获取小米音响 DID

| 系统和 Shell   | Linux *sh                                      | Windows CMD 用户                        | Windows PowerShell 用户                         |
| ------------- | ---------------------------------------------- | -------------------------------------- | ---------------------------------------------- |
| 1、安装包     | `pip install miservice==3.0.1`                   | `pip install miservice==3.0.1`           | `pip install miservice==3.0.1`                   |
| 2、设置变量   | `export MI_USER=xxx` <br> `export MI_PASS=xxx` | `set MI_USER=xxx`<br>`set MI_PASS=xxx` | `$env:MI_USER="xxx"` <br> `$env:MI_PASS="xxx"` |
| 3、取得 MI_DID | `miservice list`                                   | `miservice list`                           | `miservice list`                                   |
| 4、设置 MI_DID | `export MI_DID=xxx`                            | `set MI_DID=xxx`                       | `$env:MI_DID="xxx"`                            |

- 注意不同 shell 对环境变量的处理是不同的，尤其是 powershell 赋值时，可能需要双引号来包括值。
- 如果 `miservice list` 在输入正确验证码后仍报 `70016`，请先安装本项目，在交互终端运行 `xiaogpt --hardware 你的音箱型号` 并输入验证码。使用默认 token 路径时，随后运行 `miservice list` 即可复用这次登录。
- 如果获取 did 报错时，请更换一下无线网络，有很大概率解决问题。

## 一点原理

[不用 root 使用小爱同学和 ChatGPT 交互折腾记](https://github.com/yihong0618/gitblog/issues/258)

## 准备

1. LLM 服务的 API key
2. 小爱音响
3. 能正常联网的环境或 proxy
4. Python 3.12–3.14

## 使用

- `pip install -U --force-reinstall xiaogpt[locked]`
- 参考官方 [MiService](https://github.com/Yonsm/MiService) 项目 README 并在本地 terminal 跑 `miservice list` 拿到你音响的 DID 成功 **别忘了设置 export MI_DID=xxx** 这个 MI_DID 用
- 官方 MiService 会优先读取当前用户的 `~/.mi.token`，仅在 token 缺失或认证被拒绝时登录，重新认证会先用保存的 passToken 续期。首次登录或 passToken 也失效时可能需要在交互终端输入短信/邮件验证码；可先运行 `miservice mina` 完成登录。可通过环境变量 `XIAOGPT_MI_TOKEN_PATH` 修改 xiaogpt 使用的 token 路径，Docker 部署见下方说明；有效 token 下重启无需重新输入验证码。升级已有环境时先卸载 `miservice-fork`，避免两个发行包共用 `miservice` 模块造成冲突，再安装项目依赖。
- run `xiaogpt --hardware ${your_hardware}` hardware 你看小爱屁股上有型号，输入进来，如果在屁股上找不到或者型号不对，可以用 `miservice mina` 找到型号
- 跑起来之后就可以问小爱同学问题了，“帮我”或“请”开头的问题，会发送一份给 LLM 然后小爱同学用 tts 回答
- 如果上面不可用，可以尝试用手机抓包，<https://userprofile.mina.mi.com/device_profile/v2/conversation> 找到 cookie 利用 `--cookie '${cookie}'` cookie 别忘了用单引号包裹
- 默认用目前 ubus, 如果你的设备不支持 ubus 可以使用 `--use_command` 来使用 command 来 tts
- 使用 `--mute_xiaoai` 选项，可以快速停掉小爱的回答
- 使用 `--account ${account} --password ${password}`
- 如果有能力可以自行替换唤醒词，也可以去掉唤醒词
- LLM 调用统一使用 [Republic](https://getrepublic.org)，用 `--model provider:model` 指定模型，默认 `openai:gpt-4o-mini`。支持的 provider 见 [Republic provider 列表](https://getrepublic.org/providers/)，如 `openai`、`anthropic`、`google`、`deepseek`、`moonshot`、`zai`、`openrouter`、`ollama` 等
- 用 `--api_key` 指定 API key，不指定时读取环境变量 `REPUBLIC_<PROVIDER>_API_KEY`（如 `REPUBLIC_DEEPSEEK_API_KEY`）；`openai` 还会读取 `OPENAI_API_KEY`，`doubao` 还会读取 `ARK_API_KEY`
- 如果你遇到了墙需要用 Cloudflare Workers 替换 api_base 请使用 `--api_base ${url}` 来替换。 **请注意，此处你输入的 api 应该是'`https://xxxx/v1`'的字样，域名需要用引号包裹**
- 其他 OpenAI 兼容的服务（通义千问、Groq、PPIO、接口AI 等）用 `openai:<模型名> --api_base <服务地址> --api_format chat` 接入
- 可以跟小爱说 `开始持续对话` 自动进入持续对话状态，`结束持续对话` 结束持续对话状态。
- 可以使用 `--tts edge` 来获取更好的 tts 能力
- 可以使用 `--tts fish --fish_api_key <your-fish-key> --fish_voice_key <fish-voice>` 来获取 [fish-audio](https://fish.audio/) 能力 (如何获取 fish voice 见下)
- 可以使用 `--tts openai`、`--tts azure` 等第三方 TTS，所需的 key 等参数通过配置文件中的 `tts_options` 传入，见下方 [第三方 TTS](#第三方-tts)

e.g.

```shell
export OPENAI_API_KEY=${your_api_key}
xiaogpt --hardware LX06
# or
xiaogpt --hardware LX06 --cookie ${cookie}
# 如果你想直接输入账号密码
xiaogpt --hardware LX06 --account ${your_xiaomi_account} --password ${your_password}
# 如果你想 mute 小米的回答
xiaogpt --hardware LX06  --mute_xiaoai
# 使用流式响应，获得更快的响应
xiaogpt --hardware LX06  --mute_xiaoai --stream
# 如果你想使用 google 的 gemini
xiaogpt --hardware LX06  --mute_xiaoai --model google:gemini-2.0-flash --api_key ${gemini_key}
# 如果你想使用 DeepSeek
xiaogpt --hardware LX06  --mute_xiaoai --model deepseek:deepseek-chat --api_key ${deepseek_key}
# 如果你想使用 kimi
xiaogpt --hardware LX06  --mute_xiaoai --model moonshot:kimi-latest --api_key ${moonshot_api_key}
# 如果你想使用智谱 GLM（国内平台需指定 api_base）
xiaogpt --hardware LX06  --mute_xiaoai --model zai:glm-4-flash --api_base https://open.bigmodel.cn/api/paas/v4 --api_key ${glm_key}
# 如果你想使用阿里的通义千问（OpenAI 兼容接口）
xiaogpt --hardware LX06  --mute_xiaoai --model openai:qwen-plus --api_format chat --api_base https://dashscope.aliyuncs.com/compatible-mode/v1 --api_key ${qwen_key}
# 如果你想使用豆包（火山方舟，模型名填模型 ID 或推理接入点 ID）
xiaogpt --hardware LX06  --mute_xiaoai --model doubao:${model_or_endpoint_id} --api_key ${ark_api_key}
# 如果你想使用 Groq 的 llama
xiaogpt --hardware LX06  --mute_xiaoai --model openai:llama-3.3-70b-versatile --api_format chat --api_base https://api.groq.com/openai/v1 --api_key ${groq_key}
# 如果你想使用 PPIO 派欧云（接口AI 把 api_base 换成 https://api.jiekou.ai/openai）
xiaogpt --hardware LX06  --mute_xiaoai --model openai:deepseek/deepseek-v3.2 --api_format chat --api_base https://api.ppinfra.com/openai --api_key ${ppio_api_key}
```

使用 git clone 运行，先用 [PDM](https://pdm-project.org/) 安装依赖，再把上面的 `xiaogpt` 换成 `pdm run xiaogpt` 即可：

```shell
pdm install
export OPENAI_API_KEY=${your_api_key}
pdm run xiaogpt --hardware LX06
```

## config.yaml

如果想通过单一配置文件启动也是可以的，可以通过 `--config` 参数指定配置文件，config 文件必须是合法的 YAML 或 JSON 格式。

参数优先级：命令行参数 > 配置文件 > 默认值

```shell
cp xiao_config.yaml.example xiao_config.yaml
# 编辑 xiao_config.yaml 后
xiaogpt --config xiao_config.yaml
```

若要指定模型参数，如 temperature, top_p, max_tokens, 请在 config.yaml 中指定：

```yaml
gpt_options:
  temperature: 0.9
  top_p: 0.9
```

可用参数见 [Republic ChatOptions](https://getrepublic.org/reference/provider-api/)，服务特有的参数可以放到 `extra_body` 中。对于豆包、DeepSeek 等思考模型，设置 `reasoning_effort: none` 可以关闭深度思考，降低语音回复的延迟。

## 配置项说明

| 参数                  | 说明                                                                    | 默认值                                           |
| --------------------- | ----------------------------------------------------------------------- | ------------------------------------------------ |
| hardware              | 设备型号                                                                | `LX06`                                           |
| account               | 小米账户，也可用环境变量 `MI_USER`                                      |                                                  |
| password              | 小米账户密码，也可用环境变量 `MI_PASS`                                  |                                                  |
| cookie                | 小米账户 cookie（如果用上面密码登录可以不填）                           |                                                  |
| mi_did                | 设备 did，也可用环境变量 `MI_DID`                                       |                                                  |
| model                 | 模型，格式为 `provider:model`，参考 [Republic providers](https://getrepublic.org/providers/) | `openai:gpt-4o-mini`         |
| api_key               | 模型服务的 API key，不填则读取 `REPUBLIC_<PROVIDER>_API_KEY`            |                                                  |
| api_base              | 替换默认的 API 地址，例如 `https://xxxx/v1`                             |                                                  |
| api_format            | 对话接口格式：`chat`、`responses`、`messages`，OpenAI 兼容服务用 `chat` | provider 默认格式                                |
| gpt_options           | 模型调用参数字典，如 `temperature`、`top_p`、`max_tokens`               | `{}`                                             |
| prompt                | 自定义 prompt，作为 system 消息发送                                     | `以下请用 300 字以内回答，请只回答文字不要带链接` |
| keyword               | 自定义请求词列表                                                        | `["帮我", "请"]`                                 |
| keyword_match         | `auto` 自动、`pinyin` 同音、`exact` 精确，可在各个 `keyword_models` 条目内单独设置 | `auto` |
| keyword_aliases       | 完整触发词别名列表，按文字匹配。顶层别名指向第一个主触发词，各助手可分别设置 | `[]` |
| change_prompt_keyword | 更改提示词触发列表                                                      | `["更改提示词"]`                                 |
| start_conversation    | 开始持续对话关键词                                                      | `开始持续对话`                                   |
| end_conversation      | 结束持续对话关键词                                                      | `结束持续对话`                                   |
| stream                | 使用流式响应，获得更快的响应                                            | `false`                                          |
| mute_xiaoai           | 快速停掉小爱自己的回答                                                  | `false`                                          |
| ai_volume             | AI 提示和回答的音量，`null` 跟随音箱，`0` 仅生成文字，`1` 到 `100` 临时调节音量 | `null` |
| use_command           | 使用 MI command 与小爱交互                                              | `false`                                          |
| verbose               | 打印详细日志                                                            | `0`                                              |
| proxy                 | HTTP 代理地址，如 `http://localhost:8080`                               |                                                  |
| tts                   | TTS 类型：`mi`、`edge`、`openai`、`azure`、`volc`、`baidu`、`google`、`minimax`、`fish` | `mi`                             |
| tts_options           | TTS 参数字典，参考 [tetos](https://github.com/frostming/tetos) 获取可用参数 | `{}`                                         |
| volc_access_key       | 火山引擎 TTS 的 access key，请在[这里](https://console.volcengine.com/iam/keymanage/)获取 |                                |
| volc_secret_key       | 火山引擎 TTS 的 secret key                                              |                                                  |

## 注意

1. 请开启小爱同学的蓝牙
2. 提示词可以用 `prompt` 配置项修改，也可以对小爱说「更改提示词」+ 新的提示词临时修改
3. 目前已知 LX04、X10A 和 L05B L05C 可能需要使用 `--use_command`，否则可能会出现终端能输出 GPT 的回复但小爱同学不回答 GPT 的情况。这几个型号也只支持小爱原本的 tts.
4. 在 wsl 使用时，需要设置代理为 <http://wsl 的 ip:port(vpn 的代理端口)>, 否则会出现连接超时的情况，详情 [报错：Error communicating with OpenAI](https://github.com/yihong0618/xiaogpt/issues/235)

## QA

1. 用破解么？不用
2. 你做这玩意也没用啊？确实。。。但是挺好玩的，有用对你来说没用，对我们来说不一定呀
3. 想把它变得更好？PR Issue always welcome.
4. 还有问题？提 Issue 哈哈
5. Exception: Error <https://api2.mina.mi.com/admin/v2/device_list?master=0&requestId=app_ios_xxx>: Login failed [@KJZH001](https://github.com/KJZH001)<br>
   这是由于小米风控导致，海外地区无法登录大陆的账户，请尝试 cookie 登录
   无法抓包的可以在本地部署完毕项目后再用户文件夹`C:\Users\用户名`下面找到.mi.token，然后扔到你无法登录的服务器去<br>
   若是 linux 则请放到当前用户的 home 文件夹，此时你可以重新执行先前的命令，不出意外即可正常登录（但 cookie 可能会过一段时间失效，需要重新获取）<br>
   详情请见 [https://github.com/yihong0618/xiaogpt/issues/332](https://github.com/yihong0618/xiaogpt/issues/332)

## 视频教程

<https://www.youtube.com/watch?v=K4YA8YwzOOA>

## Docker

### 常规用法

X86/ARM Docker Image: `yihong0618/xiaogpt`

容器设置了 `XIAOGPT_MI_TOKEN_PATH=/config/.mi.token`，登录 token 会保存到 `/config/.mi.token`。请把宿主机上可写的目录挂载到 `/config`，并保持下面示例中的 `-v <your-config-dir>:/config`；已有 token 请先复制到 `<your-config-dir>/.mi.token`。首次登录或 passToken 失效后可能需要验证码，可先用 `-it` 在前台运行一次，按提示输入验证码，token 保存后再正常运行：

```shell
docker run -it --rm -v <your-config-dir>:/config -e OPENAI_API_KEY=<your-openapi-key> yihong0618/xiaogpt <命令行参数>
```

```shell
docker run -v <your-config-dir>:/config -e OPENAI_API_KEY=<your-openapi-key> yihong0618/xiaogpt <命令行参数>
```

如

```shell
docker run -v <your-config-dir>:/config -e OPENAI_API_KEY=<your-openapi-key> yihong0618/xiaogpt --account=<your-xiaomi-account> --password=<your-xiaomi-password> --hardware=<your-xiaomi-hardware>
```

### 使用配置文件

xiaogpt 的配置文件可通过指定 volume /config，以及指定参数--config 来处理，如

```shell
docker run -v <your-config-dir>:/config yihong0618/xiaogpt --config=/config/config.yaml
```

### 网络使用 host 模型

```shell
docker run -v <your-config-dir>:/config --network=host yihong0618/xiaogpt --config=/config/config.yaml
```

### 本地编译 Docker Image

```shell
 docker build -t xiaogpt .
```

如果需要在 Apple Silicon 上编译 x86 镜像

```shell
 docker buildx build --platform=linux/amd64 -t xiaogpt-x86 .
```

### 第三方 TTS

除了小爱自带的 TTS，还可以通过 [tetos](https://github.com/frostming/tetos) 使用以下第三方 TTS：

- [edge-tts](https://github.com/rany2/edge-tts)：免费，无需 key
- [openai-tts](https://platform.openai.com/docs/guides/text-to-speech)
- [azure-tts](https://learn.microsoft.com/azure/ai-services/speech-service/text-to-speech)
- [fish-tts](https://fish.audio/)
- 火山引擎（volc）、百度（baidu）、Google（google）、MiniMax（minimax）

#### Usage

你可以通过参数 `tts` 来启用它，需要 key 的 TTS 通过 `tts_options` 传参，可用参数见 [tetos](https://github.com/frostming/tetos)：

```yaml
tts: edge
# 或者
tts: openai
tts_options:
  api_key: sk-xxxx
  api_base: https://api.openai.com/v1
```

For edge 查看更多语言支持，从中选择一个

```shell
edge-tts --list-voices
```

#### 如果你想使用 [fish-tts](https://fish.audio/)

1. 注册 https://fish.audio/zh-CN/go-api/ 拿到 api key
2. 选择你想要的声音自建声音或者使用热门声音  https://fish.audio/zh-CN/text-to-speech/?modelId=e80ea225770f42f79d50aa98be3cedfc 其中 `e80ea225770f42f79d50aa98be3cedfc` 就声音的 key id
3. `xiaogpt --hardware LX06 --account xxxx --password xxxxx --mute_xiaoai --stream --tts fish --fish_api_key xxxxx --fish_voice_key xxxxx`
4. 或者在 xiao_config.yaml 中配置

```yaml
tts: fish
# TTS 参数字典，参考 https://github.com/frostming/tetos 获取可用参数
tts_options:
  api_key: xxxxx
  voice: xxxxx
```

#### 在容器中使用 edge-tts/azure-tts/openai-tts/volc/google/baidu/fish

由于第三方 TTS 会启动一个本地的 HTTP 服务供小爱拉取音频，所以需要将容器的端口映射到宿主机上，并且指定本地机器的 hostname:

```shell
docker run -v <your-config-dir>:/config -p 9527:9527 -e XIAOGPT_HOSTNAME=<your ip> yihong0618/xiaogpt --config=/config/config.yaml
```

注意端口必须映射为与容器内一致，XIAOGPT_HOSTNAME 需要设置为宿主机的 IP 地址，否则小爱无法正常播放语音。

## 推荐的类似项目

- [XiaoBot](https://github.com/longbai/xiaobot) -> Go 语言版本的 Fork, 带支持不同平台的 UI
- [MiGPT](https://github.com/idootop/mi-gpt) -> Node.js 版，支持流式响应和长短期记忆

## 感谢

- [xiaomi](https://www.mi.com/)
- [PDM](https://pdm-project.org/)
- [Republic](https://getrepublic.org) LLM 调用
- [Tetos](https://github.com/frostming/tetos) TTS 云服务支持
- @[Yonsm](https://github.com/Yonsm) 的 [MiService](https://github.com/Yonsm/MiService)
- @[pjq](https://github.com/pjq) 给了这个项目非常多的帮助
- @[frostming](https://github.com/frostming) 重构了一些代码，支持了`持续会话功能`

## 赞赏

谢谢就够了

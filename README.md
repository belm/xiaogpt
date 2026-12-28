# xiaogpt

[![PyPI](https://img.shields.io/pypi/v/xiaogpt?style=flat-square)](https://pypi.org/project/xiaogpt)
[![Docker Image Version (latest by date)](https://img.shields.io/docker/v/yihong0618/xiaogpt?color=%23086DCD&label=docker%20image)](https://hub.docker.com/r/yihong0618/xiaogpt)

<https://user-images.githubusercontent.com/15976103/226803357-72f87a41-a15b-409e-94f5-e2d262eecd53.mp4>

Play ChatGPT and other LLM with Xiaomi AI Speaker

![image](https://user-images.githubusercontent.com/15976103/220028375-c193a859-48a1-4270-95b6-ef540e54a621.png)
![image](https://user-images.githubusercontent.com/15976103/226802344-9c71f543-b73c-4a47-8703-4c200c434dec.png)

## macOS 本机管理后台

在已安装服务的 Mac 上，双击 `启动小爱.command` 或打开 [XiaoGPT 管理后台](http://127.0.0.1:17321/)。**首次使用或从旧版升级，请先在这台 Mac 上创建管理员**。没有默认账号，密码须为 10 到 128 个字符。创建前不能从 Tailscale 注册或查看数据。

已登录后，在侧栏 **账号与退出** 中修改用户名、密码或退出。登录最多保持 12 小时，服务重启、重置密码后失效。密码通过带随机盐的 scrypt 校验，登录连续失败 5 次后需要稍候再试。管理账号与小米账号、模型密钥分开管理。

同一台音箱只需一个监听进程。关闭浏览器、退出网页账号不会停止监听。服务随 macOS 用户登录自动启动，异常退出后由 launchd 重新拉起。退出 macOS 账号或电脑休眠期间无法监听。

- **运行概览** 显示最近一次成功获取小米会话的时间，支持暂停和恢复监听。暂停状态在重启后保留。
- **数据看板** 可以查看最近 7 天或 30 天的对话量、助手占比、响应时间趋势、语音各阶段耗时、异常次数和模型用量。
- **语音助手** 可以管理触发词、模型、兼容接口、密钥和提示词。可先测试连接，再保存配置。相同接口地址共用一个 macOS 钥匙串条目，编辑时密钥留空即可沿用。保存变更后监听器会重新连接。
- **对话记录** 可按来源和助手筛选，支持搜索问答及逐条删除。默认在本机保留 30 天，只记录启用后交给模型的语音提问和后台文字对话。模型请求会发送到对应的接口。
- **共享记忆** 多个助手可以共用长期偏好和最近几轮对话。「共享设置」中可以选择参与的助手，开启从新增对话自动整理记忆。
- **日程提醒** 管理一次性、每天或周一至周五的提醒、定时播报和日程简报。
- **服务设置** 可以调整 AI 回答音量、音箱参数和记录保留时间。缩短期限会清理超期记录，选择“不再记录”会保留现有记录并暂停自动清理。
- **运行日志** 可查看连接、重试和配置变更。小米登录过期时，双击 `重新登录小米.command` 并在终端完成验证。

后台默认仅监听 `127.0.0.1:17321`。生效的配置和记录分别位于 `~/Library/Application Support/XiaoGPT/` 下的 `xiao_config.yaml` 和 `console.sqlite3`。首次安装从项目目录复制配置，以后更新代码会保留后台配置和记录。请保护好本机账号及数据目录。

本机安装脚本使用 `/opt/homebrew/bin/python3` 和 `~/.local/bin/uv` 的离线依赖缓存。安装前准备好项目配置及小米登录会话，并停止原有的前台监听脚本。首次安装或更新依赖时可先联网运行第一条命令，已有缓存时直接执行 `install`。

```bash
~/.local/bin/uv run --no-project --isolated --python /opt/homebrew/bin/python3 --with-requirements requirements.txt --with keyring==25.7.0 python -c "import pypinyin"
python3 scripts/macos_service.py install    # 安装或更新并启动
python3 scripts/macos_service.py install --semantic  # 同时安装本机中文语义检索组件
python3 scripts/macos_service.py status     # 查看启动项是否已加载
python3 scripts/macos_service.py stop       # 暂停整个服务，直到再次启动或登录
python3 scripts/macos_service.py start      # 启动服务
python3 scripts/macos_service.py reset-password  # 忘记密码时在本机终端交互重设管理员
python3 scripts/macos_service.py uninstall  # 移除启动项，保留配置、记录和密钥
```

`--semantic` 是可选项。首次使用需要联网下载推理依赖和约 23 MB 的中文模型文件。安装程序从 Hugging Face 的 `Xenova/bge-small-zh-v1.5` 获取固定版本的量化模型和分词器，核对 SHA-256 后在本机试运行。以后用普通的 `install` 更新会保留已安装的组件。常驻服务不会自行下载模型。

### 让不同助手接着聊

打开 [共享记忆](http://127.0.0.1:17321/#memory) → **共享设置**，勾选需要共享的助手，选择最近 3、5 或 10 轮，也可以只共享长期记忆。保存后即可使用。新助手和换了接口地址的助手需重新勾选。

假设两位助手的触发词分别是「小弟」和「小欧」，可以这样说。

1. 「小爱同学，小弟，记住我喜欢清淡的菜。」听到确认后，这条偏好会保存在本机。
2. 「小爱同学，小欧，推荐一道晚餐。」小欧会收到同一条偏好。
3. 「小爱同学，小弟，刚才那道菜怎么做？」小弟会看到小欧的回答。
4. 「小爱同学，小欧，清空上下文。」清空当前入口的近期对话，保留长期记忆。

**长期记忆** 在音箱和后台通用，服务重启后仍会保留。说「记住」「帮我记一下」可以立即保存，也可在对话详情中点击「提取记忆」。单条最多 200 字，共 120 条、合计 10000 字。手动保存或编辑过的条目受保护，可以长期保留或设置 1、7、30、90 天后到期。手动修改或删除记忆会清空近期上下文。

**最近上下文** 只在运行内存里保留同一入口的成功问答，语音和后台文字各自独立。在同一个后台对话窗口切换参与共享的助手可以接着聊。另开「新对话」并提问会重置后台上下文。闲置 30 分钟或服务重启后重新开始。每轮最多保留问题前 600 字、回答前 1200 字。在共享记忆页可以查看和清空这两组上下文。

**较早对话摘要** 默认开启，可以在 **共享设置** 中关闭。超出所选轮数的已记录问答会在本机自动摘选重点，优先保留决定、日期和限制条件，最多再保留 12 轮、合计 600 字。摘要可能省略细节，只存在当前入口的运行内存中，清空上下文、删除相关记录或进入隐私模式时一并清除。选择「仅共享长期记忆」时不生成摘要。

提问时，在本机选出最多 12 条、合计 1400 字的记忆，连同当前入口的最近问答和较早摘要交给当前共享助手的接口。检索和摘选本身不发起额外的聊天模型请求。请只选择信任的接口。要停止共享，可取消全部勾选。独立运行的命令行脚本仍使用各自的临时会话。

### 查看助手参考了哪些记忆

- **共享记忆 → 测试检索** 可以试问「适合儿童看的书」，查看是否找到「儿子喜欢科幻小说」之类的相关记忆。测试只在本机运行，不带近期对话、不保存问题。正常提问还会结合近期对话判断「再来一个」等追问。
- **对话记录 → 对话详情 → 本轮上下文** 可查看升级后共享问答提供给模型的近期轮数、摘要轮数、长期记忆及选中理由。模型未必采用每一条。系统只关联当时的记忆条目，改写、删除或过期后无法从旧对话查看那条记忆的原文。
- **本机语义检索** 把最多 3 条语义相近的结果与词语、话题和已保存偏好一起排序。模型缺失、加载失败或计算超过 400 毫秒时，本轮继续用词语、话题和偏好筛选。向量缓存只在内存里，修改记忆时失效。
- **可能重复或冲突** 会标在列表中。对能识别的相同偏好和基本信息，只提供一条，优先采用明确保存的内容。相同优先级的说法互相矛盾时，暂不提供这组记忆，保留原条目供核对。这些规则仅覆盖常见表达，不能判定所有冲突。

### 隐私和遗忘

点名助手后使用以下指令。网页对话里可以直接输入。

| 说法 | 效果 |
| --- | --- |
| 这句别记，帮我想一个周末计划 | 只对这次提问生效。本轮不带记忆或历史，不保存到本机对话、共享上下文或自动整理队列 |
| 开启隐私模式 / 关闭隐私模式 | 同时切换所有助手和网页，清空近期上下文，暂停记录、自动整理和日程播报。重启保留开关状态，也可点击后台顶部的锁 |
| 忘掉刚才说的 | 删除当前入口最近半小时内可定位的上一轮本机问答、关联依据和待整理任务。已经保存的长期记忆需单独删除 |
| 你记得我什么 | 向参与共享的助手查询记忆数量和最近三条摘要，注意周围的人也能听见 |
| 忘掉我喜欢喝茶这件事 | 唯一匹配后，在一分钟内对同一入口、同一助手说「确认忘掉」或「取消忘掉」 |

这些控制指令由本机处理。隐私模式下的普通提问仍发送给当前模型，语音识别和播报仍依赖小米服务。XiaoGPT 无法删除第三方已有记录。请勿输入密码、验证码、密钥等敏感内容。

### 自动整理长期记忆

在 **共享记忆 → 共享设置** 打开 **自动整理长期记忆**，并在服务设置中保留对话记录。此开关默认关闭。开启后直接和任一参与共享的助手聊天即可。所有人共用一份长期记忆。

在 **共享记忆 → 记忆分析模型 → 配置模型** 选择 **统一使用独立模型**。可以从某位助手快速填入，再按需修改模型 ID、接口地址和格式。点击 **测试分析** 会用虚构的样例检查接口能否返回约定的 JSON，不读取真实对话或记忆。保存后立即生效，不会中断音箱监听或改变助手的回答模型。

密钥留空可沿用相同地址的已保存密钥。新填的密钥单独存入 macOS 钥匙串，不会覆盖助手密钥。分析模型的 ID、接口和格式独立保存，以后更改语音助手配置不会改变这些值。切换分析方式或接口地址会取消原先排队的整理任务，保留原始记录和已保存的记忆。

- **交给谁整理** 使用独立模型时，每批会将所有参与共享的助手收到的新增用户发言按时间顺序合并，连同已有长期记忆发给该接口。独立模型不可用时不会改发给其他模型。未配置时，默认由各助手分别整理，切换助手时会分开调用。
- **什么时候整理** 只处理开启后成功完成的新对话。停聊 15 分钟、累计 5 轮、最早一轮等待 30 分钟，满足任一条件就触发后台处理。服务每 15 秒检查一次，没有待处理的对话就不请求模型。重启后会继续处理未完成的任务。
- **如何判断** 每批都对照已有长期记忆，提取用户明确表达的稳定事实和习惯。例如「今晚不喝茶」通常不会改变偏好，「我已经戒茶了」可以更新此前自动提炼的喝茶习惯。可按分类查看、查阅依据并纠正。容量不足时优先清理临近到期、依据较少或较旧的自动条目，手动条目不会被自动覆盖或淘汰。
- **有效期** 临时计划优先按提到的期限清理，默认保留 7 天。近期话题默认保留 21 天。普通偏好和事实可以长期保留。标记「多日印证」表示不同日期有相关原话，不能保证模型理解正确。
- **跨天习惯** 本机会对成功整理的新发言按 13 类常见话题计数。同一话题一天只算一次，最近 30 天出现 2 天列为候选，满 3 天可在次日凌晨 3 点后整理为使用习惯，休眠时顺延。此步骤不额外请求模型。它描述全家共用音箱的使用情况，45 天没有新依据会过期。
- **数据和费用** 整理会产生额外的模型请求，可能收费。不会回扫开启前的记录，也不会把助手回答当作学习材料。常见凭据、私密提问和故障转移的问答会跳过自动整理。整理失败会在 1 分钟、5 分钟后各重试一次，连续失败会跳过该批并记录异常。
- **如何停止** 关闭自动整理或对话记录会取消待处理任务。取消共享某个助手会取消它的待处理任务。删除对话会取消该条任务。删除长期记忆时会取消所有待整理任务，避免旧内容被重新提炼。以上操作均不会删除其他已保存的长期记忆。

### 查看记忆分析日志

打开 **共享记忆 → 分析日志**。共享记忆页预览最近 3 次，本机最多保留最近 100 次。日志从升级后的下一批自动整理开始记录，不补录历史，也不包含「测试分析」。

点开一条日志，可以看到完成时间、模型、耗时、处理轮数和已有记忆数，以及新增的记忆、更新前后的内容和因容量限制淘汰的条数。记忆没有变化也会记录。每次重试单独列出，失败时显示原因和计划重试时间。

展开 **本批用户发言** 可以回看原话和处理结果，如「已有相同记忆，补充依据」「与受保护的记忆冲突」「模型判断 · 普通提问」。模型未返回有效原因时会明确标注。「引用匹配」表示发言中含有本次写入或印证记忆所引用的原文片段。同一片段出现在多轮时，每轮都会标记。「未引用」只表示没有匹配到这些片段。

分析日志不保存模型的原始回复。发言从原对话中读取，删除对话或记录到期时会一并移除关联批次。手动改写或删除记忆时会清除日志中该条记忆的变更内容。**清空分析日志** 会保留原对话、长期记忆和待整理任务。**运行日志** 只显示整理概况，不展示发言和记忆正文。

### 调整 AI 回答音量

打开 **服务设置 → AI 回答音量**，选择 **自定义**，拖动滑块或用加减按钮微调，然后点击 **保存设置**。所有助手共用这个音量。只改音量时，下次提问生效，当前对话会保留。

- **跟随音箱** 是默认选项，提示和回答都沿用音箱当前音量。
- **1% 到 100%** 会临时调整音箱的整体音量，覆盖等待提示和整段回答。播完后恢复原音量。若检测到你中途手动调了音量，则保留你的调整。读取原音量失败时沿用当前音量，调节或恢复失败会写入运行日志。
- **0%** 跳过 AI 提示和语音播报，仍会请求模型并按对话记录设置保存回答。小爱自身的语音由“打断小爱原生回答”单独控制。
- **定时音量** 以 Mac 的本地时间为准，包含开始时间，不包含结束时间，支持跨午夜。回答和日程共用。时段设为 0% 可让夜里保持安静，常规音量 0% 则全天静音。
- **等待提示** 默认等 1.5 秒。此时还没有首句才播放提示。可改为立即提示、其他延迟或不播报。流式回答收到首句时就能送播。

### 触发词听错了字怎么办

先说“小爱同学”唤醒音箱，再说“小欧小欧，为什么会下雨？”。XiaoGPT 在本机检查小米返回的文字开头。默认情况下，像“小欧小欧”“小弟小弟”这样连续重复两次、每次至少两个汉字的触发词按拼音匹配，忽略声调、空格和常见停顿。其他触发词（如“请”“帮我”）默认按文字匹配。

- “小鸥，小欧”“晓欧小哦”“小 O 小 O”都能选中小欧。“小迪小弟”“小 D 小 D”都能选中小弟。
- 想只叫一次，可把触发词改为「小欧」或「小弟」，再把匹配方式设为「同音匹配」。这样说一次或连说两次都可以。只喊名字、混用两个短名字或说「小弟弟」等常见称呼时会拦截。触发词配成「小欧小欧」时仍需连叫两次。
- 在 **语音助手 → 触发词测试** 输入小爱识别出的文字，可以查看选中的助手和去掉触发词后的问题。测试只使用已保存的配置，不调用模型、不播报、不写入对话记录。
- 在 **编辑助手** 中可以切换自动、同音或精确匹配。遇到读音也不同的固定错词，比如“小奥小奥”，可把完整写法加入别名，多个别名用逗号分隔。别名按文字匹配，保存时会检查是否与其他助手冲突。

### 连续追问和唤醒诊断

在 **运行概览** 或 **服务设置** 点「开启 15 秒追问」即可生效，点「关闭追问」可立即结束。快捷开关独立保存，不重连音箱。页面显示最近一次设备是否确认了唤醒指令。实际收音时间取决于设备，超时后仍需重新唤醒。说「就这样」「谢谢，不用了」也可以结束追问。

**服务设置 → 精简语音回答** 默认开启。主助手和备用助手会收到口语化、日常回答一两句的要求。可以说「展开讲」「详细解释」或要求讲故事。回答长度由模型决定，不会在播报中途强行截断。网页文字提问和记忆分析不受此项影响。

在 **服务设置** 把「连续追问」改为 1 到 120 秒，0 为关闭。答完后服务会尝试让音箱主动唤醒。设备确认后，窗口内下一条符合条件的新转写会交给刚才的助手。可以点名切换助手，说「结束对话」退出。记忆和日程等本地指令仍需点名。设备不支持主动唤醒时，继续使用「小爱同学」和助手触发词。

追问默认关闭，开启时同一空间其他人的话也可能被转发。「唤醒诊断」同样默认关闭。开启后仅按天汇总匹配方式和次数，不保存未命中的原话，最多保留 30 天，随更短的记录期限提前清理。关闭诊断会清除这些计数。未命中包含普通小爱指令，无法直接换算成漏识别率。

在 **数据看板** 切换 7 天或 30 天，选择图表中的日期可查看当天数据。对话详情中，轮询延时从小米记录时间算起，模型首字、首句送播和播报完成从开始请求模型算起。首句送播是交给语音服务的时刻，实际出声可能更晚。旧记录没有的指标会留空。问答和记忆分析分别汇总接口报告的 Token，未报告的用量不估算。

### 服务健康通知

运行概览、服务设置和运行日志页显示当前小米登录、音箱连接、模型请求和记忆整理异常。对应的连接或请求再次成功后解除提示。启动服务后开始监测，暂停监听时停止音箱告警。

本机 Mac 服务默认通过系统通知中心发送故障类型与处理建议，不含对话、密钥或接口返回内容。同类持续异常只提醒一次，恢复后再次发生也至少间隔 15 分钟。可在 **服务设置 → Mac 健康通知** 关闭。系统通知权限和专注模式可能影响弹窗。服务停止、电脑休眠时无法主动通知。

### 授权备用助手和恢复配置

**语音助手 → 故障转移 → 设置** 可按助手分别授权，默认为关闭。确认目标地址并输入管理员密码后才生效。主模型请求失败、返回空回答或 25 秒内没有返回文字时，最多转给指定备用助手一次。备用接口只收到本轮问题及自己的提示词。两次调用都可能产生费用。已收到文字、用户打断、隐私模式、敏感发言及记忆分析均不触发切换。记录会标明实际应答助手。更换任一方的模型、接口地址或格式后，原授权失效。

**服务设置 → 配置备份与恢复** 可导出部分设置为 JSON，包括触发词、别名、模型 ID、接口格式和播报选项。文件不含密钥、完整接口地址、设备编号、提示词、登录信息、转发授权、对话、记忆或日程。换 Mac 时先在新机配置对应助手、地址和密钥。恢复只更新本机已有且地址指纹匹配的条目。核对预览中的变更和跳过项，5 分钟内输入管理员密码确认。只导入可信备份。

### 日程提醒和主动播报

在 **日程提醒** 中设置一次、每天或周一至周五的提醒、固定文字播报和简报。时间按音箱所在 Mac 的本地时间计算。周一至周五不处理节假日调休。也可以点名后说下面这些话。

- 「小弟，五分钟后提醒我喝水。」
- 「小欧，明天上午九点提醒我开会。」
- 「小弟，每天早上八点播报今日简报。」
- 「小欧，明天有哪些日程？」
- 「小弟，取消喝水的提醒。」语音取消会暂停，之后可在后台恢复或删除。

日程独立存储，最多 100 项，每条最多 100 字。日程指令在本机处理，定时播报使用小米语音服务，无需聊天模型。简报包含当天日期、剩余日程数和接下来最多三项安排。请勿填写私密内容。

请保持 Mac 唤醒并运行服务。音箱忙或暂时离线时，最多等 5 分钟。暂停监听、隐私模式、计划时间或实际播报时处于静音状态会跳过当次。发送中断后不会重复发送同一条。后台可查看最近一次执行结果。

### 使用 Tailscale 访问

在 Mac 上登录 Tailscale，确认终端可以运行 `tailscale ip -4`，再执行 `python3 scripts/macos_service.py install --tailscale`。用同一 Tailscale 账号下的个人设备打开 `http://<Mac 的 Tailscale IPv4>:17321/`。运行日志中也会显示当前地址。远程设备仍需输入本机创建的管理员用户名和密码。请勿把 HTTP 管理端口转发到公网。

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

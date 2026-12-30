# <img src="xiaogpt/admin/static/mark.svg" width="34" alt=""> XiaoGPT

**把小爱音箱接到你选择的 AI 模型，用电脑或手机管理家里的语音助手。**

XiaoGPT 在 Mac 上常驻运行。你用「小爱同学」唤醒音箱，再说助手的名字和问题。Mac 定期从小米服务获取语音转写，按名字选择模型，再让音箱读出回答。你可以让「小弟」和「小欧」用不同的模型，记住同一份家庭偏好，接着聊同一个话题。

[快速接入](#快速接入) · [日常用法](#日常用法) · [手机预览](#手机预览) · [完整使用指南](docs/guide.md) · [命令行运行](docs/cli.md)

![浅色模式下的运行概览，可看到音箱连接、两位助手、今日用量和最近对话](docs/screenshots/overview.png)

> 本文截图来自本仓库的实际管理后台。对话、设备、模型配置和统计数据均为演示内容。安装后的默认入口是 [127.0.0.1:17321](http://127.0.0.1:17321/)。

## 可以用它做什么

| 想做的事 | 从后台哪里开始 |
| --- | --- |
| 让不同模型回答不同问题 | **语音助手** · 添加助手、配置模型和提示词，测试同音触发，按需授权备用助手 |
| 让助手上网查资料 | **服务设置 → 联网搜索** · 接入 [Magpie 搜索](docs/guide.md#联网搜索)，按助手开启手动或自动搜索，在对话详情查看来源 |
| 换个助手接着聊 | **共享记忆** · 选择参与的助手，共享最近几轮问答和长期偏好，按需开启自动整理 |
| 查一句回答是怎么来的 | **对话记录** · 搜索语音和文字问答，查看本轮提供给模型的记忆、上下文和响应耗时 |
| 让音箱到点提醒 | **日程提醒** · 设置一次性或重复提醒、定时播报和今日简报 |
| 调整夜间音量，临时暂停监听 | **服务设置** 可分时调节音量，**运行概览** 可暂停监听、开关连续追问 |
| 看用量、查故障 | **数据看板** 看 7 天或 30 天趋势，**运行日志** 查连接、重试和异常 |

## 快速接入

这条安装路径适用于 **Mac 常驻服务和网页后台**。需要一台已绑定小米账号的兼容小爱音箱、一台可保持唤醒的 Mac，以及一个支持 Chat Completions 或 Responses 的模型接口、模型 ID 和 API 密钥。请先停掉监听同一台音箱的旧脚本。

已有服务可以直接看 [更新与维护](docs/guide.md#更新与维护)。只想在终端运行脚本，见 [命令行说明](docs/cli.md)。

### 1. 准备运行环境

安装脚本使用固定路径 `/opt/homebrew/bin/python3`（Python 3.12–3.14）和 `~/.local/bin/uv`。如果路径不存在，先看 [准备 Python 和 uv](docs/guide.md#准备-python-和-uv)。

```bash
git clone https://github.com/belm/xiaogpt.git
cd xiaogpt
~/.local/bin/uv run --no-project --isolated --python /opt/homebrew/bin/python3 \
  --with-requirements requirements.txt --with keyring==25.7.0 \
  python -c "import pypinyin, keyring"
```

最后一条命令需要联网，将依赖放入 uv 缓存，供安装脚本离线使用。后续命令都在仓库根目录执行。

### 2. 选音箱，登录小米

```bash
cp -n docs/macos.example.yaml xiao_config.yaml
chmod 600 xiao_config.yaml
open -e xiao_config.yaml
```

将 [模板](docs/macos.example.yaml) 中的 `hardware` 改为音箱型号，例如 `"LX06"`。`mi_did` 填带引号的数字设备编号。只有一台音箱时，可以先留空，按型号匹配。其他字段先保留，模型稍后在网页填写。保存文件后执行以下命令。

```bash
/opt/homebrew/bin/python3 scripts/macos_service.py prepare
./重新登录小米.command
```

按终端提示完成小米登录和验证。找不到音箱时，见 [查找音箱和修改生效配置](docs/guide.md#查找音箱和修改生效配置)。`prepare` 只在首次安装时复制仓库里的配置。

登录成功后，双击 `启动小爱.command`，或执行以下命令启动常驻服务。

```bash
/opt/homebrew/bin/python3 scripts/macos_service.py start
```

### 3. 创建管理员，接入模型

在这台 Mac 上打开 **[管理后台](http://127.0.0.1:17321/)**，首次使用需创建管理员，密码为 10–128 个字符。没有默认账号。此时提示主助手缺少密钥是正常的。

进入 **语音助手**，编辑「小弟」，填好以下信息，点击 **测试连接**，成功后点 **保存更改**。

| 字段 | 怎么填 |
| --- | --- |
| API 地址 | 服务商给出的基础地址，如 `https://api.example.com/v1`。示例地址需替换，末尾不用加 `/chat/completions` |
| 模型 ID、接口格式 | 填服务商提供的模型 ID，按接口选择 Chat Completions 或 Responses |
| API 密钥 | 在网页里输入，保存到 macOS 钥匙串。同一 API 地址的语音助手共用密钥 |
| 触发词、匹配方式 | 例如 `小弟` 和「同音匹配」。可按需修改助手名称和提示词 |

[查看首次设置界面](docs/screenshots/setup.png) · [查看编辑助手界面](docs/screenshots/edit.png)

### 4. 试说第一句话

1. 在 **语音助手 → 触发词测试** 输入「小迪，为什么会下雨？」。应该匹配到「小弟」。这个测试只检查本机规则，不会调用模型或让音箱出声。
2. 在 **运行概览** 确认正在监听。说「小爱同学」，等音箱唤醒，再说「小弟，为什么会下雨？」。
3. 听到回答后，在 **对话记录** 查看这次问答。也可以在后台点 **新对话**，直接用文字提问。

![语音助手页面，输入小鸥，月亮为什么会变圆，测试结果为小欧同音匹配](docs/screenshots/assistants.png)

「小弟」「小欧」用于从转写文字中选择助手。日常仍需先唤醒小爱音箱。连续追问默认关闭，支持主动唤醒的设备可在 **运行概览** 一键开启 15 秒追问。开启后，附近其他人的话也可能发给刚才的助手。

## 日常用法

### 让小欧接着小弟的话回答

在 **语音助手 → 添加助手** 创建「小欧」，设置自己的接口和触发词。进入 **共享记忆 → 共享设置**，勾选「小弟」和「小欧」，选择共享最近 5 轮。每次先用「小爱同学」唤醒音箱，然后就可以这样聊。

> **你**　小弟，今晚想吃点清淡的，做什么好？<br>
> **小弟**　试试番茄豆腐汤，配一碗米饭，十几分钟就能上桌。<br>
> **你**　小欧，刚才那道汤，家里没有豆腐能换成什么？<br>
> **小欧**　可以换成鸡蛋。番茄煮出汁后，转小火淋入蛋液，加少许盐就好。

语音和网页各有一份近期对话，长期记忆可以跨入口使用。想让助手自己提炼习惯，可开启 [自动整理长期记忆](docs/guide.md#自动整理长期记忆)。开启后，新增发言和已有记忆会分批发给分析模型，可能产生额外费用。

<details>
<summary>展开查看共享记忆和深色模式数据看板</summary>

![共享记忆页面，展示长期记忆条目、检索测试和整理状态](docs/screenshots/memory.png)

![深色模式的数据看板，按天展示对话、响应耗时和模型用量](docs/screenshots/insights.png)

</details>

### 设提醒，管音量，保护隐私

- **联网**　接入 Magpie 后说「小弟，帮我搜一下中国国家博物馆每周哪天闭馆」。说「不用联网」可以跳过本轮搜索。
- **提醒**　说「小弟，五分钟后提醒我喝水」或「小欧，每天早上八点播报今日简报」。在 [日程提醒](docs/guide.md#日程提醒和主动播报) 查看执行结果。
- **音量**　在 [服务设置](docs/guide.md#调整-ai-回答音量) 里设定 AI 回答音量和夜间时段。音量设为 0% 时，仍可在网页查看已记录的文字回答。
- **隐私**　说「小弟，这句别记，帮我想个周末计划」可跳过本轮记忆和本机记录。也可以开启全局隐私模式。普通提问仍会发给模型，语音识别和播报仍依赖小米服务。[了解数据去向和删除方法](docs/guide.md#隐私和遗忘)

## 手机预览

手机浏览器也能查对话、测试记忆检索和管理提醒。默认仅限本机访问，配置 [Tailscale 远程访问](docs/guide.md#使用-tailscale-访问) 后，可以从同一账号的个人设备登录。请勿将管理端口直接开放到公网。

<p align="center">
  <a href="docs/screenshots/mobile-detail.png"><img src="docs/screenshots/mobile-detail.png" width="31%" alt="手机查看单轮回答的耗时和所用记忆"></a>
  <a href="docs/screenshots/mobile-recall.png"><img src="docs/screenshots/mobile-recall.png" width="31%" alt="手机测试语义检索，儿童读物匹配到孩子的阅读偏好"></a>
  <a href="docs/screenshots/mobile-planner.png"><img src="docs/screenshots/mobile-planner.png" width="31%" alt="手机查看下一次提醒和语音示例"></a>
</p>

[对话详情](docs/screenshots/mobile-detail.png) · [记忆检索](docs/screenshots/mobile-recall.png) · [日程提醒](docs/screenshots/mobile-planner.png)

## 更多帮助

- [完整使用指南](docs/guide.md) 包括设备接入、共享记忆、故障转移、备份恢复、更新和排错。
- [命令行说明](docs/cli.md) 介绍独立运行 Python 脚本和容器入口。
- 已安装的服务随 macOS 用户登录启动。关掉浏览器后仍会监听，Mac 休眠或退出系统账号期间无法工作。

本项目基于 [yihong0618/XiaoGPT](https://github.com/yihong0618/xiaogpt) 开发，采用 [MIT 许可证](LICENSE)。感谢上游贡献者以及 MiService、Republic 和 Tetos 等开源项目。

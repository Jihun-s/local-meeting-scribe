# local-meeting-scribe

[English](README.md) · [한국어](README.ko.md) · [日本語](README.ja.md) · **中文**

录制会议，把说话内容转写成文字，并生成会议纪要的应用。可以只录声音，也可以连屏幕一起录。支持 Mac（Apple Silicon）和 Windows（64 位）。

- **不限会议工具。** 直接录制电脑播放的声音和你的麦克风，所以任何会议工具都能用，不是会议主持人也可以。
- **在你的电脑上处理。** 录制、转写和说话人区分都在这台电脑上完成。撰写会议纪要的 AI 模型由你自己选择。使用外部 AI 而不是本地 LLM 时，会议内容会经过相应的服务器。
- **支持韩语、日语和英语转写。** 容易写错的人名和专业术语，登记到“术语表”后会自动纠正。
- **可以从会议纪要直接核对录音。** 每条决定事项、待办事项和未解决的问题，都标有它出现在录音中的时间。
- **已有的录音、录像文件也能转写。** 可以导入 mp4、mov、m4a、wav 等文件。

## 安装

大多数情况下无需事先安装任何东西。安装程序不会改动电脑上已有的 Python，也不需要管理员权限。（新的 Windows 电脑可能没有 Microsoft Visual C++ 运行库，这时安装会停下来，并告诉你下载地址。）

| | Mac | Windows |
|---|---|---|
| 系统 | Apple Silicon，macOS 15 或更高版本 | Windows 10（1809）或更高版本，64 位（x64） |
| 内存 | 最低 8GB（转写长会议时请关闭其他应用），建议 16GB | 与 Mac 相同 |
| 显卡 | 无需另配 | 建议使用显存 6GB 以上的 NVIDIA 显卡。没有也能用，但转写会慢很多 |
| 磁盘 | 约 5GB 可用空间 | 约 10GB 可用空间（需下载约 4.5GB） |
| 安装方法 | [双击 dmg 文件，或在终端运行一行命令](#mac) | [在 PowerShell 运行一行命令](#windows) |

Intel 和 AMD 的集成显卡不用于转写，这类电脑会用 CPU 转写。只录制的话，配置低一些也可以；如果还要用本地模型生成会议纪要，则需要更多内存。详细说明（英文）：[Mac](docs/install.md#requirements)、[Windows](docs/install-windows.md#requirements)

安装文件请只从本仓库的[发布页面](https://github.com/Jihun-s/local-meeting-scribe/releases/latest)或下面的安装命令获取。其他地方不提供官方文件。

安装程序目前只有韩语界面。下文会在按钮的原文后面注明含义。

### Mac

有两种安装方法，结果相同，选择方便的一种即可。

#### 方法 1：用 dmg 文件安装

1. 从[发布页面](https://github.com/Jihun-s/local-meeting-scribe/releases/latest)下载 `Meeting-Scribe-mac-arm64.dmg` 并打开。
2. 在打开的窗口里双击“Meeting Scribe”。（窗口里也用图示说明了这些步骤。）
3. **第一次打开时，macOS 会阻止这个应用。** 这是因为应用没有 Apple 的付费开发者签名。请按以下步骤允许：
   1. 在警告窗口中点击“完成”。
   2. 双击 dmg 窗口里的 **“Open Security Settings”** 图标，再点击“打开”。系统设置的“隐私与安全性”会打开。
   3. 点击最下方“安全性”中的 **“仍要打开”** 按钮。出现确认窗口后，再点击一次“仍要打开”，并输入 Mac 的登录密码。

   这个按钮只在 macOS 阻止应用之后的一小时左右显示。如果没有看到，请再双击一次应用。
4. 应用打开后，点击“설치 시작”（开始安装）。它会下载程序和转写模型（约 3.5GB），并把应用安装到个人文件夹的“应用程序”文件夹（`~/Applications`）。安装完成后应用会重新打开，并引导你开启录制权限。之后可以推出并删除 dmg。
   如果已经安装了旧版本，按钮会显示为“업데이트 시작”（开始更新）。会议数据、设置和已下载的模型都会保留。

#### 方法 2：用终端命令安装（不会出现 macOS 警告）

打开终端（应用程序 → 实用工具 → 终端），粘贴下面的命令，然后按 Return 键。

```
curl -fsSL https://raw.githubusercontent.com/Jihun-s/local-meeting-scribe/main/get.sh | bash
```

- 程序安装在 `~/.local/share/local-meeting-scribe`，应用安装在 `~/Applications/Meeting Scribe.app`。
- 同时会下载转写模型（约 3.1GB），所需时间取决于网速。
- 安装完成后，应用会自动打开。以后可以在“聚焦”中搜索“Meeting Scribe”，或从个人文件夹中的“应用程序”文件夹（`~/Applications`）打开。

### Windows

从开始菜单打开 PowerShell，粘贴下面的命令，然后按 Enter 键。

```
powershell -c "irm https://github.com/Jihun-s/local-meeting-scribe/releases/latest/download/get.ps1 | iex"
```

- 第一次安装时会下载约 4.5GB（软件包 1.4GB，模型 3.1GB）。
- 不会改动注册表、PATH 或安全设置。
- 安装完成后，应用会自动打开。以后从开始菜单打开“Meeting Scribe”。

### 第一次打开应用时

会显示“录制准备”界面。

- **Mac**：在 macOS 上，录制屏幕或声音的应用需要由用户自己开启权限。按照界面上的提示操作即可，只需设置一次。

  1. **录屏与系统录音**：点击“前往开启”，在 macOS 的提示中选择打开系统设置，然后在列表中开启 Meeting Scribe。这项权限用于录制电脑播放的声音，所以只录声音时也需要。
  2. **麦克风**：点击“请求权限”。用于录制你自己的声音。可以跳过。
  3. **5 秒测试录音**：确认声音能否正常录下来。

- **Windows**：没有需要开启的权限。如果麦克风在 Windows 设置中被禁用，应用会提示你。点击应用中的“打开设置”，即可打开相应的设置页面。

如果只是转写已有的文件，则不需要任何权限。用“导入文件…”选择文件即可。

### 选择撰写会议纪要的 AI 模型

安装后就可以转写和区分说话人。如果还要生成会议纪要，则另外需要一个负责整理内容的 AI 模型。请在应用的设置 →“模型连接”中选择下面其中一种。如果已经在用其中某一种，直接选它即可。

| 选项 | 需要准备 |
|---|---|
| **Ollama（推荐）** | 安装 [Ollama](https://ollama.com)，然后在应用中下载推荐模型 **`gemma4:12b`**（约 8GB） |
| Claude、Codex | 已在这台电脑上安装并登录的 Claude 或 Codex 命令行工具。在 Windows 上，也可以使用 Claude 或 Codex 桌面应用 |
| 使用 API 密钥的服务 | OpenAI、Claude、Gemini、Grok 其中之一的 API 密钥 |
| OpenAI 兼容服务器 | LM Studio、llama.cpp 等服务器的地址 |

详见“[会议纪要与模型](docs/minutes.md)”（英文）。

### 更新与卸载

更新后，设置、数据、录制文件和模型都会保留。卸载只会删除程序和应用。设置、数据、录制文件、模型和已保存的 API 密钥都会保留下来，并告诉你这些文件夹的位置。如果连设置也要删除，请在卸载命令后加上 `--all`。

| | Mac | Windows |
|---|---|---|
| 更新 | 点击应用左下角的“检查更新”，或再次运行安装命令 | 与 Mac 相同 |
| 卸载 | `~/.local/share/local-meeting-scribe/uninstall.sh` | `& "$env:LOCALAPPDATA\local-meeting-scribe\uninstall.cmd"`（PowerShell） |
| 详细说明（英文） | [docs/install.md](docs/install.md) | [docs/install-windows.md](docs/install-windows.md) |

在 Mac 上，如果更新改动了应用本身，可能需要重新开启录制权限。遇到这种情况，安装程序会提示你。

### 常见问题

- **什么时候会使用网络？** 安装时、检查是否有新版本时和下载模型时。应用会自动检查新版本：只查询 GitHub 上的发布地址，不会发送会议内容或电脑的信息。可以在设置的“自动检查新版本”中关闭。Windows 上的应用窗口由 Microsoft Edge WebView2 显示，这个组件可能会为了自身更新等原因连接 Microsoft。
  使用外部 AI 而不是本地 LLM 时，会议内容（转写的文字、说话人姓名和你选择的术语表）会经过相应的服务器。音频和视频不会发送。
- **能用 OpenAI、Grok 这类需要 API 密钥的服务吗？** 可以。在设置中选择“使用 API 密钥的服务”，再从 OpenAI、Claude、Gemini、Grok 中选择一个，然后粘贴你在该服务创建的密钥。密钥保存在这台电脑的密码管理功能中，费用由该服务的公司按实际用量收取。[详细说明](docs/minutes.md)（英文）
- **我想先看一下安装脚本。** 在 Mac 上，用 `curl -fsSL <上面的地址> -o get.sh` 下载并查看内容，然后用 `bash get.sh` 运行。在 Windows 上，请从发布页面下载 `get.ps1` 查看。
- **（Mac）权限列表里没有 Meeting Scribe。** 在“录制准备”界面点击“在访达中显示应用”，然后用权限列表下方的 `+` 添加应用，或把应用拖进列表。
- **（Mac）已经开启了权限，却仍显示“未通过”。** 更新或重新安装改动了应用之后，旧的权限记录可能会残留，导致这种情况。只把开关关掉再打开是不行的。请在“录制准备”页面点击一次“前往开启”，随后会出现“清除旧的权限记录并重新请求”按钮。点击该按钮，按提示重新开启 Meeting Scribe，然后退出应用再重新打开。
- **我发现了问题。** 请在本仓库提交 issue。issue 是公开的，请不要写入会议内容或密钥。安全问题请通过仓库的 Security 标签页 →“Report a vulnerability”私下报告。

其他问题（英文）：[Mac](docs/install.md#troubleshooting) · [Windows](docs/install-windows.md#troubleshooting)

### 从源代码安装（Mac，开发用）

```
git clone https://github.com/Jihun-s/local-meeting-scribe.git
cd local-meeting-scribe
./install.sh
```

录制工具和应用会在你的电脑上编译，因此需要 Xcode 命令行工具（`xcode-select --install`）。

## 使用方法

**在应用中**：点击左上角的“仅录制音频…”或“包含屏幕…”。（窗口较窄时，点击顶部栏的“新建录制”；左侧菜单用“菜单”打开。）录制结束后，会接着进行你事先选好的处理（转写、区分说话人、生成会议纪要）。查看过去的会议、回放、说话人姓名、术语建议、翻译和设置，都在同一个窗口里完成。[应用使用说明](docs/app.md)（英文）

**在命令行中**：在程序文件夹中运行。在 Windows 上使用同名的 `.cmd` 文件（`record.cmd`、`transcribe.cmd`、`scribe.cmd`）。

```
./record.sh --name "周会"                       # 仅录制音频。加 --video 可同时录制屏幕。按 Ctrl-C 结束
./transcribe.sh <录制文件> --diarize --minutes --terms <术语表>
./record.sh --then minutes --terms <术语表>     # 从录制到会议纪要一次完成
```

每个会议会有一个自己的文件夹，文件夹按月份归类（录制文件夹中的 `2026-12/<名称>/`）。录制文件和所有结果文件都放在这个文件夹里。如果另外指定了“会议资料库”，结果文件会以同样的结构保存到会议资料库中。无论应用使用哪种语言，文件名末尾的后缀（如 `_minutes`）都是英文。[文件夹和文件名](docs/app.md#folders-and-file-names)（英文）

| 文件 | 内容 |
|---|---|
| `<名称>.txt`、`<名称>.srt` | 转写文本，每行都带时间 |
| `<名称>_speakers.txt` | 按说话人分开的转写文本 |
| `<名称>_minutes.md` | 会议纪要：摘要、议题、决定事项、待办事项、未解决的问题 |
| `<名称>_minutes.<语言>.md` | 在应用中保存为文件的会议纪要译文 |
| `<名称>_term-suggestions.txt` | 模型认为可能转写有误的术语。只有你确认过的才会加入术语表 |

文档（英文）：[应用](docs/app.md) · [录制](docs/record.md) · [转写与术语表](docs/transcribe.md) · [会议纪要与模型](docs/minutes.md) · [说话人姓名](docs/speakers.md) · [选择本地模型](docs/local-llm.md)

> 转写文本和会议纪要都是自动生成的草稿。数字、人名和决定事项，请对照录音确认。
>
> **请告诉与会者你正在录音。** 本程序不会把录音这件事通知对方。是否可以录音、需要征得谁的同意，取决于所在国家和组织的规定。

## 语言

- 应用界面支持中文（简体）、英语、韩语和日语。第一次打开时使用系统语言（不在这四种之内时使用英语）。在右上角更改语言后，以后都会用这种语言打开。
- 安装程序和卸载程序、菜单栏和通知区域的菜单、更新窗口、选择文件窗口的标题、命令行信息以及应用中显示的命令输出，目前仍只有韩语。
- 文档有英语和韩语两种版本。本页另有日语和中文版本。

## 注意事项

- 通话开始时不会自动录制。录制需要自己开始和结束。
- Whisper 有时会写出没有人说过的话，有噪音或长时间静音时尤其如此。
- 区分说话人的方法是把相似的声音归在一起。可能把一个人分成两个，也可能把两个人合成一个，根据声音推测出的姓名也可能有错。
- 尚未测试的环境：内存 8GB 的电脑（Mac 和 Windows）、低功耗笔记本电脑，以及显存 4GB 的 NVIDIA 显卡。在 Mac 上同时录制真实通话的屏幕和麦克风，也尚未测试。
- 应用和安装程序没有代码签名。因此，第一次打开从 dmg 获取的应用时，macOS 会阻止一次；Windows 的智能应用控制也可能阻止部分文件。

## 技术构成

| 部分 | 使用的技术 |
|---|---|
| 录制 | Mac：ScreenCaptureKit。Windows：WASAPI（声音）、GDI（屏幕）。不安装驱动程序或虚拟音频设备 |
| 转写 | Whisper large-v3。Mac：mlx-whisper。Windows：faster-whisper（有 NVIDIA 显卡时用 CUDA，否则用 CPU） |
| 区分说话人 | Silero VAD、WeSpeaker（CPU） |
| 会议纪要、术语建议、翻译 | 你自己选择的模型：Ollama、OpenAI 兼容服务器、Claude 和 Codex 的命令行工具，或使用 API 密钥的服务（OpenAI、Claude、Gemini、Grok） |
| 应用 | 把只能从这台电脑访问的地址（`127.0.0.1`）上的网页显示在应用窗口中 |

模型只需从 Hugging Face 下载一次，保存在 `~/.cache/huggingface/hub`。

## 许可证

[GPL-3.0-or-later](LICENSE)，附加条款见 [NOTICE](NOTICE)。Copyright (c) 2026 Jihun-s.

任何人都可以自由使用（包括用于公司业务）、修改和分享。把原版或修改版提供给他人时，请遵守以下几点：

- 连同源代码一起，以相同的许可证提供。
- 保留作者姓名和本页的链接。
- 如果做了修改，请说明修改了什么，并且不要把它当作官方版本发布。

本程序不提供任何保证。

所使用的第三方代码和模型的许可声明：[THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md)

本项目与文档中提到的产品所属的公司没有合作关系，也未获得这些公司的认可。产品名称的权利归各公司所有。

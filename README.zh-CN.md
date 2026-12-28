# local-meeting-scribe

[English](README.md) · [한국어](README.ko.md) · [日本語](README.ja.md) · **中文**

录制会议（仅音频，或屏幕＋音频），生成转写文本、按说话人分开的文本和会议纪要。支持 macOS（Apple Silicon）和 Windows（64 位）。

- **适用于任何会议工具。** 电脑播放的声音和你的麦克风分别录在不同音轨上，不是主持人也能用。
- **默认在本地。** 录制、转写和说话人区分都在你的电脑上完成。会议纪要由你选择的模型撰写。使用外部 AI 而不是本地 LLM 时，会议内容会经过相应的服务器。
- **支持韩语、日语和英语转写。** Whisper 容易写错的人名和术语，可以用术语表纠正。
- **带时间的会议纪要。** 决定、待办和未解决的问题都标有录音中的时间。
- 已有的录制文件（mp4、mov、m4a、wav 等）也能直接使用。

## 安装

通常无需事先安装任何东西。安装程序不会改动你电脑上已有的 Python，也不需要管理员权限。（新的 Windows 电脑可能没有 Microsoft 的 Visual C++ 运行库，这时安装程序会停下并告诉你从哪里获取。）

| | Mac | Windows |
|---|---|---|
| 系统 | Apple Silicon，macOS 15 或更高 | Windows 10（1809）或更高，64 位（x64） |
| 内存 | 最低 8GB（转写长会议时请关闭其他应用），建议 16GB | 相同 |
| 显卡 | 无需另配 | 建议显存 6GB 以上的 NVIDIA 显卡。没有也能用，但会慢很多 |
| 磁盘 | 约 5GB 可用空间 | 约 10GB 可用空间（下载约 4.5GB） |
| 方法 | [双击 dmg，或在终端运行一行命令](#mac) | [在 PowerShell 运行一行命令](#windows) |

转写不使用 Intel 和 AMD 的集成显卡，而是使用 CPU。仅录制时不需要这么多；用本地模型生成纪要则需要更多内存。详细说明（英文）：[Mac](docs/install.md#requirements)、[Windows](docs/install-windows.md#requirements)。

官方文件只能通过本仓库的[发布页面](https://github.com/Jihun-s/local-meeting-scribe/releases/latest)和下面的安装命令获取。

安装程序目前只有韩语界面。下面会同时写出按钮上的文字和含义。

### Mac

有两种方法，安装的内容相同。

#### 下载后双击

1. 从[发布页面](https://github.com/Jihun-s/local-meeting-scribe/releases/latest)下载 `Meeting-Scribe-mac-arm64.dmg` 并打开。
2. 在打开的窗口里双击“Meeting Scribe”。（窗口里用图示说明了这些步骤。）
3. **第一次打开时 macOS 会阻止**，因为应用没有 Apple 的付费开发者签名。请按以下步骤允许：
   1. 在警告窗口中点击“完成”。
   2. 双击磁盘映像窗口里的 **“Open Security Settings”**，再点击“打开”。系统设置会打开“隐私与安全性”。
   3. 在最下方的“安全性”中点击 **“仍要打开”**。出现确认窗口后，再点一次“仍要打开”，并输入 Mac 密码。

   这个按钮只在 macOS 阻止应用之后出现，并显示约一小时。如果没有看到，请再双击一次应用。
4. 应用打开后，点击 「설치 시작」（开始安装）。它会下载程序和转写模型（约 3.5GB），把应用放到个人文件夹的“应用程序”（`~/Applications`）并从那里重新打开，然后逐步引导你开启录制权限。之后可以推出并删除磁盘映像。
   如果已装有旧版本，按钮会显示 「업데이트 시작」（开始更新）。会议资料、设置和已下载的模型都会保留。

#### 在终端运行一行命令（不会出现 macOS 警告）

打开终端（应用程序 → 实用工具 → 终端），粘贴下面这一行。

```
curl -fsSL https://raw.githubusercontent.com/Jihun-s/local-meeting-scribe/main/get.sh | bash
```

- 程序放在 `~/.local/share/local-meeting-scribe`，应用放在 `~/Applications/Meeting Scribe.app`。
- 同时会下载转写模型（约 3.1GB），所以第一次需要相应的下载时间。
- 完成后应用会自动打开。以后可以在“聚焦”或个人文件夹中的“应用程序”文件夹（`~/Applications`）里查找“Meeting Scribe”。

### Windows

从开始菜单打开 PowerShell，粘贴下面这一行。

```
powershell -c "irm https://github.com/Jihun-s/local-meeting-scribe/releases/latest/download/get.ps1 | iex"
```

- 不会改动注册表、PATH 或安全设置。完成后应用会自动打开。以后从开始菜单打开“Meeting Scribe”。
- 第一次会下载约 4.5GB（软件包 1.4GB，模型 3.1GB）。

### 第一次打开时

会显示“录制准备”画面。

- **Mac**：macOS 要求用户亲自开启每个录制屏幕或声音的应用。画面会引导你完成一次设置。

  1. **录屏与系统录音**：点击“前往开启”，在 macOS 的提示中选择打开系统设置，然后在列表中开启 Meeting Scribe。（仅录制音频也需要它，因为电脑的声音要通过这项权限获取。）
  2. **麦克风**：“请求权限”。你的声音会录在单独的音轨上。可以跳过。
  3. **5 秒测试录音**：告诉你声音是否真的录到了。

- **Windows**：没有需要开启的权限。如果麦克风在 Windows 设置中被禁用，画面会提示并打开相应的设置页面。

如果只想转写已有的文件，则不需要任何权限，直接使用“导入文件…”即可。

### 选择撰写会议纪要的模型

安装后即可转写和区分说话人。要生成会议纪要，还需要一个负责整理内容的 AI 模型。在应用的设置 →“模型连接”中选择下面其中一种。如果已经在用其中某一种，直接选它即可。

| 选择 | 需要准备 |
|---|---|
| **Ollama（推荐）** | 安装 [Ollama](https://ollama.com)，然后在应用中下载推荐模型 **`gemma4:12b`**（约 8GB） |
| Claude、Codex | 已在本机安装并登录的 Claude 或 Codex 命令行工具 |
| 使用 API 密钥的服务 | OpenAI、Claude、Gemini、Grok 之一的 API 密钥 |
| OpenAI 兼容服务器 | LM Studio、llama.cpp 等服务器的地址 |

详见 [docs/minutes.md](docs/minutes.md)（英文）。

### 更新与卸载

更新会保留设置、数据、录制文件和模型。卸载会删除程序和应用。数据、录制文件和模型会保留，并告诉你它们在哪里。

| | Mac | Windows |
|---|---|---|
| 更新 | 应用左下角的“检查更新”，或再次运行安装命令 | 相同 |
| 卸载 | `~/.local/share/local-meeting-scribe/uninstall.sh` | `& "$env:LOCALAPPDATA\local-meeting-scribe\uninstall.cmd"`（PowerShell） |
| 详细说明（英文） | [docs/install.md](docs/install.md) | [docs/install-windows.md](docs/install-windows.md) |

如果新版本改动了 Mac 应用本身，macOS 可能会要求你重新开启录制权限。遇到这种情况，安装程序会提示你。

### 常见问题

- **什么时候会使用网络？** 安装、检查更新（在你点击时）和下载模型时使用网络。Windows 上的应用窗口使用 Microsoft Edge WebView2，它可能会自行连接 Microsoft，例如进行更新。
  使用外部 AI 而不是本地 LLM 时，会议内容（转写的文字、说话人姓名和你选择的术语表）会经过相应的服务器。音频和视频不会发送。
- **能用 OpenAI、Grok 这类需要 API 密钥的服务吗？** 可以。在设置中选择“使用 API 密钥的服务”，选择 OpenAI、Claude、Gemini 或 Grok，再粘贴你在该公司创建的密钥。密钥保存在这台电脑的密码存储中，费用由该公司按实际用量收取。参见 [docs/minutes.md](docs/minutes.md)（英文）。
- **我想先阅读脚本再运行。** Mac：用 `curl -fsSL <上面的地址> -o get.sh` 保存，阅读后运行 `bash get.sh`。Windows：从发布页面下载 `get.ps1` 阅读。
- **（Mac）权限列表里没有 Meeting Scribe。** 在准备画面点击“在访达中显示应用”，然后用列表下方的 `+` 添加，或把应用拖进列表。
- **（Mac）已经开启，却仍显示“未通过”。** 更新改动了应用之后可能出现这种情况。从列表中移除 Meeting Scribe（−），重新开启，然后重新打开应用。
- **我发现了问题。** 请在本仓库提交 issue。issue 是公开的，请不要粘贴会议内容或密钥。安全问题请私下报告：仓库的 Security 标签页 →“Report a vulnerability”。

更多（英文）：[Mac](docs/install.md#troubleshooting) · [Windows](docs/install-windows.md#troubleshooting)。

### 从源代码安装（Mac，开发用）

```
git clone https://github.com/Jihun-s/local-meeting-scribe.git
cd local-meeting-scribe
./install.sh
```

录制工具和应用会在你的电脑上编译，因此需要 Xcode 命令行工具（`xcode-select --install`）。

## 使用方法

**在应用中**：点击左上角的“仅录制音频…”或“包含屏幕…”（窗口较窄时点击顶部栏的“新建录制”；左侧栏的其他内容用“菜单”打开）。录制结束后，会接着进行你选好的转写、区分说话人和生成纪要。过去的会议、播放、说话人姓名、术语建议、翻译和设置都在同一个窗口里。[应用使用说明](docs/app.md)（英文）

**在命令行中**（在程序文件夹中运行。Windows 使用同名的 `.cmd`：`record.cmd`、`transcribe.cmd`、`scribe.cmd`）：

```
./record.sh --name "周会"                       # 仅音频。加 --video 可录屏幕。按 Ctrl-C 结束
./transcribe.sh <录制文件> --diarize --minutes --terms <术语表>
./record.sh --then minutes --terms <术语表>     # 从录制到会议纪要一次完成
```

录制文件夹中会按月为每个会议建一个文件夹（`2026-12/<名称>/`），录制文件和所有结果都放在里面。如果设置了会议资料库，结果则放在会议资料库中同样形式的文件夹里。无论应用使用哪种语言，文件名的结尾都是英语。[文件夹和文件名](docs/app.md#folders-and-file-names)（英文）

| 文件 | 内容 |
|---|---|
| `<名称>.txt`、`<名称>.srt` | 转写文本（每行带时间） |
| `<名称>_speakers.txt` | 按说话人分开的文本 |
| `<名称>_minutes.md` | 会议纪要：摘要、议题、决定、待办、未解决的问题 |
| `<名称>_minutes.<语言>.md` | 在应用中保存的会议纪要译文 |
| `<名称>_term-suggestions.txt` | 可能写错的术语。在你接受之前，不会加入术语表 |

使用说明（英文）：[应用](docs/app.md) · [录制](docs/record.md) · [转写与术语表](docs/transcribe.md) · [会议纪要与模型](docs/minutes.md) · [说话人姓名](docs/speakers.md) · [选择本地模型](docs/local-llm.md)

> 转写文本和会议纪要都是未经人工核对的草稿。数字、人名和决定请对照录音确认。
>
> **请告诉与会者你正在录音。** 本程序不会通知对方。是否可以录音、需要征得谁的同意，取决于所在国家和组织的规定。

## 语言

- 应用画面：中文（简体）、英语、韩语、日语。默认使用系统语言（不在这四种之内时使用英语）。可在右上角更改，应用会记住你的选择。
- 目前仍只有韩语的部分：安装程序和卸载程序、菜单栏和通知区域的菜单、更新窗口、选择文件窗口的标题、命令行信息以及应用中显示的命令输出。
- 文档：英语和韩语。只有本页另有日语和中文版本。

## 已知限制

- 不会自动检测通话开始。录制需要自己开始和结束。
- Whisper 有时会写出没有人说过的话，在噪音或长时间静音处尤其如此。
- 区分说话人是把相似的声音归在一起。可能把一个人分成两个，也可能把两个人合成一个。推测出的姓名可能有错。
- 尚未测量：内存 8GB 的电脑（Mac 和 Windows）、低功耗笔记本电脑，以及显存 4GB 的 NVIDIA 显卡。尚未在 Mac 的真实通话中试过同时录制屏幕和麦克风。
- 应用和安装程序没有代码签名。Mac 首次打开 dmg 中的应用时会警告，Windows 的智能应用控制可能会阻止部分文件。

## 组成

| 部分 | 使用的技术 |
|---|---|
| 录制 | Mac：ScreenCaptureKit。Windows：WASAPI（声音）、GDI（屏幕）。不安装驱动程序或虚拟音频设备 |
| 转写 | Whisper large-v3。Mac：mlx-whisper。Windows：faster-whisper（有 NVIDIA 显卡时用 CUDA，否则用 CPU） |
| 区分说话人 | Silero VAD、WeSpeaker（CPU） |
| 会议纪要、术语建议、翻译 | 你选择的模型：Ollama、OpenAI 兼容服务器、Claude / Codex 命令行工具，或使用 API 密钥的服务（OpenAI、Claude、Gemini、Grok） |
| 应用 | 只在 `127.0.0.1` 上打开的页面，显示在窗口中 |

模型只需从 Hugging Face 下载一次，保存在 `~/.cache/huggingface/hub`。

## 许可证

[GPL-3.0-or-later](LICENSE)，附加条款见 [NOTICE](NOTICE)。Copyright (c) 2026 Jihun-s.

可以使用（包括在工作中）、修改和分享。把副本或修改版提供给他人时，请以相同的许可证连同源代码一起提供，保留作者姓名和本页链接，并说明做了修改。不要把修改版当作官方版本发布。不提供任何保证。

第三方代码和模型的声明：[THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md)。

本项目与文中提到的产品所属的公司没有关联，也未获得这些公司的认可。产品名称归各自的所有者所有。

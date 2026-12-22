<div align="center">

![wechat-apfs-dedupe](assets/hero-banner.jpg)

# wechat-apfs-dedupe

**利用 macOS APFS 写时复制（Copy-on-Write）特性，无损消除 Mac 微信附件与本地工作目录的重复占盘**

[![macOS APFS](https://img.shields.io/badge/macOS-APFS%20Clone-brightgreen)](#核心原理)
[![Python 3.9+](https://img.shields.io/badge/Python-3.9%2B-blue)](#命令行用法)
[![Zero Dependencies](https://img.shields.io/badge/Dependencies-Zero-lightgrey)](#安全机制)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

[核心原理](#核心原理) • [AI 一键向导](#ai-agent-一键向导推荐) • [命令行用法](#命令行用法) • [实测数据](#基准实测) • [常见问题](#常见问题-faq)

</div>

---

## 为什么需要这个工具？

在 Mac 上高频使用微信办公，通常会同时遇到三个难题：

1. **同一份文件占两份空间**：把 `~/Documents` 的方案、合同发给客户后，微信会在沙盒内再存一份完整副本，长期累积膨胀至数十 GB。
2. **传统链接方案走不通**：**软链接**易被微信沙盒拦截或因移动文件断链；**硬链接**会导致本地改版后微信历史快照跟着变，甚至被微信端误改污染原稿。
3. **搜索出三份极易改错**：工作目录 + 微信沙盒 + 网盘（Google Drive / OneDrive）三处同名文件同时出现在 Spotlight 搜索中，极易误改缓存副本。

| 方案对比 | 释放重复空间 | 本地改/删互不污染 | 微信沙盒兼容 | 移动/改名抗断链 |
| :--- | :---: | :---: | :---: | :---: |
| 微信自带清理 | 有限 | 安全 | 原生 | 适用 |
| 软链接 / 替身 | 支持 | 易断链 | **差（易拦截）** | **差** |
| 硬链接 | 支持 | **差（双向串改）** | 可用 | 支持 |
| **APFS 克隆（本项目）** | **支持** | **完全独立** | **完美兼容** | **支持** |

---

## 核心原理

![APFS Copy-on-Write 原理对比](assets/cow-principle.jpg)

当微信附件与本地工作目录中的文件 **大小与 SHA-256 完全一致** 时，脚本通过 macOS 原生 `cp -c`（APFS Copy-on-Write）执行原子替换：

- **未修改前**：两边指向同一份底层物理数据块，**硬盘只占 1 份空间**。
- **任意一方修改/删除**：系统自动写时复制分离数据块，**两边完全独立、永不断链、互不干扰**。

### 运行工作流

```mermaid
flowchart LR
    A["1. 只读探测<br/>(--discover)"] --> B{"校验同为 APFS 卷<br/>跳过 iCloud 占位"}
    B --> C["2. 干跑预览<br/>(--dry-run --full)"]
    C --> D["3. 首次全量去重<br/>(cp -c 原子替换)"]
    D --> E["4. 每晚增量定时<br/>(launchd 02:30)"]
```

---

## AI Agent 一键向导（推荐）

内置标准 Skill（[`skills/wechat-apfs-dedupe/SKILL.md`](skills/wechat-apfs-dedupe/SKILL.md)），适配 **Codex / Gemini CLI / Claude Code / Antigravity**。文件扫描与克隆全在本地 Python 完成，**不消耗大模型 Token 读取文件内容**。

```bash
git clone https://github.com/qianchongyang/wechat-apfs-dedupe.git
cd wechat-apfs-dedupe
```

在 AI 助手中直接发送：

> 请读取 `skills/wechat-apfs-dedupe/SKILL.md`，按向导探测本机微信路径与 `~/Documents`，先运行 `--dry-run --full` 预览可释放空间，经确认后再执行去重并配置每晚 `launchd` 定时任务。

---

## 命令行用法

```bash
# 1. 只读探测微信附件目录、APFS 同卷与 iCloud 占位状态
python3 scripts/wechat_apfs_dedupe.py --discover --source-dir ~/Documents

# 2. 只读干跑预览（不修改任何文件）
python3 scripts/wechat_apfs_dedupe.py --dry-run --full --source-dir ~/Documents

# 3. 执行首次全量去重（多微信账号按 --discover 输出追加 --target-dir）
python3 scripts/wechat_apfs_dedupe.py --full --source-dir ~/Documents

# 4. 只读检测“双击 .zip 原地解压”留下的冗余文件夹
python3 scripts/wechat_apfs_dedupe.py --check-extracted
```

<details>
<summary><b>展开配置：每晚 02:30 自动增量去重（launchd）与一键卸载</b></summary>

1. 将脚本复制到固定位置（如 `~/.local/bin/wechat_apfs_dedupe.py`）。
2. 保存为 `~/Library/LaunchAgents/com.user.wechat-apfs-dedupe.plist`（替换 `<USER>` 与 `<WECHAT_FILE_DIR>`）：

```xml
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key>
    <string>com.user.wechat-apfs-dedupe</string>
    <key>ProgramArguments</key>
    <array>
        <string>/usr/bin/python3</string>
        <string>/Users/<USER>/.local/bin/wechat_apfs_dedupe.py</string>
        <string>--recent-months</string>
        <string>2</string>
        <string>--source-dir</string>
        <string>/Users/<USER>/Documents</string>
        <string>--target-dir</string>
        <string><WECHAT_FILE_DIR></string>
    </array>
    <key>StartCalendarInterval</key>
    <dict>
        <key>Hour</key><integer>2</integer>
        <key>Minute</key><integer>30</integer>
    </dict>
    <key>StandardOutPath</key>
    <string>/Users/<USER>/.local/state/wechat-apfs-dedupe/launchd.stdout.log</string>
    <key>StandardErrorPath</key>
    <string>/Users/<USER>/.local/state/wechat-apfs-dedupe/launchd.stderr.log</string>
</dict>
</plist>
```

3. 加载、查看日志与卸载：
```bash
launchctl bootstrap "gui/$(id -u)" ~/Library/LaunchAgents/com.user.wechat-apfs-dedupe.plist
tail -n 20 ~/.local/state/wechat-apfs-dedupe/dedupe.log

# 一键停用卸载
launchctl bootout "gui/$(id -u)/com.user.wechat-apfs-dedupe"
rm ~/Library/LaunchAgents/com.user.wechat-apfs-dedupe.plist
```

</details>

---

## 基准实测

在一台开启了 iCloud“优化 Mac 储存空间”的 Apple Silicon Mac（初始可用 `110 GiB`）上的脱敏实测结果：

| 指标 | 实测数据 |
| :--- | :--- |
| 微信总目录 / 附件目录（`msg/file`） | `43.80 GB`（`162,472` 文件）/ `24.32 GB`（`10,695` 文件） |
| 源目录（`~/Documents`） | `105,228` 个本地可用文件（自动跳过 `709,442` 个 iCloud 占位） |
| 首次 `--full` 无损替换 | **`1,000` 个文件（`4.10 GB`）**（含 `3.96 GB` 本地重复 + `141.78 MB` 内部重复），失败 `0` |
| 磁盘可用空间变化（`df -h`） | **`110 GiB` → `113 GiB`**（`Used`: `308 GiB` → `306 GiB`） |

---

## 安全机制

- **绝不触发 iCloud 下载**：双重拦截 `.icloud` 与 `SF_DATALESS`（`0x40000000`）云端占位文件。
- **传输防撞车与并发锁**：跳过 5 分钟内修改的文件；`fcntl.flock` 防止多进程重入。
- **原子替换**：临时目录 `cp -c` + SHA-256 复验 + 微秒级 TOCTOU 复核 + `os.replace`。
- **解压残留只读检测**：支持 `--check-extracted` 识别微信目录内原地双击 `.zip` 解压出的同名文件夹，仅报告不擅自删除。
- **测试覆盖**：内置 11 项单元与反例测试（`python3 -m unittest -v scripts/test_wechat_apfs_dedupe.py`）。

---

## 常见问题（FAQ）

<details>
<summary><b>1. 修改或删除本地源文件，会影响微信里的历史文件吗？</b></summary>

**不会。** APFS 写时复制会在修改时自动分离数据块；删除本地源文件时，只要微信沙盒仍有引用，底层数据块不会被回收，微信内照常打开。
</details>

<details>
<summary><b>2. 在微信里修改或删除附件，会影响本地源文件吗？</b></summary>

**不会。** 微信侧的修改只作用于微信副本，删除也仅移除微信侧引用，工作目录原件完全独立。
</details>

<details>
<summary><b>3. 已释放到 iCloud 云端的占位文件能去重吗？</b></summary>

**不能，且脚本会自动跳过。** 云端占位文件在本地占 `0` 字节，无物理数据块可共享，强行读取还会触发 iCloud 回下载。这类历史附件建议直接在微信 **设置 → 存储空间管理** 中清理。
</details>

<details>
<summary><b>4. 如何彻底解决 Spotlight 搜索出三份同名副本的问题？</b></summary>

打开 **系统设置 → 聚焦（Spotlight）→ 搜索隐私**，点击 `+`（`Command + Shift + G`）添加以下目录即可让搜索只返回工作区唯一原件，不影响微信与网盘备份：
- 微信数据目录：`~/Library/Containers/com.tencent.xinWeChat/Data/Documents/xwechat_files`
- 第三方网盘目录：如 `~/Library/CloudStorage` 下的 Google Drive / OneDrive 映射目录
</details>

<details>
<summary><b>5. 为什么去重后访达里微信文件夹“逻辑大小”没变？</b></summary>

APFS 克隆在逻辑上仍显示各自完整大小，实际释放的是整块磁盘的 **可用空间（Available）**，可通过 `df -h /System/Volumes/Data` 核对。
</details>

## License

[MIT](LICENSE)

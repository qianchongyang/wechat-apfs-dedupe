# wechat-apfs-dedupe

**利用 macOS APFS 写时复制（Copy-on-Write）特性，无损消除 Mac 微信附件与本地工作目录之间的重复占盘，并附带 AI Agent 一键向导 Skill。**

![macOS APFS](https://img.shields.io/badge/macOS-APFS%20Clone-brightgreen)
![Python 3.9+](https://img.shields.io/badge/Python-3.9%2B-blue)
![Zero Dependencies](https://img.shields.io/badge/Dependencies-Zero-lightgrey)
![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)

---

## 为什么需要这个工具？

在 macOS 上高频使用微信办公，几乎都会掉进同一个存储与检索陷阱：

1. **同一份文件被本地 SSD 重复存储，微信动辄膨胀到数十上百 GB**
   每当把 `~/Documents` 里几十 MB 的标书、合同、PDF 或压缩包通过微信发给客户，微信都会将它原封不动再拷贝一份存进自己的沙盒目录（`msg/file/YYYY-MM/`）。同一个文件多发几个群，本地就多存几份冗余副本。微信自带的“存储空间管理”不会与本地工作目录做去重关联，久而久之，硬盘空间被大量重复数据白白吃掉。
2. **软链接会断链，硬链接会串改，想省空间却无从下手**
   - 用 **软链接（Symlink）/ 替身**：macOS 版微信运行在 App Sandbox 沙盒内，跨目录软链接常被权限拦截导致打不开；一旦整理、重命名或移动本地文件夹，微信里的链接立刻失效。
   - 用 **硬链接（Hardlink）**：两边指向同一份文件实体，本地文档升级改版后，微信历史聊天记录里的旧文件也会同步变成新版；反过来若在微信端误改或覆盖，还会污染本地原稿。
3. **Spotlight 搜索出多份副本，极易改错版本**
   本地工作目录一份、微信沙盒一份、网盘（Google Drive / OneDrive）同步目录再映射一份——使用 `Command + Space` 全局搜索文件名时，三份结果同时出现。稍不留神打开并修改了微信缓存里的副本，工作目录里的正式原稿却毫发无损，导致版本错乱。

### 本项目的解法

在同为 APFS 格式的系统卷上，`wechat-apfs-dedupe` 通过精确的 **文件大小 + SHA-256 哈希** 校验，找出微信附件目录中与本地工作目录（或微信内部）**内容完全一致**的副本，并使用 macOS 原生 **APFS 写时复制克隆（`cp -c`）** 进行原子替换：

- **物理空间只占 1 份**：底层共享同一份 APFS 数据块，直接释放重复占用的可用磁盘空间；
- **逻辑文件完全独立**：两边仍是各自独立的目录入口与 inode，后续任意一方修改、移动或删除，**永不断链、互不污染**；
- **零侵入、纯本地**：零第三方依赖，不修改微信数据库，不读取或触发下载 iCloud 云端占位文件。

| 方案对比 | 释放重复空间 | 本地改/删安全度 | 微信沙盒兼容性 | 移动/改名抗断链 |
| :--- | :---: | :---: | :---: | :---: |
| 微信自带清理 | 有限（不与本地文档去重） | 安全 | 原生 | 适用 |
| 软链接 / 替身 | 支持 | 易断链 | **差（沙盒易拦截）** | **差** |
| 硬链接 | 支持 | **低（双向互相覆盖）** | 可用 | 支持 |
| **APFS 克隆（本项目）** | **支持** | **高（写时复制完全独立）** | **完美兼容** | **支持** |

---

## 核心特性

- **双版本微信路径自动探测**：兼容新版 Mac 微信（4.x `xwechat_files/*/msg/file`）与旧版（`WeChat Files` / `MessageTemp`），支持 `--discover` 只读诊断。
- **严防 iCloud 自动回下载**：在 `os.lstat` 与读取前双重拦截 `.icloud` 后缀和 `SF_DATALESS`（`0x40000000`）云端占位标志，绝不触发 iCloud 静默拉取。
- **企业级安全护栏**：`fcntl.flock` 并发锁防重入、5 分钟修改静默窗避开传输中文件、临时目录克隆后全量哈希校验 + 微秒级二次 TOCTOU 复核 + `os.replace` 原子替换。
- **秒级增量定时维护**：首次 `--full` 全量清理后，可通过 `launchd` 每天凌晨仅扫描最近 2 个月目录并命中本地状态缓存，数秒静默完成。
- **内置 AI Agent Skill**：提供标准 [`skills/wechat-apfs-dedupe/SKILL.md`](skills/wechat-apfs-dedupe/SKILL.md)，可直接在 Codex、Gemini CLI、Claude Code、Antigravity 中通过自然语言向导式完成配置。

---

## 快速开始

### 方式一：通过 AI Agent Skill 向导运行（推荐）

本项目内置了面向 AI 编程助手的标准化 Skill，适用于 **Codex / Gemini CLI / Claude Code / Antigravity**。所有文件扫描、哈希比对与克隆操作均在本地 Python 执行，**不将文件内容送入大模型上下文，不消耗额外 Token**。

1. 克隆仓库到本地：
   ```bash
   git clone https://github.com/qianchongyang/wechat-apfs-dedupe.git
   cd wechat-apfs-dedupe
   ```
2. 在 AI 助手中发送以下指令（AI 将严格按“只读探测 → 干跑预览 → 确认执行 → 定时配置”向导推进）：
   > 请读取 `skills/wechat-apfs-dedupe/SKILL.md`，按向导执行：
   > 1. 自动探测本机微信附件路径与工作目录（`~/Documents`），核验 APFS 同卷与 iCloud 占位状态；
   > 2. 运行 `--dry-run --full` 只读预览可释放空间；
   > 3. 经确认后执行首次去重，并配置每晚 `launchd` 无感增量任务。

---

### 方式二：命令行手动运行

#### 1. 环境探测（只读）
```bash
python3 scripts/wechat_apfs_dedupe.py --discover --source-dir ~/Documents
```
输出会列出探测到的微信附件目录、附件总数、占盘体积、是否与源目录处于同一 APFS 卷，以及跳过的 iCloud 占位文件数。

#### 2. 干跑预览（只读，不修改任何文件）
```bash
python3 scripts/wechat_apfs_dedupe.py --dry-run --full --source-dir ~/Documents
```
*(若本机存在多个微信账号目录，请按 `--discover` 输出加上 `--target-dir "<目标路径>"`)*

#### 3. 执行首次全量去重
```bash
python3 scripts/wechat_apfs_dedupe.py --full --source-dir ~/Documents
```

#### 4. 配置每晚 `02:30` 自动增量去重（`launchd`）
1. 将脚本复制到固定目录（如 `~/.local/bin/wechat_apfs_dedupe.py`）。
2. 新建 `~/Library/LaunchAgents/com.user.wechat-apfs-dedupe.plist`（将 `<USER>` 与 `<WECHAT_FILE_DIR>` 替换为实际路径）：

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

3. 加载任务与查看日志：
```bash
plutil -lint ~/Library/LaunchAgents/com.user.wechat-apfs-dedupe.plist
launchctl bootstrap "gui/$(id -u)" ~/Library/LaunchAgents/com.user.wechat-apfs-dedupe.plist
tail -n 20 ~/.local/state/wechat-apfs-dedupe/dedupe.log
```

4. 一键停用与卸载：
```bash
launchctl bootout "gui/$(id -u)/com.user.wechat-apfs-dedupe"
rm ~/Library/LaunchAgents/com.user.wechat-apfs-dedupe.plist
```

---

## 基准实测效果（脱敏案例）

在一台开启了 iCloud“优化 Mac 储存空间”的 Apple Silicon Mac（APFS 数据卷，初始可用 `110 GiB`）上的实测数据：

| 指标 | 实测数值 |
| :--- | :--- |
| 微信总目录（`xwechat_files`） | `162,472` 个文件，占盘 `43.80 GB` |
| ├ 其中附件目录（`msg/file`） | `10,695` 个文件，占盘 `24.32 GB` |
| └ 源目录（`~/Documents`） | `105,228` 个本地可用文件（自动跳过 `709,442` 个 iCloud 占位） |
| 首次 `--full` 匹配替换 | **`1,000` 个文件（`4.10 GB`）**，失败 `0` |
| ├ 与本地文档完全一致 | `977` 个（`3.96 GB`） |
| └ 微信内部重复副本 | `23` 个（`141.78 MB`） |
| 系统可用空间变化（`df -h`） | **`110 GiB` → `113 GiB`**（`Used` 从 `308 GiB` 降至 `306 GiB`） |
| 每日增量运行（`--recent-months 2`） | 扫描近 2 月 `235` 个文件，命中状态缓存后静默退出 |

---

## 常见问题（FAQ）

### 1. 修改或升级本地源文件后，微信里的历史文件会同步变化或失效吗？
**不会同步变化，也不会失效。**
APFS 写时复制会在本地文件发生修改时将变更写入新的物理数据块；微信聊天记录中保留的依然是发送当时的历史版本快照，两边都能正常打开。

### 2. 删除本地源文件后，微信聊天记录里的附件会跟着消失吗？
**不会。**
只要微信沙盒内仍然保留着该文件的目录引用，底层物理数据块就不会被系统回收，聊天窗口内的附件依然完好可用。

### 3. 在微信里打开并修改附件，会覆盖本地源文件吗？
**不会。**
同样触发写时复制，修改仅作用于微信沙盒内的独立副本，工作目录中的原文件不受任何影响。

### 4. 在微信里删除附件或清理缓存，会删掉本地源文件吗？
**不会。**
清理操作仅移除微信侧的引用，本地工作目录中的原文件完全独立且安全。

### 5. 开启了 iCloud“优化 Mac 储存空间”，云端占位文件能去重吗？
**不能，且脚本会自动跳过它们。**
已被释放回 iCloud 云端的文件在本地只占 0 字节数据块（带有 `SF_DATALESS` 标志或 `.icloud` 后缀），既没有本地物理块可供共享，强行读取还会触发 macOS 自动回下载塞满硬盘。对于原件已安全备份在 iCloud 或网盘的历史附件，直接在微信 **设置 → 存储空间管理** 中清理过期缓存即可。

### 6. 如何彻底解决 Spotlight 搜索出多份同名副本的问题？
打开 **系统设置 → 聚焦（Spotlight）→ 搜索隐私（Search Privacy...）**，点击左下角 `+`（按 `Command + Shift + G` 粘贴路径），添加以下目录：
- 微信数据目录：`~/Library/Containers/com.tencent.xinWeChat/Data/Documents/xwechat_files`（旧版可添加 `com.tencent.xinWeChat`）
- 第三方网盘目录：如 `~/Library/CloudStorage` 下的 Google Drive / OneDrive 映射目录

添加后，Spotlight 与访达搜索**仅返回本地工作目录中的唯一原件**，不影响微信收发与网盘后台同步。

### 7. 为什么去重后在访达（Finder）看微信文件夹“大小”没变？
这是 APFS 克隆的正常表现：逻辑上每个文件依然显示完整的逻辑大小，实际释放的是整块硬盘的 **可用空间（Available）**，可通过终端执行 `df -h /System/Volumes/Data` 或在“系统设置 → 通用 → 储存空间”中核对可用容量变化。

---

## 测试验证

仓库内置 10 项单元与破坏性反例测试（覆盖 APFS 克隆与改删隔离、5 分钟静默期、`.icloud` 与 `SF_DATALESS` 拦截、软链接跳过、同大小不同哈希、TOCTOU 变更中止、`cp -c` 失败回退、`flock` 并发锁、跨年月份边界与损坏状态文件恢复）：

```bash
python3 -m unittest -v scripts/test_wechat_apfs_dedupe.py
```

## License

[MIT](LICENSE)

# wechat-apfs-dedupe

> **Mac 微信附件 APFS 写时复制（Copy-on-Write）无损去重工具 & AI Skill**
>
> 专治 Mac 用户的两大高频痛点：**① 同一个文件在 Spotlight 搜索出 3 份（本地工作区 + 微信附件 + 网盘备份）容易误改错版本**；**② 微信把你发给客户的本地文件原封不动再存一份，导致微信目录膨胀到几十 GB**。

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
![macOS APFS](https://img.shields.io/badge/macOS-APFS%20Clone-brightgreen)
![Zero AI Token Cost](https://img.shields.io/badge/Runtime-Pure%20Python%20(0%20Token)-orange)

---

## 一、为什么会有这个项目？（Mac 用户的共同痛点）

在 V2EX、知乎等社区中，**“Mac 版微信占用几十甚至上百 GB 空间、自带清理形同虚设”**常年是吐槽榜首。实际使用中，很多职场人还会遇到一个更隐蔽的困扰：

1. **同一个文件在电脑里“分身三份”**：
   - **第 1 份**：你自己的工作目录（例如 `~/Documents/业务/某项目方案.docx`）
   - **第 2 份**：发给客户后，微信自动落盘在聊天附件目录（`~/Library/Containers/com.tencent.xinWeChat/.../msg/file/YYYY-MM/某项目方案.docx`）
   - **第 3 份**：自动同步到网盘（如 Google Drive / OneDrive 在 `~/Library/CloudStorage/` 下的云端映射）
2. **搜索容易改错版本**：用 macOS 聚焦搜索（Spotlight）找文件时，3 份全都会跳出来。一不小心打开并修改了微信缓存里的那份，结果自己工作目录里的原稿根本没更新。
3. **本地白白存了两份**：网盘如果开了“流式传输”不怎么占本地空间还好，但微信附件实打实又占了一倍本地 SSD 空间；可如果手动删掉微信附件，又怕影响聊天记录回看。

**传统方案为什么不好用？**

| 方案 | 能否省空间 | 改/删本地原件是否安全 | 微信沙盒兼容性 | 缺点 |
| :--- | :---: | :---: | :---: | :--- |
| 微信自带清理 | 部分 | 安全 | 原生 | 经常“薛定谔的 0KB”，历史发过的本地同款文件不会自动关联去重 |
| 软链接（Symlink）/ 替身 | 能 | 极易断链 | **差（沙盒易拦截）** | macOS 微信运行在 App Sandbox 内，跨目录软链接常打不开；本地移动/改名即失效 |
| 硬链接（Hardlink） | 能 | **危险（互相覆盖）** | 可用 | 本地升级改版后，微信历史记录里的旧快照也会跟着变；微信端误改会污染工作原稿 |
| **APFS 克隆（`cp -c`，本项目）** | **能** | **完全独立、互不污染** | **完美兼容** | 逻辑上是两个完全独立的文件，仅在内容一模一样时共享同一份底层物理数据块 |

---

## 二、核心疑问解答（Q&A）

以下是发起本项目时最关心的 6 个核心问题，也是决定采用 **APFS 写时复制克隆** 的原因：

### Q1：为什么搜索一个文件会出 3 份？怎么防止改错文件？
因为 macOS Spotlight 默认会索引你的工作目录、微信容器目录以及 `~/Library/CloudStorage/` 下的网盘映射目录。
**彻底解决方法（零风险，30 秒搞定）**：
1. 打开 **系统设置 → 聚焦（Spotlight）→ 搜索隐私（Search Privacy...）**；
2. 点击 `+`（按 `Command + Shift + G` 粘贴路径），把以下两个目录加入隐私排除列表：
   - 微信目录：`~/Library/Containers/com.tencent.xinWeChat/Data/Documents/xwechat_files`（旧版微信可添加 `com.tencent.xinWeChat`）
   - 网盘本地映射目录：如 `~/Library/CloudStorage/GoogleDrive-你的账号`（或整个 `~/Library/CloudStorage`）
3. **效果**：以后搜索文件名**只会返回你工作目录里的唯一原件**，彻底杜绝误开/误改副本；同时**完全不影响**微信正常收发与网盘后台自动备份。

---

### Q2：两边哈希值一样时，我修改/升级了本地源文件，微信里的会同步变吗？会断链失效吗？
**既不会同步变，也不会断链失效。**
APFS 克隆采用“写时复制（Copy-on-Write）”。当你修改本地工作目录里的文件时，系统会把修改后的新数据块写到新位置，你的本地文件变成新版，而微信聊天记录里保留的依然是你当时发给客户的旧版快照，两边都能正常打开。

### Q3：我删除了本地源文件，微信里的内容会同步删除或失效吗？
**不会同步删除，也不会失效。**
底层物理数据块只要还有微信这一份在引用就不会被系统回收，微信里照常可以打开、转发。

### Q4：我在微信里打开并修改了附件，会污染我的本地源文件吗？
**绝对不会。**
同样触发写时复制，修改只发生在微信沙盒内部的那一份上，你工作目录里的原件毫发无损。

### Q5：我在微信里删除了附件或清理了缓存，会删掉我的本地源文件吗？
**绝对不会。**
删掉的只是微信侧的目录引用，你的本地源文件依然安全存在。

### Q6：我已经开启了 iCloud“优化 Mac 储存空间”，云端占位文件能去重吗？
**不能，而且本脚本会刻意跳过它们。**
当 `~/Documents` 里的旧文件已被释放到 iCloud 云端（本地仅剩 0 字节的 `.icloud` 或带 `SF_DATALESS` 标志的占位文件）时：
1. 如果强行读取它们计算哈希，会触发 macOS 从 iCloud 疯狂往本地回下载，瞬间塞爆硬盘；
2. 即使算完哈希，本地也没有物理数据块可供微信共享。
因此本脚本会在 `os.lstat` 阶段直接跳过所有云端占位文件，**绝不触发 iCloud 下载**。对于原件已安全备份在 iCloud/网盘的历史微信附件，直接在微信自带“存储空间管理”中定期清理即可。

---

## 三、脱敏实测效果参考

以下为一台开启了 iCloud 优化存储的 Mac（APFS 卷，初始可用空间 `110 GiB`）的真实实测数据（已脱敏）：

- **扫描前体量**：
  - 微信总目录（`xwechat_files`）：`162,472` 个文件，实际占盘 **43.80 GB**
  - 其中附件目录（`msg/file`）：`10,695` 个文件，实际占盘 **24.32 GB**（其余约 19.48 GB 为图片/视频/缓存）
  - 本地 `~/Documents`：扫描 `105,228` 个本地可用文件（安全跳过 `709,442` 个 iCloud 云端占位文件）
- **首次全量去重执行结果（`--full`）**：
  - 匹配到与本地 `~/Documents` 哈希完全一致的附件：**977 个（3.96 GB）**
  - 匹配到微信内部自身重复发送的附件：**23 个（141.78 MB）**
  - 实际无损替换：**1,000 个文件（合计 4.10 GB）**，失败 `0`
  - 磁盘可用空间：`110 GiB` → **`113 GiB`**（`Used` 从 `308 GiB` 降至 `306 GiB`）
- **日常增量自动运行（`launchd` 每日 `02:30`）**：
  - 仅扫描最近 2 个月附件目录并命中已去重缓存，实测单次增量扫描约 `235` 个文件，无需读写 `~/Documents` 原件即可静默结束。

> 注：APFS 克隆后，访达（Finder）显示的文件夹“逻辑大小”不会变小（因为逻辑上两边仍是独立文件），真实节省的是硬盘的 **“可用空间（Available）”**。

---

## 四、AI Agent 一键向导用法（推荐）

本仓库内置了标准 Skill（[`skills/wechat-apfs-dedupe/SKILL.md`](skills/wechat-apfs-dedupe/SKILL.md)），适用于 **Codex / Gemini / Claude Code / Antigravity** 等主流本地 AI 编程助手。

你无需手动研究参数，只需把仓库克隆到本地（或直接把 GitHub 地址发给你的 AI 助手）：

```bash
git clone https://github.com/qianchongyang/wechat-apfs-dedupe.git
cd wechat-apfs-dedupe
```

然后直接对你的 AI 助手说：

> 请读取 `skills/wechat-apfs-dedupe/SKILL.md`，按向导帮我：
> 1. 自动探测我电脑上微信附件的实际路径与工作目录（`~/Documents`），确认是否同为 APFS 卷及 iCloud 占位情况；
> 2. 先只读扫描预览（`--dry-run --full`），告诉我能省多少空间；
> 3. 等我确认后再执行首次去重，并帮我配好每晚定时无感增量任务。

AI 助手会全程调用本地 Python 脚本完成哈希比对与克隆（**0 大模型 token 消耗在文件内容上**），并在每一步危险操作前向你确认。

---

## 五、手动命令行与定时任务指南

如果你习惯自己操作命令行：

### 1. 环境探测（只读）
```bash
python3 scripts/wechat_apfs_dedupe.py --discover --source-dir ~/Documents
```

### 2. 干跑预览（只读，不改任何文件）
```bash
python3 scripts/wechat_apfs_dedupe.py --dry-run --full --source-dir ~/Documents
```
*(若电脑上有多个微信账号，按 `--discover` 提示加上 `--target-dir "<你的微信附件路径>"`)*

### 3. 首次全量去重
```bash
python3 scripts/wechat_apfs_dedupe.py --full --source-dir ~/Documents
```

### 4. 配置每晚 `02:30` 自动增量去重（`launchd`）
1. 将脚本复制到固定位置（如 `~/.local/bin/wechat_apfs_dedupe.py`）。
2. 创建 `~/Library/LaunchAgents/com.user.wechat-apfs-dedupe.plist`（将 `<你的用户名>` 和 `<微信附件路径>` 替换为实际值）：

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
        <string>/Users/<你的用户名>/.local/bin/wechat_apfs_dedupe.py</string>
        <string>--recent-months</string>
        <string>2</string>
        <string>--source-dir</string>
        <string>/Users/<你的用户名>/Documents</string>
        <string>--target-dir</string>
        <string><你的微信附件路径></string>
    </array>
    <key>StartCalendarInterval</key>
    <dict>
        <key>Hour</key><integer>2</integer>
        <key>Minute</key><integer>30</integer>
    </dict>
    <key>StandardOutPath</key>
    <string>/Users/<你的用户名>/.local/state/wechat-apfs-dedupe/launchd.stdout.log</string>
    <key>StandardErrorPath</key>
    <string>/Users/<你的用户名>/.local/state/wechat-apfs-dedupe/launchd.stderr.log</string>
</dict>
</plist>
```

3. 加载并查看日志：
```bash
launchctl bootstrap "gui/$(id -u)" ~/Library/LaunchAgents/com.user.wechat-apfs-dedupe.plist
tail -n 20 ~/.local/state/wechat-apfs-dedupe/dedupe.log
```

4. 一键停用卸载：
```bash
launchctl bootout "gui/$(id -u)/com.user.wechat-apfs-dedupe"
rm ~/Library/LaunchAgents/com.user.wechat-apfs-dedupe.plist
```

---

## 六、内置安全护栏

- **只读源目录**：全程仅读取源目录文件大小与哈希，绝不修改、移动或删除源目录任何文件。
- **严防 iCloud 自动下载**：在 `os.lstat` 与读取前双重拦截 `.icloud` 后缀和 `SF_DATALESS`（`0x40000000`）标志位。
- **防传输撞车**：默认跳过修改时间在 5 分钟内（`--min-age-seconds 300`）的文件，避开正在收发中的附件。
- **原子替换 + 二次 TOCTOU 复核**：先通过 `/bin/cp -c` 克隆到同目录临时文件，校验大小与 SHA-256、恢复权限与时间戳，并在 `os.replace` 前微秒级复核原目标未被改动。
- **并发锁**：通过 `fcntl.flock` 防止定时任务与手动执行同时运行冲突。
- **测试覆盖**：内置 10 项单元与破坏性反例测试（`python3 -m unittest -v scripts/test_wechat_apfs_dedupe.py`）。

## License

[MIT](LICENSE)

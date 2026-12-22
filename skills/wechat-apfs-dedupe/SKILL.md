---
name: wechat-apfs-dedupe
description: "macOS 微信附件 APFS 写时复制（Copy-on-Write）无损去重向导。自动探测微信实际附件目录与本地工作目录、识别 iCloud 云端占位状态、只读预览可释放空间、在用户确认后执行 APFS 克隆去重，并配置每晚 launchd 无感增量任务与 Spotlight 搜索隐私屏蔽。"
---

# macOS 微信附件 APFS 无损去重向导

当用户希望**释放 Mac 版微信与本地工作目录（如 `~/Documents`）之间重复文档占用的空间**，或解决 **Spotlight 搜索出多份副本（本地 / 微信 / 网盘）容易改错文件** 时，严格按以下 5 步向导执行。

> **安全红线**
> - 严禁直接删除微信附件或修改 `~/Documents` 源文件；
> - 严禁读取或触发下载 iCloud 云端占位文件（`.icloud` 或 `SF_DATALESS` 标志 `0x40000000`）；
> - 严禁在未经用户确认前执行实际替换或写入 `~/Library/LaunchAgents/` 定时任务；
> - 全程使用本地 Python 脚本完成哈希比对与 `cp -c`，绝不将用户文件内容读入大模型上下文。

---

## 第一步：只读探测本机环境

首先确认本仓库脚本路径（若用户未在本地克隆，引导其先克隆 `https://github.com/qianchongyang/wechat-apfs-dedupe.git` 或下载 `scripts/wechat_apfs_dedupe.py`）。

运行只读探测命令（如用户有多个工作目录，可分别指定 `--source-dir`）：

```bash
python3 scripts/wechat_apfs_dedupe.py --discover --source-dir ~/Documents
```

### 你需要向用户核对并汇报的信息：
1. **微信实际附件路径**：
   - 新版 Mac 微信（4.x+）：通常位于 `~/Library/Containers/com.tencent.xinWeChat/Data/Documents/xwechat_files/<账号ID>/msg/file`
   - 旧版 Mac 微信：通常位于 `~/Library/Containers/com.tencent.xinWeChat/Data/Library/Application Support/com.tencent.xinWeChat/*/*/Message/MessageTemp/*/File` 或 `WeChat Files/*/FileStorage/File`
   - 若探测到**多个账号目录**，必须列出路径和附件体积让用户选择，禁止猜测。
2. **APFS 同卷校验**：确认 `与源目录同卷=True`。若不在同一 APFS 卷（例如微信或工作目录在外接非 APFS 硬盘），明确告知无法使用 APFS 克隆省空间并中止。
3. **iCloud 存储状态**：向用户展示“本地可用文件数”与“iCloud 云端占位文件数”，并说明：**云端占位文件本地只占 0 字节，脚本会自动跳过它们，绝不会触发 iCloud 下载**。
4. **压缩包原地解压残留（可选检查）**：若 `--discover` 显示 `同目录解压残留 > 0`，运行 `python3 scripts/wechat_apfs_dedupe.py --check-extracted --target-dir "<探测到的微信附件目录>"` 列出清单，告知用户这些是在访达中双击 `.zip` 原地解压留下的多余文件夹；仅在用户明确确认未在其中做过独立批注后，才引导或协助通过 macOS 废纸篓安全清理（严禁静默 `rm -rf`）。

---

## 第二步：只读预览可释放空间（Dry-Run）

使用上一步确认好的 `--source-dir` 与 `--target-dir`，执行全量只读预览：

```bash
python3 scripts/wechat_apfs_dedupe.py \
  --dry-run --full \
  --source-dir ~/Documents \
  --target-dir "<探测到的微信附件目录>"
```

向用户清晰汇报：
- 扫描的微信附件总数与总体积；
- 与源目录内容（SHA-256）完全一致的重复附件数及预计可释放大小；
- 微信内部自身重复的附件数及大小；
- 解释 **APFS 克隆（`cp -c`）特性**：两边后续修改、删除完全独立、互不污染、永不断链，仅在内容一致时共享底层物理块。

---

## 第三步：向导确认与首次全量去重

**等待用户明确同意后**，记录执行前可用空间并执行首次全量去重：

```bash
df -h /System/Volumes/Data
python3 scripts/wechat_apfs_dedupe.py \
  --full \
  --source-dir ~/Documents \
  --target-dir "<探测到的微信附件目录>"
df -h /System/Volumes/Data
```

向用户汇报：
- 实际替换成功数、失败数（应为 `0`）、释放的物理空间；
- 提示用户可在微信聊天窗口随机打开 1–2 个历史附件确认一切正常。

---

## 第四步：屏蔽 Spotlight 搜索多份副本（防误改）

询问用户是否经常通过 Spotlight（`Command + Space`）或访达搜出“工作目录 + 微信缓存 + 网盘备份”多份结果。若是，指导用户：
1. 打开 **系统设置 → 聚焦（Spotlight）→ 搜索隐私（Search Privacy...）**；
2. 点击 `+`（按 `Command + Shift + G` 粘贴路径），添加：
   - 微信数据目录：`~/Library/Containers/com.tencent.xinWeChat/Data/Documents/xwechat_files`（或旧版 `com.tencent.xinWeChat` 目录）
   - 第三方网盘本地映射目录（如 Google Drive / OneDrive 在 `~/Library/CloudStorage/` 下的目录）
3. 说明：此操作不影响微信正常收发与网盘自动备份，仅让搜索只返回工作目录中的唯一原件。

---

## 第五步：配置每晚定时无感增量任务（可选）

询问用户是否希望每天凌晨自动对最近 2 个月新增的微信附件执行增量去重（通常只需数秒，自动跳过已去重文件和 5 分钟内刚收发的文件）。

**征得用户同意后**：
1. 将脚本部署到固定位置（如 `~/.local/bin/wechat_apfs_dedupe.py`）；
2. 创建 `~/Library/LaunchAgents/com.user.wechat-apfs-dedupe.plist`（每天 `02:30` 运行 `--recent-months 2 --source-dir <用户源目录> --target-dir <用户微信附件目录>`）；
3. 执行校验与加载，并试跑一次确认日志落盘正常：

```bash
plutil -lint ~/Library/LaunchAgents/com.user.wechat-apfs-dedupe.plist
launchctl bootout "gui/$(id -u)/com.user.wechat-apfs-dedupe" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" ~/Library/LaunchAgents/com.user.wechat-apfs-dedupe.plist
launchctl kickstart -p "gui/$(id -u)/com.user.wechat-apfs-dedupe"
```

4. 必须告知用户如何查看日志与一键停用：
   - 查看日志：`tail -n 20 ~/.local/state/wechat-apfs-dedupe/dedupe.log`
   - 停用卸载：`launchctl bootout "gui/$(id -u)/com.user.wechat-apfs-dedupe" && rm ~/Library/LaunchAgents/com.user.wechat-apfs-dedupe.plist`

#!/usr/bin/env python3
"""
WeChat (macOS) attachment APFS Copy-on-Write deduplication script.

Safely replaces duplicate files in WeChat's attachment directory with APFS
clones (`cp -c`) pointing to identical local files in a source directory
(such as ~/Documents) or earlier copies inside WeChat, freeing physical disk
space without breaking macOS App Sandbox, links, or independent file edits.
"""

from __future__ import annotations

import argparse
import fcntl
import glob
import hashlib
import json
import logging
import os
import re
import stat
import subprocess
import sys
import tempfile
import time
import zipfile
from collections import defaultdict
from datetime import datetime

DEFAULT_SOURCE_DIR = os.path.expanduser("~/Documents")
DEFAULT_STATE_FILE = os.path.expanduser(
    "~/.local/state/wechat-apfs-dedupe/state.json"
)
DEFAULT_LOCK_FILE = os.path.expanduser(
    "~/.local/state/wechat-apfs-dedupe/run.lock"
)
DEFAULT_LOG_FILE = os.path.expanduser(
    "~/.local/state/wechat-apfs-dedupe/dedupe.log"
)

WECHAT_DIR_PATTERNS = [
    os.path.expanduser(
        "~/Library/Containers/com.tencent.xinWeChat/Data/Documents/xwechat_files/*/msg/file"
    ),
    os.path.expanduser(
        "~/Library/Containers/com.tencent.xinWeChat/Data/Library/Application Support"
        "/com.tencent.xinWeChat/*/*/Message/MessageTemp/*/File"
    ),
    os.path.expanduser(
        "~/Library/Containers/com.tencent.xinWeChat/Data/Documents/WeChat Files/*/FileStorage/File"
    ),
]

SF_DATALESS = 0x40000000
MONTH_DIR_RE = re.compile(r"^\d{4}-\d{2}$")
ARCHIVE_EXTS = (".zip", ".rar", ".7z", ".tar", ".tgz", ".tar.gz")


def fmt_bytes(n: int) -> str:
    val = float(n)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if val < 1024:
            return f"{val:.2f} {unit}"
        val /= 1024
    return f"{val:.2f} PB"


def auto_detect_target_dirs(
    patterns: list[str] | None = None,
) -> list[str]:
    """Return existing WeChat attachment directories matching known macOS paths."""
    found: list[str] = []
    for pat in patterns or WECHAT_DIR_PATTERNS:
        for match in sorted(glob.glob(pat)):
            if os.path.isdir(match) and match not in found:
                found.append(match)
    return found


def sha256_file(path: str) -> str:
    st = os.lstat(path)
    if (getattr(st, "st_flags", 0) or 0) & SF_DATALESS:
        raise OSError(f"dataless file skipped: {path}")
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(1024 * 1024):
            h.update(chunk)
    return h.hexdigest()


def is_regular_local_file(st: os.stat_result, name: str) -> bool:
    if name.startswith(".") or name.endswith(".icloud"):
        return False
    if not stat.S_ISREG(st.st_mode):
        return False
    if st.st_size <= 0:
        return False
    if (getattr(st, "st_flags", 0) or 0) & SF_DATALESS:
        return False
    return True


def recent_month_prefixes(months: int, now: datetime | None = None) -> set[str]:
    if now is None:
        now = datetime.now()
    y, m = now.year, now.month
    result = set()
    for _ in range(max(1, months)):
        result.add(f"{y:04d}-{m:02d}")
        m -= 1
        if m == 0:
            m = 12
            y -= 1
    return result


def collect_target_files(
    target_dir: str,
    full: bool,
    recent_months: int,
    min_age_seconds: int,
    state: dict[str, list[int]],
    now_ts: float,
) -> tuple[dict[int, list[tuple[str, os.stat_result]]], int, int]:
    """Scan WeChat attachment directory for candidate files."""
    by_size: dict[int, list[tuple[str, os.stat_result]]] = defaultdict(list)
    total_scanned = 0
    skipped_state = 0
    allowed_months = None if full else recent_month_prefixes(recent_months)

    if not os.path.isdir(target_dir):
        return by_size, 0, 0

    for entry in os.scandir(target_dir):
        if entry.is_dir(follow_symlinks=False):
            if allowed_months is not None and MONTH_DIR_RE.match(entry.name):
                if entry.name not in allowed_months:
                    continue
            for dp, dirs, fns in os.walk(entry.path):
                dirs[:] = [d for d in dirs if not d.startswith(".")]
                for fn in fns:
                    p = os.path.join(dp, fn)
                    try:
                        st = os.lstat(p)
                    except OSError:
                        continue
                    if not is_regular_local_file(st, fn):
                        continue
                    total_scanned += 1
                    if (now_ts - st.st_mtime) < min_age_seconds:
                        continue
                    rec = state.get(p)
                    if rec == [st.st_ino, st.st_size, st.st_mtime_ns]:
                        skipped_state += 1
                        continue
                    by_size[st.st_size].append((p, st))
        elif entry.is_file(follow_symlinks=False):
            try:
                st = os.lstat(entry.path)
            except OSError:
                continue
            if not is_regular_local_file(st, entry.name):
                continue
            total_scanned += 1
            if (now_ts - st.st_mtime) < min_age_seconds:
                continue
            rec = state.get(entry.path)
            if rec == [st.st_ino, st.st_size, st.st_mtime_ns]:
                skipped_state += 1
                continue
            by_size[st.st_size].append((entry.path, st))

    return by_size, total_scanned, skipped_state


def collect_source_candidates(
    source_dir: str, needed_sizes: set[int]
) -> dict[int, list[tuple[str, os.stat_result]]]:
    """Scan source_dir only for local files whose sizes exist in needed_sizes."""
    by_size: dict[int, list[tuple[str, os.stat_result]]] = defaultdict(list)
    if not needed_sizes or not os.path.isdir(source_dir):
        return by_size

    for dp, dirs, fns in os.walk(source_dir):
        dirs[:] = [d for d in dirs if not d.startswith(".")]
        for fn in fns:
            if fn.startswith(".") or fn.endswith(".icloud"):
                continue
            p = os.path.join(dp, fn)
            try:
                st = os.lstat(p)
            except OSError:
                continue
            if st.st_size not in needed_sizes:
                continue
            if not is_regular_local_file(st, fn):
                continue
            by_size[st.st_size].append((p, st))

    return by_size


def atomic_apfs_clone_replace(
    src_path: str,
    dst_path: str,
    expected_size: int,
    expected_hash: str,
    expected_dst_st: os.stat_result,
    min_age_seconds: int,
) -> bool:
    """Clone src_path onto a temp file in dst's dir via `cp -c` and atomically replace dst_path."""
    try:
        src_st_now = os.lstat(src_path)
        dst_st_now = os.lstat(dst_path)
    except OSError:
        return False

    if src_st_now.st_dev != dst_st_now.st_dev:
        logging.warning("跳过跨文件系统文件: %s -> %s", src_path, dst_path)
        return False

    if (
        dst_st_now.st_ino != expected_dst_st.st_ino
        or dst_st_now.st_size != expected_dst_st.st_size
        or dst_st_now.st_mtime_ns != expected_dst_st.st_mtime_ns
    ):
        logging.info("目标文件在扫描后发生变更，跳过: %s", dst_path)
        return False

    if (time.time() - dst_st_now.st_mtime) < min_age_seconds:
        return False

    if src_st_now.st_size != expected_size or not is_regular_local_file(
        src_st_now, os.path.basename(src_path)
    ):
        return False

    dst_dir = os.path.dirname(dst_path)
    with tempfile.TemporaryDirectory(dir=dst_dir, prefix=".apfs_dedupe_") as tmpdir:
        tmp_clone = os.path.join(tmpdir, "clone")
        res = subprocess.run(
            ["/bin/cp", "-c", src_path, tmp_clone],
            capture_output=True,
            text=True,
        )
        if res.returncode != 0:
            logging.warning(
                "cp -c 失败 (%s -> %s): %s", src_path, dst_path, res.stderr.strip()
            )
            return False

        try:
            tmp_st = os.lstat(tmp_clone)
            if tmp_st.st_size != expected_size:
                logging.warning("克隆大小校验失败: %s", dst_path)
                return False
            if sha256_file(tmp_clone) != expected_hash:
                logging.warning("克隆哈希校验失败: %s", dst_path)
                return False
            os.chmod(tmp_clone, dst_st_now.st_mode & 0o7777)
            os.utime(tmp_clone, ns=(dst_st_now.st_atime_ns, dst_st_now.st_mtime_ns))
            dst_st_final = os.lstat(dst_path)
            if (
                dst_st_final.st_ino != expected_dst_st.st_ino
                or dst_st_final.st_size != expected_dst_st.st_size
                or dst_st_final.st_mtime_ns != expected_dst_st.st_mtime_ns
            ):
                logging.info("目标文件在替换前发生变更，跳过: %s", dst_path)
                return False
            os.replace(tmp_clone, dst_path)
        except OSError as exc:
            logging.warning("原子替换失败 (%s): %s", dst_path, exc)
            return False

    return True


def load_state(state_file: str) -> dict[str, list[int]]:
    if not os.path.exists(state_file):
        return {}
    try:
        with open(state_file, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            return data
    except Exception as exc:
        logging.warning("读取状态文件失败，将重建 (%s): %s", state_file, exc)
    return {}


def save_state_atomic(state_file: str, state: dict[str, list[int]]) -> None:
    parent = os.path.dirname(state_file)
    if parent:
        os.makedirs(parent, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(dir=parent or ".", prefix=".state_", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False)
        os.replace(tmp_path, state_file)
    except Exception:
        if os.path.exists(tmp_path):
            os.unlink(tmp_path)
        raise


def find_extracted_archive_dirs(
    target_dir: str,
) -> list[tuple[str, str, str, int, int]]:
    """Read-only: find subdirectories under target_dir likely extracted from same-dir archives."""
    results: list[tuple[str, str, str, int, int]] = []
    if not os.path.isdir(target_dir):
        return results

    for sub in sorted(os.scandir(target_dir), key=lambda e: e.name):
        if not sub.is_dir(follow_symlinks=False) or sub.name.startswith("."):
            continue
        try:
            entries = list(os.scandir(sub.path))
        except OSError:
            continue
        dirs_by_name = {
            e.name: e.path
            for e in entries
            if e.is_dir(follow_symlinks=False) and not e.name.startswith(".")
        }
        if not dirs_by_name:
            continue
        files_by_name = {
            e.name: e.path
            for e in entries
            if e.is_file(follow_symlinks=False) and not e.name.startswith(".")
        }
        if not files_by_name:
            continue

        zip_tops_cache: dict[str, set[str]] = {}
        for dname, dpath in sorted(dirs_by_name.items()):
            matched_arc: str | None = None
            for fname in files_by_name:
                lower = fname.lower()
                for ext in ARCHIVE_EXTS:
                    if lower.endswith(ext):
                        stem = fname[: -len(ext)]
                        if dname == stem or dname.startswith(stem + " "):
                            matched_arc = fname
                            break
                if matched_arc:
                    break

            if not matched_arc:
                for fname, fpath in files_by_name.items():
                    if not fname.lower().endswith(".zip"):
                        continue
                    if fname not in zip_tops_cache:
                        try:
                            with zipfile.ZipFile(fpath, "r") as zf:
                                zip_tops_cache[fname] = {
                                    n.split("/")[0] for n in zf.namelist() if n
                                }
                        except Exception:
                            zip_tops_cache[fname] = set()
                    if dname in zip_tops_cache[fname]:
                        matched_arc = fname
                        break

            if matched_arc:
                f_cnt = 0
                d_bytes = 0
                for dp, _, fns in os.walk(dpath):
                    for fn in fns:
                        fp = os.path.join(dp, fn)
                        try:
                            st = os.lstat(fp)
                            if stat.S_ISREG(st.st_mode):
                                f_cnt += 1
                                d_bytes += st.st_blocks * 512
                        except OSError:
                            pass
                results.append((sub.name, dpath, matched_arc, f_cnt, d_bytes))

    return results


def inspect_environment(source_dir: str) -> int:
    """Read-only environment inspection for interactive setup wizards."""
    targets = auto_detect_target_dirs()
    print(f"源目录: {source_dir} (存在={os.path.isdir(source_dir)})")
    if os.path.isdir(source_dir):
        src_dev = os.lstat(source_dir).st_dev
        local_cnt = 0
        dataless_cnt = 0
        for dp, dirs, fns in os.walk(source_dir):
            dirs[:] = [d for d in dirs if not d.startswith(".")]
            for fn in fns:
                if fn.startswith("."):
                    continue
                if fn.endswith(".icloud"):
                    dataless_cnt += 1
                    continue
                p = os.path.join(dp, fn)
                try:
                    st = os.lstat(p)
                    if not stat.S_ISREG(st.st_mode):
                        continue
                    if (getattr(st, "st_flags", 0) or 0) & SF_DATALESS:
                        dataless_cnt += 1
                    elif st.st_size > 0:
                        local_cnt += 1
                except OSError:
                    pass
        print(
            f"源目录文件统计: 本地可用={local_cnt}, iCloud云端占位(将自动跳过)={dataless_cnt}"
        )
    else:
        src_dev = None

    if not targets:
        print("未自动探测到微信附件目录，请通过 --target-dir 手动指定。")
        return 1

    print(f"探测到 {len(targets)} 个微信附件目录:")
    for idx, t in enumerate(targets, 1):
        t_dev = os.lstat(t).st_dev
        same_vol = src_dev is not None and t_dev == src_dev
        f_cnt = 0
        f_bytes = 0
        for dp, dirs, fns in os.walk(t):
            dirs[:] = [d for d in dirs if not d.startswith(".")]
            for fn in fns:
                p = os.path.join(dp, fn)
                try:
                    st = os.lstat(p)
                    if is_regular_local_file(st, fn):
                        f_cnt += 1
                        f_bytes += st.st_size
                except OSError:
                    pass
        extracted = find_extracted_archive_dirs(t)
        ext_bytes = sum(x[4] for x in extracted)
        print(
            f"  [{idx}] {t}\n"
            f"      附件数={f_cnt}, 占盘={fmt_bytes(f_bytes)}, 与源目录同卷={same_vol}, "
            f"同目录解压残留={len(extracted)}个 ({fmt_bytes(ext_bytes)})"
        )
    return 0


def print_extracted_report(target_dir: str) -> int:
    """Print read-only report of extracted archive folders in target_dir."""
    items = find_extracted_archive_dirs(target_dir)
    total_bytes = sum(x[4] for x in items)
    print(f"扫描目录: {target_dir}")
    print(f"匹配同目录压缩包的原地解压文件夹: {len(items)} 个, 合计 {fmt_bytes(total_bytes)}")
    for month, dpath, arc, f_cnt, d_bytes in sorted(
        items, key=lambda x: x[4], reverse=True
    ):
        print(f"  [{month}] {os.path.basename(dpath)}/ ({f_cnt}文件, {fmt_bytes(d_bytes)}) <-- {arc}")
    return 0


def run_dedupe(args: argparse.Namespace) -> int:
    now_ts = time.time()
    state = load_state(args.state_file)

    target_by_size, total_scanned, skipped_state = collect_target_files(
        target_dir=args.target_dir,
        full=args.full,
        recent_months=args.recent_months,
        min_age_seconds=args.min_age_seconds,
        state=state,
        now_ts=now_ts,
    )

    if not target_by_size:
        logging.info(
            "扫描完成: 目标文件=%d, 已去重跳过=%d, 无需比对源目录",
            total_scanned,
            skipped_state,
        )
        return 0

    source_by_size = collect_source_candidates(
        args.source_dir, set(target_by_size.keys())
    )

    matched_docs_cnt = 0
    matched_docs_bytes = 0
    matched_internal_cnt = 0
    matched_internal_bytes = 0
    replaced_cnt = 0
    replaced_bytes = 0
    failed_cnt = 0

    for sz, dst_items in target_by_size.items():
        src_items = source_by_size.get(sz, [])
        if not src_items and (not args.dedupe_internal or len(dst_items) < 2):
            continue

        src_by_hash: dict[str, tuple[str, os.stat_result]] = {}
        for sp, sst in src_items:
            try:
                h = sha256_file(sp)
                if h not in src_by_hash:
                    src_by_hash[h] = (sp, sst)
            except OSError:
                continue

        internal_first_by_hash: dict[str, tuple[str, os.stat_result]] = {}
        for dp, dst_st in dst_items:
            try:
                h = sha256_file(dp)
            except OSError:
                continue

            chosen_src: tuple[str, os.stat_result] | None = None

            if h in src_by_hash:
                chosen_src = src_by_hash[h]
                matched_docs_cnt += 1
                matched_docs_bytes += sz
            elif args.dedupe_internal:
                if h in internal_first_by_hash:
                    first_p, first_st = internal_first_by_hash[h]
                    if first_st.st_ino != dst_st.st_ino:
                        chosen_src = (first_p, first_st)
                        matched_internal_cnt += 1
                        matched_internal_bytes += sz
                else:
                    internal_first_by_hash[h] = (dp, dst_st)

            if chosen_src is None:
                continue

            src_p, _ = chosen_src
            if args.dry_run:
                continue

            if atomic_apfs_clone_replace(
                src_path=src_p,
                dst_path=dp,
                expected_size=sz,
                expected_hash=h,
                expected_dst_st=dst_st,
                min_age_seconds=args.min_age_seconds,
            ):
                replaced_cnt += 1
                replaced_bytes += sz
                try:
                    new_st = os.lstat(dp)
                    state[dp] = [new_st.st_ino, new_st.st_size, new_st.st_mtime_ns]
                except OSError:
                    pass
            else:
                failed_cnt += 1

    if not args.dry_run and replaced_cnt > 0:
        save_state_atomic(args.state_file, state)

    mode = "DRY-RUN" if args.dry_run else "EXEC"
    scope = "FULL" if args.full else f"RECENT-{args.recent_months}M"
    logging.info(
        "[%s][%s] 扫描=%d, 缓存跳过=%d | 匹配源目录=%d (%s), 内部重复=%d (%s) | 实际替换=%d (%s), 失败=%d",
        mode,
        scope,
        total_scanned,
        skipped_state,
        matched_docs_cnt,
        fmt_bytes(matched_docs_bytes),
        matched_internal_cnt,
        fmt_bytes(matched_internal_bytes),
        replaced_cnt,
        fmt_bytes(replaced_bytes),
        failed_cnt,
    )
    return 1 if failed_cnt > 0 and replaced_cnt == 0 else 0


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="APFS clone deduplication for macOS WeChat attachments"
    )
    p.add_argument(
        "--discover",
        action="store_true",
        help="Read-only: detect WeChat attachment directories and check APFS/iCloud status",
    )
    p.add_argument(
        "--check-extracted",
        action="store_true",
        help="Read-only: list subdirectories likely extracted in-place from same-dir archives",
    )
    p.add_argument("--source-dir", default=DEFAULT_SOURCE_DIR)
    p.add_argument("--target-dir", default=None)
    p.add_argument("--state-file", default=DEFAULT_STATE_FILE)
    p.add_argument("--lock-file", default=DEFAULT_LOCK_FILE)
    p.add_argument("--log-file", default=DEFAULT_LOG_FILE)
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--full", action="store_true")
    p.add_argument("--recent-months", type=int, default=2)
    p.add_argument("--min-age-seconds", type=int, default=300)
    p.add_argument("--no-dedupe-internal", action="store_false", dest="dedupe_internal")
    p.set_defaults(dedupe_internal=True)
    return p.parse_args(argv)


def setup_logging(log_file: str) -> None:
    parent = os.path.dirname(log_file)
    if parent:
        os.makedirs(parent, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        handlers=[
            logging.FileHandler(log_file, encoding="utf-8"),
            logging.StreamHandler(sys.stdout),
        ],
        force=True,
    )


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.discover:
        return inspect_environment(os.path.expanduser(args.source_dir))

    args.source_dir = os.path.expanduser(args.source_dir)
    if args.target_dir is None:
        detected = auto_detect_target_dirs()
        if len(detected) == 1:
            args.target_dir = detected[0]
        elif len(detected) == 0:
            print(
                "错误: 未探测到微信附件目录，请使用 --target-dir 显式指定。",
                file=sys.stderr,
            )
            return 2
        else:
            print(
                "错误: 探测到多个微信附件目录，请使用 --target-dir 指定其中一个:\n  "
                + "\n  ".join(detected),
                file=sys.stderr,
            )
            return 2
    else:
        args.target_dir = os.path.expanduser(args.target_dir)

    if args.check_extracted:
        return print_extracted_report(args.target_dir)

    setup_logging(args.log_file)

    lock_parent = os.path.dirname(args.lock_file)
    if lock_parent:
        os.makedirs(lock_parent, exist_ok=True)
    lock_fd = open(args.lock_file, "w", encoding="utf-8")
    try:
        fcntl.flock(lock_fd.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        logging.info("已有另一个去重进程正在运行，本次跳过退出")
        lock_fd.close()
        return 0

    try:
        return run_dedupe(args)
    finally:
        try:
            fcntl.flock(lock_fd.fileno(), fcntl.LOCK_UN)
        finally:
            lock_fd.close()


if __name__ == "__main__":
    sys.exit(main())

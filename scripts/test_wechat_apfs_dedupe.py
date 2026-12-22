#!/usr/bin/env python3
"""Unit and adversarial negative tests for wechat_apfs_dedupe.py."""

import fcntl
import os
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(__file__))
import wechat_apfs_dedupe as dedupe


class TestWechatApfsDedupe(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.src = self.root / "Documents"
        self.dst = self.root / "WeChat" / "msg" / "file"
        self.state = self.root / "state.json"
        self.lock = self.root / "run.lock"
        self.log = self.root / "dedupe.log"
        self.src.mkdir(parents=True)
        self.dst.mkdir(parents=True)

    def tearDown(self):
        self.tmp.cleanup()

    def _make_old(self, path: Path, content: bytes, age_sec: int = 600):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        old = time.time() - age_sec
        os.utime(path, (old, old))
        return path

    def _run(self, extra_args=None):
        args = [
            "--source-dir", str(self.src),
            "--target-dir", str(self.dst),
            "--state-file", str(self.state),
            "--lock-file", str(self.lock),
            "--log-file", str(self.log),
        ]
        if extra_args:
            args.extend(extra_args)
        return dedupe.main(args)

    def test_apfs_clone_and_isolation(self):
        payload = b"hello world " * 10000
        s = self._make_old(self.src / "2026" / "report.docx", payload)
        cur_month = time.strftime("%Y-%m")
        d = self._make_old(self.dst / cur_month / "report.docx", payload)
        orig_ino = d.stat().st_ino
        os.chmod(d, 0o640)
        orig_mtime = d.stat().st_mtime_ns

        rc = self._run(["--recent-months", "2"])
        self.assertEqual(rc, 0)
        self.assertNotEqual(d.stat().st_ino, orig_ino)
        self.assertTrue(self.state.exists())
        self.assertEqual(d.read_bytes(), payload)
        self.assertEqual(d.stat().st_mode & 0o777, 0o640)
        self.assertEqual(d.stat().st_mtime_ns, orig_mtime)

        s.write_bytes(b"updated v2")
        self.assertEqual(d.read_bytes(), payload)

        s.unlink()
        self.assertEqual(d.read_bytes(), payload)

        rc2 = self._run(["--recent-months", "2"])
        self.assertEqual(rc2, 0)
        self.assertIn("已去重跳过=1", self.log.read_text(encoding="utf-8"))

    def test_negative_min_age_skips_fresh_file(self):
        payload = b"fresh file content " * 500
        self._make_old(self.src / "a.bin", payload)
        cur_month = time.strftime("%Y-%m")
        d = self._make_old(self.dst / cur_month / "a.bin", payload, age_sec=10)
        orig_ino = d.stat().st_ino

        rc = self._run(["--min-age-seconds", "300"])
        self.assertEqual(rc, 0)
        self.assertEqual(d.stat().st_ino, orig_ino)
        self.assertFalse(self.state.exists())

    def test_negative_icloud_and_symlink_skipped(self):
        payload = b"secret cloud " * 500
        self._make_old(self.src / "file.docx.icloud", payload)
        real = self._make_old(self.src / "real.docx", payload)
        sym = self.src / "link.docx"
        sym.symlink_to(real)

        cur_month = time.strftime("%Y-%m")
        d = self._make_old(self.dst / cur_month / "test.docx", payload)
        d_sym = self.dst / cur_month / "sym.docx"
        d_sym.symlink_to(d)

        real.unlink()
        orig_ino = d.stat().st_ino
        rc = self._run(["--full"])
        self.assertEqual(rc, 0)
        self.assertEqual(d.stat().st_ino, orig_ino)

    def test_negative_same_size_different_content(self):
        self._make_old(self.src / "x.bin", b"A" * 4096)
        cur_month = time.strftime("%Y-%m")
        d = self._make_old(self.dst / cur_month / "x.bin", b"B" * 4096)
        orig_ino = d.stat().st_ino

        rc = self._run(["--full"])
        self.assertEqual(rc, 0)
        self.assertEqual(d.stat().st_ino, orig_ino)
        self.assertEqual(d.read_bytes(), b"B" * 4096)

    def test_negative_toctou_abort_on_target_change(self):
        payload = b"toctou data " * 500
        s = self._make_old(self.src / "t.bin", payload)
        d = self._make_old(self.dst / "2026-12" / "t.bin", payload)
        old_st = os.lstat(d)

        d.write_bytes(b"modified by user!")
        ok = dedupe.atomic_apfs_clone_replace(
            str(s), str(d), len(payload), dedupe.sha256_file(str(s)), old_st, 0
        )
        self.assertFalse(ok)
        self.assertEqual(d.read_bytes(), b"modified by user!")

    def test_negative_cp_failure_preserves_target(self):
        payload = b"cp fail test " * 500
        s = self._make_old(self.src / "f.bin", payload)
        d = self._make_old(self.dst / "2026-12" / "f.bin", payload)
        st = os.lstat(d)
        h = dedupe.sha256_file(str(s))

        with mock.patch("subprocess.run") as mrun:
            mrun.return_value = subprocess.CompletedProcess(
                args=[], returncode=1, stdout="", stderr="mock cp error"
            )
            ok = dedupe.atomic_apfs_clone_replace(str(s), str(d), len(payload), h, st, 0)
        self.assertFalse(ok)
        self.assertEqual(d.read_bytes(), payload)

    def test_negative_concurrent_lock_skips(self):
        with open(self.lock, "w", encoding="utf-8") as lf:
            fcntl.flock(lf.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            with mock.patch.object(dedupe, "run_dedupe") as m_run:
                rc = self._run(["--dry-run"])
            self.assertEqual(rc, 0)
            m_run.assert_not_called()
            self.assertIn("已有另一个去重进程正在运行", self.log.read_text(encoding="utf-8"))
            fcntl.flock(lf.fileno(), fcntl.LOCK_UN)

    def test_internal_dedupe_and_year_boundary_and_dataless(self):
        self.assertEqual(
            dedupe.recent_month_prefixes(2, datetime(2026, 1, 15)),
            {"2026-01", "2025-12"},
        )
        fake_st = os.stat_result((0o100644, 1, 1, 1, 0, 0, 4096, 0, 0, 0))
        st_dl = type(
            "FakeSt", (), {"st_mode": 0o100644, "st_size": 4096, "st_flags": dedupe.SF_DATALESS}
        )()
        self.assertFalse(dedupe.is_regular_local_file(st_dl, "doc.pdf"))
        self.assertTrue(dedupe.is_regular_local_file(fake_st, "doc.pdf"))

        payload = b"internal dup " * 500
        cur_month = time.strftime("%Y-%m")
        d1 = self._make_old(self.dst / cur_month / "copy1.bin", payload)
        d2 = self._make_old(self.dst / cur_month / "copy2.bin", payload)
        ino1, ino2 = d1.stat().st_ino, d2.stat().st_ino

        rc = self._run(["--recent-months", "2"])
        self.assertEqual(rc, 0)
        kept = (d1.stat().st_ino == ino1) + (d2.stat().st_ino == ino2)
        self.assertEqual(kept, 1)

    def test_negative_recent_months_scope_and_corrupt_state(self):
        payload = b"old month " * 500
        self._make_old(self.src / "old.bin", payload)
        d_old = self._make_old(self.dst / "2024-01" / "old.bin", payload)
        orig_ino = d_old.stat().st_ino

        self.state.write_text("{broken json", encoding="utf-8")
        rc = self._run(["--recent-months", "2"])
        self.assertEqual(rc, 0)
        self.assertEqual(d_old.stat().st_ino, orig_ino)

        rc_full = self._run(["--full"])
        self.assertEqual(rc_full, 0)
        self.assertNotEqual(d_old.stat().st_ino, orig_ino)

    def test_auto_detect_target_dirs(self):
        wx1 = self.root / "xwechat_files" / "wxid_abc" / "msg" / "file"
        wx1.mkdir(parents=True)
        detected = dedupe.auto_detect_target_dirs(
            [str(self.root / "xwechat_files" / "*" / "msg" / "file")]
        )
        self.assertEqual(detected, [str(wx1)])

    def test_check_extracted_archive_dirs(self):
        import zipfile

        m_dir = self.dst / "2026-12"
        m_dir.mkdir(parents=True)

        # Case 1: stem match (foo.zip + foo/)
        (m_dir / "pack.zip").write_bytes(b"fake zip")
        ext1 = m_dir / "pack"
        ext1.mkdir()
        (ext1 / "doc.txt").write_bytes(b"hello" * 100)

        # Case 2: zip internal top-level dir match (renamed(1).zip -> inner_dir/)
        z2 = m_dir / "renamed(1).zip"
        with zipfile.ZipFile(z2, "w") as zf:
            zf.writestr("inner_dir/a.txt", "abc")
        ext2 = m_dir / "inner_dir"
        ext2.mkdir()
        (ext2 / "a.txt").write_bytes(b"abc")

        # Case 3 (negative): unrelated folder without matching archive
        unrelated = m_dir / "normal_folder"
        unrelated.mkdir()
        (unrelated / "note.txt").write_bytes(b"keep me")

        items = dedupe.find_extracted_archive_dirs(str(self.dst))
        found_names = {os.path.basename(x[1]): x[2] for x in items}
        self.assertEqual(found_names, {"pack": "pack.zip", "inner_dir": "renamed(1).zip"})
        self.assertEqual(self._run(["--check-extracted"]), 0)
        self.assertTrue(ext1.exists() and ext2.exists() and unrelated.exists())


if __name__ == "__main__":
    unittest.main()

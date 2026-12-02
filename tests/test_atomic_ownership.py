"""Root-written public snapshots retain private submitter access across replace."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from cua_contracts import protocol


class AtomicOwnershipTest(unittest.TestCase):
    def test_owner_is_applied_before_replace_without_widening_mode(self):
        for existing in (False, True):
            with self.subTest(existing=existing):
                self._check_atomic_owner(existing)

    def _check_atomic_owner(self, existing):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "progress.json"
            if existing:
                path.write_text('{"sequence": 1}')
            original_lstat = Path.lstat
            original_replace = os.replace
            parent = path.parent.stat()
            expected = (12345, 23456) if existing else (parent.st_uid, parent.st_gid)

            def lstat(candidate, *args, **kwargs):
                if candidate == path and existing:
                    return SimpleNamespace(st_uid=12345, st_gid=23456)
                return original_lstat(candidate, *args, **kwargs)

            def replace(source, target):
                chown.assert_called_once()
                self.assertEqual(chown.call_args.args[1:], expected)
                self.assertEqual(Path(source).stat().st_mode & 0o777, 0o600)
                if existing:
                    self.assertEqual(json.loads(path.read_text()), {"sequence": 1})
                else:
                    self.assertFalse(path.exists())
                original_replace(source, target)

            with (
                patch.object(protocol.os, "geteuid", return_value=0),
                patch.object(protocol.os, "fchown") as chown,
                patch.object(Path, "lstat", lstat),
                patch.object(protocol.os, "replace", side_effect=replace),
            ):
                protocol.atomic_write(path, {"sequence": 2})
            self.assertEqual(json.loads(path.read_text()), {"sequence": 2})
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            self.assertEqual(list(path.parent.glob("*.tmp")), [])


    def test_unprivileged_writer_does_not_change_ownership(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "progress.json"
            with (
                patch.object(protocol.os, "geteuid", return_value=10250),
                patch.object(protocol.os, "fchown") as chown,
            ):
                protocol.atomic_write(path, {"sequence": 1})
            chown.assert_not_called()
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)

    def test_symlink_is_replaced_without_modifying_its_target(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            outside = root / "outside.json"
            outside.write_text("preserved")
            path = root / "progress.json"
            path.symlink_to(outside)
            protocol.atomic_write(path, {"sequence": 1})
            self.assertFalse(path.is_symlink())
            self.assertEqual(outside.read_text(), "preserved")
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)

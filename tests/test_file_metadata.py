"""The host attribute broker validates the actual opened target, without file bytes."""

import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from oea.contracts.configuration import Workspace
from oea.workspace.environment import WorkspacePaths
from oea.workspace.file_io import authorized_metadata


class FileMetadataTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="oea-file-metadata-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.business,self.private = self.root / "business",self.root / "private"
        self.business.mkdir()
        self.private.mkdir()
        self.paths = WorkspacePaths.prepare(Workspace(project=self.business,read_scope="configured"),"instance","run",self.root / "state")

    def test_metadata_uses_attributes_without_reading_file_content(self):
        source = self.business / "source.txt"
        source.write_text("business source",encoding="utf-8")
        with patch("pathlib.Path.open",side_effect=AssertionError("Attribute broker must not open a content stream")):
            observed = authorized_metadata(self.paths,str(source))
        self.assertTrue(observed["exists"])
        self.assertEqual(observed["bytes"],len(b"business source"))
        self.assertNotIn("sha256",observed)

    def test_retargeted_parent_is_rejected_after_actual_handle_open(self):
        slot = self.business / "slot"
        slot.mkdir()
        source = slot / "source.txt"
        source.write_text("allowed",encoding="utf-8")
        (self.private / "source.txt").write_text("not authorized",encoding="utf-8")
        resolve = WorkspacePaths.resolve
        changed = False
        def swap(paths,value,**kwargs):
            nonlocal changed
            target = resolve(paths,value,**kwargs)
            if not changed:
                changed = True
                slot.rename(self.business / "previous-slot")
                if os.name == "nt":
                    result = subprocess.run(["cmd","/c","mklink","/J",str(slot),str(self.private)],capture_output=True)
                    self.assertEqual(result.returncode,0,result.stderr.decode(errors="replace"))
                else:
                    os.symlink(self.private,slot,target_is_directory=True)
            return target
        try:
            with patch.object(WorkspacePaths,"resolve",autospec=True,side_effect=swap):
                observed = authorized_metadata(self.paths,str(source))
            self.assertIn("observation_error",observed)
            self.assertNotIn("identity",observed)
            self.assertNotIn("bytes",observed)
        finally:
            if os.name == "nt" and slot.exists():
                os.rmdir(slot)  # Remove only this test-created junction.
            elif slot.is_symlink():
                slot.unlink()

    def test_current_denies_and_registered_storage_are_checked_before_attributes(self):
        from dataclasses import replace
        source = self.private / "secret.txt"
        source.write_text("private",encoding="utf-8")
        broad = replace(self.paths,readable_roots=(Path(source.anchor),),protected_storage_roots=(self.private,))
        observed = authorized_metadata(broad,str(source))
        self.assertEqual(observed,{"observation_error":"PERMISSION_DENIED"})

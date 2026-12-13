import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from bootstrap_uv import extract
from chipcontext.connect import CLIENTS
from chipcontext.executable import eda_executable
from chipcontext.setup import LOCATIONS, SKILL, setup


class SetupTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()

    def test_project_install_and_repeat(self):
        self.assertEqual(set(LOCATIONS), set(CLIENTS))
        for client in CLIENTS:
            with self.subTest(client=client):
                project = self.root / ("芯片 项目 " + client)
                project.mkdir()
                result = setup(project, client, "auto")
                path = Path(result["mcp"])
                self.assertEqual(path, project / CLIENTS[client][0])
                self.assertEqual(Path(result["skill"]).read_bytes(), SKILL.read_bytes())
                original = path.read_bytes()
                self.assertIn(b"--session", original)
                self.assertEqual(result, setup(project, client, "auto"))
                self.assertEqual(path.read_bytes(), original)

    def test_existing_skill_is_preserved(self):
        file = self.root / ".claude/skills/chipcontext/SKILL.md"
        file.parent.mkdir(parents=True)
        file.write_text("local instructions")
        with self.assertRaises(ValueError):
            setup(self.root, "claude")
        self.assertEqual(file.read_text(), "local instructions")
        self.assertFalse((self.root / ".mcp.json").exists())

    def test_conflicting_mcp_does_not_leave_new_skill(self):
        file = self.root / ".mcp.json"
        old = b'{"mcpServers":{"chipcontext":{"command":"other"}}}'
        file.write_bytes(old)
        with self.assertRaises(ValueError):
            setup(self.root, "claude")
        self.assertEqual(file.read_bytes(), old)
        self.assertFalse((self.root / ".claude/skills/chipcontext/SKILL.md").exists())

    def test_explicit_executable(self):
        with patch.dict(os.environ, CHIPCONTEXT_LCEDA_PRO=sys.executable):
            self.assertEqual(eda_executable(), sys.executable)
        for invalid in ("relative.exe", str(self.root), str(self.root / "missing.exe")):
            with patch.dict(os.environ, CHIPCONTEXT_LCEDA_PRO=invalid):
                with self.assertRaisesRegex(ValueError, "CHIPCONTEXT_LCEDA_PRO"):
                    eda_executable()

    @unittest.skipUnless(os.name == "nt", "Windows search paths")
    def test_windows_path_and_fallback(self):
        standard = self.root / "Programs/LcEdaPro/lceda-pro.exe"
        explicit = self.root / "custom path/lceda-pro.exe"
        for file in (standard, explicit):
            file.parent.mkdir(parents=True)
            file.touch()
        with patch.dict(os.environ, CHIPCONTEXT_LCEDA_PRO="", PATH=str(explicit.parent)):
            with patch("chipcontext.executable.windows_candidates", return_value=[standard]):
                self.assertEqual(eda_executable(), str(explicit))
                os.environ["PATH"] = ""
                self.assertEqual(eda_executable(), str(standard))

    def test_gbk_pipe_keeps_json_and_markdown(self):
        script = """
import sys
import chipcontext as app
app.project_context=lambda *args: {"text": "• © Ω Ω 中文"}
app.prepare_context=lambda *args: "• © Ω Ω 中文"
sys.exit(app.main())
"""
        for args in (["project", "U1", "--session", "demo", "--stage", "power"], ["brief"]):
            with self.subTest(args=args):
                r = subprocess.run(
                    [sys.executable, "-c", script, *args],
                    env=dict(os.environ, PYTHONIOENCODING="gbk"),
                    capture_output=True,
                    timeout=30,
                )
                self.assertEqual(r.returncode, 0, r.stderr)
                text = r.stdout.decode("utf8").strip()
                if args[0] == "project":
                    text = json.loads(text)["text"]
                self.assertEqual(text, "• © Ω Ω 中文")

    def test_python_bootstrap_hash_and_conflict(self):
        f = io.BytesIO()
        with zipfile.ZipFile(f, "w") as z:
            z.writestr("uv-0.12.14.data/scripts/uv.exe", b"test fixture")
        payload = f.getvalue()
        digest = hashlib.sha256(payload).hexdigest()
        dest = self.root / "tools/uv.exe"
        with self.assertRaises(ValueError):
            extract(payload, "bad hash", dest)
        self.assertFalse(dest.exists())
        extract(payload, digest, dest)
        extract(payload, digest, dest)
        self.assertEqual(dest.read_bytes(), b"test fixture")
        dest.write_bytes(b"existing")
        with self.assertRaises(ValueError):
            extract(payload, digest, dest)
        self.assertEqual(dest.read_bytes(), b"existing")

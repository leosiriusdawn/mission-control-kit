"""The sh launcher: finds a Python that really runs, survives stubs and absences, and always exits 0."""

import os
import shutil
import sys
import unittest

from hub_fixture import HOOKS, World, new_session_id, stub_programs, write

SH = shutil.which("sh")


@unittest.skipIf(SH is None, "no POSIX sh on PATH")
class LauncherTest(unittest.TestCase):
    def setUp(self) -> None:
        self.world = World()
        self.addCleanup(self.world.close)

    def test_runs_the_hook_from_a_path_with_spaces(self) -> None:
        write(self.world.hub / "notes" / "via launcher.md", "x\n")

        result = self.world.run_launcher("turn-end", {"session_id": new_session_id()})

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("notes/via launcher.md", self.world.tracked(self.world.hub))

    def test_exits_zero_and_logs_when_the_hook_program_fails(self) -> None:
        lone = self.world.base / "launcher only"
        lone.mkdir()
        shutil.copy(self.world.hub / HOOKS / "run", lone / "run")

        result = self.world.run_launcher("turn-end", {}, launcher=lone / "run")

        self.assertEqual(result.returncode, 0)
        self.assertIn(b"turn-end", result.stderr)
        self.assertEqual(sorted(path.name for path in lone.iterdir()), ["run"])

    @unittest.skipIf(os.name == "nt", "stub executables are POSIX scripts")
    def test_skips_a_python3_that_is_only_an_installer_stub(self) -> None:
        stubs = stub_programs(self.world.base / "stubs", ["python3"], real_python=sys.executable)
        write(self.world.hub / "notes" / "stubbed.md", "x\n")

        result = self.world.run_launcher("turn-end", {}, path_prefix=stubs)

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("notes/stubbed.md", self.world.tracked(self.world.hub))

    @unittest.skipIf(os.name == "nt", "stub executables are POSIX scripts")
    def test_logs_and_exits_zero_when_no_python_works(self) -> None:
        stubs = stub_programs(self.world.base / "stubs", ["python3", "python", "py"])

        result = self.world.run_launcher("turn-end", {}, path_prefix=stubs)

        self.assertEqual(result.returncode, 0)
        self.assertIn("turn-end", self.world.hook_log())


if __name__ == "__main__":
    unittest.main()

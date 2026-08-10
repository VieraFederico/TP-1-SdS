"""Unit tests for java_runner (subprocess mocked). Do not require Java."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from bridge.java_runner import (
    JavaArtifactError,
    RunRequest,
    build_cim_command,
    configure_jar_path,
    default_outputs_dir,
    run_cim,
    simulation_root,
    validate_run_request,
)


class TestBuildCommand(unittest.TestCase):
    def test_ideal_cli_always_passes_wraps(self) -> None:
        jar = Path("dummy.jar").resolve()
        with mock.patch(
            "bridge.java_runner.resolve_artifact",
            return_value=("jar", jar),
        ):
            req = RunRequest(
                n=100,
                l=20.0,
                m=5,
                rc=1.0,
                wraps=False,
                seed=7,
                reps=3,
                warmup=20,
                output_dir=Path("out"),
            )
            cmd, legacy, mode, _artifact = build_cim_command(
                req, legacy=False, output_dir=Path("out")
            )
        self.assertFalse(legacy)
        self.assertEqual(mode, "jar")
        self.assertIn("--wraps", cmd)
        self.assertEqual(cmd[cmd.index("--wraps") + 1], "false")
        self.assertEqual(cmd[0:3], ["java", "-jar", str(jar)])
        self.assertIn("run", cmd)
        self.assertIn("--output-dir", cmd)
        self.assertEqual(cmd[cmd.index("--warmup") + 1], "20")

    def test_ideal_cli_wraps_true(self) -> None:
        jar = Path("dummy.jar").resolve()
        with mock.patch(
            "bridge.java_runner.resolve_artifact",
            return_value=("jar", jar),
        ):
            req = RunRequest(n=10, l=20.0, m=5, rc=1.0, wraps=True)
            cmd, legacy, _mode, _artifact = build_cim_command(
                req, legacy=False, output_dir=Path("out")
            )
        self.assertFalse(legacy)
        self.assertEqual(cmd[cmd.index("--wraps") + 1], "true")

    def test_legacy_passes_only_n(self) -> None:
        jar = Path("dummy.jar").resolve()
        with mock.patch(
            "bridge.java_runner.resolve_artifact",
            return_value=("jar", jar),
        ):
            req = RunRequest(n=42, l=20.0, m=5, rc=1.0, wraps=True)
            cmd, legacy, _mode, _artifact = build_cim_command(req, legacy=True)
        self.assertTrue(legacy)
        self.assertEqual(cmd[-1], "42")
        self.assertNotIn("--wraps", cmd)
        self.assertNotIn("--l", cmd)

    def test_auto_defaults_to_ideal_cli(self) -> None:
        jar = Path("dummy.jar").resolve()
        with mock.patch(
            "bridge.java_runner.resolve_artifact",
            return_value=("jar", jar),
        ):
            req = RunRequest(n=7, l=20.0, m=5, rc=1.0, wraps=True)
            cmd, legacy, _mode, _artifact = build_cim_command(
                req, legacy=None, output_dir=Path("out")
            )
        self.assertFalse(legacy)
        self.assertIn("run", cmd)
        self.assertIn("--wraps", cmd)
        self.assertEqual(cmd[cmd.index("--wraps") + 1], "true")
        self.assertEqual(cmd[cmd.index("--n") + 1], "7")


class TestRunCimMocked(unittest.TestCase):
    def test_run_cim_writes_request_json_with_wraps(self) -> None:
        completed = mock.Mock(
            returncode=0,
            stdout="Wrote output.csv\n",
            stderr="",
        )

        def _fake_run(cmd, **kwargs):
            Path(kwargs["cwd"]).joinpath("output.csv").write_text(
                "10\n20\n", encoding="utf-8"
            )
            return completed

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            run_dir = tmp_path / "run1"
            cwd = tmp_path / "cwd"
            cwd.mkdir()

            req = RunRequest(
                n=10,
                l=20.0,
                m=5,
                rc=1.0,
                wraps=True,
                seed=1,
                output_dir=run_dir,
            )
            with mock.patch(
                "bridge.java_runner.resolve_artifact",
                return_value=("classpath", Path("classes")),
            ), mock.patch(
                "bridge.java_runner.subprocess.run",
                side_effect=_fake_run,
            ) as run_mock:
                result = run_cim(req, legacy=True, cwd=cwd)

            run_mock.assert_called_once()
            kwargs = run_mock.call_args.kwargs
            self.assertIs(kwargs.get("shell"), False)
            self.assertIsInstance(run_mock.call_args.args[0], list)

            self.assertEqual(result.returncode, 0)
            self.assertTrue(result.legacy)
            self.assertFalse(result.request.wraps)
            self.assertIsNotNone(result.combined_output)
            self.assertIsNotNone(result.request_json)
            assert result.request_json is not None
            meta = json.loads(result.request_json.read_text(encoding="utf-8"))
            self.assertFalse(meta["wraps"])
            self.assertTrue(meta["requested_wraps"])
            self.assertFalse(meta["wraps_forwarded_to_java"])
            self.assertIn("command", meta)
            self.assertFalse(meta["wall_clock_is_metric"])
            self.assertEqual(meta["n"], 10)


class TestPathsAndValidation(unittest.TestCase):
    def test_simulation_root_points_at_simulation_dir(self) -> None:
        root = simulation_root()
        self.assertEqual(root.name, "simulation")
        self.assertTrue((root / "bridge" / "java_runner.py").is_file())
        self.assertTrue((root / "main.py").is_file())
        self.assertEqual(default_outputs_dir(), root / "outputs")

    def test_validate_rejects_nan(self) -> None:
        with self.assertRaises(ValueError):
            validate_run_request(
                RunRequest(n=10, l=float("nan"), m=5, rc=1.0, wraps=False)
            )

    def test_validate_rejects_negative_warmup(self) -> None:
        with self.assertRaises(ValueError):
            validate_run_request(
                RunRequest(
                    n=10,
                    l=20.0,
                    m=5,
                    rc=1.0,
                    wraps=False,
                    warmup=-1,
                )
            )


class TestConfigure(unittest.TestCase):
    def test_configure_missing_raises(self) -> None:
        with self.assertRaises(JavaArtifactError):
            configure_jar_path(Path("definitely-missing-cim-artifact-xyz.jar"))


if __name__ == "__main__":
    unittest.main()

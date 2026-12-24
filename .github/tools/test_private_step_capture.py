#!/usr/bin/env python3
"""Behavior tests for the private CI output boundary."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess
import tempfile
import unittest

from private_step_capture import summary


HOOK = Path(__file__).with_name("private_step_capture.sh")


class PrivateStepCaptureTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory(prefix="gdpp-private-step-")
        self.root = Path(self.temporary.name)

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def run_script(self, script: str, extra_environment: dict[str, str] | None = None) -> subprocess.CompletedProcess[bytes]:
        environment = {
            **os.environ,
            "BASH_ENV": str(HOOK),
            "GITHUB_ACTIONS": "true",
            "GITHUB_ACTION": "__run_17",
            "GITHUB_JOB": "compiler-core",
            "GITHUB_WORKSPACE": str(HOOK.parents[2]),
            "RUNNER_TEMP": str(self.root),
        }
        environment.pop("GDPP_PRIVATE_CAPTURE_ACTIVE", None)
        environment.update(extra_environment or {})
        return subprocess.run(
            ["bash", "--noprofile", "--norc", "-c", script],
            env=environment,
            capture_output=True,
            timeout=15,
        )

    def test_success_emits_only_a_stage_summary_and_removes_raw_output(self) -> None:
        result = self.run_script(
            "printf '%s\\n' '/private/source/file.cpp: secret source line'"
        )
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stderr, b"")
        self.assertIn(b"status=success", result.stdout)
        self.assertNotIn(b"source/file.cpp", result.stdout)
        self.assertNotIn(b"secret source line", result.stdout)
        self.assertEqual(list(self.root.glob("gdpp-private-step.*")), [])

    def test_failure_is_bounded_to_category_exit_and_safe_test_name(self) -> None:
        result = self.run_script(
            "printf '%s\\n' "
            "'/home/runner/work/private/source.cpp:41: fatal error: secret' "
            "'[fail] private unit case' "
            "'       /private/source/test.cpp:42: requirement failed: secret' "
            "'[fail] private unit case' "
            "'The following tests FAILED:' "
            "'  7 - gdpp.runtime.contract (Failed)'; exit 7"
        )
        self.assertEqual(result.returncode, 7)
        self.assertEqual(result.stderr, b"")
        self.assertIn(b"status=failed", result.stdout)
        self.assertIn(b"category=compile", result.stdout)
        self.assertIn(b"exit=7", result.stdout)
        self.assertIn(b"tests=gdpp.runtime.contract", result.stdout)
        case_id = hashlib.sha256(b"private unit case").hexdigest().encode("ascii")[:16]
        self.assertIn(b"cases=" + case_id, result.stdout)
        self.assertEqual(result.stdout.count(case_id), 1)
        self.assertNotIn(b"private unit case", result.stdout)
        self.assertNotIn(b"secret", result.stdout)
        self.assertNotIn(b"test.cpp", result.stdout)
        self.assertNotIn(b"runner/work", result.stdout)
        logs = list(self.root.glob("gdpp-private-step.*"))
        self.assertEqual(len(logs), 1)
        self.assertIn(b"secret", logs[0].read_bytes())
        self.assertEqual(stat.S_IMODE(logs[0].stat().st_mode), 0o600)

    def test_workflow_cleanup_can_chain_the_capture_exit_handler(self) -> None:
        result = self.run_script(
            "trap 'status=$?; printf cleanup-secret; "
            "gdpp_private_capture_exit \"$status\"' EXIT; exit 9"
        )
        self.assertEqual(result.returncode, 9)
        self.assertIn(b"status=failed", result.stdout)
        self.assertNotIn(b"cleanup-secret", result.stdout)

    def test_capture_setup_fails_closed_when_the_temp_directory_is_missing(self) -> None:
        result = self.run_script("printf private-command-must-not-run",
                                 {"RUNNER_TEMP": str(self.root / "missing")})
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, b"")
        self.assertEqual(result.stderr,
            b"private-stage status=failed category=capture-initialization exit=1\n")

    def test_capture_setup_fails_closed_when_permissions_cannot_be_set(self) -> None:
        bin_root = self.root / "bin"
        bin_root.mkdir()
        chmod = bin_root / "chmod"
        chmod.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
        chmod.chmod(0o755)
        result = self.run_script("printf private-command-must-not-run",
                                 {"PATH": str(bin_root) + os.pathsep + os.environ["PATH"]})
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, b"")
        self.assertEqual(result.stderr,
            b"private-stage status=failed category=capture-initialization exit=1\n")


def identifiers(*values: str) -> str:
    return ",".join(sorted(hashlib.sha256(value.encode()).hexdigest()[:16] for value in values))


def progress(**changes) -> str:
    record = {"schema": 2, "phase": "cancel_positive", "reason": "cancel_baseline",
              "last_phase": "finish", "returncode": 1, "script_errors": 0,
              "engine_errors": 0, "records": 6, "engine_locations": [], **changes}
    return "GDPP_EDITOR_PROGRESS_DIAGNOSTIC=" + json.dumps(record)


class PrivateSummaryTest(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.log = Path(temporary.name) / "step.log"

    def assert_summary(self, lines: list[str], expected: str, *, status: int = 8) -> None:
        self.log.write_bytes(("\r\n".join(lines) + "\r\n").encode())
        prefix = "private-stage job=compiler-core step=__run_17 status="
        result = "success" if status == 0 else "failed " + expected
        self.assertEqual(summary(self.log, status, "compiler-core", "__run_17"), prefix + result)

    def test_success_hides_all_diagnostics(self) -> None:
        self.assert_summary([
            "Cannot bootstrap the MSVC dependency launcher: private detail",
            "GDPP_EDITOR_WORKFLOW_FAILED: private reason: private details",
            "GDPP_OFFICIAL_RUNTIME_PHASE stage=aot case=0123456789abcdef state=done",
            "GDPP_ADDON_COLD_IMPORT_PHASE phase=runtime state=done",
            progress(),
        ], "", status=0)

    def test_failure_categories_and_public_fields(self) -> None:
        cases = (
            (["SCRIPT ERROR: private detail"], "category=godot exit=8 codes=script-error"),
            (["command timed out after 600s; see /private/export.log"], "category=timeout exit=8"),
            (["Test timeout computed to be: 1200", "The following tests FAILED:",
              "  7 - gdpp.runtime.contract (Failed)"],
             "category=test exit=8 tests=gdpp.runtime.contract"),
            (["  30 - gdpp.cil.roslyn (Failed)    managed-aot", "  45 - gdpp.unit (Timeout)",
              "  56 - gdpp.architecture (Not Run)  private-label"],
             "category=timeout exit=8 tests=gdpp.architecture,gdpp.cil.roslyn,gdpp.unit"),
            (["7/7 Test #7: gdpp.runtime.contract ***Timeout 1200s"], "category=timeout exit=8"),
            (["binary path audit: checkout path in sdk/lib/linux/x86_64/runtime.a",
              "binary path audit: checkout path in sdk/lib/../../private/source.cpp"],
             "category=package exit=8 paths=sdk/lib/linux/x86_64/runtime.a"),
            (["https://private.example/asset?signature=secret",
              "GDPP_DOWNLOAD_FAILED artifact=editor http=503 curl=22",
              "GDPP_DOWNLOAD_FAILED artifact=templates http=404 curl=22",
              "GDPP_DOWNLOAD_FAILED artifact=/private/source http=404 curl=22",
              "GDPP_DOWNLOAD_FAILED artifact=other http=secret curl=22"],
             "category=download exit=8 artifact=templates http=404 curl=22"),
        )
        for lines, expected in cases:
            with self.subTest(diagnostic=lines[0]):
                self.assert_summary(lines, expected)

    def test_public_diagnostic_codes(self) -> None:
        cases = (
            (["official runtime feature AOT export emitted a forbidden diagnostic",
              "WARNING: GDPP: release build: /private/project.cpp secret", "lto-wrapper: private details"],
             "command", "addon-warning,engine-diagnostic,lto-wrapper"),
            (["GDPP_EDITOR_DISPLAY_FAILED=surface-extension", "GDPP_EDITOR_DISPLAY_FAILED=cpu-device"],
             "command", "editor-display-cpu-device,editor-display-surface-extension"),
            (["CMake Deprecation Warning: Compatibility with CMake < 3.10 will be removed",
              "CMake Error: Error evaluating generator expression: private target name"],
             "configure", "generator-expression"),
            (["/private/plugin/source.gd:12: error[GDS4046]: secret",
              "ERROR: GDPP AOT: /private/source.gd:6: GDS4075: secret", "The following tests FAILED:"],
             "test", "GDS4046,GDS4075,addon-error"),
            (["error[PRJ0012] private/root", "MSB1001: hidden", "System.BadImageFormatException: secret.dll",
              "PRJ12345 UNKNOWN1234 CS1234private"],
             "command", "MSB1001,PRJ0012,managed-bad-image"),
            (["private/fixture.dll expected exit 42, managed 42, native 8", "native stderr private detail"],
             "command", "managed-exit-42,native-exit-8"),
        )
        for lines, category, codes in cases:
            with self.subTest(codes=codes):
                self.assert_summary(lines, f"category={category} exit=8 codes={codes}")

    def test_compiler_diagnostics_deduplicate_locations_across_checkouts(self) -> None:
        locations = identifiers("a.cpp:42", "b.hpp:95")
        self.assert_summary([
            "/home/private/a.cpp:42:8: error: secret [-Werror=unused-parameter]",
            "relative/path/a.cpp:42: fatal error: secret [-Werror,-Wshadow]",
            r"C:\private\a.cpp(42,8): error C2664: secret",
            r"C:\private\b.hpp(95) : warning C4702: secret",
            "clang: error: unable to execute command: Killed: 9",
        ], "category=resource exit=8 codes=-Werror,-Werror=unused-parameter,-Wshadow,C2664,C4702,"
           f"process-killed locations={locations}")

    def test_tracebacks_hide_paths_and_symbols(self) -> None:
        frames = identifiers("private.py:18", "customer.cpp:234", "local.gd:13", "CMakeLists.txt:49")
        self.assert_summary([
            '  File "/home/project/private.py", line 18, in secret',
            r'2:   File "C:\project\private.py", line 18, in secret',
            "51:    at: secret (editor/customer.cpp:234)",
            "         [0] secret (res://private/local.gd:13)",
            "CMake Error at src/private/CMakeLists.txt:49 (message):",
        ], f"category=configure exit=8 frames={frames}")

    def test_nested_cmake_failures_expose_only_fixed_stage_codes(self) -> None:
        stages = (
            ("Cannot detect MSVC header dependencies", "msvc-include-probe"),
            ("Cannot bootstrap the MSVC dependency launcher", "msvc-launcher-bootstrap"),
            ("Cannot execute the MSVC dependency launcher", "msvc-launcher-execute"),
            ("The MSVC host launcher does not implement the dependency encoding protocol",
             "msvc-launcher-protocol"),
            ("Cannot prove the MSVC Unicode header dependency contract", "msvc-unicode-probe"),
            ("Cannot load the selected MSVC native host environment", "msvc-host-environment"),
            ("MSVC native host environment is incomplete", "msvc-host-environment"),
            ("Cannot locate the selected MSVC installation", "msvc-host-compiler"),
            ("The selected MSVC installation has no native host environment", "msvc-host-compiler"),
            ("GDPP_MSVC_DEPENDENCY_HOST_LAUNCHER must be an existing absolute executable",
             "msvc-launcher-override"),
            ("The C++ compiler is not able to compile a simple test program", "cmake-compiler-probe"),
            ("The CXX compiler identification is unknown", "cmake-compiler-identification"),
            ("Could not find compiler set in environment variable CXX", "cmake-compiler-discovery"),
            ("Could not find CMAKE_ROOT", "cmake-installation"),
            ("Could not find any instance of Visual Studio", "cmake-msvc-installation"),
            ("Failed to run MSBuild command", "cmake-msbuild-probe"),
            ("CMAKE_MAKE_PROGRAM is not set", "cmake-build-tool"),
            ("Invalid character escape '\\U'", "cmake-path-escape"),
            ("The source directory does not appear to contain CMakeLists.txt", "cmake-source-directory"),
        )
        for diagnostic, code in stages:
            with self.subTest(diagnostic=diagnostic):
                self.assert_summary(["CMake Error at /private/customer/CMakeLists.txt:42:",
                                     diagnostic + r"; see C:\private\probe.stderr.bin"],
                                    f"category=configure exit=8 codes={code}")
        self.assert_summary(["CMake Error: private customer diagnostic"], "category=configure exit=8")

    def test_unittest_failures_hash_only_distinct_method_names(self) -> None:
        cases = identifiers("test_timeout", "test_shutdown")
        self.assert_summary([
            "FAIL: test_timeout (test_runner.PrivateCase.test_timeout) (argument=secret)",
            "ERROR: test_shutdown (__main__.PrivateCase.test_shutdown)",
            "FAIL: test_timeout (__main__.PrivateCase.test_timeout) (argument=another-secret)",
            "ERROR: parse_file (/private/source.py:42)",
            "FAIL: secret assertion content",
        ], f"category=command exit=8 cases={cases}")

    def test_editor_failure_reasons_are_deduplicated_and_bounded(self) -> None:
        reasons = [f"case-{index}" for index in range(20)]
        lines = [f"ERROR: GDPP_EDITOR_WORKFLOW_FAILED: {reason}: {detail}"
                 for reason in reasons for detail in ("private.gd", "private details")]
        expected = ",".join(identifiers(*reasons).split(",")[:12])
        self.assert_summary(lines, f"category=command exit=8 cases={expected} codes=addon-error")

    def test_only_last_valid_runtime_and_import_phases_are_reported(self) -> None:
        self.assert_summary([
            "GDPP_OFFICIAL_RUNTIME_PHASE stage=import case=none state=done",
            "53: GDPP_OFFICIAL_RUNTIME_PHASE stage=source case=0123456789abcdef state=start",
            "GDPP_ADDON_COLD_IMPORT_PHASE phase=export state=done",
            "24: GDPP_ADDON_COLD_IMPORT_PHASE phase=cold-import state=start",
            "command timed out: /private/checkout/project",
        ], "category=timeout exit=8 runtime=source:0123456789abcdef:start cold_import=cold-import:start")

    def test_ignores_malformed_or_embedded_markers(self) -> None:
        for line in (
            "GDPP_EDITOR_WORKFLOW_FAILED: : private details",
            "GDPP_EDITOR_WORKFLOW_FAILED: " + "x" * 513 + ": private details",
            "GDPP_OFFICIAL_RUNTIME_PHASE stage=private-source case=none state=start",
            "GDPP_OFFICIAL_RUNTIME_PHASE stage=source case=/private/source.gd state=start",
            "GDPP_OFFICIAL_RUNTIME_PHASE stage=aot case=ABCDEF0123456789 state=start",
            "GDPP_OFFICIAL_RUNTIME_PHASE stage=export case=none state=private-state",
            "GDPP_OFFICIAL_RUNTIME_PHASE stage=export case=none state=start private-token",
            "private: GDPP_OFFICIAL_RUNTIME_PHASE stage=export case=none state=start",
            "GDPP_ADDON_COLD_IMPORT_PHASE phase=/private/source state=start",
            "GDPP_ADDON_COLD_IMPORT_PHASE phase=runtime state=secret",
            "GDPP_ADDON_COLD_IMPORT_PHASE phase=editor state=start token-secret",
            "private: GDPP_ADDON_COLD_IMPORT_PHASE phase=export state=start",
            "source.gd: secret-token " + progress(),
        ):
            with self.subTest(line=line):
                self.assert_summary([line], "category=command exit=8")

    def test_progress_reports_only_public_fields_and_engine_locations(self) -> None:
        marker = progress(engine_errors=2, engine_locations=[
            {"file": "os_unix.cpp", "line": 731}, {"file": "os_linuxbsd.cpp", "line": 1},
        ])
        for prefix in ("", "127: "):
            with self.subTest(prefix=prefix):
                self.assert_summary([
                    prefix + marker, "AssertionError: /private/customer/source.gd secret-token",
                    "The following tests FAILED:", "  7 - gdpp.godot.editor_progress_input (Failed)",
                ], "category=test exit=8 tests=gdpp.godot.editor_progress_input "
                   "gui=cancel_positive:cancel_baseline gui_last=finish gui_rc=1 gui_script_errors=0 "
                   "gui_engine_errors=2 gui_records=6 gui_engine_at=os_unix.cpp:731,os_linuxbsd.cpp:1")

    def test_editor_progress_rejects_private_or_malformed_engine_locations(self) -> None:
        variants = [
            "private-source", {"file": "os_unix.cpp", "line": 1},
            [{"file": "os_unix.cpp", "line": index + 1} for index in range(5)],
            ["private-source"], [{"file": "/private/customer/os_unix.cpp", "line": 1}],
            [{"file": "gdpp.cpp", "line": 1}], [{"file": "os_unix.cpp", "line": True}],
            [{"file": "os_unix.cpp", "line": 0}], [{"file": "os_unix.cpp", "line": 1000001}],
            [{"file": "os_unix.cpp", "line": "private-source"}],
            [{"file": "os_unix.cpp", "line": 1, "function": "private-function"}],
            [{"file": "os_unix.cpp", "line": 1}, {"file": "os_unix.cpp", "line": 1}],
        ]
        for locations in variants:
            with self.subTest(locations=locations):
                self.assert_summary([progress(engine_locations=locations)], "category=command exit=8 gui=invalid")

    def test_progress_rejects_unknown_fields_invalid_types_and_overflow(self) -> None:
        for field, value in (
            ("path", "/private/customer.gd"), ("phase", "private"), ("reason", "private"),
            ("last_phase", "private"), ("schema", True), ("schema", 1),
            ("returncode", True), ("returncode", "secret"), ("returncode", 2**32),
            ("returncode", -(2**31) - 1), ("script_errors", -1), ("engine_errors", 65536),
            ("records", 65), ("records", 1.5), ("records", {"secret": 1}),
        ):
            with self.subTest(field=field, value=value):
                self.assert_summary([progress(**{field: value})], "category=command exit=8 gui=invalid")

    def test_progress_rejects_malformed_json_and_duplicate_keys_or_records(self) -> None:
        valid = progress(engine_locations=[{"file": "os_unix.cpp", "line": 1}])
        for lines in (
            [valid, valid], [valid + " secret-token"],
            [valid.replace('"schema": 2', '"schema": 2, "schema": 2')],
            [valid.replace('"line": 1', '"line": 1, "line": 1')],
            ["GDPP_EDITOR_PROGRESS_DIAGNOSTIC=" + "x" * 1025],
            ['GDPP_EDITOR_PROGRESS_DIAGNOSTIC={"schema":NaN,"secret":"secret-token"}'],
            ['GDPP_EDITOR_PROGRESS_DIAGNOSTIC=["secret-token"]'],
        ):
            with self.subTest(lines=lines):
                self.assert_summary(lines, "category=command exit=8 gui=invalid")


if __name__ == "__main__":
    unittest.main()

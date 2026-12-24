#!/usr/bin/env python3
"""Behavior tests for the public process evidence runner."""

from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import run_process
from check_log_contract import validate


class ProcessRunnerTest(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory(prefix="gdpp-process-runner-")
        self.addCleanup(temporary.cleanup)
        self.log = Path(temporary.name) / "process.log"

    def run_tool(self, child: str, timeout: str | None = None) -> subprocess.CompletedProcess[bytes]:
        options = ["--timeout-seconds", timeout] if timeout else []
        return subprocess.run(
            [sys.executable, run_process.__file__, "--label", "test-child", "--log", str(self.log),
             *options, "--", sys.executable, "-c", child],
            capture_output=True, timeout=10,
        )

    def test_log_contract_accepts_exact_lines_with_different_endings(self) -> None:
        for ending in (b"\n", b"\r\n", b""):
            with self.subTest(ending=ending):
                self.log.write_bytes(b"prefix text\nGDPP_RUNTIME_FAILURE_OK" + ending)
                self.assertEqual(validate(self.log, ["GDPP_RUNTIME_FAILURE_OK"], ["prefix"]), [])

    def test_log_contract_reports_missing_lines_and_text_separately(self) -> None:
        self.log.write_bytes(b"GDPP_RUNTIME_FAILURE_OK extra\n")
        failures = validate(self.log, ["GDPP_RUNTIME_FAILURE_OK"], ["GDPP_AOT_SUMMARY"])
        self.assertEqual(len(failures), 2)
        self.assertTrue(all(str(self.log) in failure for failure in failures))

    def test_missing_log_is_an_actionable_failure(self) -> None:
        failures = validate(self.log, ["GDPP_RUNTIME_FAILURE_OK"], [])
        self.assertEqual(len(failures), 1)
        self.assertIn("cannot read", failures[0])

    def test_success_preserves_binary_output(self) -> None:
        result = self.run_tool("import sys; sys.stdout.buffer.write(b'payload\\x00\\xff')")
        self.assertEqual(result.returncode, 0)
        self.assertEqual(self.log.read_bytes(), b"payload\x00\xff")
        self.assertIn(b"payload\x00\xff", result.stdout)
        self.assertIn(b"unsigned_hex=0x00000000", result.stdout)

    def test_failure_reports_full_status_and_returns_gate_failure(self) -> None:
        result = self.run_tool("raise SystemExit(7)")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(self.log.read_bytes(), b"")
        self.assertIn(b"decimal=7 unsigned_hex=0x00000007", result.stdout)

    def test_timeout_preserves_output_and_terminates_the_child(self) -> None:
        result = self.run_tool(
            "import sys,time; print('before-timeout', flush=True); time.sleep(30)",
            "0.1",
        )
        self.assertEqual(result.returncode, 1)
        self.assertIn(b"before-timeout", self.log.read_bytes())
        self.assertIn(b"timeout_seconds=0.1", result.stdout)

    def test_windows_application_error_is_reduced_to_safe_fields(self) -> None:
        payload = b"""\
<Events>
  <Event xmlns="http://schemas.microsoft.com/win/2004/08/events/event">
    <EventData>
      <Data Name="AppName">Godot_v4.7.1-stable_win64.exe</Data>
      <Data Name="AppPath">D:\\private\\customer\\Godot.exe</Data>
      <Data Name="ModuleName">gdpp_compiler.windows.x86_64.dll</Data>
      <Data Name="ModulePath">D:\\private\\gdpp_compiler.dll</Data>
      <Data Name="ExceptionCode">c0000409</Data>
      <Data Name="FaultingOffset">00000000000abcde</Data>
    </EventData>
  </Event>
</Events>
"""
        records = run_process.parse_windows_application_errors(
            payload, "Godot_v4.7.1-stable_win64.exe"
        )
        self.assertEqual(
            records,
            [
                {
                    "app": "Godot_v4.7.1-stable_win64.exe",
                    "module": "gdpp_compiler.windows.x86_64.dll",
                    "exception": "c0000409",
                    "offset": "00000000000abcde",
                }
            ],
        )

    def test_windows_dump_output_is_reduced_to_safe_fields(self) -> None:
        output = """\
PROCESS_NAME:  Godot_v4.7.1-stable_win64.exe
PRIVATE_PATH: D:\\private\\customer\\source.gd
EXCEPTION_CODE: (NTSTATUS) 0xc0000409
STACK_TEXT:
000000ab`1234f000 00007ff9`11112222 : 00000000`00000000 : gdpp_compiler+0x1234
000000ab`1234f080 00007ff9`33334444 : 00000000`00000000 : Godot+0x5678

MODULE_NAME: gdpp_compiler
IMAGE_NAME: gdpp_compiler.windows.x86_64.dll
FAILURE_BUCKET_ID: FAIL_FAST_FATAL_APP_EXIT_c0000409
GDPP_RAW_STACK_BEGIN
000000ab`1234f000 00007ff9`11112222 gdpp_compiler.windows.x86_64+0x1234
000000ab`1234f008 00007ff9`33334444 private_customer_module+0x5678
000000ab`1234f010 00007ff9`55556666 ~gdpp_compiler.windows.x86_64+0x9abc
GDPP_RAW_STACK_END
"""
        evidence = run_process.safe_windows_dump_evidence(output)
        self.assertIn("PROCESS_NAME:  Godot_v4.7.1-stable_win64.exe", evidence)
        self.assertIn("MODULE_NAME: gdpp_compiler", evidence)
        self.assertTrue(any("gdpp_compiler+0x1234" in line for line in evidence))
        self.assertIn("RAW_STACK_POINTERS:", evidence)
        self.assertTrue(
            any(
                "gdpp_compiler.windows.x86_64+0x1234" in line
                for line in evidence
            )
        )
        self.assertTrue(
            any(
                "~gdpp_compiler.windows.x86_64+0x9abc" in line
                for line in evidence
            )
        )
        self.assertNotIn("private", "\n".join(evidence).lower())


if __name__ == "__main__":
    unittest.main()

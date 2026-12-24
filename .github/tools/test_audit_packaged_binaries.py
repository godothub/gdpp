#!/usr/bin/env python3
"""Tests for the native release path audit."""

from pathlib import Path
import tempfile
import unittest

from audit_packaged_binaries import SCAN_CHUNK_SIZE, audit


class PackagedBinaryAuditTest(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory(prefix="gdpp-binary-audit-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.source = self.root / "private/source"

    def check_products(self, products: tuple[str, ...], *, component: bool = False) -> None:
        for relative in products:
            path = self.root / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"clean native payload")
        self.assertEqual(audit(self.root, self.source, component=component), [])
        for relative in products:
            with self.subTest(relative=relative):
                path = self.root / relative
                path.write_bytes(b"/home/runner/work/gdpp/gdpp/build/ci/toolchain/include")
                self.assertEqual(audit(self.root, self.source, component=component), [relative])
                path.write_bytes(b"clean native payload")

    def test_release_products(self) -> None:
        self.check_products((
            "binary/gdpp_compiler.windows.x86_64.dll",
            "binary/libgdpp_compiler.linux.x86_64.so",
            "binary/libgdpp_compiler.macos.universal.dylib",
            "sdk/lib/windows/x86_64/gdpp_host_runtime.lib",
            "sdk/lib/linux/x86_64/libgdpp_host_runtime.a",
            "macos/universal/gdpp", "linux/x86_64/gdpp", "windows/x86_64/gdpp.exe",
            "tools/mac-universal/gdpp-ninja",
            "tools/mac-universal/gdpp-diagnostics",
            "tools/linux-x64/gdpp-diagnostics",
            "tools/windows-x64/gdpp-diagnostics.exe",
        ))

    def test_components_before_packaging(self) -> None:
        self.check_products((
            "lib/web/wasm32/nothreads/godot44/runtime.a",
            "lib/ios/arm64/device/runtime.a",
            "addons/gdpp/binary/compiler.dylib",
            "compiler/windows/x86_64/gdpp.exe",
            "addons/gdpp/tools/linux-x64/gdpp-diagnostics",
        ), component=True)

    def test_checkout_path_encodings(self) -> None:
        relative = "lib/windows/x86_64/mingw/runtime.a"
        sdk = self.root / relative
        sdk.parent.mkdir(parents=True)
        for path in (str(self.source.resolve()), "D:/a/_temp/gdpp-mingw/mingw64/include/c++",
                     r"D:\a\_temp\mingw64\include"):
            for encoding in ("utf-8", "utf-16-le"):
                with self.subTest(path=path, encoding=encoding):
                    sdk.write_bytes(path.encode(encoding))
                    self.assertEqual(audit(self.root, self.source, component=True), [relative])

    def test_checkout_path_split_across_streaming_chunks(self) -> None:
        relative = "binary/libgdpp_compiler.linux.x86_64.so"
        editor = self.root / relative
        editor.parent.mkdir()
        needle = str(self.source.resolve()).encode("utf-8")
        editor.write_bytes(b"x" * (SCAN_CHUNK_SIZE - len(needle) // 2) + needle + b"tail")
        self.assertEqual(audit(self.root, self.source), [relative])

    def test_requires_at_least_one_native_product(self) -> None:
        self.assertEqual(audit(self.root, self.source), ["release contains no native products to audit"])


if __name__ == "__main__":
    unittest.main()

"""Check the shipped Android artifacts, including native 16 KB page alignment."""

import argparse
import json
import struct
import zipfile
from pathlib import Path


def verify(path: Path) -> dict:
    failures = []
    expected_abis = {"armeabi-v7a", "arm64-v8a", "x86", "x86_64"}
    native_files = []
    with zipfile.ZipFile(path) as archive:
        names = archive.namelist()
        prefix = "base/" if path.suffix == ".aab" else ""
        bundle_name = prefix + "assets/index.android.bundle"
        bundle = archive.read(bundle_name)
        if bundle[:8] != bytes.fromhex("c61fbc03c103191f"):
            failures.append("The embedded JavaScript bundle is not Hermes bytecode")
        abis = {name.split("/")[-2] for name in names if name.endswith(".so")}
        if abis != expected_abis:
            failures.append(f"Expected {sorted(expected_abis)}, found {sorted(abis)}")
        for abi in sorted(expected_abis):
            if not any(prefix + f"lib/{abi}/{library}" in names
                       for library in ("libhermesvm.so", "libhermes.so")):
                failures.append(f"Missing Hermes native library for {abi}")
        if any(name.endswith("/libjsc.so") for name in names):
            failures.append("Unexpected JavaScriptCore native library")
        for name in names:
            if not name.endswith(".so"):
                continue
            data = archive.read(name)
            if data[:4] != b"\x7fELF":
                failures.append(f"Invalid ELF file: {name}")
                continue
            native_files.append(name)
            if name.split("/")[-2] not in {"arm64-v8a", "x86_64"}:
                continue
            if data[4:6] != b"\x02\x01":
                failures.append(f"Expected 64-bit little-endian ELF: {name}")
                continue
            phoff = struct.unpack_from("<Q", data, 32)[0]
            phsize, phnum = struct.unpack_from("<HH", data, 54)
            for index in range(phnum):
                offset = phoff + index * phsize
                kind = struct.unpack_from("<I", data, offset)[0]
                if kind != 1:  # PT_LOAD
                    continue
                file_offset, virtual_address = struct.unpack_from("<QQ", data, offset + 8)
                alignment = struct.unpack_from("<Q", data, offset + 48)[0]
                if alignment < 16384 or (virtual_address - file_offset) % 16384:
                    failures.append(f"Native library lacks 16 KB alignment: {name}")
                    break
    result = {
        "artifact": str(path),
        "abis": sorted(abis),
        "native_libraries": len(native_files),
        "hermes_bytecode": bundle[:8].hex(),
        "failures": failures,
    }
    print(json.dumps(result, indent=2))
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("artifacts", nargs="+", type=Path)
    args = parser.parse_args()
    results = [verify(path) for path in args.artifacts]
    raise SystemExit(1 if any(result["failures"] for result in results) else 0)

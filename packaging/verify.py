# SPDX-FileCopyrightText: 2026 kakabus125
# SPDX-License-Identifier: AGPL-3.0-only
# See NOTICE in the project root for additional terms under AGPLv3 section 7.

"""Verify a portable archive offline without starting or extracting its binaries."""

import argparse
import hashlib
import io
import json
from pathlib import Path, PurePosixPath
import struct
import zipfile

from build import EDITION, RELEASE, ROOT, VERSION


def require(ok, message):
    if not ok:
        raise ValueError(message)


def pe64(data):
    require(data[:2] == b"MZ", "Missing Windows executable header")
    pe = struct.unpack_from("<I", data, 60)[0]
    require(
        data[pe : pe + 6] == b"PE\0\0\x64\x86"
        and struct.unpack_from("<H", data, pe + 24)[0] == 0x20B,
        "Expected a Windows AMD64 PE32+ binary",
    )


def verify(file):
    prefix = RELEASE + "/"
    with zipfile.ZipFile(file) as outer:
        names = outer.namelist()
        require(
            len(names) == len(set(n.casefold() for n in names)),
            "Duplicate Windows path",
        )
        for name in names:
            require(
                name.startswith(prefix)
                and not any(p in (".", "..", "") for p in name.split("/"))
                and "\\" not in name
                and ":" not in name,
                "Wrong release folder or invalid member",
            )
            require(
                PurePosixPath(name).name not in {".env", ".git"}
                and not name.lower().endswith(
                    (".sqlite3", ".db", ".log", ".py", ".bundle")
                ),
                "Unexpected profile or source file",
            )

        def read(name):
            return outer.read(prefix + name)

        manifest = read("SHA256SUMS.txt").decode("utf-8").splitlines()
        sums = {}
        for line in manifest:
            digest, name = line.split("  ", 1)
            require(name not in sums, "Duplicate checksum")
            sums[name] = digest
        require(
            set(sums) == {f[len(prefix) :] for f in names} - {"SHA256SUMS.txt"},
            "Incomplete checksum list",
        )
        for name, digest in sums.items():
            require(
                hashlib.sha256(read(name)).hexdigest() == digest,
                "Hash mismatch for " + name,
            )
        for name in ("ArgonTrace.exe", "runtime/python.exe", "runtime/python314.dll"):
            pe64(read(name))
        for name in (
            "LICENSE",
            "NOTICE",
            "SECURITY.md",
            "CHANGELOG.md",
            "docs/QUICKSTART.md",
            "docs/RELEASE.md",
            "THIRD-PARTY.txt",
            "README.md",
            "START-RU.md",
            ".env.example",
        ):
            require(
                read(name).replace(b"\r\n", b"\n")
                == (ROOT / name).read_bytes().replace(b"\r\n", b"\n"),
                "Source archive mismatch for " + name,
            )
        for name in (
            "CHECK.cmd",
            "START.cmd",
            "run.cmd",
            "runtime/LICENSE.txt",
            "runtime/zig-license.txt",
            "runtime/python314.zip",
        ):
            require(bool(read(name)), "Missing file " + name)
        with zipfile.ZipFile(io.BytesIO(read("runtime/argontrace.zip"))) as inner:
            require(inner.testzip() is None, "Damaged Python archive")
            modules = sorted(
                f[6:-1]
                for f in inner.namelist()
                if f.startswith("scope/") and f.endswith(".pyc")
            )
            expected = json.loads((ROOT / "packaging/modules.json").read_text())
            require(modules == expected, "Wrong module inventory")
            require(
                EDITION.encode() in inner.read("scope/edition.pyc"), "Wrong edition"
            )
            require(
                VERSION.encode() in inner.read("scope/__init__.pyc"), "Wrong version"
            )
    print(
        f"{EDITION} {VERSION} · {len(sums)} checked files · {len(expected)} application modules"
    )
    print(hashlib.sha256(file.read_bytes()).hexdigest(), file.name)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("archive", type=Path)
    verify(cli.parse_args().archive)

# SPDX-FileCopyrightText: 2026 kakabus125
# SPDX-License-Identifier: AGPL-3.0-only
# See NOTICE in the project root for additional terms under AGPLv3 section 7.

"""Build the portable Windows package with CPython 3.14 on Linux or Windows."""

import argparse
import hashlib
import importlib.util
import io
import json
import marshal
import os
import struct
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "dist"
EDITION = "Community"
VERSION = "0.4.2"
RELEASE = f"ArgonTrace-{VERSION}-{EDITION}-Windows-x64"
PYTHON_URL = "https://www.python.org/ftp/python/3.14.11/python-3.14.11-embed-amd64.zip"
PYTHON_SHA = "52b9775fe08eb7344068fb2ea161482cd78fdccbbe921603271cd60aaaec5964"
TZ_SHA = "0a10eec6e13ef16b627fabed9a5f2ba61a62b1c67f327305f4e7e412a70b4aec"


def check(url, digest, disk=None):
    if disk:
        data = Path(disk).read_bytes()
    else:
        with urllib.request.urlopen(url, timeout=120) as a:
            data = a.read()
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError("Dependency hash mismatch")
    return zipfile.ZipFile(io.BytesIO(data))


def compile_module(path, source):
    code = compile(source, path, "exec", dont_inherit=True, optimize=1)
    return (
        importlib.util.MAGIC_NUMBER + struct.pack("<III", 0, 0, 0) + marshal.dumps(code)
    )


def vendor(archive, runtime, directory):
    manifest = json.loads((ROOT / "packaging/wheels.json").read_text())
    for name, digest in manifest.items():
        package, version, *_ = name.split("-")
        url = local = None
        if directory is not None:
            local = directory / name
        else:
            with urllib.request.urlopen(
                f"https://pypi.org/pypi/{package}/{version}/json", timeout=60
            ) as response:
                url = next(
                    w["url"]
                    for w in json.load(response)["urls"]
                    if w["filename"] == name
                )
        with check(url, digest, local) as wheel:
            for path in wheel.namelist():
                if path.startswith("/") or ".." in path.split("/"):
                    raise ValueError(path)
                if path.endswith(".py"):
                    archive.writestr(path + "c", compile_module(path, wheel.read(path)))
                elif path.endswith(("METADATA", "port.yaml", "entry_points.txt")):
                    archive.writestr(path, wheel.read(path))
                elif "LICENSE" in path.upper() or "AUTHOR" in path.upper():
                    dest = runtime / "notices" / package / Path(path).name
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    dest.write_bytes(wheel.read(path))


def build():
    if sys.version_info[:2] != (3, 14):
        raise SystemExit("Build with CPython 3.14")
    p = argparse.ArgumentParser()
    p.add_argument("--embed")
    p.add_argument("--tzdata")
    p.add_argument("--zig")
    p.add_argument("--wheels", type=Path, help="Pre-fetched universal wheels")
    a = p.parse_args()
    manifest = json.loads((ROOT / "packaging/modules.json").read_text())
    actual = sorted(f.name for f in (ROOT / "scope").glob("*.py"))
    if manifest != actual:
        raise SystemExit(
            "Unexpected application modules. Review packaging/modules.json"
        )
    for path, key, value in [
        ("scope/edition.py", "EDITION", EDITION),
        ("scope/__init__.py", "VERSION", VERSION),
    ]:
        if (
            f'{key} = "{value}"'
            not in (ROOT / path).read_text(encoding="utf-8").splitlines()
        ):
            raise SystemExit("Edition or version mismatch")
    for namespace in ("argontrace", "ledgerscope"):
        if sorted(f.name for f in (ROOT / namespace).glob("*.py")) != [
            "__init__.py",
            "__main__.py",
        ]:
            raise SystemExit("Unexpected launcher files")
    DIST.mkdir(exist_ok=True)
    embed = check(PYTHON_URL, PYTHON_SHA, a.embed)
    tzurl = None
    if not a.tzdata:
        with urllib.request.urlopen(
            "https://pypi.org/pypi/tzdata/2026.6/json", timeout=60
        ) as f:
            tzurl = next(
                v["url"]
                for v in json.load(f)["urls"]
                if v["filename"].endswith(".whl") and v["digests"]["sha256"] == TZ_SHA
            )
    tz = check(tzurl, TZ_SHA, a.tzdata)
    if a.zig:
        zig = Path(a.zig).resolve()
    else:
        import ziglang

        zig = Path(ziglang.__file__).parent / ("zig.exe" if os.name == "nt" else "zig")
    with TemporaryDirectory() as work:
        base = Path(work) / RELEASE
        runtime = base / "runtime"
        runtime.mkdir(parents=True)
        for f in embed.namelist():
            if Path(f).name != f:
                raise ValueError("Unexpected CPython archive path")
            if f not in ("python314._pth", "pythonw.exe", "python.cat"):
                (runtime / f).write_bytes(embed.read(f))
        (runtime / "python314._pth").write_bytes(
            b"python314.zip\r\nargontrace.zip\r\n.\r\n"
        )
        with zipfile.ZipFile(
            runtime / "argontrace.zip", "w", zipfile.ZIP_DEFLATED
        ) as z:
            vendor(z, runtime, a.wheels)
            for src in sorted((ROOT / "scope").glob("*.py")):
                name = "scope/" + src.name
                z.writestr(name + "c", compile_module(name, src.read_bytes()))
            for src in sorted((ROOT / "argontrace").glob("*.py")):
                name = "argontrace/" + src.name
                z.writestr(name + "c", compile_module(name, src.read_bytes()))
            for src in sorted((ROOT / "ledgerscope").glob("*.py")):
                name = "ledgerscope/" + src.name
                z.writestr(name + "c", compile_module(name, src.read_bytes()))
            for name in tz.namelist():
                if name.startswith("tzdata/"):
                    if name.endswith(".py"):
                        z.writestr(name + "c", compile_module(name, tz.read(name)))
                    else:
                        z.writestr(name, tz.read(name))
                elif "/licenses/" in name:
                    (runtime / ("tzdata-" + Path(name).name + ".txt")).write_bytes(
                        tz.read(name)
                    )
        exe = base / "ArgonTrace.exe"
        subprocess.run(
            [
                str(zig),
                "cc",
                "-target",
                "x86_64-windows-gnu",
                "-Os",
                "-s",
                "-municode",
                str(ROOT / "packaging/windows.c"),
                "-o",
                str(exe),
            ],
            check=True,
        )
        copyfile(zig.parent / "LICENSE", runtime / "zig-license.txt")
        for f in [
            "README.md",
            "START-RU.md",
            "THIRD-PARTY.txt",
            "LICENSE",
            "NOTICE",
            "SECURITY.md",
            ".env.example",
            "CHANGELOG.md",
        ]:
            copyfile(ROOT / f, base / f)
        for path in (
            "docs/assets/banner.png",
            "docs/assets/trace-btc.png",
            "docs/QUICKSTART.md",
            "docs/RELEASE.md",
        ):
            (base / path).parent.mkdir(parents=True, exist_ok=True)
            copyfile(ROOT / path, base / path)
        for file, args in [
            ("START.cmd", "%*"),
            ("run.cmd", "%*"),
            ("CHECK.cmd", "--check --json"),
        ]:
            cmd = [
                "@echo off",
                "rem SPDX-FileCopyrightText: 2026 kakabus125",
                "rem SPDX-License-Identifier: AGPL-3.0-only",
                "rem See NOTICE for additional terms under AGPLv3 section 7.",
                "setlocal",
                'cd /d "%~dp0"',
                'set "ARGONTRACE_BIN_DIR=%CD%"',
                r'"%~dp0runtime\python.exe" -I -B -m scope ' + args,
                'set "rc=%errorlevel%"',
            ]
            if file == "CHECK.cmd":
                cmd.append("pause")
            elif file == "START.cmd":
                cmd.append('if not "%rc%"=="0" pause')
            cmd.append("exit /b %rc%")
            (base / file).write_bytes(("\r\n".join(cmd) + "\r\n").encode("ascii"))
        if os.name == "nt":
            env = dict(os.environ, ARGONTRACE_HOME=str(Path(work) / "empty-test-home"))
            for binary in (
                [str(exe)],
                [str(runtime / "python.exe"), "-I", "-B", "-m", "scope"],
            ):
                data = json.loads(
                    subprocess.check_output(
                        [*binary, "--check", "--json"], env=env, cwd=base
                    )
                )
                assert data["edition"] == EDITION and data["version"] == VERSION
                assert data["trace"] == 11 and data["networks"] == 16
        hashes = []
        for f in sorted(base.rglob("*")):
            if f.is_file():
                hashes.append(
                    hashlib.sha256(f.read_bytes()).hexdigest()
                    + "  "
                    + f.relative_to(base).as_posix()
                )
        (base / "SHA256SUMS.txt").write_text("\n".join(hashes) + "\n", encoding="utf-8")
        out = DIST / (RELEASE + ".zip")
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=8) as z:
            for f in sorted(base.rglob("*")):
                if f.is_file():
                    z.write(f, f.relative_to(Path(work)))
        print(out, hashlib.sha256(out.read_bytes()).hexdigest())


if __name__ == "__main__":
    build()

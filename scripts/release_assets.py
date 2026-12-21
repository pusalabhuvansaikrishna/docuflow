"""Release helper used by .github/workflows/release.yml (standard library only).

    python scripts/release_assets.py version [--tag v1.2.3]   print the app version; fail if the tag differs
    python scripts/release_assets.py expected 1.2.3           list the file names a complete release contains
    python scripts/release_assets.py verify DIR 1.2.3         check that DIR holds exactly those files, each valid
    python scripts/release_assets.py checksums DIR            write DIR/SHA256SUMS.txt

The version lives in one place, docuflow/__init__.py (__version__). Every installer name, the Windows
installer metadata, the macOS Info.plist, the Debian package and the GitHub Release tag are derived from it.
"""
from __future__ import annotations

import argparse
import hashlib
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP = "Docuflow"
CHECKSUMS = "SHA256SUMS.txt"

# Semantic version (https://semver.org), without build metadata: 1.0.0, 1.2.3-rc.1
SEMVER = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(?:-([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?$")

# key -> (file name suffix, minimum plausible size in bytes, magic check)
ASSETS: dict[str, tuple[str, int, str]] = {
    "windows-setup": ("windows-x64-setup.exe", 10_000_000, "exe"),
    "windows-portable": ("windows-x64-portable.zip", 10_000_000, "zip"),
    "macos-arm64": ("macos-arm64.dmg", 10_000_000, "dmg"),
    "macos-x64": ("macos-x64.dmg", 10_000_000, "dmg"),
    "linux-appimage": ("linux-x64.AppImage", 10_000_000, "appimage"),
    "linux-deb": ("linux-x64.deb", 10_000_000, "deb"),
    "linux-tar": ("linux-x64.tar.gz", 10_000_000, "gzip"),
}
NOTES_SUFFIX = "release-notes.md"


def read_version(root: Path = ROOT) -> str:
    text = (root / "docuflow" / "__init__.py").read_text(encoding="utf-8")
    m = re.search(r'^__version__\s*=\s*"([^"]+)"', text, re.M)
    if not m:
        raise SystemExit("docuflow/__init__.py has no __version__ = \"...\" line")
    return m.group(1)


def check_version(version: str) -> str:
    if not SEMVER.match(version):
        raise SystemExit(f"Version {version!r} is not a semantic version like 1.2.3 or 1.2.3-rc.1")
    return version


def numeric_version(version: str) -> str:
    """1.2.3-rc.1 -> 1.2.3 (Windows file versions and CFBundleVersion only accept numbers)."""
    return check_version(version).split("-", 1)[0]


def debian_version(version: str) -> str:
    """1.2.3-rc.1 -> 1.2.3~rc.1 so that pre-releases sort before the final release in dpkg."""
    return check_version(version).replace("-", "~", 1)


def expected_names(version: str) -> dict[str, str]:
    check_version(version)
    names = {key: f"{APP}-{version}-{suffix}" for key, (suffix, _, _) in ASSETS.items()}
    names["notes"] = f"{APP}-{version}-{NOTES_SUFFIX}"
    return names


def _magic_ok(path: Path, kind: str) -> bool:
    with path.open("rb") as f:
        head = f.read(16)
        if kind == "exe":
            return head[:2] == b"MZ"
        if kind == "zip":
            return head[:4] == b"PK\x03\x04"
        if kind == "gzip":
            return head[:2] == b"\x1f\x8b"
        if kind == "deb":
            if head[:8] != b"!<arch>\n":
                return False
            f.seek(8)
            return f.read(16).rstrip(b" /") == b"debian-binary"
        if kind == "appimage":
            # ELF executable with the AppImage type-2 marker ("AI" 0x02) at offset 8
            return head[:4] == b"\x7fELF" and head[8:11] == b"AI\x02"
        if kind == "dmg":
            f.seek(-512, 2)
            return f.read(4) == b"koly"  # UDIF trailer
    return False


def verify(directory: Path, version: str, require: list[str] | None = None) -> list[str]:
    """Return a list of problems (empty = the directory is a complete, valid release)."""
    names = expected_names(version)
    keys = require if require is not None else list(ASSETS)
    problems: list[str] = []
    present = {p.name for p in directory.iterdir() if p.is_file()} if directory.is_dir() else set()
    wanted = {names[k] for k in keys} | ({names["notes"]} if require is None else set())
    for key in keys:
        name = names[key]
        path = directory / name
        if name not in present:
            problems.append(f"missing: {name}")
            continue
        _, min_size, kind = ASSETS[key]
        size = path.stat().st_size
        if size < min_size:
            problems.append(f"too small ({size} bytes): {name}")
        elif not _magic_ok(path, kind):
            problems.append(f"not a valid {kind} file: {name}")
    if require is None:
        if names["notes"] not in present:
            problems.append(f"missing: {names['notes']}")
        for extra in sorted(present - wanted - {CHECKSUMS}):
            problems.append(f"unexpected file: {extra}")
    return problems


def write_checksums(directory: Path) -> Path:
    lines = []
    for path in sorted(p for p in directory.iterdir() if p.is_file() and p.name != CHECKSUMS):
        h = hashlib.sha256()
        with path.open("rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        lines.append(f"{h.hexdigest()}  {path.name}\n")
    out = directory / CHECKSUMS
    out.write_text("".join(lines), encoding="utf-8", newline="\n")
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    v = sub.add_parser("version")
    v.add_argument("--tag", help="fail unless this tag equals v<version>")
    v.add_argument("--format", choices=["plain", "numeric", "debian"], default="plain")
    e = sub.add_parser("expected")
    e.add_argument("version")
    c = sub.add_parser("verify")
    c.add_argument("dir", type=Path)
    c.add_argument("version")
    c.add_argument("--only", help="comma-separated asset keys to check (default: a complete release)")
    s = sub.add_parser("checksums")
    s.add_argument("dir", type=Path)
    args = ap.parse_args(argv)

    if args.cmd == "version":
        version = check_version(read_version())
        if args.tag and args.tag != f"v{version}":
            print(f"error: tag {args.tag} does not match __version__ {version} (expected v{version})", file=sys.stderr)
            return 1
        print({"plain": version, "numeric": numeric_version(version), "debian": debian_version(version)}[args.format])
    elif args.cmd == "expected":
        for name in expected_names(args.version).values():
            print(name)
    elif args.cmd == "verify":
        only = [k.strip() for k in args.only.split(",")] if args.only else None
        unknown = [k for k in only or [] if k not in ASSETS]
        if unknown:
            print(f"error: unknown asset keys {unknown}; known: {sorted(ASSETS)}", file=sys.stderr)
            return 2
        problems = verify(args.dir, args.version, only)
        for p in problems:
            print(f"error: {p}", file=sys.stderr)
        if problems:
            return 1
        print(f"OK: {args.dir} contains a valid {'set' if only else 'complete release'} for {args.version}")
    elif args.cmd == "checksums":
        out = write_checksums(args.dir)
        print(out.read_text(encoding="utf-8"), end="")
    return 0


if __name__ == "__main__":
    sys.exit(main())

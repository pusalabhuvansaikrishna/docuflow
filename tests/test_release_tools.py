"""Release tooling: version source, asset validation, checksums, website build (no network, no builds)."""
import hashlib
import importlib.util
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


ra = _load("release_assets")
bs = _load("build_site")

# Minimal file bodies with the right signatures (the validator checks magic bytes and a size floor).
BIG = 10_000_001


def _write(path: Path, kind: str, size: int = BIG):
    with path.open("wb") as f:
        if kind == "exe":
            f.write(b"MZ")
        elif kind == "zip":
            f.write(b"PK\x03\x04")
        elif kind == "gzip":
            f.write(b"\x1f\x8b")
        elif kind == "deb":
            f.write(b"!<arch>\n" + b"debian-binary   ")
        elif kind == "appimage":
            f.write(b"\x7fELF" + b"\x02\x01\x01\x00" + b"AI\x02")
        f.truncate(size)
        if kind == "dmg":
            f.seek(size - 512)
            f.write(b"koly")


def _complete(tmp_path: Path, version="1.2.3"):
    names = ra.expected_names(version)
    for key, (_, _, kind) in ra.ASSETS.items():
        _write(tmp_path / names[key], kind)
    (tmp_path / names["notes"]).write_text("notes")
    return names


def test_version_is_single_source_and_semver():
    version = ra.read_version()
    import docuflow

    assert version == docuflow.__version__
    assert ra.SEMVER.match(version)
    # the PyInstaller spec reads the same line
    spec = (ROOT / "docuflow.spec").read_text(encoding="utf-8")
    assert 'Path("docuflow/__init__.py")' in spec


def test_tag_must_match_version(capsys):
    version = ra.read_version()
    assert ra.main(["version", "--tag", f"v{version}"]) == 0
    assert capsys.readouterr().out.strip() == version
    assert ra.main(["version", "--tag", "v0.0.0-nope"]) == 1


@pytest.mark.parametrize("good", ["1.0.0", "0.1.0", "10.20.30", "1.0.0-rc.1", "2.0.0-beta"])
def test_semver_accepts(good):
    assert ra.check_version(good) == good


@pytest.mark.parametrize("bad", ["1.0", "v1.0.0", "01.0.0", "1.0.0+build", "1.0.0-", "latest"])
def test_semver_rejects(bad):
    with pytest.raises(SystemExit):
        ra.check_version(bad)


def test_derived_versions():
    assert ra.numeric_version("1.2.3-rc.1") == "1.2.3"
    assert ra.debian_version("1.2.3-rc.1") == "1.2.3~rc.1"
    assert ra.debian_version("1.2.3") == "1.2.3"


def test_expected_names():
    names = ra.expected_names("1.2.3")
    assert names["windows-setup"] == "Docuflow-1.2.3-windows-x64-setup.exe"
    assert names["macos-arm64"] == "Docuflow-1.2.3-macos-arm64.dmg"
    assert names["linux-appimage"] == "Docuflow-1.2.3-linux-x64.AppImage"
    assert names["linux-deb"] == "Docuflow-1.2.3-linux-x64.deb"
    assert len(set(names.values())) == len(names)


def test_names_match_build_scripts():
    """The build scripts must produce exactly the names the validator and the website expect."""
    build_sh = (ROOT / "build.sh").read_text(encoding="utf-8")
    build_ps1 = (ROOT / "build.ps1").read_text(encoding="utf-8")
    iss = (ROOT / "packaging" / "windows" / "docuflow.iss").read_text(encoding="utf-8")
    assert 'Docuflow-$VERSION-macos-$ARCH.dmg' in build_sh
    assert 'NAME="Docuflow-$VERSION-linux-$ARCH"' in build_sh
    assert "Docuflow-$version-windows-x64-portable.zip" in build_ps1
    assert "OutputBaseFilename=Docuflow-{#AppVersion}-windows-x64-setup" in iss
    js = (ROOT / "website" / "js" / "releases.js").read_text(encoding="utf-8")
    pattern = re.search(r"var ASSET_RE = /(.+)/i;", js).group(1).replace("\\/", "/")
    for key, name in ra.expected_names("1.2.3").items():
        matched = re.search(pattern, name, re.I) is not None
        assert matched == (key != "notes"), name


def test_verify_complete_release(tmp_path):
    _complete(tmp_path)
    assert ra.verify(tmp_path, "1.2.3") == []
    ra.write_checksums(tmp_path)
    assert ra.verify(tmp_path, "1.2.3") == []  # SHA256SUMS.txt is allowed


def test_verify_reports_missing_invalid_small_and_extra(tmp_path):
    names = _complete(tmp_path)
    (tmp_path / names["macos-x64"]).unlink()
    _write(tmp_path / names["linux-deb"], "zip")  # wrong content
    _write(tmp_path / names["windows-setup"], "exe", size=1000)  # truncated
    (tmp_path / "stray.txt").write_text("x")
    problems = ra.verify(tmp_path, "1.2.3")
    text = "\n".join(problems)
    assert f"missing: {names['macos-x64']}" in text
    assert f"not a valid deb file: {names['linux-deb']}" in text
    assert f"too small (1000 bytes): {names['windows-setup']}" in text
    assert "unexpected file: stray.txt" in text
    assert len(problems) == 4


def test_verify_subset(tmp_path):
    names = ra.expected_names("1.2.3")
    _write(tmp_path / names["windows-setup"], "exe")
    _write(tmp_path / names["windows-portable"], "zip")
    assert ra.main(["verify", str(tmp_path), "1.2.3", "--only", "windows-setup,windows-portable"]) == 0
    assert ra.main(["verify", str(tmp_path), "1.2.3"]) == 1
    assert ra.main(["verify", str(tmp_path), "1.2.3", "--only", "nope"]) == 2


def test_checksums_format(tmp_path):
    (tmp_path / "b.bin").write_bytes(b"hello")
    (tmp_path / "a.bin").write_bytes(b"")
    out = ra.write_checksums(tmp_path)
    lines = out.read_text().splitlines()
    assert lines == [
        f"{hashlib.sha256(b'').hexdigest()}  a.bin",
        f"{hashlib.sha256(b'hello').hexdigest()}  b.bin",
    ]
    ra.write_checksums(tmp_path)  # rerun does not checksum itself
    assert "SHA256SUMS.txt" not in out.read_text()


def test_release_notes_template():
    filled = ra.render_notes("1.2.3", windows_signed=False)
    for key, name in ra.expected_names("1.2.3").items():
        if key != "notes":
            assert name in filled, name
    assert "{{" not in filled
    # the signing sentence must match what the build did - never claim a signature that is not there
    assert "**not code-signed**" in filled and "SignPath Foundation" not in filled
    signed = ra.render_notes("1.2.3", windows_signed=True)
    assert "Authenticode-signed" in signed and "not code-signed" not in signed
    # macOS is not signed in either case
    assert "not signed with an Apple Developer ID" in signed


def test_release_notes_command(tmp_path):
    assert ra.main(["notes", "1.2.3", "--windows-signed", "", "--out", str(tmp_path)]) == 0
    text = (tmp_path / "Docuflow-1.2.3-release-notes.md").read_text(encoding="utf-8")
    assert "not code-signed" in text


def test_windows_signing_is_optional_and_pinned():
    wf = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
    steps = re.findall(r"uses: signpath/[^\n]+", wf)
    assert len(steps) == 2 and all(re.search(r"@[0-9a-f]{40} ", s) for s in steps)
    # every SignPath step runs only when signing is configured
    blocks = re.findall(r"- name: [^\n]*\n(?:(?!      - ).*\n)*?        uses: signpath/", wf)
    assert len(blocks) == 2
    for block in blocks:
        assert "if: steps.signing.outputs.enabled == 'true'" in block


def test_build_site(tmp_path):
    out = bs.build("someone/Docuflow", tmp_path / "site")
    html = (out / "index.html").read_text(encoding="utf-8")
    assert "{{" not in html
    assert 'content="someone/Docuflow"' in html
    assert "connect-src https://api.github.com;" in html
    assert "https://github.com/someone/Docuflow/releases" in html
    assert (out / ".nojekyll").exists()
    assert (out / "js" / "releases.js").exists() and (out / "js" / "app.js").exists()
    assert not (out / "tests").exists()
    # every local reference is relative and exists, so the site works under /<repo>/
    for ref in re.findall(r'(?:src|href)="([^"#][^"]*)"', html):
        if ref.startswith(("http://", "https://")):
            continue
        assert not ref.startswith("/"), ref
        assert (out / ref).exists(), ref


@pytest.mark.parametrize("repo", ["", "owner", "owner/", "/repo", "a/b/c", "owner/re po", "{{REPOSITORY}}"])
def test_build_site_rejects_bad_repo(tmp_path, repo):
    with pytest.raises(ValueError):
        bs.build(repo, tmp_path / "site")


@pytest.mark.parametrize("api", ["http://example.com", "ftp://x", "https://x;y", "javascript:alert(1)"])
def test_build_site_rejects_bad_api(tmp_path, api):
    with pytest.raises(ValueError):
        bs.build("owner/repo", tmp_path / "site", api)


def test_workflows_pin_actions_to_commits():
    for wf in (ROOT / ".github" / "workflows").glob("*.yml"):
        for line in wf.read_text(encoding="utf-8").splitlines():
            m = re.search(r"uses:\s*([^\s#]+)", line)
            if m:
                ref = m.group(1).split("@", 1)
                assert len(ref) == 2 and re.fullmatch(r"[0-9a-f]{40}", ref[1]), f"{wf.name}: {line.strip()}"

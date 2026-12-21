"""Build the static download website (website/ -> an output folder for GitHub Pages).

    python scripts/build_site.py --repo OWNER/REPO [--out _site] [--api-base https://api.github.com]

The site has no build tooling or dependencies: this copies website/ (without its tests), fills in the
repository and API address, and adds .nojekyll. All paths in the site are relative, so the output works
at https://OWNER.github.io/REPO/, at a custom domain, or from any local folder served over HTTP.
"""
from __future__ import annotations

import argparse
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "website"
REPO_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})/[A-Za-z0-9._-]{1,100}$")
# https for real use; plain http only for a local test server.
API_RE = re.compile(r"^(https://[A-Za-z0-9.-]+(:\d+)?|http://(localhost|127\.0\.0\.1)(:\d+)?)(/[A-Za-z0-9._~/-]*)?$")
TEMPLATED = {".html"}
SKIP_DIRS = {"tests", "node_modules"}


def build(repo: str, out: Path, api_base: str = "https://api.github.com") -> Path:
    if not REPO_RE.match(repo):
        raise ValueError(f"--repo must look like OWNER/REPO, got {repo!r}")
    api_base = api_base.rstrip("/")
    if not API_RE.match(api_base):
        raise ValueError(f"--api-base must be an https:// address (or http://localhost for testing), got {api_base!r}")
    out = out.resolve()
    if out == SRC.resolve() or SRC.resolve() in out.parents:
        raise ValueError("--out must not be inside website/")
    if out.exists():
        shutil.rmtree(out)
    values = {"{{REPOSITORY}}": repo, "{{API_BASE}}": api_base}
    for path in sorted(SRC.rglob("*")):
        rel = path.relative_to(SRC)
        if any(part in SKIP_DIRS for part in rel.parts) or path.is_dir():
            continue
        dest = out / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        if path.suffix in TEMPLATED:
            text = path.read_text(encoding="utf-8")
            for key, value in values.items():
                text = text.replace(key, value)
            leftover = re.findall(r"\{\{[A-Z_]+\}\}", text)
            if leftover:
                raise ValueError(f"{rel}: unknown placeholders {sorted(set(leftover))}")
            dest.write_text(text, encoding="utf-8", newline="\n")
        else:
            shutil.copy2(path, dest)
    (out / ".nojekyll").write_text("", encoding="utf-8")
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--repo", required=True, help="GitHub repository, OWNER/REPO (in Actions: $GITHUB_REPOSITORY)")
    ap.add_argument("--out", type=Path, default=ROOT / "_site")
    ap.add_argument("--api-base", default="https://api.github.com")
    args = ap.parse_args(argv)
    try:
        out = build(args.repo, args.out, args.api_base)
    except ValueError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    files = [p for p in out.rglob("*") if p.is_file()]
    print(f"Built {len(files)} files into {out} for {args.repo}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

# Releasing Docuflow

Source code lives in this GitHub repository. Installers are attached to **GitHub Releases**. Users download them from the
**download website** (GitHub Pages), which reads the newest release from the GitHub API in the visitor's browser.
Publishing a release therefore updates the website automatically: no website change or redeploy is needed.

```
git tag vX.Y.Z ──► release.yml ──► Windows / macOS / Linux builds on native runners ──► tests ──► GitHub Release
                                                                                                      │
             https://<owner>.github.io/<repo>/  ◄── reads /releases/latest in the browser ◄────────────┘
```

## One-time repository setup

1. **Pages:** *Settings → Pages → Build and deployment → Source:* **GitHub Actions**. Then run
   *Actions → Website → Run workflow* once, or push a change under `website/`. The site is published at
   `https://<owner>.github.io/<repo>/`.
2. **Actions permissions:** *Settings → Actions → General*:
   - "Allow all actions", or allow GitHub-created actions (every third-party action is pinned to a commit SHA).
   - Leave *Workflow permissions* at the default **read** access. The release job requests `contents: write`
     for itself.
3. **Repository visibility:** the website reads the public GitHub API without a token, so the repository (or at least
   its releases) must be **public**. Private repositories also need a paid plan for Pages.
4. **Optional, recommended:** a tag ruleset (*Settings → Rules → Rulesets*, target `v*` tags) so that only maintainers
   can create and delete release tags.

No secrets are required. Workflows use the automatic `GITHUB_TOKEN`.

## Publishing a new version

1. **Set the version** in `docuflow/__init__.py`. This is the only place it is defined:
   ```python
   __version__ = "1.0.1"
   ```
   Use [semantic versioning](https://semver.org):
   - `1.0.1` for bug fixes
   - `1.1.0` for new features
   - `2.0.0` for incompatible changes
   - `1.1.0-rc.1` for a pre-release

   Pre-releases are published as GitHub pre-releases and are **not** shown on the download website.
2. **Commit and push** the change to `main`. Wait for the **CI** workflow to pass.
3. **Tag and push the tag:**
   ```bash
   git tag v1.0.1
   git push origin v1.0.1
   ```
   The tag must be exactly `v` + `__version__`; the workflow stops otherwise.
4. **Wait for the build.** *Actions → Release* takes about 20–30 minutes. Every platform is built on its own runner
   and then tested:
   - **Windows:** the installer is installed silently, the app is self-tested and started, then uninstalled.
   - **macOS:** each DMG is mounted, and the app inside is self-tested and started.
   - **Linux:** the `.deb` is installed with apt on clean Ubuntu 20.04/22.04/24.04 and Debian 11/12 containers. The
     app's window is started on a virtual display, and the AppImage and the tarball are self-tested.
5. **Check the release** under *Releases*. The workflow creates it as a draft, uploads every file, checks the uploaded
   list, and only then publishes it. If any platform fails, nothing is published. Fix the problem, delete the tag
   (`git push --delete origin v1.0.1 && git tag -d v1.0.1`), and tag again.
6. **Check the website.** It shows the new version within about 5 minutes; browsers cache the API answer for that long.

### Build without publishing

*Actions → Release → Run workflow* builds and tests everything and keeps the files as workflow artifacts for 14 days.
Nothing is published.

Ticking **publish** (on `main` only) also creates the tag `v<version>` on that commit and publishes the release,
exactly as pushing the tag would.

### What a release contains

| File | Built by |
|---|---|
| `Docuflow-X.Y.Z-windows-x64-setup.exe` | `build.ps1 -Installer`: Inno Setup, per-user install, Start menu entry, uninstaller |
| `Docuflow-X.Y.Z-windows-x64-portable.zip` | `build.ps1 -Zip` |
| `Docuflow-X.Y.Z-macos-arm64.dmg` / `-macos-x64.dmg` | `build.sh --package` on Apple Silicon / Intel runners |
| `Docuflow-X.Y.Z-linux-x64.tar.gz` | `build.sh --package` in an AlmaLinux 8 container (glibc 2.28) |
| `Docuflow-X.Y.Z-linux-x64.deb` / `.AppImage` | `packaging/linux/make_packages.sh`, repackaging the same Linux build |
| `Docuflow-X.Y.Z-release-notes.md` | `packaging/RELEASE_NOTES.md`; also the start of the release description |
| `SHA256SUMS.txt` | `scripts/release_assets.py checksums` |

`scripts/release_assets.py verify` refuses to publish unless exactly these files exist and each one has the right
file signature and a plausible size. The release description is the notes file followed by GitHub's automatically
generated list of changes.

### Where the version is used

`docuflow/__init__.py` → the app (sidebar "vX.Y.Z", Qt application version), `docuflow.spec` (macOS `Info.plist`; pre-release suffixes are
dropped there because macOS only accepts numbers), the Windows installer (`/DAppVersion`, file properties), the Debian
package version (`1.1.0-rc.1` becomes `1.1.0~rc.1`), every file name, the Git tag, and through the release, the
website.

## Code signing (not configured)

The builds are **not code-signed**. They work, but users see warnings. The download page, the release notes and the
README describe how to get past them. Signing needs certificates that only the project owner can obtain:

- **Windows:** an Authenticode code-signing certificate from a CA. Since 2023 these must be stored on hardware or in a
  cloud HSM, for example Azure Trusted Signing, DigiCert KeyLocker or SSL.com eSigner. Sign `Docuflow.exe` and the
  setup `.exe` with `signtool sign /fd sha256 /tr <timestamp-url> /td sha256 ...`; Inno Setup can call it through
  `SignTool=`. Even with a certificate, SmartScreen builds reputation over time unless it is an EV certificate.
- **macOS:** an Apple Developer Program membership (paid) and a *Developer ID Application* certificate. Sign the
  `.app` with the hardened runtime (`codesign --deep --options runtime --timestamp -s "Developer ID Application: ..."`),
  then notarize the DMG (`xcrun notarytool submit --wait`) and staple it (`xcrun stapler staple`). In CI, the
  certificate (`.p12`), its password and an App Store Connect API key would be stored as **repository secrets** and
  imported into a temporary keychain.
- **Linux:** packages are not signed. Users can verify downloads with `SHA256SUMS.txt`.

Until signing is set up, nothing in the project claims that the apps are signed or notarized. PyInstaller's automatic
ad-hoc signature on macOS is needed for Apple Silicon, but it is not a Developer ID signature.

## The download website

- **Source:** `website/`. Plain HTML, CSS and JavaScript, with no framework, no build tools and no npm
  dependencies.
  - `website/js/releases.js` matches asset names to platforms, calls the API, and caches the result in
    `sessionStorage` for 5 minutes. On API errors it falls back to the last known release.
  - `website/js/app.js` renders the page. Release notes come from GitHub's rendered HTML and are reduced to a small
    set of safe tags.
- **Tests:** `node --test "website/tests/*.test.mjs"` (Node 18+).
- **Build:** `python scripts/build_site.py --repo OWNER/REPO --out _site`. This copies the site, fills in the
  repository and API address, and sets a Content-Security-Policy that only allows connections to `api.github.com`.
- **Deploy:** `.github/workflows/pages.yml` runs on changes under `website/` or manually.
- **Preview locally:**
  ```bash
  python scripts/build_site.py --repo OWNER/REPO --out _site
  python -m http.server 8000 --directory _site      # open http://localhost:8000/
  ```
- **Paths:** every path is relative, so the site works at `/<repo>/`, at the domain root, or on a custom domain. For a
  custom domain, add it under *Settings → Pages → Custom domain*. GitHub then creates the CNAME setting; the site
  needs no change.
- **API limit:** unauthenticated GitHub API calls are limited to 60 per hour per visitor IP address. The 5-minute
  cache keeps normal visits well below that. If the limit is hit anyway, the page says so and links to the Releases
  page.

## Building locally

| Platform | Command | Output in `dist/` |
|---|---|---|
| Windows | `.\setup.ps1 -Dev`, then `.\build.ps1 -Zip -Installer` (installer needs Inno Setup 6: `winget install JRSoftware.InnoSetup`) | `Docuflow-X.Y.Z-windows-x64-setup.exe`, `-portable.zip` |
| macOS | `bash setup.sh --dev`, then `bash build.sh --package` | `Docuflow-X.Y.Z-macos-<arch>.dmg` |
| Linux | `bash setup.sh --dev`, then `bash build.sh --package`, then `bash packaging/linux/make_packages.sh dist/Docuflow-X.Y.Z-linux-x64.tar.gz` | `.tar.gz`, `.deb`, `.AppImage` |

PyInstaller cannot cross-compile, so each platform must be built on that platform. A Linux build made on a new
distribution only runs on equally new ones. Release builds use AlmaLinux 8 so they also run on older systems.
Test the Linux packages in a clean container:
`docker run --rm -v "$PWD:/src:ro" ubuntu:22.04 bash /src/packaging/linux/test_packages.sh /src/dist X.Y.Z`.

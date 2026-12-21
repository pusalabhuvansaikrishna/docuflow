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

## Code signing

### Windows: SignPath (prepared, not active yet)

The release workflow signs `Docuflow.exe` and the setup `.exe` through [SignPath](https://signpath.io). Open-source
projects can get a free certificate from the [SignPath Foundation](https://signpath.org). Until the repository is
configured, the steps are skipped. The build is then unsigned, and the release notes say so. Whether a release is
signed is decided by what the build actually did, never by a setting.

How it works (`.github/workflows/release.yml`, job *Windows x64*):

1. `build.ps1` builds `dist\Docuflow`.
2. `Docuflow.exe` is uploaded as a workflow artifact and sent to SignPath. The signed file replaces it after
   `Get-AuthenticodeSignature` reports `Valid`.
3. `build.ps1 -PackageOnly -Zip -Installer` packages the signed program into the portable zip and the installer.
4. The installer is signed the same way, then tested (silent install, self-test, uninstall).
5. *Report signatures* prints both signatures, and fails if signing was configured but a file is not validly signed.

One-time setup:

1. **Licence.** SignPath Foundation only signs projects with an OSI-approved open-source licence and no proprietary
   components. The repository needs a `LICENSE` file first. Docuflow bundles PyMuPDF (AGPL-3.0), so AGPL-3.0 is the
   natural choice.
2. **Apply** at <https://signpath.org/apply> with the repository URL. The Foundation also requires a *code signing
   policy* on the project page, for example a README section that names the team members who approve releases. They
   describe what is needed during the review.
3. After approval, in SignPath:
   - install the SignPath GitHub App for the repository (*trusted build system*);
   - create a project (for example `docuflow`) and an artifact configuration with the contents of
     `packaging/windows/signpath-artifact-configuration.xml`;
   - note the signing policy slug (usually `release-signing`) and create an API token for a CI user that may submit
     to that policy.
4. In GitHub, under *Settings → Secrets and variables → Actions*:
   - secret `SIGNPATH_API_TOKEN`;
   - variables `SIGNPATH_ORGANIZATION_ID`, `SIGNPATH_PROJECT_SLUG` and `SIGNPATH_SIGNING_POLICY_SLUG`;
   - optionally `SIGNPATH_ARTIFACT_CONFIGURATION_SLUG` (otherwise the project's default configuration is used).
5. Run *Actions → Release → Run workflow* without *publish*. The log shows "SignPath signing is configured" and the
   signer of both files. Depending on the signing policy, someone may have to approve each request in SignPath.

What is not signed: the Inno Setup uninstaller (`unins000.exe`) and the Python/Qt libraries in `_internal\`. Windows
only shows SmartScreen prompts for files that are started directly, so this does not affect users. A new certificate
still has to build SmartScreen reputation, so early downloads can show a warning even when signed.

### macOS (not configured)

This needs an Apple Developer Program membership (paid) and a *Developer ID Application* certificate. Sign the `.app`
with the hardened runtime (`codesign --deep --options runtime --timestamp -s "Developer ID Application: ..."`), then
notarize the DMG (`xcrun notarytool submit --wait`) and staple it (`xcrun stapler staple`). In CI, the certificate
(`.p12`), its password and an App Store Connect API key would be stored as **repository secrets** and imported into a
temporary keychain. Until then, the macOS app is described as not signed and not notarized. PyInstaller's automatic
ad-hoc signature is needed for Apple Silicon, but it is not a Developer ID signature.

### Linux

Packages are not signed. Users can verify downloads with `SHA256SUMS.txt`.

## In-app updates

Docuflow 1.1.0 and later update themselves from this repository's GitHub Releases (`docuflow/core/updater.py`; the
repository is `UPDATE_REPO` in `docuflow/__init__.py`):

- **Check:** at most once a day, and on demand in *Settings → Updates*, the app requests
  `https://api.github.com/repos/<repo>/releases/latest`. Drafts and pre-releases are ignored. A release is offered
  when its tag is a higher semantic version than the running one. Users can turn the automatic check off or skip a
  version. The request carries only the User-Agent `Docuflow/<version>`.
- **Download:** the asset that matches the installation:

  | Installation | Asset | How it is replaced |
  |---|---|---|
  | Windows installer (`unins000.exe` next to the exe) | `-windows-x64-setup.exe` | silent Inno Setup run (`/SILENT /CURRENTUSER` or `/ALLUSERS`) |
  | Windows portable | `-windows-x64-portable.zip` | files replaced in place; the old `_internal` is removed |
  | macOS `.app` | `-macos-<arch>.dmg` | the app bundle is replaced (not when running from the DMG or a translocated path) |
  | AppImage (`$APPIMAGE`) | `-linux-x64.AppImage` | the file is replaced, and renamed if its name contains the version |
  | Debian package (`/opt/docuflow`) | `-linux-x64.deb` | `pkexec apt-get install` (asks for the password) |
  | Linux tar.gz | `-linux-x64.tar.gz` | files replaced in place |
  | Running from source | – | not updated; the dialog links to the release |

  URLs must use HTTPS on `github.com` or GitHub's asset hosts, including redirects. TLS is verified with `certifi`'s
  CA bundle. The file's size must match the API and its SHA-256 must match the release's `SHA256SUMS.txt`. Otherwise
  nothing is installed.
- **Install:** the app writes a small helper script (PowerShell on Windows, `/bin/sh` elsewhere) to the data folder's
  `updates/` directory, starts it detached, and quits. The helper waits for the app to exit, replaces the
  installation (and restores the old files if copying fails), then starts Docuflow again. At the next start Docuflow
  reports whether the update succeeded; `updates/update.log` has the details.
- **Releasing:** nothing extra. Every release already has all assets and `SHA256SUMS.txt`. Never re-upload a file to
  an existing release with a different checksum, because clients would refuse it.

Checksums detect corrupted or altered downloads. They come from the same GitHub release, so they do not protect
against someone who controls the repository. Code signing (above) adds that for Windows.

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

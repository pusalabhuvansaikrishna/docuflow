// node --test "website/tests/*.test.mjs"   (Node 18+, no dependencies)
import { test } from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const R = require("../js/releases.js");

const V = "1.2.3";
const DL = (name) => `https://github.com/owner/Docuflow/releases/download/v${V}/${name}`;
const asset = (name, size = 123456789) => ({ name, browser_download_url: DL(name), size });
const FULL_ASSETS = [
  `Docuflow-${V}-windows-x64-setup.exe`,
  `Docuflow-${V}-windows-x64-portable.zip`,
  `Docuflow-${V}-macos-x64.dmg`,
  `Docuflow-${V}-macos-arm64.dmg`,
  `Docuflow-${V}-linux-x64.tar.gz`,
  `Docuflow-${V}-linux-x64.deb`,
  `Docuflow-${V}-linux-x64.AppImage`,
  `Docuflow-${V}-release-notes.md`,
  "SHA256SUMS.txt",
].map((n) => asset(n));

function releaseJson(assets = FULL_ASSETS, extra = {}) {
  return {
    tag_name: `v${V}`,
    name: `Docuflow ${V}`,
    published_at: "2026-12-20T10:00:00Z",
    html_url: `https://github.com/owner/Docuflow/releases/tag/v${V}`,
    body: "## Notes",
    body_html: "<h2>Notes</h2>",
    prerelease: false,
    assets,
    ...extra,
  };
}

function memoryStorage() {
  const m = new Map();
  return { getItem: (k) => (m.has(k) ? m.get(k) : null), setItem: (k, v) => m.set(k, String(v)), map: m };
}

function fakeFetch(responses) {
  const calls = [];
  const fn = async (url, init) => {
    calls.push({ url, init });
    const r = responses.shift();
    if (r instanceof Error) throw r;
    return {
      status: r.status,
      ok: r.status >= 200 && r.status < 300,
      headers: { get: (h) => (r.headers || {})[h.toLowerCase()] ?? null },
      json: async () => r.body,
    };
  };
  fn.calls = calls;
  return fn;
}

test("classifies every published asset name", () => {
  assert.deepEqual(
    pick(R.classifyAsset(`Docuflow-${V}-windows-x64-setup.exe`)),
    { os: "windows", arch: "x64", kind: "installer", format: ".exe" }
  );
  assert.deepEqual(pick(R.classifyAsset(`Docuflow-${V}-windows-x64-portable.zip`)), { os: "windows", arch: "x64", kind: "portable", format: ".zip" });
  assert.deepEqual(pick(R.classifyAsset(`Docuflow-${V}-macos-arm64.dmg`)), { os: "macos", arch: "arm64", kind: "dmg", format: ".dmg" });
  assert.deepEqual(pick(R.classifyAsset(`Docuflow-${V}-macos-x64.dmg`)), { os: "macos", arch: "x64", kind: "dmg", format: ".dmg" });
  assert.deepEqual(pick(R.classifyAsset(`Docuflow-${V}-linux-x64.AppImage`)), { os: "linux", arch: "x64", kind: "appimage", format: ".AppImage" });
  assert.deepEqual(pick(R.classifyAsset(`Docuflow-${V}-linux-x64.deb`)), { os: "linux", arch: "x64", kind: "deb", format: ".deb" });
  assert.deepEqual(pick(R.classifyAsset(`Docuflow-${V}-linux-x64.tar.gz`)), { os: "linux", arch: "x64", kind: "tarball", format: ".tar.gz" });
  // pre-release versions contain hyphens; matching works from the end of the name
  assert.equal(R.classifyAsset("Docuflow-2.0.0-rc.1-macos-arm64.dmg").arch, "arm64");
});

test("ignores files that are not installers", () => {
  for (const n of ["SHA256SUMS.txt", `Docuflow-${V}-release-notes.md`, "Docuflow-1.2.3-windows-x64.dmg", "notes.txt", "", null]) {
    assert.equal(R.classifyAsset(n), null, String(n));
  }
});

test("groups assets per platform in recommended order", () => {
  const rel = R.parseRelease(releaseJson());
  assert.equal(rel.version, V);
  assert.deepEqual(rel.platforms.windows.map((a) => a.kind), ["installer", "portable"]);
  assert.deepEqual(rel.platforms.macos.map((a) => a.arch), ["arm64", "x64"]);
  assert.deepEqual(rel.platforms.linux.map((a) => a.kind), ["appimage", "deb", "tarball"]);
  assert.equal(rel.assetCount, 7);
  assert.equal(rel.checksums.name, "SHA256SUMS.txt");
  // download URLs are GitHub's, unchanged
  assert.equal(rel.platforms.windows[0].url, DL(`Docuflow-${V}-windows-x64-setup.exe`));
});

test("only lists platforms that exist in the release", () => {
  const rel = R.parseRelease(releaseJson([asset(`Docuflow-${V}-macos-arm64.dmg`)]));
  assert.equal(rel.platforms.windows.length, 0);
  assert.equal(rel.platforms.linux.length, 0);
  assert.equal(rel.platforms.macos.length, 1);
  assert.equal(R.primaryAsset(rel, "windows"), null);
  assert.equal(R.primaryAsset(rel, "macos", "x64").arch, "arm64"); // falls back to what exists
  assert.equal(rel.checksums, null);
});

test("an empty release has no downloads", () => {
  const rel = R.parseRelease(releaseJson([]));
  assert.equal(rel.assetCount, 0);
});

test("rejects non-https download URLs", () => {
  const bad = { name: `Docuflow-${V}-linux-x64.deb`, browser_download_url: "javascript:alert(1)", size: 1 };
  assert.equal(R.parseRelease(releaseJson([bad])).assetCount, 0);
});

test("primary asset per OS", () => {
  const rel = R.parseRelease(releaseJson());
  assert.equal(R.primaryAsset(rel, "windows").kind, "installer");
  assert.equal(R.primaryAsset(rel, "linux").kind, "appimage");
  assert.equal(R.primaryAsset(rel, "macos", "arm64").arch, "arm64");
  assert.equal(R.primaryAsset(rel, "macos", "x64").arch, "x64");
});

test("detects the visitor's OS", () => {
  assert.equal(R.detectOS("Mozilla/5.0 (Windows NT 10.0; Win64; x64)", "Win32"), "windows");
  assert.equal(R.detectOS("Mozilla/5.0 (Macintosh; Intel Mac OS X 14_5)", "MacIntel"), "macos");
  assert.equal(R.detectOS("Mozilla/5.0 (X11; Linux x86_64)", "Linux x86_64"), "linux");
  assert.equal(R.detectOS("Mozilla/5.0 (Linux; Android 14; Pixel 8) Mobile", "Linux armv81"), "mobile");
  assert.equal(R.detectOS("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X)", "iPhone"), "mobile");
  assert.equal(R.detectOS("", ""), null);
});

test("derives the repository from the GitHub Pages address", () => {
  assert.equal(R.repoFromLocation("owner.github.io", "/Docuflow/"), "owner/Docuflow");
  assert.equal(R.repoFromLocation("owner.github.io", "/Docuflow/index.html"), "owner/Docuflow");
  assert.equal(R.repoFromLocation("owner.github.io", "/"), "owner/owner.github.io");
  assert.equal(R.repoFromLocation("docuflow.example.com", "/"), null);
  assert.ok(R.isValidRepo("owner/Docuflow"));
  assert.ok(!R.isValidRepo("{{REPOSITORY}}"));
  assert.ok(!R.isValidRepo("owner/../x/y"));
});

test("formats sizes and dates", () => {
  assert.equal(R.formatSize(0), "");
  assert.equal(R.formatSize(512), "512 bytes");
  assert.equal(R.formatSize(1536), "1.5 KB");
  assert.equal(R.formatSize(123456789), "118 MB");
  assert.equal(R.formatDate("2026-12-20T10:00:00Z", "en-GB"), "20 December 2026");
  assert.equal(R.formatDate("not a date"), "");
});

test("fetches the latest release with GitHub's rendered notes", async () => {
  const fetch = fakeFetch([{ status: 200, body: releaseJson() }]);
  const res = await R.fetchLatest({ repo: "owner/Docuflow", fetch, storage: memoryStorage(), now: 1000 });
  assert.equal(res.status, "ok");
  assert.equal(res.release.version, V);
  assert.equal(fetch.calls[0].url, "https://api.github.com/repos/owner/Docuflow/releases/latest");
  assert.equal(fetch.calls[0].init.headers.Accept, "application/vnd.github.html+json");
});

test("caches for a few minutes, then asks GitHub again", async () => {
  const storage = memoryStorage();
  const fetch = fakeFetch([
    { status: 200, body: releaseJson() },
    { status: 200, body: releaseJson(FULL_ASSETS, { tag_name: "v1.3.0" }) },
  ]);
  const opts = { repo: "owner/Docuflow", fetch, storage };
  const a = await R.fetchLatest({ ...opts, now: 0 });
  const b = await R.fetchLatest({ ...opts, now: R.DEFAULT_TTL_MS - 1 });
  assert.equal(a.cached, false);
  assert.equal(b.cached, true);
  assert.equal(fetch.calls.length, 1);
  const c = await R.fetchLatest({ ...opts, now: R.DEFAULT_TTL_MS + 1 });
  assert.equal(c.release.version, "1.3.0");
  assert.equal(fetch.calls.length, 2);
});

test("no release yet (404)", async () => {
  const fetch = fakeFetch([{ status: 404, body: { message: "Not Found" } }]);
  const res = await R.fetchLatest({ repo: "owner/Docuflow", fetch, storage: memoryStorage(), now: 0 });
  assert.equal(res.status, "none");
});

test("rate limit and network errors fall back to the last known release", async () => {
  const storage = memoryStorage();
  const ok = fakeFetch([{ status: 200, body: releaseJson() }]);
  await R.fetchLatest({ repo: "owner/Docuflow", fetch: ok, storage, now: 0 });

  const limited = fakeFetch([{ status: 403, headers: { "x-ratelimit-remaining": "0" }, body: {} }]);
  const r1 = await R.fetchLatest({ repo: "owner/Docuflow", fetch: limited, storage, now: R.DEFAULT_TTL_MS * 2 });
  assert.equal(r1.status, "error");
  assert.match(r1.message, /rate limit/);
  assert.equal(r1.release.version, V);

  const offline = fakeFetch([new TypeError("Failed to fetch")]);
  const r2 = await R.fetchLatest({ repo: "owner/Docuflow", fetch: offline, storage, now: R.DEFAULT_TTL_MS * 3 });
  assert.equal(r2.status, "error");
  assert.match(r2.message, /Could not reach GitHub/);
  assert.equal(r2.release.version, V);
});

test("errors without any cached release", async () => {
  const fetch = fakeFetch([{ status: 500, body: {} }]);
  const res = await R.fetchLatest({ repo: "owner/Docuflow", fetch, storage: null, now: 0 });
  assert.equal(res.status, "error");
  assert.equal(res.release, undefined);
});

test("invalid repository configuration never calls the API", async () => {
  const fetch = fakeFetch([]);
  const res = await R.fetchLatest({ repo: "{{REPOSITORY}}", fetch, storage: null });
  assert.equal(res.status, "error");
  assert.equal(fetch.calls.length, 0);
});

test("a malformed API response is an error, not a crash", async () => {
  const fetch = fakeFetch([{ status: 200, body: { unexpected: true } }]);
  const res = await R.fetchLatest({ repo: "owner/Docuflow", fetch, storage: null, now: 0 });
  assert.equal(res.status, "error");
});

test("asset names produced by the release tooling are all recognised", async () => {
  // Same names as scripts/release_assets.py expected_names(); keep both lists in sync.
  const names = FULL_ASSETS.map((a) => a.name).filter((n) => /\.(exe|zip|dmg|AppImage|deb|gz)$/.test(n));
  for (const n of names) assert.ok(R.classifyAsset(n), n);
});

function pick(c) {
  return c && { os: c.os, arch: c.arch, kind: c.kind, format: c.format };
}

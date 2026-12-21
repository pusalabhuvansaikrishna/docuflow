/*
 * Latest-release detection for the Docuflow download page (no dependencies).
 * Works in the browser (window.DocuflowReleases) and in Node for the tests (module.exports).
 *
 * The page never hard-codes versions or download URLs: everything comes from
 * GET https://api.github.com/repos/<owner>/<repo>/releases/latest  (the newest published, non-pre-release).
 */
(function (root, factory) {
  if (typeof module === "object" && module.exports) module.exports = factory();
  else root.DocuflowReleases = factory();
})(typeof self !== "undefined" ? self : this, function () {
  "use strict";

  // Asset names are produced by scripts/release_assets.py: Docuflow-<version>-<os>-<arch><suffix>
  var ASSET_RE = /-(windows|macos|linux)-(x64|arm64)(-setup\.exe|-portable\.zip|\.dmg|\.appimage|\.deb|\.tar\.gz)$/i;
  var KINDS = {
    "-setup.exe": { kind: "installer", label: "Installer", format: ".exe", order: 0 },
    "-portable.zip": { kind: "portable", label: "Portable", format: ".zip", order: 1 },
    ".dmg": { kind: "dmg", label: "Disk image", format: ".dmg", order: 0 },
    ".appimage": { kind: "appimage", label: "AppImage", format: ".AppImage", order: 0 },
    ".deb": { kind: "deb", label: "Debian / Ubuntu", format: ".deb", order: 1 },
    ".tar.gz": { kind: "tarball", label: "Portable", format: ".tar.gz", order: 2 },
  };
  var ARCH_LABELS = {
    windows: { x64: "64-bit (x64)", arm64: "ARM64" },
    macos: { arm64: "Apple Silicon", x64: "Intel" },
    linux: { x64: "x86-64", arm64: "ARM64" },
  };
  var OSES = ["windows", "macos", "linux"];
  var REPO_RE = /^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})\/[A-Za-z0-9._-]{1,100}$/;
  var CACHE_PREFIX = "docuflow-release:";
  var DEFAULT_TTL_MS = 5 * 60 * 1000; // new releases show up within 5 minutes

  function classifyAsset(name) {
    if (typeof name !== "string") return null;
    var m = ASSET_RE.exec(name);
    if (!m) return null;
    var os = m[1].toLowerCase();
    var arch = m[2].toLowerCase();
    var info = KINDS[m[3].toLowerCase()];
    // Only combinations a platform can actually have (e.g. no .dmg for Windows).
    var allowed = { windows: ["installer", "portable"], macos: ["dmg"], linux: ["appimage", "deb", "tarball"] }[os];
    if (allowed.indexOf(info.kind) < 0) return null;
    return {
      os: os,
      arch: arch,
      archLabel: ARCH_LABELS[os][arch] || arch,
      kind: info.kind,
      label: info.label,
      format: info.format,
      order: info.order,
    };
  }

  function isHttpsUrl(url) {
    return typeof url === "string" && /^https:\/\/[^\s]+$/i.test(url);
  }

  function parseRelease(json) {
    if (!json || typeof json !== "object" || typeof json.tag_name !== "string") {
      throw new Error("Unexpected response from GitHub");
    }
    var platforms = { windows: [], macos: [], linux: [] };
    var checksums = null;
    var assets = Array.isArray(json.assets) ? json.assets : [];
    assets.forEach(function (a) {
      if (!a || !isHttpsUrl(a.browser_download_url)) return;
      if (a.name === "SHA256SUMS.txt") {
        checksums = { name: a.name, url: a.browser_download_url, size: a.size || 0 };
        return;
      }
      var c = classifyAsset(a.name);
      if (!c) return;
      c.name = a.name;
      c.url = a.browser_download_url;
      c.size = typeof a.size === "number" ? a.size : 0;
      platforms[c.os].push(c);
    });
    OSES.forEach(function (os) {
      platforms[os].sort(function (x, y) {
        if (x.order !== y.order) return x.order - y.order;
        // macOS: Apple Silicon first; elsewhere x64 first
        var rank = os === "macos" ? { arm64: 0, x64: 1 } : { x64: 0, arm64: 1 };
        var rx = x.arch in rank ? rank[x.arch] : 9;
        var ry = y.arch in rank ? rank[y.arch] : 9;
        return rx - ry;
      });
    });
    var count = platforms.windows.length + platforms.macos.length + platforms.linux.length;
    return {
      tag: json.tag_name,
      version: json.tag_name.replace(/^v(?=\d)/, ""),
      name: typeof json.name === "string" && json.name.trim() ? json.name.trim() : json.tag_name,
      publishedAt: json.published_at || null,
      url: isHttpsUrl(json.html_url) ? json.html_url : null,
      notesHtml: typeof json.body_html === "string" ? json.body_html : null,
      notesText: typeof json.body === "string" ? json.body : "",
      prerelease: !!json.prerelease,
      platforms: platforms,
      checksums: checksums,
      assetCount: count,
    };
  }

  /** The recommended download for an OS, e.g. the Windows installer or the Apple Silicon DMG. */
  function primaryAsset(release, os, arch) {
    var list = (release && release.platforms[os]) || [];
    if (!list.length) return null;
    if (arch) {
      for (var i = 0; i < list.length; i++) if (list[i].arch === arch) return list[i];
    }
    return list[0];
  }

  function formatSize(bytes) {
    if (typeof bytes !== "number" || !isFinite(bytes) || bytes <= 0) return "";
    var units = ["bytes", "KB", "MB", "GB"];
    var i = 0;
    var v = bytes;
    while (v >= 1024 && i < units.length - 1) {
      v /= 1024;
      i++;
    }
    return (i === 0 ? String(v) : v.toFixed(v >= 100 ? 0 : 1)) + " " + units[i];
  }

  function formatDate(iso, locale) {
    if (!iso) return "";
    var d = new Date(iso);
    if (isNaN(d.getTime())) return "";
    try {
      return new Intl.DateTimeFormat(locale || undefined, { year: "numeric", month: "long", day: "numeric" }).format(d);
    } catch (e) {
      return d.toISOString().slice(0, 10);
    }
  }

  /** Best guess of the visitor's desktop OS: "windows" | "macos" | "linux" | "mobile" | null. */
  function detectOS(userAgent, platform) {
    var ua = String(userAgent || "");
    var p = String(platform || "");
    if (/android|iphone|ipad|ipod|mobile/i.test(ua) && !/windows nt/i.test(ua)) return "mobile";
    if (/win/i.test(p) || /windows nt/i.test(ua)) return "windows";
    if (/mac/i.test(p) || /mac os x|macintosh/i.test(ua)) return "macos";
    if (/linux|x11|bsd/i.test(p) || /linux|x11|cros/i.test(ua)) return "linux";
    return null;
  }

  function isValidRepo(repo) {
    return typeof repo === "string" && REPO_RE.test(repo);
  }

  /** owner/repo from a GitHub Pages address: owner.github.io/repo/ -> owner/repo, owner.github.io/ -> owner/owner.github.io */
  function repoFromLocation(hostname, pathname) {
    var m = /^([A-Za-z0-9-]+)\.github\.io$/i.exec(String(hostname || ""));
    if (!m) return null;
    var owner = m[1];
    var first = String(pathname || "/").split("/").filter(Boolean)[0];
    var repo = first && !/\.html?$/i.test(first) ? decodeURIComponent(first) : owner + ".github.io";
    var full = owner + "/" + repo;
    return isValidRepo(full) ? full : null;
  }

  function cacheGet(storage, key, now, ttlMs) {
    if (!storage) return null;
    try {
      var raw = storage.getItem(key);
      if (!raw) return null;
      var entry = JSON.parse(raw);
      if (!entry || typeof entry.t !== "number") return null;
      entry.fresh = now - entry.t >= 0 && now - entry.t < ttlMs;
      return entry;
    } catch (e) {
      return null;
    }
  }

  function cacheSet(storage, key, value, now) {
    if (!storage) return;
    try {
      storage.setItem(key, JSON.stringify({ t: now, v: value }));
    } catch (e) {
      /* storage full or disabled: caching is optional */
    }
  }

  // Keep only what the page needs (smaller cache, nothing unexpected stored).
  function slim(json) {
    return {
      tag_name: json.tag_name,
      name: json.name,
      published_at: json.published_at,
      html_url: json.html_url,
      body_html: json.body_html,
      body: json.body,
      prerelease: json.prerelease,
      assets: (json.assets || []).map(function (a) {
        return { name: a.name, browser_download_url: a.browser_download_url, size: a.size };
      }),
    };
  }

  /**
   * Fetch the latest published release.
   * Resolves to {status: "ok", release, cached} | {status: "none"} | {status: "error", message, release?}
   * (on errors, a previously cached release is returned as `release` so the page can still offer downloads).
   */
  function fetchLatest(options) {
    var repo = options.repo;
    var apiBase = String(options.apiBase || "https://api.github.com").replace(/\/+$/, "");
    var fetchImpl = options.fetch;
    var storage = options.storage || null;
    var now = typeof options.now === "number" ? options.now : Date.now();
    var ttl = typeof options.ttlMs === "number" ? options.ttlMs : DEFAULT_TTL_MS;
    if (!isValidRepo(repo)) return Promise.resolve({ status: "error", message: "The repository is not configured." });

    var key = CACHE_PREFIX + repo;
    var cached = cacheGet(storage, key, now, ttl);
    if (cached && cached.fresh) {
      if (cached.v === null) return Promise.resolve({ status: "none", cached: true });
      try {
        return Promise.resolve({ status: "ok", release: parseRelease(cached.v), cached: true });
      } catch (e) {
        /* corrupt cache entry: fetch again */
      }
    }
    function stale() {
      if (!cached || !cached.v) return undefined;
      try {
        return parseRelease(cached.v);
      } catch (e) {
        return undefined;
      }
    }

    var url = apiBase + "/repos/" + repo + "/releases/latest";
    return fetchImpl(url, { headers: { Accept: "application/vnd.github.html+json" } })
      .then(function (res) {
        if (res.status === 404) {
          cacheSet(storage, key, null, now);
          return { status: "none" };
        }
        if (res.status === 403 || res.status === 429) {
          var remaining = res.headers && res.headers.get ? res.headers.get("x-ratelimit-remaining") : null;
          var message =
            remaining === "0" || res.status === 429
              ? "GitHub's API rate limit for your network has been reached. Try again in a few minutes."
              : "GitHub refused the request (HTTP " + res.status + ").";
          return { status: "error", message: message, release: stale() };
        }
        if (!res.ok) {
          return { status: "error", message: "GitHub returned HTTP " + res.status + ".", release: stale() };
        }
        return res.json().then(function (json) {
          var release = parseRelease(json);
          cacheSet(storage, key, slim(json), now);
          return { status: "ok", release: release, cached: false };
        });
      })
      .catch(function (err) {
        return {
          status: "error",
          message: "Could not reach GitHub" + (err && err.message ? " (" + err.message + ")" : "") + ".",
          release: stale(),
        };
      });
  }

  return {
    classifyAsset: classifyAsset,
    parseRelease: parseRelease,
    primaryAsset: primaryAsset,
    formatSize: formatSize,
    formatDate: formatDate,
    detectOS: detectOS,
    isValidRepo: isValidRepo,
    repoFromLocation: repoFromLocation,
    fetchLatest: fetchLatest,
    CACHE_PREFIX: CACHE_PREFIX,
    DEFAULT_TTL_MS: DEFAULT_TTL_MS,
  };
});

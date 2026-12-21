/* Docuflow download page: fills the page from the latest GitHub Release (see releases.js). */
(function () {
  "use strict";
  var R = window.DocuflowReleases;
  var OS_NAMES = { windows: "Windows", macos: "macOS", linux: "Linux" };

  function $(sel, root) {
    return (root || document).querySelector(sel);
  }
  function el(tag, attrs, children) {
    var node = document.createElement(tag);
    Object.keys(attrs || {}).forEach(function (k) {
      if (k === "text") node.textContent = attrs[k];
      else if (k === "className") node.className = attrs[k];
      else node.setAttribute(k, attrs[k]);
    });
    (children || []).forEach(function (c) {
      if (c) node.appendChild(typeof c === "string" ? document.createTextNode(c) : c);
    });
    return node;
  }
  function meta(name) {
    var m = document.querySelector('meta[name="' + name + '"]');
    var v = m ? m.getAttribute("content") : "";
    return v && v.indexOf("{{") < 0 ? v : "";
  }

  // ---- configuration: build-time values, falling back to the GitHub Pages address --------------
  var repo = meta("docuflow-repository");
  if (!R.isValidRepo(repo)) repo = R.repoFromLocation(location.hostname, location.pathname) || "";
  var apiBase = meta("docuflow-api") || "https://api.github.com";
  var repoUrl = repo ? "https://github.com/" + repo : "";
  var releasesUrl = repoUrl ? repoUrl + "/releases" : "";

  function fixLinks() {
    var targets = {
      repo: repoUrl,
      releases: releasesUrl,
      docs: repoUrl && repoUrl + "#readme",
      issues: repoUrl && repoUrl + "/issues",
    };
    document.querySelectorAll("[data-link]").forEach(function (a) {
      var url = targets[a.getAttribute("data-link")];
      if (url) a.href = url;
      else a.hidden = true;
    });
    var year = $("#year");
    if (year) year.textContent = String(new Date().getFullYear());
  }

  // ---- release notes: GitHub's rendered HTML, reduced to a small safe subset -------------------
  var ALLOWED = {
    P: [], BR: [], HR: [], H1: [], H2: [], H3: [], H4: [], H5: [], H6: [], UL: [], OL: [], LI: [],
    STRONG: [], B: [], EM: [], I: [], CODE: [], PRE: [], BLOCKQUOTE: [], A: ["href"], DEL: [],
    TABLE: [], THEAD: [], TBODY: [], TR: [], TH: [], TD: [], DETAILS: [], SUMMARY: [],
  };
  var DROP = { SCRIPT: 1, STYLE: 1, IFRAME: 1, OBJECT: 1, EMBED: 1, FORM: 1, INPUT: 1, BUTTON: 1, TEMPLATE: 1, SVG: 1, MATH: 1 };

  function sanitize(html) {
    var doc = new DOMParser().parseFromString("<div>" + html + "</div>", "text/html");
    var out = document.createDocumentFragment();
    function walk(src, dst) {
      Array.prototype.forEach.call(src.childNodes, function (n) {
        if (n.nodeType === 3) {
          dst.appendChild(document.createTextNode(n.nodeValue));
          return;
        }
        if (n.nodeType !== 1) return;
        var tag = n.tagName.toUpperCase();
        if (DROP[tag]) return;
        if (!ALLOWED[tag]) {
          walk(n, dst); // keep the text of unknown elements (e.g. <span>, <div>)
          return;
        }
        var href = tag === "A" ? n.getAttribute("href") || "" : "";
        var safeLink = /^https:\/\//i.test(href);
        // links are kept only for https targets; anything else becomes plain text
        var copy = document.createElement(tag === "A" && !safeLink ? "span" : tag.toLowerCase());
        if (tag === "A" && safeLink) {
          copy.setAttribute("href", href);
          copy.setAttribute("rel", "noopener nofollow");
        }
        walk(n, copy);
        dst.appendChild(copy);
      });
    }
    walk(doc.body.firstChild, out);
    return out;
  }

  // ---- rendering ---------------------------------------------------------------------------------
  function downloadButton(asset, primary) {
    var size = R.formatSize(asset.size);
    var text = asset.os === "macos" ? asset.archLabel : asset.label;
    return el(
      "a",
      {
        className: "btn " + (primary ? "btn-primary" : "btn-ghost") + " btn-download",
        href: asset.url,
        "data-asset": asset.name,
        title: asset.name,
      },
      [
        el("span", { className: "btn-main", text: text }),
        el("span", { className: "btn-sub", text: asset.format + (size ? " · " + size : "") }),
      ]
    );
  }

  function renderPlatforms(release, detected) {
    ["windows", "macos", "linux"].forEach(function (os) {
      var card = $("#platform-" + os);
      var box = $("[data-downloads]", card);
      box.textContent = "";
      card.classList.toggle("detected", os === detected);
      $(".badge", card).hidden = os !== detected;
      var assets = release ? release.platforms[os] : [];
      if (!assets.length) {
        box.appendChild(
          el("p", { className: "muted small" }, [
            release ? "No " + OS_NAMES[os] + " download in this release. " : "Downloads are not available right now. ",
            releasesUrl ? el("a", { href: releasesUrl, rel: "noopener", text: "See all releases" }) : null,
          ])
        );
        card.classList.add("empty");
        return;
      }
      card.classList.remove("empty");
      assets.forEach(function (a, i) {
        // macOS: both architectures are primary choices; elsewhere the first format is the recommended one.
        box.appendChild(downloadButton(a, os === "macos" ? a.kind === "dmg" && i < 2 : i === 0));
      });
    });
  }

  function renderRelease(release) {
    $("#release-version").textContent = release.name === release.tag ? "Docuflow " + release.version : release.name;
    $("#release-date").textContent = release.publishedAt ? "Published " + R.formatDate(release.publishedAt) : "";
    var plats = $("#release-platforms");
    plats.textContent = "";
    ["windows", "macos", "linux"].forEach(function (os) {
      if (release.platforms[os].length) plats.appendChild(el("span", { className: "chip", text: OS_NAMES[os] }));
    });
    if (release.url) $("#release-link").href = release.url;
    var notes = $("#release-notes");
    notes.textContent = "";
    if (release.notesHtml) notes.appendChild(sanitize(release.notesHtml));
    else if (release.notesText) notes.appendChild(el("pre", { className: "plain-notes", text: release.notesText }));
    else notes.appendChild(el("p", { className: "muted", text: "No release notes were published for this version." }));
    if (release.checksums) {
      $("#checksums-link").href = release.checksums.url;
      $("#checksum-note").hidden = false;
    }
  }

  function setHero(release, detected, macArch) {
    var link = $("#hero-download");
    var label = $("#hero-download-label");
    $("#hero-version").textContent = release ? "Version " + release.version : "Download from GitHub Releases";
    var asset = release && (detected === "windows" || detected === "linux" || (detected === "macos" && macArch))
      ? R.primaryAsset(release, detected, detected === "macos" ? macArch : null)
      : null;
    if (asset) {
      link.href = asset.url;
      label.textContent = "Download for " + OS_NAMES[detected] + (detected === "macos" ? " (" + asset.archLabel + ")" : "");
      $("#hero-note").textContent = asset.label + " " + asset.format + (asset.size ? " · " + R.formatSize(asset.size) : "") + " · other systems below";
    } else {
      var known = release && detected && OS_NAMES[detected];
      link.href = known ? "#platform-" + detected : "#download";
      label.textContent = known ? "Download for " + OS_NAMES[detected] : "Download Docuflow";
    }
  }

  function status(text, kind) {
    var s = $("#download-status");
    s.textContent = "";
    s.className = kind === "error" ? "status-error" : "muted";
    if (typeof text === "string") s.textContent = text;
    else s.appendChild(text);
  }

  function errorMessage(message) {
    return el("span", {}, [
      message + " ",
      releasesUrl ? el("a", { href: releasesUrl, rel: "noopener", text: "Open GitHub Releases" }) : null,
    ]);
  }

  // Chromium on macOS can tell Apple Silicon from Intel; other browsers can't, so we don't guess.
  function macArchitecture() {
    var uad = navigator.userAgentData;
    if (!uad || !uad.getHighEntropyValues) return Promise.resolve(null);
    return uad
      .getHighEntropyValues(["architecture"])
      .then(function (v) {
        return v.architecture === "arm" ? "arm64" : v.architecture === "x86" ? "x64" : null;
      })
      .catch(function () {
        return null;
      });
  }

  function storage() {
    try {
      return window.sessionStorage;
    } catch (e) {
      return null;
    }
  }

  function start() {
    fixLinks();
    var platform = (navigator.userAgentData && navigator.userAgentData.platform) || navigator.platform;
    var detected = R.detectOS(navigator.userAgent, platform);
    if (detected === "mobile") $("#hero-note").textContent = "Docuflow is a desktop app for Windows, macOS and Linux. Open this page on your computer to install it.";

    if (!repo) {
      status(errorMessage("This page could not determine which GitHub repository to use."), "error");
      renderPlatforms(null, detected);
      setHero(null, detected, null);
      return;
    }

    Promise.all([
      R.fetchLatest({ repo: repo, apiBase: apiBase, fetch: window.fetch.bind(window), storage: storage() }),
      detected === "macos" ? macArchitecture() : Promise.resolve(null),
    ]).then(function (results) {
      var result = results[0];
      var macArch = results[1];
      var release = result.release || null;
      if (result.status === "none") {
        status(errorMessage("No version has been published yet. Check back soon."), "error");
        $("#release-version").textContent = "No release yet";
        $("#release-notes").textContent = "";
        $("#release-notes").appendChild(el("p", { className: "muted", text: "Release notes appear here when the first version is published." }));
      } else if (result.status === "error") {
        status(errorMessage(result.message + (release ? " Showing the last known release." : "")), "error");
        if (!release) {
          $("#release-version").textContent = "Unavailable";
          $("#release-notes").textContent = "";
          $("#release-notes").appendChild(el("p", { className: "muted" }, [errorMessage("The release notes could not be loaded.")]));
        }
      } else if (!release.assetCount) {
        status(errorMessage("Version " + release.version + " has no downloadable files yet."), "error");
      } else {
        status("Version " + release.version + (release.publishedAt ? " · " + R.formatDate(release.publishedAt) : ""));
      }
      renderPlatforms(release, detected);
      if (release) renderRelease(release);
      setHero(release && release.assetCount ? release : null, detected, macArch);
    });
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start);
  else start();
})();

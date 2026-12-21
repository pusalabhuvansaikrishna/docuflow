/* Docuflow download page: fills the page from the latest GitHub Release (see releases.js). */
(function () {
  "use strict";
  var R = window.DocuflowReleases;
  var OS_NAMES = { windows: "Windows", macos: "macOS", linux: "Linux" };
  var OSES = ["windows", "macos", "linux"];
  var DOWNLOAD_ICON = "M12 3v12m0 0 5-5m-5 5-5-5M4 19h16";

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
  function icon(path) {
    var ns = "http://www.w3.org/2000/svg";
    var svg = document.createElementNS(ns, "svg");
    svg.setAttribute("viewBox", "0 0 24 24");
    svg.setAttribute("class", "ico");
    svg.setAttribute("aria-hidden", "true");
    var p = document.createElementNS(ns, "path");
    p.setAttribute("d", path);
    svg.appendChild(p);
    return svg;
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
    P: 1, BR: 1, HR: 1, H1: 1, H2: 1, H3: 1, H4: 1, H5: 1, H6: 1, UL: 1, OL: 1, LI: 1,
    STRONG: 1, B: 1, EM: 1, I: 1, CODE: 1, PRE: 1, BLOCKQUOTE: 1, A: 1, DEL: 1,
    TABLE: 1, THEAD: 1, TBODY: 1, TR: 1, TH: 1, TD: 1, DETAILS: 1, SUMMARY: 1,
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

  // ---- download tiles ---------------------------------------------------------------------------
  function describe(asset) {
    var size = R.formatSize(asset.size);
    return asset.format + (size ? " · " + size : "");
  }

  function primaryButton(asset, text) {
    return el("a", { className: "btn btn-primary btn-block", href: asset.url, "data-asset": asset.name, title: asset.name }, [
      icon(DOWNLOAD_ICON),
      el("span", { text: text }),
    ]);
  }

  function altLinks(prefix, assets) {
    if (!assets.length) return null;
    var p = el("p", { className: "alt" }, [prefix]);
    assets.forEach(function (a, i) {
      if (i) p.appendChild(document.createTextNode(" · "));
      p.appendChild(el("a", { href: a.url, "data-asset": a.name, title: a.name, text: a.label + " " + describe(a) }));
    });
    return p;
  }

  function renderTile(os, release, macArch) {
    var box = $("[data-actions]", $("#tile-" + os));
    box.textContent = "";
    var assets = release ? release.platforms[os] : [];
    if (!assets.length) {
      box.appendChild(el("span", { className: "btn btn-block is-disabled", "aria-disabled": "true", text: release ? "Not in this release" : "Coming soon" }));
      if (releasesUrl) box.appendChild(el("p", { className: "alt" }, [el("a", { href: releasesUrl, rel: "noopener", text: "See all releases on GitHub" })]));
      return;
    }
    if (os === "macos") {
      var dmgs = assets.filter(function (a) { return a.kind === "dmg"; });
      if (dmgs.length > 1) {
        var two = el("div", { className: "btn-two" });
        dmgs.forEach(function (a) {
          var preferred = !macArch || a.arch === macArch;
          two.appendChild(
            el("a", { className: "btn " + (preferred ? "btn-primary" : "btn-ghost"), href: a.url, "data-asset": a.name, title: a.name }, [
              el("span", { text: a.archLabel }),
              el("span", { className: "btn-meta", text: describe(a) }),
            ])
          );
        });
        box.appendChild(two);
        box.appendChild(el("p", { className: "alt" }, ["Apple Silicon = M1 or newer. ", el("a", { href: "#install", text: "Which Mac do I have?" })]));
        return;
      }
      var only = dmgs[0] || assets[0];
      box.appendChild(primaryButton(only, "Download for macOS"));
      box.appendChild(el("p", { className: "alt", text: only.archLabel + " · " + describe(only) }));
      return;
    }
    var main = assets[0];
    box.appendChild(primaryButton(main, "Download for " + OS_NAMES[os]));
    var sameName = main.format.replace(/^\./, "").toLowerCase() === main.label.toLowerCase();
    box.appendChild(el("p", { className: "alt", text: (sameName ? "" : main.label + " · ") + describe(main) }));
    var rest = assets.slice(1);
    if (rest.length) box.appendChild(altLinks("Also: ", rest));
  }

  function markDetected(detected) {
    OSES.forEach(function (os) {
      var tile = $("#tile-" + os);
      tile.classList.toggle("detected", os === detected);
      $(".tile-badge", tile).hidden = os !== detected;
    });
  }

  // ---- hero / CTA -------------------------------------------------------------------------------
  function setMainButtons(release, detected, macArch) {
    var desktop = detected && OS_NAMES[detected];
    var asset = null;
    if (release && desktop && (detected !== "macos" || macArch)) {
      asset = R.primaryAsset(release, detected, detected === "macos" ? macArch : null);
    }
    var href, label, note;
    if (asset) {
      href = asset.url;
      label = "Download for " + OS_NAMES[detected] + (detected === "macos" ? " (" + asset.archLabel + ")" : "");
      note = "Version " + release.version + " · " + asset.label + " " + describe(asset);
    } else if (release && desktop && release.platforms[detected].length) {
      href = "#tile-" + detected; // macOS without a known chip: let the visitor pick
      label = "Download for " + OS_NAMES[detected];
      note = "Version " + release.version + " · Free";
    } else {
      href = "#download";
      label = "Download Docuflow";
      note = release ? "Version " + release.version + " · Windows, macOS and Linux" : "Free · Windows, macOS and Linux";
    }
    if (detected === "mobile") note = "Docuflow is a desktop app. Open this page on your computer to install it.";
    [["#hero-download", "#hero-download-label"], ["#cta-download", "#cta-label"]].forEach(function (pair) {
      var link = $(pair[0]);
      if (!link) return;
      link.href = href;
      if (asset) link.setAttribute("data-asset", asset.name);
      $(pair[1]).textContent = label;
    });
    $("#hero-note").textContent = note;
    $("#hero-version").textContent = release ? "Version " + release.version + " is available" : "Free desktop app";
  }

  // ---- release section ----------------------------------------------------------------------------
  function renderRelease(release) {
    $("#release-version").textContent = release.name === release.tag ? "Docuflow " + release.version : release.name;
    $("#release-date").textContent = release.publishedAt ? "Published " + R.formatDate(release.publishedAt) : "";
    var plats = $("#release-platforms");
    plats.textContent = "";
    OSES.forEach(function (os) {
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

  function setReleasePlaceholder(title, message) {
    $("#release-version").textContent = title;
    var notes = $("#release-notes");
    notes.textContent = "";
    notes.appendChild(el("p", { className: "muted" }, message));
  }

  function status(parts, isError) {
    var s = $("#download-status");
    s.textContent = "";
    s.className = isError ? "status-error" : "muted";
    parts.forEach(function (p) {
      if (p) s.appendChild(typeof p === "string" ? document.createTextNode(p) : p);
    });
  }
  function releasesLink(text) {
    return releasesUrl ? el("a", { href: releasesUrl, rel: "noopener", text: text || "GitHub Releases" }) : null;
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

  function render(release, detected, macArch) {
    OSES.forEach(function (os) {
      renderTile(os, release, macArch);
    });
    setMainButtons(release && release.assetCount ? release : null, detected, macArch);
  }

  function start() {
    fixLinks();
    var platform = (navigator.userAgentData && navigator.userAgentData.platform) || navigator.platform;
    var detected = R.detectOS(navigator.userAgent, platform);
    markDetected(detected);

    if (!repo) {
      status(["Downloads can't be listed here. ", releasesLink("Open GitHub Releases")], true);
      render(null, detected, null);
      setReleasePlaceholder("Unavailable", ["The release notes could not be loaded."]);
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
        status(["The first version is on its way. ", releasesLink("Watch releases on GitHub")], false);
        setReleasePlaceholder("Coming soon", ["Release notes appear here when the first version is published."]);
      } else if (result.status === "error") {
        status([result.message + (release ? " Showing the last known version. " : " "), releasesLink("Open GitHub Releases")], true);
        if (!release) setReleasePlaceholder("Unavailable", ["The release notes could not be loaded. ", releasesLink("See them on GitHub")]);
      } else if (!release.assetCount) {
        status(["Version " + release.version + " has no downloads yet. ", releasesLink("See GitHub Releases")], true);
      } else {
        status(["Version " + release.version + (release.publishedAt ? " · released " + R.formatDate(release.publishedAt) : "") + " · free"], false);
      }
      render(release, detected, macArch);
      if (release) renderRelease(release);
    });
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start);
  else start();
})();

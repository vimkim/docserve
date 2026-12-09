// Shared document controls. The four states are banner, directory, compact,
// and compact-directory; closing a directory always returns to its own layout.
import { createCopyPathButton, setCopyPath } from "./copy-path.js";

const standaloneKey = "__docserve_standalone";
const frame = document.getElementById("document-frame");
const embedded = window.frameElement?.hasAttribute("data-docserve-document");
const sortDefaults = { title: "asc", created: "desc", modified: "desc" };
const minPaneWidth = 280;
const minReaderWidth = 320;

function originalURL(value) {
  const url = documentURL(value);
  url.search += (url.search ? "&" : "?") + standaloneKey + "=1";
  return url;
}

function documentURL(value) {
  const url = new URL(value, location.href);
  // Do not reserialize ordinary query strings: an HTML page may depend on them.
  if (url.searchParams.has(standaloneKey)) {
    url.search = url.search.slice(1).split("&").filter(part => !new URLSearchParams(part).has(standaloneKey)).join("&");
  }
  return url;
}

function label(value) {
  try { return decodeURIComponent(value); } catch { return value; }
}

function pad2(value) {
  return String(value).padStart(2, "0");
}

function formatLocalDate(iso, withSeconds = false) {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return null;
  const base = `${date.getFullYear()}-${pad2(date.getMonth() + 1)}-${pad2(date.getDate())} ${pad2(date.getHours())}:${pad2(date.getMinutes())}`;
  return withSeconds ? `${base}:${pad2(date.getSeconds())}` : base;
}

function compareNames(a, b) {
  const aFold = a.name.toLowerCase(), bFold = b.name.toLowerCase();
  if (aFold !== bFold) return aFold < bFold ? -1 : 1;
  if (a.name !== b.name) return a.name < b.name ? -1 : 1;
  return 0;
}

if (window.frameElement?.hasAttribute("data-docserve-preview")) {
  document.documentElement.classList.add("docserve-finder-preview");
} else if (frame && window.parent !== window) {
  // Plain HTTP LAN browsers can omit Fetch Metadata. Both our document frame
  // and an author's supporting frames must recover the original HTML page.
  location.replace(originalURL(location.href));
} else if (embedded) {
  document.documentElement.classList.add("docserve-embedded");
} else if (new URL(location.href).searchParams.get(standaloneKey) !== "1") {
  initialize();
}

function initialize() {
  let view = "banner";
  let currentURL = documentURL(location.href);
  let browsingURL = new URL("./", currentURL);
  let directoryData, entries = [], visits = [], request, generation = 0;
  let finderLoaded = false;
  let copyURL;
  let sortMode = "modified", sortOrder = sortDefaults.modified;
  let customPaneWidth = null;
  const header = document.querySelector(".toolbar");
  const nav = header.querySelector("nav");
  const extras = [...nav.children].filter(node => node.id === "theme-toggle" || (!frame && node.id === "raw-link"));
  header.id = "document-banner";
  const brand = document.createElement("a");
  brand.className = "docserve-brand";
  brand.setAttribute("aria-label", "docserve — Go to root");
  brand.href = "/";
  brand.innerHTML = '<span aria-hidden="true">▤</span><span class="brand-name">docserve</span>';
  header.prepend(brand);
  nav.innerHTML = `<button id="directory-toggle" type="button" aria-controls="document-directory" aria-expanded="false">Directory listing</button>
    <a href="/" class="document-root">Go to root</a>
    <a id="standalone-link" target="_blank" rel="noopener" aria-label="Open standalone"><span class="standalone-label">Open standalone </span>↗</a>
    <button id="compact-view" type="button" aria-label="Compact view" title="Switch to floating controls">− <span class="compact-label">Compact view</span></button>`;
  nav.querySelector("#standalone-link").before(...extras);
  const compareLink = document.createElement("a");
  compareLink.textContent = "Compare with previous Git version";
  nav.querySelector("#standalone-link").before(compareLink);
  const bannerCopy = createCopyPathButton();
  nav.querySelector("#standalone-link").before(bannerCopy);

  const floating = document.createElement("nav");
  floating.id = "document-floating";
  floating.setAttribute("aria-label", "Compact document navigation");
  floating.hidden = true;
  floating.innerHTML = `<button id="compact-directory-toggle" type="button" aria-controls="document-directory" aria-expanded="false">Directory listing</button>
    <span id="compact-filename"></span>
    <button id="expand-banner" type="button" aria-label="Expand banner" title="Return to the banner">▤ <span class="expand-label">Expand banner</span></button>
    <a id="compact-standalone" target="_blank" rel="noopener" aria-label="Open standalone">↗</a>`;
  const compactCompare = compareLink.cloneNode(true);
  compactCompare.textContent = "⇄";
  compactCompare.setAttribute("aria-label", "Compare with previous Git version");
  compactCompare.title = "Compare with previous Git version";
  floating.querySelector("#expand-banner").before(compactCompare);
  const compactCopy = createCopyPathButton();
  floating.querySelector("#expand-banner").before(compactCopy);
  const pane = document.createElement("aside");
  pane.id = "document-directory";
  pane.setAttribute("aria-label", "Directory listing");
  pane.hidden = true;
  pane.innerHTML = `<div class="directory-top">
      <div class="directory-heading">
        <h2>Directory listing</h2>
        <div class="directory-top-actions">
          <a id="full-directory-link">Full directory listing</a>
          <a href="/" class="directory-root-link">Go to root</a>
          <button id="close-directory" type="button" aria-label="Close directory listing">×</button>
        </div>
      </div>
      <div id="navigation-tools" hidden></div>
      <div class="directory-location"><button id="directory-up" type="button" aria-label="Parent directory">↑</button><span id="directory-path"></span></div>
      <div class="directory-controls">
        <input id="directory-filter" type="search" aria-label="Filter this directory" placeholder="Filter this directory…">
        <div class="directory-sort" role="group" aria-label="Sort directory entries">
          <button type="button" data-sort="title" aria-pressed="false">Title</button>
          <button type="button" data-sort="created" aria-pressed="false">Created</button>
          <button type="button" data-sort="modified" aria-pressed="true" data-order="desc">Modified</button>
        </div>
      </div>
    </div>
    <div class="directory-scroll">
      <p id="directory-status" role="status" aria-live="polite"></p>
      <ul id="directory-entries" aria-label="Directory entries"></ul>
      <section class="directory-recent-section"><h3>Recently visited</h3><ul id="directory-recent" aria-label="Recently visited"></ul></section>
    </div>
    <div id="directory-resize-handle" role="separator" aria-orientation="vertical" aria-label="Resize directory listing" tabindex="0"></div>`;
  const backdrop = document.createElement("button");
  backdrop.id = "directory-backdrop";
  backdrop.type = "button";
  backdrop.tabIndex = -1;
  backdrop.setAttribute("aria-label", "Close directory listing");
  backdrop.hidden = true;
  const layout = document.createElement("div");
  layout.id = "document-layout";
  const reader = document.createElement("div");
  reader.id = "document-reader";
  const main = document.getElementById(frame ? "html-content" : "content");
  main.before(layout);
  reader.append(main);
  layout.append(pane, reader);
  document.body.append(floating, backdrop);

  const directoryToggle = document.getElementById("directory-toggle");
  const compactToggle = document.getElementById("compact-directory-toggle");
  const compactButton = document.getElementById("compact-view");
  const expandButton = document.getElementById("expand-banner");
  const filter = document.getElementById("directory-filter");
  const status = document.getElementById("directory-status");
  const entryList = document.getElementById("directory-entries");
  const recentList = document.getElementById("directory-recent");
  const tools = document.getElementById("navigation-tools");
  const sortButtons = [...pane.querySelectorAll(".directory-sort button[data-sort]")];
  const resizeHandle = document.getElementById("directory-resize-handle");
  const narrow = matchMedia("(max-width: 800px)");
  const isOpen = () => view === "directory" || view === "compact-directory";

  function maxPaneWidth() {
    return Math.max(minPaneWidth, window.innerWidth - minReaderWidth);
  }

  function clampPaneWidth(px) {
    return Math.round(Math.max(minPaneWidth, Math.min(px, maxPaneWidth())));
  }

  function syncResizeAttributes() {
    const max = maxPaneWidth();
    const current = customPaneWidth ?? Math.round(pane.getBoundingClientRect().width || clampPaneWidth(window.innerWidth * 0.45));
    resizeHandle.setAttribute("aria-valuemin", String(minPaneWidth));
    resizeHandle.setAttribute("aria-valuemax", String(max));
    resizeHandle.setAttribute("aria-valuenow", String(clampPaneWidth(current)));
  }

  function applyPaneWidth(px) {
    if (px === null) {
      customPaneWidth = null;
      document.documentElement.style.removeProperty("--directory-pane-width");
    } else {
      customPaneWidth = clampPaneWidth(px);
      document.documentElement.style.setProperty("--directory-pane-width", `${customPaneWidth}px`);
    }
    syncResizeAttributes();
  }

  function updateLayout() {
    const compact = view === "compact" || view === "compact-directory";
    document.body.dataset.documentView = view;
    header.hidden = compact;
    floating.hidden = !compact;
    pane.hidden = !isOpen();
    compactButton.hidden = view === "directory";
    expandButton.hidden = view === "compact-directory";
    directoryToggle.setAttribute("aria-expanded", String(view === "directory"));
    compactToggle.setAttribute("aria-expanded", String(view === "compact-directory"));
    backdrop.hidden = !isOpen() || !narrow.matches;
    reader.inert = isOpen() && narrow.matches;
    document.documentElement.style.setProperty("--document-banner-height", `${compact ? 0 : header.getBoundingClientRect().height}px`);
    if (customPaneWidth !== null) applyPaneWidth(customPaneWidth);
    else if (view === "directory") syncResizeAttributes();
  }

  function changeView(next) {
    view = next;
    updateLayout();
    if (isOpen()) {
      void loadDirectory();
      filter.focus();
      if (!finderLoaded) {
        finderLoaded = true;
        import("./navigation.js").catch(() => { finderLoaded = false; });
      }
    }
  }

  function closeDirectory() {
    const compact = view === "compact-directory";
    changeView(compact ? "compact" : "banner");
    (compact ? compactToggle : directoryToggle).focus();
  }

  function updateDocument() {
    const name = label(currentURL.pathname.split("/").filter(Boolean).pop() || "/");
    document.getElementById("filename").textContent = name;
    document.getElementById("compact-filename").textContent = name;
    const compareURL = `/__serve_html__/compare.html?${new URLSearchParams({ url: currentURL.pathname + currentURL.search })}`;
    compareLink.href = compactCompare.href = compareURL;
    const original = originalURL(currentURL);
    document.getElementById("standalone-link").href = original;
    document.getElementById("compact-standalone").href = original;
    if (copyURL !== currentURL.pathname) {
      copyURL = currentURL.pathname;
      void loadDocumentPath(copyURL);
    }
    browsingURL = new URL("./", currentURL);
    tools.dataset.scopeUrl = browsingURL.pathname;
    if (isOpen()) void loadDirectory();
  }

  async function api(endpoint, parameters, signal) {
    const response = await fetch(`/__serve_html__/api/${endpoint}?${new URLSearchParams(parameters)}`, { signal, cache: "no-store" });
    let data = null;
    try { data = await response.json(); } catch { /* Non-JSON error body from proxy or server. */ }
    if (!response.ok) throw new Error(data?.error || `Request failed (HTTP ${response.status}).`);
    if (data === null) throw new Error(`Invalid server response (HTTP ${response.status}).`);
    return data;
  }

  async function loadDocumentPath(url) {
    for (const button of [bannerCopy, compactCopy]) setCopyPath(button, "");
    try {
      const data = await api("path", { url });
      if (url === currentURL.pathname) {
        for (const button of [bannerCopy, compactCopy]) setCopyPath(button, data.server_path);
      }
    } catch { /* Keep reading available when path metadata cannot be loaded. */ }
  }

  function plainClick(event) {
    return event.button === 0 && !event.ctrlKey && !event.metaKey && !event.shiftKey && !event.altKey;
  }

  function openFile(event, value) {
    if (!plainClick(event)) return;
    let canNavigateFrame = false;
    if (frame) {
      try {
        canNavigateFrame = Boolean(frame.contentDocument && frame.contentWindow?.location);
      } catch {
        canNavigateFrame = false;
      }
    }
    const close = narrow.matches || view === "compact-directory";
    if (close && canNavigateFrame) closeDirectory();
    if (canNavigateFrame) {
      event.preventDefault();
      const url = new URL(value, location.href);
      frame.contentWindow.location.assign(/\.html?$/i.test(url.pathname) ? originalURL(url) : url);
    }
  }

  function sortEntries(items) {
    const sorted = [...items];
    if (sortMode === "title") {
      sorted.sort(compareNames);
      if (sortOrder === "desc") sorted.reverse();
      return sorted;
    }
    const field = sortMode === "created" ? "created_at" : "modified_at";
    const known = [], unknown = [];
    for (const item of sorted) {
      if (item[field]) known.push(item);
      else unknown.push(item);
    }
    known.sort((a, b) => {
      const aVal = a[field], bVal = b[field];
      if (aVal !== bVal) {
        const aMs = Date.parse(aVal), bMs = Date.parse(bVal);
        if (!Number.isNaN(aMs) && !Number.isNaN(bMs) && aMs !== bMs) {
          return (aMs < bMs ? -1 : 1) * (sortOrder === "desc" ? -1 : 1);
        }
        return (aVal < bVal ? -1 : 1) * (sortOrder === "desc" ? -1 : 1);
      }
      return compareNames(a, b);
    });
    unknown.sort(compareNames);
    return [...known, ...unknown];
  }

  function updateSortControls() {
    for (const button of sortButtons) {
      const active = button.dataset.sort === sortMode;
      button.setAttribute("aria-pressed", String(active));
      if (active) button.dataset.order = sortOrder;
      else delete button.dataset.order;
    }
  }

  function entry(item, recent = false) {
    const li = document.createElement("li");
    const link = document.createElement("a");
    link.href = item.url;
    const directory = item.kind === "directory";
    const name = recent ? item.path || "/" : item.name;
    const icon = document.createElement("span");
    icon.className = "directory-icon";
    icon.setAttribute("aria-hidden", "true");
    icon.textContent = directory ? "▱" : /\.html?$/i.test(item.url) ? "<>" : "#";
    const title = document.createElement("span");
    title.className = "directory-entry-name";
    title.textContent = name + (directory && name !== "/" ? "/" : item.symlink ? "@" : "");
    link.append(icon, title);
    if (label(new URL(item.url, location.href).pathname) === label(currentURL.pathname)) link.setAttribute("aria-current", "page");
    link.addEventListener("click", event => {
      if (directory && plainClick(event)) {
        event.preventDefault();
        browsingURL = new URL(item.url, location.href);
        void loadDirectory();
      } else {
        openFile(event, item.url);
      }
    });
    li.append(link);
    if (!recent) {
      const dateField = sortMode === "created" ? "created_at" : "modified_at";
      const dateLabel = sortMode === "created" ? "Created" : "Modified";
      const iso = item[dateField];
      const shortDate = iso ? formatLocalDate(iso, false) : null;
      if (shortDate) {
        const time = document.createElement("time");
        time.className = "directory-entry-date";
        time.dateTime = iso;
        time.title = `${dateLabel}: ${formatLocalDate(iso, true)}`;
        time.textContent = shortDate;
        li.append(time);
      } else {
        const unavailable = document.createElement("span");
        unavailable.className = "directory-entry-date is-unavailable";
        unavailable.title = `${dateLabel} date unavailable`;
        unavailable.textContent = "Unavailable";
        li.append(unavailable);
      }
    }
    if (item.server_path) li.append(createCopyPathButton(item.server_path, name));
    return li;
  }

  function renderEntries() {
    updateSortControls();
    const query = filter.value.toLocaleLowerCase();
    const filtered = entries.filter(item => item.name.toLocaleLowerCase().includes(query));
    const visible = sortEntries(filtered);
    entryList.replaceChildren(...visible.map(item => entry(item)));
    recentList.replaceChildren(...visits.slice(0, 5).map(item => entry(item, true)));
    status.textContent = visible.length ? "" : filter.value ? "No matching files." : "This directory is empty.";
  }

  async function loadDirectory() {
    request?.abort();
    request = new AbortController();
    const signal = request.signal;
    const current = ++generation;
    entryList.setAttribute("aria-busy", "true");
    status.textContent = "Loading directory…";
    try {
      const [data, history] = await Promise.all([
        api("directory", { url: browsingURL.pathname }, signal),
        api("recent", { scope_url: browsingURL.pathname }, signal).catch(error => { if (error.name === "AbortError") throw error; return { results: [] }; }),
      ]);
      if (current !== generation) return;
      directoryData = data;
      browsingURL = new URL(data.url, location.href);
      tools.dataset.scopeUrl = browsingURL.pathname;
      entries = data.entries;
      visits = history.results;
      filter.value = "";
      document.getElementById("directory-path").textContent = "/" + data.path;
      document.getElementById("directory-up").disabled = data.parent === null;
      document.getElementById("full-directory-link").href = data.url;
      renderEntries();
    } catch (error) {
      if (error.name !== "AbortError" && current === generation) {
        entries = [];
        visits = [];
        entryList.replaceChildren();
        recentList.replaceChildren();
        status.textContent = `Could not load this directory: ${error.message}`;
      }
    } finally {
      if (current === generation) entryList.setAttribute("aria-busy", "false");
    }
  }

  function keydown(event) {
    if (!isOpen() || event.defaultPrevented || document.querySelector("dialog[open]")) return;
    if (event.key === "Escape") {
      event.preventDefault();
      closeDirectory();
    } else if (event.key === "Tab" && narrow.matches) {
      const stops = [...pane.querySelectorAll('a[href], button:not(:disabled), input')].filter(node => !node.hidden && node.getClientRects().length);
      const first = stops[0], last = stops.at(-1);
      if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last?.focus(); }
      else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first?.focus(); }
    }
  }

  let dragStart = null;
  resizeHandle.addEventListener("pointerdown", event => {
    if (event.button !== 0 || view !== "directory" || narrow.matches) return;
    event.preventDefault();
    dragStart = { x: event.clientX, width: pane.getBoundingClientRect().width };
    document.body.classList.add("directory-resizing");
    resizeHandle.setPointerCapture?.(event.pointerId);
  });
  resizeHandle.addEventListener("pointermove", event => {
    if (!dragStart) return;
    applyPaneWidth(dragStart.width + (event.clientX - dragStart.x));
  });
  function stopResize(event) {
    if (!dragStart) return;
    dragStart = null;
    document.body.classList.remove("directory-resizing");
    if (event?.pointerId !== undefined) {
      try { resizeHandle.releasePointerCapture?.(event.pointerId); } catch { /* Ignore already-released pointer. */ }
    }
  }
  resizeHandle.addEventListener("pointerup", stopResize);
  resizeHandle.addEventListener("pointercancel", stopResize);
  resizeHandle.addEventListener("dblclick", () => {
    if (view === "directory" && !narrow.matches) applyPaneWidth(null);
  });
  resizeHandle.addEventListener("keydown", event => {
    if (view !== "directory" || narrow.matches) return;
    const step = event.shiftKey ? 64 : 24;
    const current = customPaneWidth ?? pane.getBoundingClientRect().width;
    if (event.key === "ArrowLeft") {
      event.preventDefault();
      applyPaneWidth(current - step);
    } else if (event.key === "ArrowRight") {
      event.preventDefault();
      applyPaneWidth(current + step);
    } else if (event.key === "Home") {
      event.preventDefault();
      applyPaneWidth(minPaneWidth);
    } else if (event.key === "End") {
      event.preventDefault();
      applyPaneWidth(maxPaneWidth());
    } else if (event.key === "Enter" || event.key === "0") {
      event.preventDefault();
      applyPaneWidth(null);
    }
  });

  for (const button of sortButtons) {
    button.addEventListener("click", () => {
      const nextMode = button.dataset.sort;
      if (nextMode === sortMode) sortOrder = sortOrder === "asc" ? "desc" : "asc";
      else {
        sortMode = nextMode;
        sortOrder = sortDefaults[nextMode];
      }
      renderEntries();
    });
  }

  directoryToggle.addEventListener("click", () => view === "directory" ? closeDirectory() : changeView("directory"));
  compactToggle.addEventListener("click", () => view === "compact-directory" ? closeDirectory() : changeView("compact-directory"));
  compactButton.addEventListener("click", () => { changeView("compact"); compactToggle.focus(); });
  expandButton.addEventListener("click", () => { changeView("banner"); compactButton.focus(); });
  document.getElementById("close-directory").addEventListener("click", closeDirectory);
  backdrop.addEventListener("click", closeDirectory);
  document.getElementById("directory-up").addEventListener("click", () => {
    if (!directoryData?.parent) return;
    browsingURL = new URL(directoryData.parent, location.href);
    void loadDirectory();
  });
  filter.addEventListener("input", renderEntries);
  document.addEventListener("keydown", keydown);
  narrow.addEventListener("change", updateLayout);
  window.addEventListener("resize", () => {
    if (view === "directory") {
      if (customPaneWidth !== null) applyPaneWidth(customPaneWidth);
      else syncResizeAttributes();
    }
  });
  new ResizeObserver(updateLayout).observe(header);

  if (frame) {
    async function synchronizeFrame() {
      let url, child;
      try {
        child = frame.contentDocument;
        url = documentURL(frame.contentWindow.location.href);
        if (!child || child.body?.hasAttribute("data-docserve-html-viewer")) return;
      } catch { return; }
      if (url.origin !== location.origin || url.pathname.startsWith("/__serve_html__/")) return;
      const changed = url.pathname !== currentURL.pathname;
      currentURL = url;
      history.replaceState(null, "", url);
      document.title = child.title || label(url.pathname.split("/").pop()) || "Directory listing";
      updateDocument();
      child.addEventListener("keydown", keydown);
      frame.contentWindow.addEventListener("hashchange", synchronizeFrame, { once: true });
      if (changed) {
        try {
          await fetch("/__serve_html__/api/visit", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ url: url.pathname }) });
          if (isOpen()) void loadDirectory();
        } catch { /* Reading still works when visit history cannot be updated. */ }
      }
    }
    frame.addEventListener("load", synchronizeFrame);
    if (location.hash) frame.src = originalURL(currentURL);
    if (frame.contentDocument?.readyState === "complete") void synchronizeFrame();
  }
  updateDocument();
  updateLayout();
}

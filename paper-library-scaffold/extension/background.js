// Background page: tracks which tabs have a detected paper, drives the
// toolbar button's enabled/disabled + badge state, and talks to the local
// capture listener (FR-9.3/9.4/9.6).
const LISTENER_URL = "http://127.0.0.1:8765/capture";

const tabPapers = new Map(); // tabId -> detection from publishers.js

function setIdle(tabId) {
  browser.browserAction.disable(tabId);
  browser.browserAction.setBadgeText({ tabId, text: "" });
  browser.browserAction.setTitle({ tabId, title: "Paper Library Capture" });
}

function setReady(tabId, paper) {
  browser.browserAction.enable(tabId);
  browser.browserAction.setBadgeText({ tabId, text: "" });
  browser.browserAction.setTitle({ tabId, title: `Capture: ${paper.title || paper.sourceUrl}` });
}

function setBadge(tabId, text, color) {
  browser.browserAction.setBadgeText({ tabId, text });
  browser.browserAction.setBadgeBackgroundColor({ tabId, color });
}

function notify(title, message) {
  browser.notifications.create({
    type: "basic",
    iconUrl: browser.runtime.getURL("icons/icon-48.png"),
    title,
    message,
  });
}

// Cross-origin fetch for supplementary files (Nature's media.springernature.com,
// Figshare, etc.) -- background scripts get real cross-origin access to any
// host declared in the manifest's permissions, unlike a content script's
// fetch(), which is bound by the article page's own CORS policy. Still uses
// credentials: "include", so it rides the browser's existing cookie jar for
// that origin rather than an independent unauthenticated identity.
async function fetchBytesAsBase64(url) {
  const resp = await fetch(url, {
    credentials: "include",
    cache: "force-cache",
    headers: { Accept: "application/pdf,application/octet-stream,*/*" },
  });
  if (!resp.ok) {
    throw new Error(`fetch failed: HTTP ${resp.status}`);
  }
  const buf = await resp.arrayBuffer();
  let binary = "";
  const bytes = new Uint8Array(buf);
  const chunkSize = 0x8000;
  for (let i = 0; i < bytes.length; i += chunkSize) {
    binary += String.fromCharCode.apply(null, bytes.subarray(i, i + chunkSize));
  }
  const contentType = (resp.headers.get("content-type") || "").split(";")[0].trim();
  return { base64: btoa(binary), contentType };
}

async function fetchSupplementaryFiles(links) {
  console.log(`[paper-library-capture] ${(links || []).length} supplementary link(s) detected:`, links);
  const saved = [];
  const failed = [];
  for (const link of links || []) {
    try {
      const fileFetch = await fetchBytesAsBase64(link.url);
      const filename = PaperLibraryPublishers.filenameFromUrl(link.url, fileFetch.contentType);
      console.log(`[paper-library-capture] SI fetch OK: ${link.url} -> "${filename}"`);
      saved.push({ filename, base64: fileFetch.base64 });
    } catch (e) {
      console.error(`[paper-library-capture] SI fetch FAILED: ${link.url} -- ${e.message}`);
      failed.push({ label: link.label, url: link.url, error: e.message });
    }
  }
  return { saved, failed };
}

// New/navigating tabs start disabled; the content script re-enables them if
// the destination page matches a supported publisher pattern.
browser.tabs.onCreated.addListener((tab) => setIdle(tab.id));
browser.tabs.onUpdated.addListener((tabId, changeInfo) => {
  if (changeInfo.status === "loading") {
    tabPapers.delete(tabId);
    setIdle(tabId);
  }
});
browser.tabs.onRemoved.addListener((tabId) => tabPapers.delete(tabId));

browser.runtime.onMessage.addListener((message, sender) => {
  if (message.type === "paper-detected" && sender.tab) {
    tabPapers.set(sender.tab.id, message.paper);
    setReady(sender.tab.id, message.paper);
  }
});

browser.browserAction.onClicked.addListener(async (tab) => {
  const paper = tabPapers.get(tab.id);
  if (!paper) return; // shouldn't happen -- button is disabled until detection

  setBadge(tab.id, "...", "#888888");

  let captureData;
  try {
    captureData = await browser.tabs.sendMessage(tab.id, { type: "do-capture" });
  } catch (e) {
    setBadge(tab.id, "!", "#cc3333");
    notify("Capture failed", `Could not read the PDF from this tab: ${e.message}`);
    return;
  }

  if (!captureData || !captureData.ok) {
    setBadge(tab.id, "!", "#cc3333");
    notify("Capture failed", (captureData && captureData.reason) || "Unknown error reading the PDF.");
    return;
  }

  // Same-origin SI files were already fetched in the content script (correct
  // Referer, no CORS issue). Cross-origin ones couldn't be -- fetched here
  // instead, which has real cross-origin access but sends the extension's
  // own Referer, so this path is only used when it has to be (see
  // content-script.js for why same-origin/cross-origin are split there).
  const csSupplementary = captureData.supplementary || [];
  const { saved: bgSaved, failed: bgFailed } = await fetchSupplementaryFiles(captureData.supplementaryLinks);
  const supplementary = [...csSupplementary.filter((f) => f.base64), ...bgSaved];
  const failedSupplementary = [...csSupplementary.filter((f) => f.error), ...bgFailed];

  let response;
  try {
    response = await fetch(LISTENER_URL, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        doi: captureData.paper.doi,
        source_url: captureData.paper.sourceUrl,
        publisher: captureData.paper.publisher,
        fallback_title: captureData.paper.title,
        pdf_base64: captureData.pdfBase64,
        supplementary,
      }),
    });
  } catch (e) {
    // Listener process isn't running (FR-9.6) -- connection never lands.
    setBadge(tab.id, "!", "#cc3333");
    notify(
      "Listener not running",
      "Start it with: python3 listener/server.py -- then click capture again."
    );
    return;
  }

  const result = await response.json().catch(() => ({ status: "failed", reason: "invalid listener response" }));

  if (result.status === "captured") {
    setBadge(tab.id, "✓", "#2e7d32");
    const parts = [result.title || paper.title || "Paper added to your library."];
    if (typeof result.supplementary_saved === "number" && result.supplementary_saved > 0) {
      parts.push(`+${result.supplementary_saved} supplementary file(s)`);
    }
    if (failedSupplementary.length > 0) {
      parts.push(`(${failedSupplementary.length} supplementary file(s) could not be fetched)`);
    }
    notify("Captured", parts.join(" "));
  } else if (result.status === "duplicate") {
    setBadge(tab.id, "=", "#1565c0");
    notify("Already in library", `This paper is already captured (${result.paper_id}).`);
  } else if (result.status === "processing-error") {
    setBadge(tab.id, "!", "#cc3333");
    notify("Processing error", result.reason || "Extraction/indexing failed after capture.");
  } else {
    setBadge(tab.id, "!", "#cc3333");
    notify("Capture failed", result.reason || "Could not identify or store this paper.");
  }
});

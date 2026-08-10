// Runs only on the four publisher article-page patterns declared in
// manifest.json's content_scripts.matches -- i.e. only after the human has
// actually navigated to one of these pages (FR-9.1: never triggered from a
// bare DOI/URL they haven't viewed).
(function () {
  function readMetaTags() {
    const tags = {};
    document.querySelectorAll("meta[name^='citation_']").forEach((el) => {
      const name = el.getAttribute("name");
      const content = el.getAttribute("content");
      // First occurrence wins (some pages repeat citation_author etc.;
      // we only care about the single-valued fields anyway).
      if (name && content && !(name in tags)) {
        tags[name] = content;
      }
    });
    return tags;
  }

  function readLinks() {
    return Array.from(document.querySelectorAll("a[href]")).map((a) => ({
      text: a.textContent || "",
      href: a.href,
    }));
  }

  function detectCurrentPaper() {
    return window.PaperLibraryPublishers.detectPaper(window.location.href, readMetaTags(), readLinks());
  }

  function detectAndReport() {
    const paper = detectCurrentPaper();
    if (paper) {
      browser.runtime.sendMessage({ type: "paper-detected", paper });
    }
  }

  // Fetch bytes for a URL already surfaced by the *already loaded* document
  // (the main PDF, or a supplementary file linked from the page). Prefers
  // the browser's HTTP cache and sends the page's own credentials/cookies,
  // so this reuses whatever session the user already authenticated with
  // rather than making an independent unauthenticated request (FR-9.4/9.7).
  //
  // Known limitation (documented in requirements §6): for publishers that
  // render the PDF inline via PDF.js from a blob: URL, a same-URL re-request
  // like this may not hit a warm cache entry and could re-fetch over the
  // network. That's still within the user's own authenticated session and
  // still a single human-triggered request, consistent with FR-10.2 -- but
  // it means "bytes already in the tab" is approximated, not guaranteed, in
  // this first cut.
  async function fetchBytesAsBase64(url) {
    // fetch()'s default headers look more bot-like than a real link click's
    // (no Accept for a document/binary response) -- some publisher download
    // endpoints sit behind bot-detection that keys off this. Sec-Fetch-* are
    // browser-controlled and can't be spoofed from JS, but Accept can.
    //
    // referrer is set explicitly because a content script's fetch runs in an
    // isolated world and doesn't necessarily inherit the page's Referer.
    // Wiley's /action/downloadSupplement and Science's /doi/suppl/ are
    // classic anti-hotlinking endpoints -- both 403 for us while the main
    // PDF on the same origin succeeds, which is exactly the shape of a
    // Referer check.
    const resp = await fetch(url, {
      credentials: "include",
      cache: "force-cache",
      referrer: window.location.href,
      referrerPolicy: "unsafe-url",
      headers: { Accept: "application/pdf,application/octet-stream,*/*" },
    });
    if (!resp.ok) {
      const detail = resp.redirected ? ` (redirected to ${resp.url})` : "";
      const ctype = resp.headers.get("content-type") || "unknown";
      throw new Error(`fetch failed: HTTP ${resp.status}${detail}, content-type=${ctype}`);
    }
    const buf = await resp.arrayBuffer();
    let binary = "";
    const bytes = new Uint8Array(buf);
    const chunkSize = 0x8000;
    for (let i = 0; i < bytes.length; i += chunkSize) {
      binary += String.fromCharCode.apply(null, bytes.subarray(i, i + chunkSize));
    }
    const contentType = (resp.headers.get("content-type") || "").split(";")[0].trim();
    return { base64: btoa(binary), bytes, contentType };
  }

  // Firefox runs content scripts with the extension's own principal, so even
  // a same-origin fetch() is treated as cross-origin and carries an
  // `Origin: moz-extension://<uuid>` header. Confirmed live: Science's SI
  // endpoint 403s that request while the byte-identical fetch from the
  // page's own context returns 200 -- every variant, including with no
  // credentials, which rules out session/Referer as the factor.
  //
  // Calling the page's own fetch through Xray vision (wrappedJSObject) makes
  // the request indistinguishable from one the page itself issued. Bytes come
  // back via a data: URL because only plain strings cross the Xray boundary
  // cleanly -- marshalling an ArrayBuffer/TypedArray across it is fragile.
  async function pageContextFetchBase64(url) {
    if (typeof cloneInto !== "function" || typeof exportFunction !== "function") {
      throw new Error("Xray helpers unavailable (non-Firefox?)");
    }
    const pageWindow = window.wrappedJSObject;
    if (!pageWindow || typeof pageWindow.fetch !== "function") {
      throw new Error("page context unavailable");
    }

    const resp = await pageWindow.fetch(url, cloneInto({ credentials: "include" }, window));
    if (!resp.ok) {
      throw new Error(`page-context fetch failed: HTTP ${resp.status}`);
    }
    const contentType = (resp.headers.get("content-type") || "").split(";")[0].trim();
    const blob = await resp.blob();

    const dataUrl = await new Promise((resolve, reject) => {
      const reader = new pageWindow.FileReader();
      reader.onload = exportFunction(function () {
        resolve(String(reader.result));
      }, window);
      reader.onerror = exportFunction(function () {
        reject(new Error("FileReader failed reading the fetched blob"));
      }, window);
      reader.readAsDataURL(blob);
    });

    const comma = dataUrl.indexOf(",");
    if (comma < 0) {
      throw new Error("unexpected data URL shape from FileReader");
    }
    return { base64: dataUrl.slice(comma + 1), contentType };
  }

  function looksLikePdf(bytes) {
    // "%PDF-" magic bytes. A paywall/interstitial redirect served instead
    // of the real file shows up here as an HTML page, not a PDF -- catching
    // it client-side gives a clear, fast failure instead of silently
    // uploading and indexing garbage.
    return (
      bytes.length > 4 &&
      bytes[0] === 0x25 &&
      bytes[1] === 0x50 &&
      bytes[2] === 0x44 &&
      bytes[3] === 0x46
    );
  }

  browser.runtime.onMessage.addListener((message) => {
    if (message.type !== "do-capture") return undefined;

    const paper = detectCurrentPaper();
    if (!paper) {
      return Promise.resolve({ ok: false, reason: "no longer on a detected paper page" });
    }

    return (async () => {
      let pdfFetch;
      try {
        pdfFetch = await fetchBytesAsBase64(paper.pdfUrl);
      } catch (e) {
        return { ok: false, reason: `could not read the PDF from this tab: ${e.message}` };
      }
      if (!looksLikePdf(pdfFetch.bytes)) {
        return {
          ok: false,
          reason:
            "the document at the PDF URL doesn't look like a real PDF -- likely a paywall/login " +
            "interstitial rather than the article itself. Make sure you're actually viewing the " +
            "full PDF (not just the abstract) before capturing.",
        };
      }

      // Split by origin, because the two cases fail in opposite directions:
      //
      // - Same-origin SI links (Science's /doi/suppl/, Wiley's
      //   /action/downloadSupplement) must be fetched from *this* tab with
      //   the page's own principal -- see pageContextFetchBase64. Fetching
      //   them from the background script, or with the content script's own
      //   extension principal, gets a 403.
      // - Genuinely cross-origin links (Nature's media.springernature.com,
      //   ACS's Figshare datasets) can't be read from here at all: the
      //   page's CORS policy governs, and those CDNs don't grant it. Those
      //   go to the background script, which has real cross-origin access
      //   via the manifest's host permissions.
      console.log(
        `[paper-library-capture] detected ${paper.supplementary.length} supplementary link(s) on this page:`,
        paper.supplementary
      );

      const supplementary = [];
      const crossOriginLinks = [];
      for (const link of paper.supplementary) {
        let sameOrigin = false;
        try {
          sameOrigin = new URL(link.url).origin === window.location.origin;
        } catch (e) {
          // malformed URL -- let the background script's fetch fail on it normally
        }
        console.log(
          `[paper-library-capture] ${link.url} -> ${sameOrigin ? "same-origin, fetching here" : "cross-origin, handing to background"}`
        );
        if (!sameOrigin) {
          crossOriginLinks.push(link);
          continue;
        }
        // Page-context first (see pageContextFetchBase64 -- publisher SI
        // endpoints reject the extension-principal request), falling back to
        // the plain content-script fetch if the Xray path is unavailable.
        let fileFetch = null;
        let pageContextError = null;
        try {
          fileFetch = await pageContextFetchBase64(link.url);
          console.log(`[paper-library-capture] SI fetch OK via page context: ${link.url}`);
        } catch (e) {
          pageContextError = e.message;
          console.warn(`[paper-library-capture] page-context SI fetch failed (${e.message}), trying direct fetch`);
          try {
            fileFetch = await fetchBytesAsBase64(link.url);
            console.log(`[paper-library-capture] SI fetch OK via direct fetch: ${link.url}`);
          } catch (e2) {
            console.error(
              `[paper-library-capture] SI fetch FAILED both ways: ${link.url} -- ` +
                `page-context: ${pageContextError} | direct: ${e2.message}`
            );
            supplementary.push({
              filename: link.label,
              url: link.url,
              error: `page-context: ${pageContextError}; direct: ${e2.message}`,
            });
            continue;
          }
        }

        const filename = window.PaperLibraryPublishers.filenameFromUrl(link.url, fileFetch.contentType);
        console.log(`[paper-library-capture] SI saved as "${filename}"`);
        supplementary.push({ filename, base64: fileFetch.base64 });
      }

      return {
        ok: true,
        paper,
        pdfBase64: pdfFetch.base64,
        supplementary,
        supplementaryLinks: crossOriginLinks,
      };
    })();
  });

  detectAndReport();
})();

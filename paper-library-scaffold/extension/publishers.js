// Pure detection/URL-construction logic, shared between the content script
// (via a plain <script> include, no bundler) and the Node unit tests in
// test/publishers.test.js.
//
// Deliberately has no DOM/browser API dependency: callers pass in the page
// URL and a plain {name: content} map of <meta> tags they've already read
// from `document`, so this same code runs unmodified in either environment.
(function (root, factory) {
  if (typeof module !== "undefined" && module.exports) {
    module.exports = factory();
  } else {
    root.PaperLibraryPublishers = factory();
  }
})(typeof self !== "undefined" ? self : this, function () {
  function normalizeDoi(doi) {
    if (!doi) return null;
    return doi.trim().replace(/^https?:\/\/(dx\.)?doi\.org\//i, "");
  }

  // DOI from an Atypon-style /doi/... URL path (Wiley, Science, ACS all run
  // on this platform pattern): /doi/10.xxxx/yyyy, /doi/pdf/10.xxxx/yyyy,
  // /doi/full/10.xxxx/yyyy, /doi/abs/10.xxxx/yyyy all carry the same DOI.
  function doiFromAtyponPath(pathname) {
    const m = pathname.match(/\/doi\/(?:pdf\/|epdf\/|full\/|abs\/)?(10\.\d{4,9}\/\S+)$/);
    return m ? decodeURIComponent(m[1]) : null;
  }

  function atyponPdfUrl(href) {
    return href.replace(/\/doi\/(?!pdf\/|epdf\/)/, "/doi/pdf/");
  }

  // Wiley specifically: confirmed live (network tab, real Angewandte capture)
  // that the actual downloadable-file endpoint is /doi/pdfdirect/<doi>, not
  // /doi/pdf/<doi> -- the latter (which citation_pdf_url also points to)
  // just opens Wiley's in-page PDF.js viewer rather than returning bytes.
  // "pdf" here is the same generic Atypon path Science/ACS use and hasn't
  // been shown to need this -- keeping it Wiley-only rather than changing
  // atyponPdfUrl for everyone off one publisher's behavior.
  function wileyPdfDirectUrl(href) {
    return href.replace(/\/doi\/(?:pdf\/|epdf\/|full\/|abs\/|pdfdirect\/)?/, "/doi/pdfdirect/");
  }

  // ?download=true is what actually triggers a file response instead of the
  // viewer, on top of the pdfdirect path.
  function withDownloadParam(href) {
    if (/[?&]download=/.test(href)) return href;
    return href + (href.includes("?") ? "&" : "?") + "download=true";
  }

  // Does this look like an actual article page (not the homepage, a search
  // results list, etc.)? citation_doi/citation_pdf_url are near-universal on
  // real article pages across these platforms, so they're a reliable signal
  // even when a publisher's URL shape doesn't match what we assumed.
  function hasArticleMetaSignal(metaTags) {
    return Boolean(metaTags.citation_doi || metaTags.citation_pdf_url);
  }

  const RULES = [
    {
      name: "wiley",
      // onlinelibrary.wiley.com hosts Angewandte Chemie / Wiley-VCH under
      // the same /doi/ path scheme as other Wiley journals.
      matches: (url, metaTags) =>
        /(^|\.)onlinelibrary\.wiley\.com$/.test(url.hostname) &&
        (/^\/doi\//.test(url.pathname) || hasArticleMetaSignal(metaTags)),
      doiFromUrl: (url) => doiFromAtyponPath(url.pathname),
      // wileyPdfDirectUrl rewrites *either* starting point -- the citation_pdf_url
      // meta tag (which points at the broken /doi/pdf/ path) or the plain
      // article URL -- to the confirmed-working /doi/pdfdirect/ path.
      pdfUrl: (url, metaTags) => withDownloadParam(wileyPdfDirectUrl(metaTags.citation_pdf_url || url.href)),
    },
    {
      name: "science",
      matches: (url, metaTags) =>
        /(^|\.)science\.org$/.test(url.hostname) &&
        (/^\/doi\//.test(url.pathname) || hasArticleMetaSignal(metaTags)),
      doiFromUrl: (url) => doiFromAtyponPath(url.pathname),
      pdfUrl: (url, metaTags) => metaTags.citation_pdf_url || atyponPdfUrl(url.href),
    },
    {
      name: "nature",
      matches: (url) => /(^|\.)nature\.com$/.test(url.hostname) && /^\/articles\//.test(url.pathname),
      doiFromUrl: () => null, // Nature article URLs carry an internal id, not the DOI
      pdfUrl: (url, metaTags) =>
        metaTags.citation_pdf_url || url.href.replace(/\/articles\/([^/?#]+).*/, "/articles/$1.pdf"),
    },
    {
      name: "acs",
      // Whole domain, not just /doi/* -- real ACS article URLs don't
      // reliably carry a /doi/ prefix, so accept either that path shape OR
      // the citation meta tags (present on every real article page) rather
      // than requiring the path.
      matches: (url, metaTags) =>
        /(^|\.)pubs\.acs\.org$/.test(url.hostname) &&
        (/^\/doi\//.test(url.pathname) || hasArticleMetaSignal(metaTags)),
      doiFromUrl: (url) => doiFromAtyponPath(url.pathname),
      pdfUrl: (url, metaTags) => metaTags.citation_pdf_url || atyponPdfUrl(url.href),
    },
  ];

  function matchPublisher(urlString, metaTags) {
    let url;
    try {
      url = new URL(urlString);
    } catch (e) {
      return null;
    }
    metaTags = metaTags || {};
    const rule = RULES.find((r) => r.matches(url, metaTags));
    return rule ? { rule, url } : null;
  }

  // Real downloadable files (SI PDFs, datasets, videos) vs. same-page TOC
  // anchors: verified against a live Nature article (24 links containing
  // "supplementary", only 4 are actual files -- the rest are #fragment jumps
  // to the same page). A recognizable file extension in the href catches
  // Nature/Science-shaped links, but is NOT sufficient on its own -- see
  // KNOWN_SI_HOST_PATTERNS below for confirmed counterexamples.
  const SUPPLEMENTARY_FILE_EXT_RE = /\.(pdf|docx?|xlsx?|csv|zip|txt|mp4|mov|avi|pptx?)(\?.*)?$/i;

  // Confirmed-live counterexamples where the extension check misses a real
  // file: ACS's SI download is /article-supplement/<id>/pdf/<name>/ -- "pdf"
  // is a path *segment*, not a suffix, no trailing extension at all. Its
  // Figshare-hosted datasets (ndownloader.figstatic.com/files/<id>) have no
  // extension anywhere in the URL -- Figshare serves by opaque numeric id.
  // Wiley's downloadSupplement endpoint is a well-known convention but has
  // NOT been confirmed against a live SI link (the one test article had no
  // SI at all) -- flag if it still doesn't work once you hit a Wiley paper
  // that has supplementary files.
  const KNOWN_SI_HOST_PATTERNS = [
    /pubs\.acs\.org\/.*\/article-supplement\//i, // ACS
    /\.figshare\.com\//i, // Figshare-hosted datasets (linked from ACS, others)
    /figstatic\.com\//i, // Figshare's download-proxy domain
    /\/doi\/suppl\/.*\/suppl_file\//i, // Science/AAAS (also extension-matched, kept as a safety net)
    /onlinelibrary\.wiley\.com\/action\/downloadSupplement/i, // Wiley -- unconfirmed, see above
  ];

  function looksLikeSupplementaryFile(href) {
    if (SUPPLEMENTARY_FILE_EXT_RE.test(href.pathname)) return true;
    return KNOWN_SI_HOST_PATTERNS.some((re) => re.test(href.href));
  }

  // links: array of {text, href} already read from the live document by the
  // content script. mainPdfUrl is excluded so the primary document isn't
  // double-counted as a "supplementary" file.
  function findSupplementaryLinks(links, mainPdfUrl) {
    if (!Array.isArray(links)) return [];
    const seen = new Set();
    const results = [];
    for (const link of links) {
      if (!link || !link.href) continue;
      let href;
      try {
        href = new URL(link.href);
      } catch (e) {
        continue;
      }
      if (!looksLikeSupplementaryFile(href)) continue;
      if (mainPdfUrl && href.href === mainPdfUrl) continue;
      if (seen.has(href.href)) continue;
      seen.add(href.href);
      results.push({
        label: (link.text || "").trim().slice(0, 200) || href.pathname.split("/").pop(),
        url: href.href,
      });
    }
    return results;
  }

  const EXT_BY_CONTENT_TYPE = {
    "application/pdf": ".pdf",
    "application/zip": ".zip",
    "application/msword": ".doc",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": ".docx",
    "application/vnd.ms-excel": ".xls",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": ".xlsx",
    "text/csv": ".csv",
    "text/plain": ".txt",
    "video/mp4": ".mp4",
  };

  // Real SI links aren't always a clean /path/to/file.ext. Confirmed live:
  // - ACS's endpoint (.../article-supplement/<id>/pdf/<name>/) ends in a
  //   trailing slash with no extension anywhere -- falls through to the
  //   path-segment logic below.
  // - Wiley's endpoint (onlinelibrary.wiley.com/action/downloadSupplement
  //   ?doi=...&file=anie...-sup-0001-misc_information.pdf) carries the real
  //   filename in a `file=` query param -- the path itself is just
  //   "downloadSupplement" and would be useless as a filename. Checked first.
  function filenameFromUrl(urlString, contentType) {
    let parsed;
    try {
      parsed = new URL(urlString);
    } catch (e) {
      parsed = null;
    }

    if (parsed) {
      for (const key of ["file", "filename", "fileName"]) {
        const val = parsed.searchParams.get(key);
        if (val && /\.[a-zA-Z0-9]{1,5}$/.test(val)) {
          return decodeURIComponent(val);
        }
      }
    }

    const pathname = parsed ? parsed.pathname : "";
    const segments = pathname.split("/").filter(Boolean);
    let name = segments.length ? decodeURIComponent(segments[segments.length - 1]) : "";
    if (!name) name = "supplementary-file";
    if (!/\.[a-zA-Z0-9]{1,5}$/.test(name) && EXT_BY_CONTENT_TYPE[contentType]) {
      name += EXT_BY_CONTENT_TYPE[contentType];
    }
    return name;
  }

  // metaTags: plain object of <meta name="..." content="..."> pairs, and
  // links: array of {text, href} from every <a> on the page -- both already
  // read from the live document by the content script.
  function detectPaper(urlString, metaTags, links) {
    metaTags = metaTags || {};
    const matched = matchPublisher(urlString, metaTags);
    if (!matched) return null;
    const { rule, url } = matched;

    const doi = normalizeDoi(metaTags.citation_doi) || rule.doiFromUrl(url);
    const pdfUrl = rule.pdfUrl(url, metaTags);

    return {
      publisher: rule.name,
      doi: doi || null,
      arxivId: metaTags.citation_arxiv_id || null,
      title: metaTags.citation_title || null,
      pdfUrl,
      sourceUrl: urlString,
      supplementary: findSupplementaryLinks(links, pdfUrl),
    };
  }

  return { detectPaper, matchPublisher, normalizeDoi, findSupplementaryLinks, filenameFromUrl, RULES };
});

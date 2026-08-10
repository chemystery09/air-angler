// Plain Node test, no framework: `node extension/test/publishers.test.js`
const assert = require("assert");
const { detectPaper, matchPublisher, findSupplementaryLinks, filenameFromUrl } = require("../publishers.js");

let passed = 0;
function check(name, fn) {
  try {
    fn();
    passed++;
    console.log(`ok - ${name}`);
  } catch (e) {
    console.error(`FAIL - ${name}`);
    console.error(`  ${e.message}`);
    process.exitCode = 1;
  }
}

// --- Wiley: the ONE ground-truth case, from the actual working download
// link the user copied out of their Network tab for the real Angewandte
// page that was failing (10.1002/anie.202503680). Everything else below is
// this same transform applied to other starting shapes. ---
check("wiley: matches the confirmed-working real download link exactly", () => {
  const url = "https://onlinelibrary.wiley.com/doi/10.1002/anie.202503680";
  const meta = {
    citation_doi: "10.1002/anie.202503680",
    citation_title: "Angewandte Chemie Novit – Elevating Top-Tier Chemistry Research",
    citation_pdf_url: "https://onlinelibrary.wiley.com/doi/pdf/10.1002/anie.202503680",
  };
  const r = detectPaper(url, meta);
  assert.strictEqual(r.doi, "10.1002/anie.202503680");
  assert.strictEqual(
    r.pdfUrl,
    "https://onlinelibrary.wiley.com/doi/pdfdirect/10.1002/anie.202503680?download=true"
  );
});

// citation_pdf_url points at the broken /doi/pdf/ path -- must be rewritten
// to /doi/pdfdirect/, not used as-is.
check("wiley: citation_pdf_url's /doi/pdf/ path gets rewritten to /doi/pdfdirect/", () => {
  const url = "https://onlinelibrary.wiley.com/doi/10.1002/anie.202012345";
  const meta = {
    citation_doi: "10.1002/anie.202012345",
    citation_pdf_url: "https://onlinelibrary.wiley.com/doi/pdf/10.1002/anie.202012345",
    citation_title: "A Wiley Paper Title",
  };
  const r = detectPaper(url, meta);
  assert.strictEqual(r.publisher, "wiley");
  assert.strictEqual(r.doi, "10.1002/anie.202012345");
  assert.strictEqual(
    r.pdfUrl,
    "https://onlinelibrary.wiley.com/doi/pdfdirect/10.1002/anie.202012345?download=true"
  );
  assert.strictEqual(r.title, "A Wiley Paper Title");
});

// --- Wiley without meta tags at all: falls back to URL-derived DOI + constructed PDF URL ---
check("wiley: falls back to URL-derived DOI when no meta tags present", () => {
  const url = "https://onlinelibrary.wiley.com/doi/10.1002/anie.202012345";
  const r = detectPaper(url, {});
  assert.strictEqual(r.doi, "10.1002/anie.202012345");
  assert.strictEqual(
    r.pdfUrl,
    "https://onlinelibrary.wiley.com/doi/pdfdirect/10.1002/anie.202012345?download=true"
  );
});

// --- Wiley already on the /doi/pdf/ URL (user opened the PDF tab directly) ---
check("wiley: /doi/pdf/ tab URL is rewritten to /doi/pdfdirect/, gets ?download=true", () => {
  const url = "https://onlinelibrary.wiley.com/doi/pdf/10.1002/anie.202012345";
  const r = detectPaper(url, {});
  assert.strictEqual(
    r.pdfUrl,
    "https://onlinelibrary.wiley.com/doi/pdfdirect/10.1002/anie.202012345?download=true"
  );
});

// --- Already on the correct pdfdirect URL: left as-is (idempotent), not double-prefixed ---
check("wiley: /doi/pdfdirect/ URL is left alone, not double-prefixed", () => {
  const url = "https://onlinelibrary.wiley.com/doi/pdfdirect/10.1002/anie.202012345?download=true";
  const r = detectPaper(url, {});
  assert.strictEqual(
    r.pdfUrl,
    "https://onlinelibrary.wiley.com/doi/pdfdirect/10.1002/anie.202012345?download=true"
  );
});

// --- Science / AAAS ---
check("science: detects DOI + constructs PDF url on science.org", () => {
  const url = "https://www.science.org/doi/10.1126/science.abc1234";
  const meta = { citation_doi: "10.1126/science.abc1234" };
  const r = detectPaper(url, meta);
  assert.strictEqual(r.publisher, "science");
  assert.strictEqual(r.doi, "10.1126/science.abc1234");
  assert.strictEqual(r.pdfUrl, "https://www.science.org/doi/pdf/10.1126/science.abc1234");
});

// --- Nature / Springer Nature ---
check("nature: uses citation_pdf_url when present (real AlphaFold-shaped example)", () => {
  const url = "https://www.nature.com/articles/s41586-021-03819-2";
  const meta = {
    citation_doi: "10.1038/s41586-021-03819-2",
    citation_pdf_url: "https://www.nature.com/articles/s41586-021-03819-2.pdf",
    citation_title: "Highly accurate protein structure prediction with AlphaFold",
  };
  const r = detectPaper(url, meta);
  assert.strictEqual(r.publisher, "nature");
  assert.strictEqual(r.doi, "10.1038/s41586-021-03819-2");
  assert.strictEqual(r.pdfUrl, "https://www.nature.com/articles/s41586-021-03819-2.pdf");
});

check("nature: constructs PDF url from article id when meta tag missing", () => {
  const url = "https://www.nature.com/articles/s41586-021-03819-2";
  const r = detectPaper(url, {});
  assert.strictEqual(r.pdfUrl, "https://www.nature.com/articles/s41586-021-03819-2.pdf");
  assert.strictEqual(r.doi, null); // no URL-embedded DOI on Nature, and no meta tag here
});

// --- ACS ---
check("acs: detects DOI + constructs PDF url on pubs.acs.org (/doi/ path)", () => {
  const url = "https://pubs.acs.org/doi/10.1021/jacs.1c01234";
  const r = detectPaper(url, {});
  assert.strictEqual(r.publisher, "acs");
  assert.strictEqual(r.doi, "10.1021/jacs.1c01234");
  assert.strictEqual(r.pdfUrl, "https://pubs.acs.org/doi/pdf/10.1021/jacs.1c01234");
});

check("acs: detects via citation meta tags on a non-/doi/ URL shape (reported broken)", () => {
  // Real ACS article URLs don't reliably carry a /doi/ path prefix -- this
  // is the case the domain-wide match (vs. the old /doi/*-only pattern) is
  // meant to cover.
  const url = "https://pubs.acs.org/action/showFullText?doi=10.1021%2Fjacs.1c01234";
  const meta = {
    citation_doi: "10.1021/jacs.1c01234",
    citation_pdf_url: "https://pubs.acs.org/doi/pdf/10.1021/jacs.1c01234",
  };
  const r = detectPaper(url, meta);
  assert.strictEqual(r.publisher, "acs");
  assert.strictEqual(r.doi, "10.1021/jacs.1c01234");
  assert.strictEqual(r.pdfUrl, "https://pubs.acs.org/doi/pdf/10.1021/jacs.1c01234");
});

check("acs: still inert on non-article pages with no meta signal (e.g. homepage)", () => {
  assert.strictEqual(detectPaper("https://pubs.acs.org/", {}), null);
});

// --- Supplementary-file detection, against a real Nature article's <a> tags
// (fetched live: 24 links contain "supplementary" in text/href, only 4 are
// actual downloadable files -- the rest are #fragment jumps to the TOC) ---
check("findSupplementaryLinks: filters TOC fragment links, keeps only real files", () => {
  const mainPdfUrl = "https://www.nature.com/articles/s41586-021-03819-2.pdf";
  const links = [
    { text: "Supplementary Methods 1.15", href: "https://www.nature.com/articles/s41586-021-03819-2#MOESM1" },
    { text: "Supplementary Methods", href: "https://www.nature.com/articles/s41586-021-03819-2#MOESM1" },
    { text: "Supplementary Information", href: "https://www.nature.com/articles/s41586-021-03819-2#MOESM1" },
    {
      text: "Supplementary Information (download PDF )",
      href: "https://media.springernature.com/original/springer-static/esm/art%3A10.1038%2Fs41586-021-03819-2/MediaObjects/41586_2021_3819_MOESM1_ESM.pdf",
    },
    {
      text: "Supplementary Video 1 (download MP4 )",
      href: "https://media.springernature.com/original/springer-static/esm/art%3A10.1038%2Fs41586-021-03819-2/MediaObjects/41586_2021_3819_MOESM3_ESM.mp4",
    },
    {
      text: "Supplementary Video 2 (download MP4 )",
      href: "https://media.springernature.com/original/springer-static/esm/art%3A10.1038%2Fs41586-021-03819-2/MediaObjects/41586_2021_3819_MOESM4_ESM.mp4",
    },
    {
      text: "Supplementary Video 3 (download MP4 )",
      href: "https://media.springernature.com/original/springer-static/esm/art%3A10.1038%2Fs41586-021-03819-2/MediaObjects/41586_2021_3819_MOESM5_ESM.mp4",
    },
    // Main article PDF itself must not be double-counted as "supplementary".
    { text: "Download PDF", href: mainPdfUrl },
    // Unrelated in-page nav link, no file extension.
    { text: "References", href: "https://www.nature.com/articles/s41586-021-03819-2#Bib1" },
  ];

  const result = findSupplementaryLinks(links, mainPdfUrl);
  assert.strictEqual(result.length, 4);
  assert.ok(result.every((f) => /\.(pdf|mp4)$/i.test(new URL(f.url).pathname)));
  assert.ok(!result.some((f) => f.url === mainPdfUrl));
});

// --- Real ACS article <a> tags (fetched live from the JACS nitrogen-fixation
// paper). The SI link (repeated ~20x for each inline figure/table reference)
// has NO file extension -- "pdf" is a path segment, not a suffix -- and
// there's a separate Figshare-hosted dataset link with no extension at all.
// Also present: ~10 "Download to Slide" per-figure PNG export buttons on an
// unrelated CDN domain, which must NOT be swept up as "supplementary". ---
check("findSupplementaryLinks: real ACS page -- extensionless SI + Figshare link, no false positives", () => {
  const siUrl = "https://pubs.acs.org/jacsat/article-supplement/3735326/pdf/ja4c15514_si_001/";
  const figshareUrl = "https://ndownloader.figstatic.com/files/51613736";
  const links = [
    { text: "Supporting Information", href: "https://pubs.acs.org/jacsat/article/147/3/2756/3735326/Catalyst-Free-Nitrogen-Fixation-by-Microdroplets#supplementary-data" },
    { text: "Supporting Information", href: "javascript:;" },
    {
      text: "Download to Slide",
      href: "https://acs.silverchair-cdn.com/DownloadFile/DownloadImage.aspx?image=https://acs.silverchair-cdn.com/acs/content_public/journal/jacsat/147/3/10.1021_jacs.4c15514/3/ja4c15514_0001.png?Expires=1789009183&Signature=abc",
    },
    { text: "Figure S1", href: siUrl },
    { text: "Figure S2", href: siUrl },
    { text: "Figure S3", href: siUrl },
    { text: "Table S1", href: siUrl },
    { text: "https://pubs.acs.org/doi/10.1021/jacs.4c15514", href: "https://pubs.acs.org/doi/10.1021/jacs.4c15514?goto=supporting-info" },
    { text: "PDF", href: siUrl },
    { text: "Download", href: figshareUrl },
    { text: "sifile1", href: siUrl },
  ];

  const result = findSupplementaryLinks(links, "https://pubs.acs.org/doi/pdf/10.1021/jacs.4c15514");
  const urls = result.map((f) => f.url).sort();
  assert.deepStrictEqual(urls, [figshareUrl, siUrl].sort());
  assert.ok(!result.some((f) => /DownloadImage\.aspx/.test(f.url)), "figure-slide export buttons must be excluded");
});

// --- Real Science article <a> tags. suppl_file/*.pdf already matches the
// extension check; this pins the real link and confirms the main-PDF
// dedupe (two separate "Download PDF" hrefs for the same document) works. ---
check("findSupplementaryLinks: real Science page", () => {
  const mainPdfUrl = "https://www.science.org/doi/pdf/10.1126/science.adv2362?download=true";
  const links = [
    { text: "Supplementary Materials", href: "https://www.science.org/doi/10.1126/science.adv2362#supplementary-materials" },
    { text: "Download", href: "https://www.science.org/doi/suppl/10.1126/science.adv2362/suppl_file/science.adv2362_sm.pdf" },
    { text: "Downloads", href: "https://www.science.org/doi/10.1126/science.adv2362#" },
    { text: "Download PDF", href: mainPdfUrl },
    { text: "Download PDF", href: "https://www.science.org/doi/pdf/10.1126/science.adv2362" },
  ];

  const result = findSupplementaryLinks(links, mainPdfUrl);
  assert.strictEqual(result.length, 1);
  assert.strictEqual(result[0].url, "https://www.science.org/doi/suppl/10.1126/science.adv2362/suppl_file/science.adv2362_sm.pdf");
});

// --- Real Nature Chemistry article <a> tags (fetched live, second sample --
// includes XLSX source-data files and citation-needed.springer.com links not
// in the original AlphaFold sample). Confirms detection finds all 6 real
// files even though this capture failed live -- proving the bug was the
// cross-origin fetch, not detection. ---
check("findSupplementaryLinks: real Nature Chemistry page, second live sample", () => {
  const mainPdfUrl = "https://www.nature.com/articles/s41557-026-02109-6.pdf";
  const esmBase =
    "https://media.springernature.com/original/springer-static/esm/art%3A10.1038%2Fs41557-026-02109-6/MediaObjects/41557_2026_2109_";
  const links = [
    { text: "Download PDF", href: mainPdfUrl },
    { text: "Download PDF", href: mainPdfUrl },
    { text: "Supplementary Information", href: "https://www.nature.com/articles/s41557-026-02109-6#MOESM1" },
    {
      text: "Download references",
      href: "https://citation-needed.springer.com/v2/references/10.1038/s41557-026-02109-6?format=refman&flavour=references",
    },
    { text: "Supplementary Information (download PDF )", href: esmBase + "MOESM1_ESM.pdf" },
    { text: "Source Data Extended Data Fig. 1 (download XLSX )", href: esmBase + "MOESM2_ESM.xlsx" },
    { text: "Source Extended Data Fig. 3 (download XLSX )", href: esmBase + "MOESM3_ESM.xlsx" },
    { text: "Source Data Extended Data Fig. 4 (download XLSX )", href: esmBase + "MOESM4_ESM.xlsx" },
    { text: "Source Data Fig. 2 (download XLSX )", href: esmBase + "MOESM5_ESM.xlsx" },
    { text: "Source Data Fig. 3 (download XLSX )", href: esmBase + "MOESM6_ESM.xlsx" },
    { text: "Source Data Fig. 4 (download XLSX )", href: esmBase + "MOESM7_ESM.xlsx" },
    { text: "Source Data Fig. 5 (download XLSX )", href: esmBase + "MOESM8_ESM.xlsx" },
    {
      text: "Download citation",
      href: "https://citation-needed.springer.com/v2/references/10.1038/s41557-026-02109-6?format=refman&flavour=citation",
    },
    { text: "Download PDF", href: mainPdfUrl },
    { text: "Supplementary information", href: "https://www.nature.com/articles/s41557-026-02109-6#Sec15" },
  ];

  const result = findSupplementaryLinks(links, mainPdfUrl);
  assert.strictEqual(result.length, 8);
  assert.ok(result.every((f) => /\.(pdf|xlsx)$/i.test(new URL(f.url).pathname)));
  assert.ok(!result.some((f) => f.url === mainPdfUrl));
  assert.ok(!result.some((f) => f.url.includes("citation-needed.springer.com")));
});

check("findSupplementaryLinks: dedupes repeated hrefs and handles empty input", () => {
  const href = "https://media.springernature.com/.../MOESM1_ESM.pdf";
  const result = findSupplementaryLinks(
    [
      { text: "a", href },
      { text: "b", href },
    ],
    null
  );
  assert.strictEqual(result.length, 1);
  assert.deepStrictEqual(findSupplementaryLinks([], "https://x/y.pdf"), []);
  assert.deepStrictEqual(findSupplementaryLinks(undefined, null), []);
});

// --- non-matching pages: extension must stay inert (FR-9.1) ---
check("unsupported domain returns null (extension icon must stay disabled)", () => {
  assert.strictEqual(detectPaper("https://www.google.com/search?q=paper", {}), null);
  assert.strictEqual(matchPublisher("https://arxiv.org/abs/1706.03762"), null);
});

check("publisher domain but non-article path returns null", () => {
  assert.strictEqual(detectPaper("https://onlinelibrary.wiley.com/", {}), null);
  assert.strictEqual(detectPaper("https://www.nature.com/", {}), null);
});

// --- filenameFromUrl: real ACS trailing-slash SI URL, no extension anywhere ---
check("filenameFromUrl: trailing-slash URL falls back through path segments, guesses ext from content-type", () => {
  const url = "https://pubs.acs.org/jacsat/article-supplement/3735326/pdf/ja4c15514_si_001/";
  assert.strictEqual(filenameFromUrl(url, "application/pdf"), "ja4c15514_si_001.pdf");
});

// --- filenameFromUrl: real Wiley downloadSupplement URL -- filename lives in
// the `file=` query param, NOT the path (path is just "downloadSupplement") ---
check("filenameFromUrl: Wiley's real query-param filename is used, not the useless path segment", () => {
  const url =
    "https://onlinelibrary.wiley.com/action/downloadSupplement?doi=10.1002%2Fanie.202218016&file=anie202218016-sup-0001-misc_information.pdf";
  assert.strictEqual(filenameFromUrl(url, "application/pdf"), "anie202218016-sup-0001-misc_information.pdf");
});

// --- findSupplementaryLinks: real Wiley SI link is matched by
// KNOWN_SI_HOST_PATTERNS (path-extension check alone would miss it, since
// "downloadSupplement" has no extension) ---
check("findSupplementaryLinks: real Wiley downloadSupplement link is detected", () => {
  const wileySiUrl =
    "https://onlinelibrary.wiley.com/action/downloadSupplement?doi=10.1002%2Fanie.202218016&file=anie202218016-sup-0001-misc_information.pdf";
  const links = [
    { text: "Download PDF", href: "https://onlinelibrary.wiley.com/doi/pdfdirect/10.1002/anie.202218016?download=true" },
    { text: "Supporting Information", href: wileySiUrl },
  ];
  const result = findSupplementaryLinks(
    links,
    "https://onlinelibrary.wiley.com/doi/pdfdirect/10.1002/anie.202218016?download=true"
  );
  assert.strictEqual(result.length, 1);
  assert.strictEqual(result[0].url, wileySiUrl);
});

check("filenameFromUrl: normal URL with extension already present is untouched", () => {
  const url = "https://www.science.org/doi/suppl/10.1126/science.adv2362/suppl_file/science.adv2362_sm.pdf";
  assert.strictEqual(filenameFromUrl(url, "application/pdf"), "science.adv2362_sm.pdf");
});

check("filenameFromUrl: Figshare opaque numeric id, no extension, no useful content-type mapping", () => {
  const url = "https://ndownloader.figstatic.com/files/51613736";
  assert.strictEqual(filenameFromUrl(url, "application/octet-stream"), "51613736");
});

check("filenameFromUrl: bare-domain URL and unknown content-type both fall back sanely", () => {
  assert.strictEqual(filenameFromUrl("https://example.com/", null), "supplementary-file");
  assert.strictEqual(filenameFromUrl("not a url at all", "application/pdf"), "supplementary-file.pdf");
});

console.log(`\n${passed} passed`);
if (process.exitCode) {
  console.error("SOME TESTS FAILED");
} else {
  console.log("ALL TESTS PASSED");
}

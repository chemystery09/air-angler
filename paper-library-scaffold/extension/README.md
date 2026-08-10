# Paper Library Capture (Firefox extension)

One-click capture for the paper already open in the current tab, per
`paper-library-requirements.md` §3.9/§3.10.

## What's here

- `manifest.json` — Manifest V2 WebExtension, passes `web-ext lint` clean.
- `publishers.js` — pure DOI/PDF-URL detection logic for the four v1
  publisher platforms (Wiley, Science/AAAS, Nature, ACS). No DOM/browser API
  dependency, so it's unit-tested directly under Node (`test/publishers.test.js`).
- `content-script.js` — runs only on the four matched article-page URL
  patterns; reads `citation_*` meta tags, reports detection to the
  background page, and (on click) fetches the main PDF plus any
  *same-origin* supplementary files (see below for why the split matters).
- `background.js` — tracks per-tab detection state, drives the toolbar
  button's enabled/disabled state and badge feedback, fetches *cross-origin*
  supplementary files, and POSTs the captured bytes to the local listener at
  `http://127.0.0.1:8765/capture`.
- `icons/` — placeholder toolbar icons.

### Supplementary files: same-origin vs. cross-origin fetch, and why both matter

Two failure modes here, found and fixed in sequence against real pages —
worth understanding both since a naive fix for one reintroduces the other:

1. **Cross-origin SI CDNs** (Nature's `media.springernature.com`, ACS's
   Figshare-hosted `ndownloader.figstatic.com`): a content script's
   `fetch()` is bound by the *page's* CORS policy, and neither CDN grants
   it cross-origin reads, so those fetches silently failed (detection found
   the files correctly, they just never made it past the fetch). Fix:
   background scripts get real cross-origin access to any host declared in
   `permissions`, so these are fetched from `background.js` instead.
2. **Same-origin SI endpoints that reject the extension principal**
   (Science's `/doi/suppl/.../suppl_file/`, Wiley's
   `/action/downloadSupplement`): these 403 for *any* fetch issued by the
   extension -- from the background script, and also from the content
   script's own `fetch()`. Firefox runs content scripts with the
   extension's principal, so even a same-origin request carries an
   `Origin: moz-extension://<uuid>` header and these endpoints reject it.

   This was pinned down by running the same URL five ways from the page's
   own DevTools console (plain / explicit Referer / Accept header / no
   force-cache / **no credentials at all**): all five returned 200, while
   the content script got 403 on the identical URL in the same tab and
   session. Since the no-credentials variant also succeeded, session,
   cookies, and Referer are all ruled out -- the only remaining difference
   is which principal issues the request. Worth remembering as the
   diagnostic for this class of bug: **compare page-context vs.
   content-script fetch before theorizing about headers.**

   Fix: `pageContextFetchBase64` in `content-script.js` calls the *page's*
   own `fetch` through Firefox's Xray vision (`window.wrappedJSObject`), so
   the request is indistinguishable from one the page itself issued. Bytes
   come back as a `data:` URL via the page's `FileReader`, because only
   plain strings cross the Xray boundary reliably -- marshalling an
   ArrayBuffer/TypedArray across it is fragile. Falls back to the plain
   content-script fetch if the Xray helpers aren't available.

Net design: `content-script.js` handles same-origin supplementary links
(page-principal fetch, falling back to a direct one); anything cross-origin
goes to `background.js`, the only place that needs elevated cross-origin
permissions. Both log every link and every fetch outcome -- the content
script to the **page's** console, the background script to its own
(`about:debugging` → Inspect). Check both before assuming a future
publisher's SI failure is one of the bugs above.

## Automated test coverage

```bash
node extension/test/publishers.test.js   # DOI/PDF-URL detection, 15 cases across all 4 publishers
npx web-ext lint --source-dir=extension  # manifest/schema validation
```

Both pass clean as of this writing. There is no Firefox instance in this
sandbox (Wiley/Science/ACS all block the sandbox's automated browser via
Cloudflare or similar), so all of the URL-construction logic in this section
was fixed against **real bugs reported from an actual Firefox session**, not
guessed — see `test/publishers.test.js` for the exact failing
cases (ACS's real non-`/doi/`-shaped article URL, Wiley's `pdfdirect` vs.
`pdf` distinction) each fix was written against. The local listener side of
the round trip has also been verified for real, both via curl and via live
captures from Firefox (see `../listener/`).

What's still unverified by anything automated: toolbar button enable/disable
timing and cross-script messaging, since those only exist at runtime in a
real browser.

## Manual test procedure (do this before trusting it in daily use)

1. Start the listener: `python3 listener/server.py` (from the repo root).
2. In Firefox, go to `about:debugging#/runtime/this-firefox`.
3. Click **Load Temporary Add-on…** and select `extension/manifest.json`.
4. Visit an article page on one of the four supported platforms (e.g. a
   Nature article at `nature.com/articles/...`). The toolbar icon should
   go from disabled/grey to enabled — that's `content-script.js` detecting
   the page and messaging the background script.
5. Click the toolbar icon. Expect one of: a green "✓" badge + a
   "Captured" notification, a blue "=" badge if it's already in the
   library, or a red "!" badge with a notification explaining what failed.
6. Check `library/papers/` for the new paper directory, `source.pdf`,
   `extracted.md`, and `figures/`.
7. Stop the listener, click capture again on a fresh page — you should get
   the "listener not running" notification within a couple seconds, not a
   hang (FR-9.6/NFR-7).

Temporary add-ons are unloaded when Firefox closes; reload via
`about:debugging` each session, or package it properly once it's stable.

## Known publisher quirks (confirmed against real pages)

`content-script.js` fetches the PDF via `fetch(pdfUrl, {credentials:
"include", cache: "force-cache"})` against a URL derived from the article
page, riding the page's session cookies rather than making an independent
request. What that URL needs to be is publisher-specific and not always
what it looks like:

- **Wiley** (`onlinelibrary.wiley.com`): the on-page "PDF" button opens an
  in-page PDF.js viewer, not a direct file download, and both the
  `citation_pdf_url` meta tag and the naive `/doi/` → `/doi/pdf/` URL
  transform point at that *same viewer page* (confirmed: capturing it saved
  the article's HTML, not a PDF). The actual downloadable-file endpoint,
  found via the Network tab on a real Angewandte Chemie article, is
  `/doi/pdfdirect/<doi>?download=true` — see `wileyPdfDirectUrl` in
  `publishers.js`. Every ACS/Science page tested so far has *not* shown this
  problem, so the rewrite is Wiley-only rather than applied to the shared
  Atypon URL helper.
- **ACS** (`pubs.acs.org`): real article URLs don't reliably carry a `/doi/`
  path prefix (one real example: `/jacsat/article/147/3/2756/...`), so
  detection is gated on the `citation_doi`/`citation_pdf_url` meta tags
  rather than the URL shape.

If a fifth publisher (or a Wiley/ACS page shaped differently than the ones
above) fails the same way — `source.pdf` turns out to be HTML when you
check `file library/papers/<id>/source.pdf` — the fix is the same
diagnostic: find the real file URL via DevTools' Network tab (filter for
`content-type: application/pdf`), not the on-page link href.

### Supplementary-info detection

`findSupplementaryLinks` in `publishers.js` originally matched only links
whose URL *path* ended in a known file extension (`.pdf`, `.zip`, etc.) —
this correctly filters Nature's TOC anchors from its real download links,
but undercounts on other platforms, confirmed against real pages:

- **ACS**: the real SI endpoint is
  `/article-supplement/<id>/pdf/<name>/` — note the trailing slash, "pdf" is
  a path *segment*, not a suffix, so there's no extension anywhere in the
  URL. Matched via `KNOWN_SI_HOST_PATTERNS` instead.
- **Figshare** (`ndownloader.figstatic.com`, linked from some ACS pages for
  datasets): no extension anywhere in the URL at all — Figshare serves by
  opaque numeric id and only reveals the real filename/type via the
  response's `Content-Type` header at fetch time. Matched by hostname.
- **Wiley** (`onlinelibrary.wiley.com/action/downloadSupplement?doi=...&file=...`):
  confirmed against a real Angewandte Chemie SI link. Matched by path via
  `KNOWN_SI_HOST_PATTERNS` same as ACS/Figshare -- but the filename needs
  its own fix (see below), since the URL *path* here is just
  `/action/downloadSupplement`, useless as a filename.
- **Science** (`science.org/doi/suppl/.../suppl_file/*.pdf`): already
  extension-matched, confirmed against a real link, no special-casing needed.
- **Nature**: unchanged from the original `media.springernature.com` +
  extension-match case (see the Nature test above) -- confirmed working,
  same "Supplementary Information" link pattern.

Filenames for URLs with no usable path-derived name (ACS's trailing slash,
Wiley's query-param-only filename) are handled by `filenameFromUrl`:

1. Check query params (`file`, `filename`, `fileName`) for a value that
   already looks like a real filename (has an extension) -- this is what
   Wiley's `?file=anie...-sup-0001-misc_information.pdf` needs, since the
   path alone doesn't carry it.
2. Otherwise fall back through path segments (dropping empty ones from a
   trailing slash, ACS's case).
3. If the resulting name still has no extension, guess one from the
   fetched response's `Content-Type` header.

All four publishers' SI detection has now been confirmed against at least
one real link each.

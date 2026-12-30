# SLMAP — everything that needs to be done

This is the full work breakdown, in dependency order. It is deliberately
exhaustive: every known defect, every unbuilt feature, every operational task
that stands between this repository and a map a Sierra Leonean journalist can
publish from.

Paths are relative to the repository root.

**Legend** — ⛔ blocker · ⚠️ correctness risk · 🔧 engineering · 📄 documentation
· 🌍 operations · 🤝 partnership

**Status** — ✅ done · ◐ partly done, with what remains stated in the note

---

## Where the project actually stands

Verified by execution on 2026-09-16, not by reading the code; test counts and
the boundary rows updated 2026-11-25. The counts are out of date the week they
are written: CI prints today's.

| Check | Result |
|---|---|
| `npm run typecheck` | ✅ clean |
| `npm run dev` | ✅ renders a live map |
| `npm run lint` | ✅ clean, zero disables |
| `npm test` | ✅ 153 passing, 2 expected failures |
| `npm run build` | ✅ clean |
| `ruff check .` | ✅ clean |
| `pytest` | ✅ 138 passing, 5 expected failures |
| `python3 pipeline/boundaries/check_vintage.py` | ✅ provinces and districts current; chiefdoms blocked, and correctly declared |
| `python3 pipeline/publish.py --dry-run` | ✅ reports 0 ready, 6 pending |
| CI | ✅ `.github/workflows/ci.yml`, three jobs |
| `.gitignore` | ✅ exists |
| Data layers on the site | **4 of 6**: where water has been seen, under water in the rains, low ground and vegetation health. In the repository all six are `pending`; see 2.2 |

Phase 0 is complete. The honest summary is otherwise unchanged: the *shell* is
built and the *documentation* is unusually good. Four layers now go all the way
from their source to the reader's screen, by way of GitHub Pages; the
architecture still has not been tested by a single end-to-end run against real
object storage, and no layer has been checked on the ground. Phase 1 is
mostly done: OCHA COD-AB is in `data/`, provinces and districts are the 2017
structure, and per-district numbers are unblocked. Chiefdoms are not — COD-AB
carries the 149 pre-2017 chiefdoms, not the 190 — and that level stays blocked
until a source with all 190 exists.

---

## Phase 0 — Make it build, make it safe ✅ DONE

Nothing else matters until this phase is green. These are small, bounded, and
every one of them is blocking.

**All twelve are done.** The descriptions below are kept as written, because
the reasoning is the record; each heading carries what was actually done and
where it departed from the plan.

### 0.1 ⛔ Fix the `renderMarkdown` infinite loop ✅

> **Done.** The paragraph branch now takes its first line unconditionally — by
> elimination it is a paragraph line — and tests the block-start regex only on
> continuation lines, which both guarantees progress and keeps the wrapped
> paragraph in one `<p>`. Headings widened to six hashes.

**File:** `apps/web/src/lib/markdown.ts`

`next build` dies with `FATAL ERROR: Ineffective mark-compacts near heap limit`
while prerendering `/methods/admin-boundaries`. It is not a memory-tuning
problem — raising `--max-old-space-size` to 6GB fails at the identical
~2,035MB, because the allocation is unbounded.

The paragraph branch is the cause:

```js
if (line.trim()) {
  const buf: string[] = [];
  while (i < lines.length && lines[i].trim() && !/^[#>|`]|^[-*]\s|^\d+\.\s/.test(lines[i])) {
    buf.push(lines[i]);
    i++;
  }
  out.push(`<p>${inline(buf.join(" "))}</p>`);
  continue;            // <-- i was never incremented
}
```

A line can be non-blank (so it enters the branch) yet match the inner
exclusion regex (so the inner loop runs zero times). `i` never advances, the
`continue` re-enters the same branch, and the loop pushes empty `<p></p>`
strings until the heap is exhausted.

The trigger in this repo is `docs/methods/admin-boundaries.md:7`, which begins
with a single backtick:

```
`pipeline/boundaries/fetch_admin.py` pulls geoBoundaries gbOpen SLE, and what
```

`^[#>|`]` excludes it from the paragraph loop, and the fenced-code branch only
catches triple backticks, so nothing consumes the line.

**Fix** — guarantee forward progress:

```js
if (buf.length === 0) {           // nothing consumed; emit the line verbatim
  out.push(`<p>${inline(lines[i])}</p>`);
  i++;
  continue;
}
```

Other lines that fall through the same gap and will trigger it again: a heading
of five or more hashes, `#heading` with no space, and any paragraph line
starting with `|`, `>` or a single backtick.

**Done when:** `npm run build` completes; a regression test renders every file
in `docs/methods/` under a timeout (task 0.9).

### 0.2 ⛔ Add `.gitignore` — it does not exist ✅

> **Done.** Plus `*-key.json`, `.env*`, `*.pem` and `credentials.json`.
> `data/*.geojson` is deliberately still tracked: it is the join key and must
> be reviewable in a diff. **Push protection still has to be switched on in the
> repository settings — that part is not code and is not done.**

**File:** `.gitignore` (create)

`pipeline/README.md` states: *"`.gitignore` already covers
`*-service-account.json` and `gee-key.json`."* **There is no `.gitignore` in
this repository.** A contributor who follows the Earth Engine setup
instructions and runs `git add -A` will commit a Google Cloud service-account
private key.

This is the highest-severity item in the document and takes two minutes.

Minimum contents:

```gitignore
# secrets — see pipeline/README.md
*-service-account.json
gee-key.json
.env
.env.local

# python
.venv/
__pycache__/
*.pyc

# node
node_modules/
.next/
out/

# pipeline outputs — geodata never goes in git
pipeline/out/
*.tif
*.pmtiles
```

Also enable **GitHub secret scanning with push protection** on the repository
(free for public repos), so this is enforced rather than merely documented.

**Done when:** the file exists, `git status` is clean after a pipeline run, and
push protection is on.

### 0.3 ⛔ Add CI — `.github/` does not exist ✅

> **Done.** Three jobs, actions pinned to SHAs resolved from upstream. The
> boundary count assertion departs from the wording here — see the note under
> 1.2.

**Files:** `.github/workflows/ci.yml` (create)

`README.md`, `docs/architecture.md` and `docs/methods/admin-boundaries.md` all
refer to `.github/workflows/`. The directory has never existed. Nothing is
checked on any commit.

CI must, at minimum:

- `npm ci && npx tsc --noEmit && npm run lint && npm run build` in `apps/web`
- `ruff check` and `pytest` over `pipeline/`
- **assert the boundary counts are 5 / 16 / 190 and fail the build if not** —
  `docs/methods/admin-boundaries.md` explicitly requires this be a machine
  check, not a human one
- assert every `config.py` threshold cited in `docs/methods/` matches the value
  in the doc (task 0.9)
- validate `data/manifest.json` against a JSON Schema (task 0.10)

Pin `actions/checkout`, `setup-node` and `setup-python` to commit SHAs, not
tags.

### 0.4 ⚠️ `publish.py` never uploads anything ✅

> **Done.** `main()` walks `pipeline/out/`, matches by filename, uploads, and
> takes the returned URL as the manifest's. It also uploads `manifest.json`
> itself, without which `/api/manifest` has nothing to fetch. Promotion to
> `ready` is gated on a citation, a finished methods page, and correct
> boundaries for per-unit layers.

**File:** `pipeline/publish.py`

`upload()` is fully implemented — boto3, correct content types, sensible
`Cache-Control` — and **is never called**. `main()` stamps the manifest, prints
a summary and exits. There is no code path in the repository that puts a byte
into object storage.

The architecture's central claim — pipeline writes to R2, app reads the
manifest — has therefore never executed end to end.

Wire `main()` to walk `pipeline/out/`, upload each artefact, and write the
returned URL into the corresponding layer's `url` field before the manifest is
written. Bump `updated`, and set `status: "ready"` only on a successful upload.

**Done when:** a dry run lists what it would upload; a real run uploads, and
the manifest's `url` fields are populated from the upload results rather than
hand-edited.

### 0.5 🔧 `next.config.mjs` caches a route that does not exist ✅

> **Done.** Built the route, which was the better option. It fetches the
> published manifest, validates it, and falls back to the committed copy —
> saying which it used. `Explorer` fetches it on mount; components read it from
> a context rather than importing the JSON.

**File:** `apps/web/next.config.mjs`

The `headers()` block sets `Cache-Control` for `source: "/api/manifest"`. There
is no `/api/manifest` route — the only route is `/api/og`. The header is
inert.

Decide which is intended:

- If the app should serve the manifest over HTTP (so the pipeline can update
  layers without redeploying the app), **build `/api/manifest`**. This is the
  better architecture and is what `docs/architecture.md` describes when it says
  the app "fetches it at build time (ISR) and revalidates hourly."
- If the manifest stays a build-time import, delete the header block.

Right now it is neither: `lib/manifest.ts` imports the JSON statically, which
means **every pipeline run requires a Vercel redeploy to surface new data.**
That contradicts the decoupling the whole design rests on. Prefer building the
route.

### 0.6 🔧 Resolve the naming and the double nesting ✅

> **Done.** Flattened, and `slmap` is now the machine-readable name (package,
> bucket, citation) with **Salone Watch** kept as the wordmark. Parsed by a
> computer: `slmap`. Read by a person: Salone Watch.

Three separate identities are in play:

| Identity | Where |
|---|---|
| `SLMAP` | repo name, root directory |
| `salone-watch` | `apps/web/package.json`, `CITATION.cff`, `config.py` R2 bucket default |
| `Salone Watch` | UI wordmark, `lib/i18n.ts`, OG card |

And the project sits at `SLMAP/SLMAP/`, so every path is doubled.

Pick one name and flatten the nesting. This is a mechanical change and gets
more expensive every week it waits — it touches `package.json`, `CITATION.cff`,
`i18n.ts`, the R2 bucket name, and the `process.cwd()/../../docs/methods` path
in `app/methods/[slug]/page.tsx`. Do it before there are deploy URLs, a DOI, or
external links to break.

### 0.7 🔧 Environment variables are undocumented ✅

> **Done.** `apps/web/.env.example` and `pipeline/.env.example`, each saying
> what happens when the variable is unset.

**Files:** `apps/web/.env.example`, `pipeline/.env.example` (create)

Referenced across the code, documented nowhere:

| Variable | Used by | Purpose |
|---|---|---|
| `NEXT_PUBLIC_SITE_URL` | `app/layout.tsx`, `lib/url-state.ts` | OG `metadataBase`, share URLs |
| `NEXT_PUBLIC_CDN_BASE` | `lib/manifest.ts` | overrides manifest `cdn` |
| `NEXT_PUBLIC_BASEMAP_URL` | `next.config.mjs`, `lib/manifest.ts` | the background map, when it is not in `public/` |
| `R2_BUCKET`, `R2_ENDPOINT`, `CDN_BASE` | `pipeline/config.py` | object storage |
| `GEE_PROJECT` | `pipeline/config.py` | Earth Engine |
| `GCS_STAGING_BUCKET` | `pipeline/config.py` | Earth Engine export staging (GCS), added with 3.2 |
| `GEE_SERVICE_ACCOUNT_KEY` | Actions only | EE auth in CI |

### 0.8 🔧 `npm run lint` has no configuration ✅

> **Done.** Both `exhaustive-deps` disables became real fixes rather than
> better-worded suppressions: `Explorer` reads `window.location.search` so its
> empty dependency array is honest, and `MapView` routes `onMove` through a ref
> so `moveend` calls today's callback instead of the one from mount. The linter
> also found dead code.

`package.json` defines `"lint": "next lint"` with no `eslint.config.mjs` and no
eslint dependency. The code contains `// eslint-disable-next-line` comments
that currently suppress nothing. Add flat-config ESLint with
`eslint-config-next`, and fix or justify each existing disable — three of them
sit on `react-hooks/exhaustive-deps` in `Explorer.tsx` and `MapView.tsx`, which
is where stale-closure bugs live.

### 0.9 🔧 No tests exist ✅

> **Done.** 69 Vitest and 47 pytest. Found and fixed two bugs: `?lng=` put the
> reader at 0°N 0°E, and two methods pages promised to record their parameters
> and did not.

Start small and cover what has already broken:

**Web (Vitest):**
- `renderMarkdown` against every file in `docs/methods/`, under a timeout — the
  regression test for 0.1
- `parseView` / `serialiseView` round-trip, including malformed query strings
- `searchPlaces` ranking and empty input
- manifest schema validation and the `schemaVersion` mismatch path

**Pipeline (pytest):**
- boundary count assertions
- **a test asserting every threshold in `config.py` appears with the same value
  in its methods doc.** `config.py` says divergence "is how a dataset quietly
  becomes a lie" — make that a machine check.

### 0.10 ⚠️ `manifest.ts` throws at module load ✅

> **Done.** `manifest.ts` returns problems as data and the app shows a banner;
> `data/manifest.schema.json` is validated by CI, by `publish.py` before it
> writes, and by the app before it trusts a fetched manifest.

**File:** `apps/web/src/lib/manifest.ts`

A `schemaVersion` mismatch throws at import time, which means it crashes the
*build*, not a request. Refusing bad data is right; the blast radius is wrong.
Validate the manifest in CI against a JSON Schema (`data/manifest.schema.json`,
to be written) so a mismatch fails the pipeline where it is legible, and
degrade to a visible in-app banner at runtime.

### 0.11 📄 `CITATION.cff` has a placeholder repository URL ✅

> **Done.** Real URL and a version. `date-released` and the DOI wait on 8.1.

`repository-code: "https://github.com/REPLACE-ME/salone-watch"`. Set the real
URL. Add `version`, `date-released` and the Zenodo DOI once task 8.1 mints one.

### 0.12 📄 No `LICENSE` at the repository root ✅

> **Done.** Both licence files are at the root.

`LICENSE` and `LICENSE-DATA` are in `SLMAP/`, so GitHub's licence detection
does not see them. Move or duplicate to the root.

---

## Phase 1 — Boundaries: the join key

⛔ **Everything that produces a per-unit number is blocked on this phase.**

### 1.1 ⛔ Replace geoBoundaries with OCHA COD-AB ◐

> **Landed for provinces and districts; chiefdoms blocked.** The ITOS feature
> service the fetcher was written for no longer answers, so `fetch_admin.py`
> now reads COD-AB from HDX — still stdlib-only, from the GeoJSON bundle,
> recorded by SHA-256 in `data/boundaries-provenance.json`, with `--from-file` for
> a machine with no route to HDX. COD-AB v02 (reviewed 30 October 2025) has the
> 2017 provinces and districts, **5 and 16**. Its third level is **not** the 190
> chiefdoms: it is 167 units — the 149 pre-2017 chiefdoms re-parented into the
> 2017 districts, plus city and Western Area units. Decided 2026-11-25: land
> provinces and districts, and land chiefdoms **blocked**, per level, with the
> reason in the manifest. The blocked state follows the count, so the day
> COD-AB carries 190 a re-run unblocks it. COD-AB spells Falaba "Fabala"; that
> is corrected by p-code, with the source spelling kept. Licence is CC BY-IGO,
> recorded in `LICENSE-DATA`. **Remaining:** a source with all 190 chiefdoms
> (10.8). A second review hardened the landing: duplicate level ids fail the
> gate, an undeclared mismatch blocks every level in Python as it does in the
> app, a short or malformed chiefdom file is refused rather than landed blocked,
> rings collapsed to zero area are caught, and a changed source file is
> reported. **On 18 December 2026 HDX replaced the file** with a release that
> has the same 5 and 16 but a new p-code for every unit, and 209 units at the
> third level. It passed every check above and would have broken every link and
> join, so the fetcher now refuses a file that drops p-codes already in `data/`
> unless told `--accept-new-pcodes`. **Not adopted, and a decision to take:**
> `docs/methods/admin-boundaries.md` says what it changes, what is unclear
> about it and what adopting it takes.

**Files:** `pipeline/boundaries/fetch_admin.py`, `data/sle-adm{1,2,3}.geojson`

The shipped files are the pre-2017 structure. Confirmed by counting features:

| Level | In repo | Sierra Leone has | Missing |
|---|---|---|---|
| ADM1 Province | 4 | 5 | North West Province |
| ADM2 District | 14 | 16 | Falaba, Karene |
| ADM3 Chiefdom | 165 | 190 | 25 chiefdoms |

Falaba was split from Koinadugu and Karene from Bombali in the 2017
reorganisation, which also created North West Province.

Why this outranks almost everything else: a boundary error is **silent**. Every
polygon renders, every statistic computes, and the map looks correct. A
"worst-affected district" ranking would be wrong in a way no reader could
detect, two districts of real people would report under their former parents,
and the dataset would not reconcile with Stats SL or NDMA figures — which means
no Sierra Leonean institution could use it.

Switch to **OCHA Common Operational Datasets (COD-AB)** on HDX: maintained
against the current structure, and already the reference set for NDMA and the
UN clusters, so the join to official data works by construction.

**Do not** hand-patch by splitting existing polygons. Falaba's and Karene's
boundaries are legally defined; approximating them produces a file that looks
authoritative and is not.

### 1.2 ⛔ Make the count assertion a CI gate ◐

> **Done, with a deliberate departure.** `pipeline/boundaries/check_vintage.py`
> runs in CI. It does not flatly assert 5/16/190, because that would leave the
> build red from now until 1.1 lands and a permanently red build is one nobody
> reads. It fails when the manifest's counts disagree with the files on disk,
> when the counts are the wrong vintage and the manifest does *not* declare
> itself blocked, or when it declares itself blocked without saying why. Wrong
> counts, honestly declared, pass with a warning in the job summary. That is
> the thing this task is actually for: no one can publish *around* it.
> `publish.py` enforces the other half by refusing to promote any per-unit
> layer while the manifest is blocked, and `test_boundaries.py` marks the
> 5/16/190 assertion strict-xfail, so the day COD-AB lands the build fails
> until the obsolete marker is removed. **Since COD-AB landed** the gate is
> per level: each level carries its own `status` and `blocker`, a per-unit
> layer declares its `adminLevel`, and `publish.py` holds it only if that level
> is blocked — or if it does not say which level while any is. The strict-xfail
> now covers chiefdoms alone.

Already present as a runtime check in `fetch_admin.py` (exit code 2). Promote
it to CI so no one can publish around it.

### 1.3 ⚠️ `places.ts` districts are also pre-2017 ✅

> **Done, with 2.5.** The seed list is gone. The district of every place is
> worked out in the pipeline from the committed boundaries and kept as a
> p-code, so there is no name to mismatch. The build refuses to write a
> gazetteer in which a district has no town, and `apps/web/tests/places.test.ts`
> checks that Falaba and Karene reach the page.

**File:** `apps/web/src/lib/places.ts`

The 27 seed places predate the reorganisation in coverage: **not one of them
falls in Falaba, Karene or North West Province**, so the two newest districts
are unsearchable. `district` is also a free-text string that is never joined to
the boundary data, so nothing detects a mismatch. Re-derive both from COD-AB
alongside 1.1, and add a test asserting every `district` value exists in the
ADM2 file.

### 1.4 🔧 Publish admin boundaries as PMTiles
Convert COD-AB to vector PMTiles with `tippecanoe`, upload, and fill
`manifest.admin.url` (currently `sle-admin.pmtiles`, which does not exist).

### 1.5 🔧 Clear the manifest blocker ✅

> **Done.** Automated rather than manual: `fetch_admin.py --write-manifest`
> updates the counts, source, vintage and status, and removes the blocker, as
> part of landing the data. Clearing a blocker should not be a step someone has
> to remember afterwards. It ran on 2026-11-25: provinces and districts `ok`,
> chiefdoms set `blocked` with their reason — setting a blocker is part of
> landing the data too.

Update `manifest.admin`: `count` to match `expected`, `status` to `ok`, remove
`blocker`, set `source` and `vintage` to the COD-AB values.

---

## Phase 2 — The shell: basemap, boundaries, search

Per `docs/architecture.md`: *"Basemap + admin boundaries + search. Proves the
shell."* Most of this is built; it needs real data underneath it.

### 2.1 🔧 Build a Sierra Leone basemap ✅

> **Done.** The demo bucket below was taken away, and for as long as the site
> depended on it readers had a grey rectangle for a map.
> `pipeline/basemap/cut_basemap.py` now cuts Sierra Leone out of the map of the
> world that Protomaps makes from OpenStreetMap every day: 113,779 tiles to zoom
> 15, 97 MB, in some ten seconds, with nothing but Python. Those are the tiles
> planetiler would have drawn, so there was no need to draw them again. The
> Pages workflow does this before every build and serves the file with the site,
> and when no build can be had it carries over the copy that the site has. The
> style in `lib/basemap.ts` is written for what goes on top of it: pale land,
> grey water, the names people find their way by, and no borders but the
> government's. **Known gap:** OpenStreetMap is uneven. Freetown has its
> houses one by one, but of the 8,640 villages and hamlets in
> `data/places-osm.json`, 3,864 had no house drawn within 500 metres on
> 22 December 2026. So nothing may be counted from this map, people least of
> all (Phase 5), and `/about` tells readers that a place that looks empty may
> well be lived in.

`basemapUrl()` falls back to `https://demo-bucket.protomaps.com/v4.pmtiles` —
a **whole-planet demo bucket with no availability guarantee**, fine for first
boot, unacceptable in production. Extract Sierra Leone from an OSM planet
extract with `planetiler`, producing a PMTiles file of roughly 50–150MB, and
publish it.

### 2.2 🌍 Stand up Cloudflare R2

> **Not blocking any more.** Until there is a bucket the Pages workflow makes the
> layers and serves them with the site: `pipeline/site_layers.py`, and
> `docs/hosting.md`, "The data layers". There is room for about 600 MB more. A
> flood layer that is drawn again every month, with its downloads, is what will
> need the bucket.

Create the bucket, attach a custom domain so egress stays zero-rated, and
configure CORS to permit **HTTP range requests** — PMTiles is unusable without
them. Replace the `https://data.example.org` placeholder in
`data/manifest.json` and `config.py`. Set a spend cap the same day.

### 2.3 🔧 Point the app at the real basemap ✅

> **Done.** The app takes `NEXT_PUBLIC_BASEMAP_URL` when that is set, then the
> file that `npm run basemap` puts in `public/`, then the published one, once
> the CDN in the manifest is real (2.2). There is no fallback to anybody else's
> server any more. With no background the map draws the districts and the towns
> by itself, and the console says how to get one.

Set `NEXT_PUBLIC_BASEMAP_URL`, keep the demo fallback for local development
only, and log a visible warning when the fallback is in use.

### 2.4 🔧 Make admin boundaries interactive ✅

> **Done.** Level switcher (none / province / district / chiefdom), hover via
> feature state, and a click-through readout carrying the unit's name, level
> and p-code. Both level and selected unit are URL state. Reads published
> PMTiles with `promoteId: "pcode"` when they exist, and until 1.4 falls back to
> `/api/outlines/<level>.json`: the committed boundaries as TopoJSON, 85 KB
> compressed for the districts against 271 KB of GeoJSON. **Since then:** names
> on the map, a list of districts to choose from by keyboard, and the unit
> framed when a link opens it. `/api/boundaries` is still there, as the
> download.

`MapView.tsx` renders the basemap and one data layer. It never adds the admin
source at all. Add boundary rendering, hover highlighting via feature state, a
click-through to per-unit statistics, and a level switcher for
province/district/chiefdom.

### 2.5 🔧 Replace the seed gazetteer ✅

> **Done.** `pipeline/places/build_gazetteer.py` writes 8,732 towns, villages
> and hamlets from OpenStreetMap and 43 Freetown places from COD-AB level 4 and
> the NGA names server, in two files because the licences differ. Every id an
> old link may carry still works, and the build refuses to drop one. Several
> hand-typed positions were wrong, Lungi by 3.9 km. Culvert is in neither
> source. It kept its hand-typed position until 25 December 2026, which was 3 km
> out, and has the one from a study of 2025 since. `docs/methods/places.md` has the
> accuracy measured against the NGA server.

`places.ts` documents itself as temporary: 27 hand-typed approximate
coordinates, *"NOT a data source"*. Build a real gazetteer from OSM plus
COD-AB in the pipeline and delete the file. Keep the Freetown neighbourhoods —
they are the places that flood every August and the first thing a journalist
searches for.

### 2.6 🔧 Accessibility and mobile ◐

> **Partly done.** Mobile layout below 760px (sidebar becomes a sheet, map
> keeps the larger half), 44px touch targets on coarse pointers, visible focus
> rings, and `prefers-reduced-motion` honoured in MapView's `flyTo` as well as
> in CSS. The palette contrast audit is now `tests/palettes.test.ts` rather
> than an opinion — it found that a diverging ramp's arms are indistinguishable
> by lightness, so the legend now prints an explicit sign. Everything on the map
> can be reached without a pointer, what search and the map did is announced,
> and there are dark colours for a device set to dark. CI runs axe on every
> kind of page and state of the map, light and dark, on a computer's screen and
> on a phone's, and finds nothing. **Not done:** no testing with a real screen
> reader or a real handset. Axe finds perhaps a third of what a person would.

The target user has a phone and patchy 3G, and the current layout is a fixed
sidebar beside a map. Needs: a mobile layout, keyboard navigation through the
layer panel, screen-reader descriptions for map state, a contrast audit of the
three palettes in `Legend.tsx`, and honest respect for `prefers-reduced-motion`
(`MapView` hard-codes a 900ms `flyTo`).

### 2.7 🔧 Offline and low-bandwidth ✅

> **Done — built it, and corrected the claim.** The doc was wrong
> in a way worth spelling out: a PMTiles read is a Range request, the response
> is 206, and the Cache API refuses to store a 206 outright. Tiles do not cache
> cleanly in a service worker. `public/sw.js` keeps what can be kept: the map's
> own page, its scripts, the district outlines and the names of every village on
> the first visit, and each page as it is read, whether the reader arrived on it
> or came to it by a link. After that the map opens with no
> connection, finds a village and says which district it is in. Pages are asked
> for from the network first and the saved copy answers when it fails or takes
> over four seconds; downloads, other sites, range requests and anything but a
> GET are left alone. **Since then:** the background map, since 2.1 put it on our
> own domain. The page keeps the parts it reads, in `lib/tiles.ts`, each under
> its byte range: what was looked at close by is there again without a
> connection, and the rest of the country from afar. `tests/sw.test.ts` and
> `tests/tiles.test.ts` check the rules, and `e2e/offline.spec.ts` unplugs the
> network and uses the map. **Known gap:** nobody can choose a district to take
> along whole. They have to look at it first.

`docs/architecture.md` claims PMTiles "caches cleanly in a service worker,
which is what makes the offline story plausible for a user in Kenema on 3G."
No service worker exists. Either build it or drop the claim.

### 2.8 🔧 See the place, not only the map ✅

> **Done.** "Satellite" and "Hybrid", beside "Map": the Sentinel-2 mosaic of 2025
> by EOX, at 10 m, by itself or with the roads and the names of our own
> background map on it (`lib/imagery.ts`, `basemapStyle()` in `lib/basemap.ts`).
> `bg=` in a link opens on one. It is the only thing on the map from another
> site, so it is asked for only when a reader chooses it, and its licence keeps
> it out of embeds: see `docs/hosting.md`. **Known gap:** at 10 m a house cannot be
> made out. Pictures that show one need a paid service or one with a key.

---

## Phase 3 — Flood frequency: the headline layer

The layer the project is for. Nothing here ships without validation.

### 3.1 🔧 Start from DE Africa WOfS, not Sentinel-1 ✅

> **Done, and it is not the flood layer.** `pipeline/flood/water_seen.py` adds up Digital
> Earth Africa's yearly counts since 2015. The check of 3.7 found that they do not show the
> floods of Freetown. So the layer is on the map as **Where water has been seen**
> (`water-seen`), with Freetown, the other towns and the larger villages left blank, and
> `flood-frequency` stays `pending`: radar, which was to make it, does not show the floods of
> towns either (3.7). **Known gap:** nearly four in five
> villages, and over a third of the ground that is built on outside Freetown, are too small
> or too thinly built for that, and still read as dry.

`docs/methods/flood-frequency.md` named **Digital Earth Africa WOfS** as the
primary source — continental, Landsat-derived, already computed and validated
by an institution you can cite. `pipeline/flood/wofs.py` is named for it but
implements only the Sentinel-1 path. Build the WOfS ingest first: it is faster,
it is citable, and it gives a baseline to validate the S1 work against. Keep S1
for the July–August cloud season, where the local contribution genuinely lies.

### 3.2 ⚠️ Earth Engine cannot export to R2 ◐

> **Partly done.** The export now targets a distinct `GCS_STAGING_BUCKET`, is
> cast to one band type (Earth Engine rejects a GeoTIFF of mixed types), and
> writes masked pixels as `EXPORT_NODATA` with a no-data tag rather than the
> default 0, which would have read as "never flooded". The
> setting (config, `.env.example`), and `wofs.py` refuses to start without it
> rather than handing Earth Engine an R2 bucket name. `docs/hosting.md` has a
> section on the staging hop and says plainly that its cost is unmeasured.
> **Not done:** the download-and-repackage step from GCS to `pipeline/out/`,
> and a real month's GCS bill.

**File:** `pipeline/flood/wofs.py`

```python
task = ee.batch.Export.image.toCloudStorage(
    bucket=C.R2_BUCKET,       # R2_BUCKET defaults to "salone-watch-data"
```

`Export.image.toCloudStorage` writes to **Google Cloud Storage**. R2 is
S3-compatible, not GCS-compatible, and Earth Engine has no R2 target. This call
will fail against a real R2 bucket.

The export path has to be: Earth Engine → GCS (or Drive) → Actions downloads →
`rio-cogeo` repackages → `publish.py` uploads to R2. Add a distinct
`GCS_STAGING_BUCKET` setting rather than overloading `R2_BUCKET`, and document
whether GCS staging fits the free tier — it is the one place the ~$10/year
claim in `docs/hosting.md` is untested.

### 3.3 ⚠️ `n_obs` counts images, not valid observations ✅

> **Done.** Each pass is masked to where it has VV data, is off the swath's
> noisy near and far edges, *and* sees the ground (3.4) — all before
> thresholding, so `count()` and `mean()` see valid observations only. The edge
> mask (`S1_EDGE_MIN_ANGLE` / `S1_EDGE_MAX_ANGLE`, from Mullissa et al. 2021)
> came out of review: border noise sits far below the water threshold and
> recurs at the same swath position every repeat, so it counted as persistent
> water. Scenes whose look direction cannot be computed are dropped rather
> than failing the run. The constant is now `MIN_VALID_OBSERVATIONS`. Not run
> against Earth Engine yet — nothing in `wofs.py` has been.

```python
water = s1.map(lambda i: i.lt(C.S1_WATER_THRESHOLD_DB).rename("water"))
n_obs = water.count().rename("n_obs")
```

`.lt()` yields 0/1 for every pixel with data, so `count()` returns the number of
overlapping scenes rather than the number of usable observations. The
`MIN_CLEAR_OBSERVATIONS = 20` mask — the guard that is supposed to stop a
thinly-observed pixel rendering as "0% flooded" — therefore does not measure
what its name and its methods doc claim.

Count the valid-data mask before thresholding. Also rename the constant:
`MIN_CLEAR_OBSERVATIONS` describes cloud screening, and SAR has no clouds.

### 3.4 ⚠️ The slope mask may remove the study area ✅

> **Done, in code.** The flat 5° cut is gone. `geometry_valid` computes
> layover and active shadow per pass from the S1 incidence angle and look
> direction (Vollrath et al. 2020), so a slope hidden from one orbit direction
> still counts from the other. Review caught that the mask alone was not
> enough: with the cut gone, slopes facing away from the sensor are darker for
> geometry alone and would read as water at a fixed threshold. Backscatter is
> now slope-corrected with the same paper's volume model before thresholding,
> which leaves flat ground — where the threshold was set — unchanged.
> `range_slope`, `sees_ground` and `volume_factor` are scalar references for
> the per-pixel code, and `tests/test_flood.py` checks them. Passive layover
> and passive shadow are not detected, and are listed as known failure modes.
> A second review caught that the flattened value is NaN in layover and
> shadow, so the mask now goes on before the speckle filter as well as after. The DEM is still SRTM,
> which reads Freetown's roofs as terrain; FABDEM is 4.1.

```python
steep = slope.gt(5)
out = out.updateMask(n_obs.gte(...)).updateMask(steep.Not())
```

Masking everything steeper than 5° is a blunt instrument for radar shadow and
layover. The Freetown Peninsula is mountainous, and Kroo Bay, Susan's Bay and
Dworzark sit on or below slopes that will be discarded — the exact settlements
the project exists to observe. Compute a proper layover/shadow mask from the S1
viewing geometry instead, and if a slope threshold survives, justify the number
in the methods doc and record it in `config.py`.

### 3.5 🔧 Remove the hard-coded end date ✅

> **Done.** The end is the first day of the run's month, so a run covers
> every complete month and no partial one, and the export is named for the
> months it covers.

`s1_water_frequency(C.FLOOD_START, "2026-01-01")` silently stops including
data. Derive the end date from the run date.

### 3.6 🔧 COG → raster PMTiles packaging ◐

> **Partly done.** `pipeline/rastertiles.py` draws PMTiles from a GeoTIFF of
> numbers, in the colours of the legend, and works a sample of the pixels out
> again afterwards. All four layers on the map go through it. **Not done:** the
> run that takes an export out of Earth Engine and through it, and the COG to
> download.

`docs/architecture.md` specifies static rasters as raster PMTiles. No packaging
step exists. Add it to the pipeline and install `tippecanoe` and the PMTiles
CLI in the workflow (`requirements.txt` notes they are not pip-installable).

### 3.7 ⛔ Validate before publishing ◐

> **Checked, and it does not pass.** [`docs/flood-check.md`](docs/flood-check.md): the
> satellite record of 2015 to 2025 does not show the floods of any of the four places.
> In the days after each one that we found, the ground was under cloud or no picture was
> taken. The record does show open ground that is under water for part of the time: river
> plains, but also tidal shore and rice swamps. The owner decided on 24 December 2026 that
> this much goes on the map under another name, without Freetown (3.1). `flood-frequency`
> stays `pending`, and so does exposure (Phase 5), which counts from it.
>
> **Radar has been checked too, and passes in open country only.**
> [`docs/radar-check.md`](docs/radar-check.md): the rule of `wofs.py`, run on Digital Earth
> Africa's copy of the pictures, shows none of 14 floods in Freetown, and none of 16 in six
> other towns. It does show the river floods on the lower Scarcies and the lower Sewa, except
> where rice stands in the water. A share of all passes, which is what the layer was planned to
> show, makes little of them. **The owner chose** on 25 December 2026 to count rainy seasons
> instead, under another name and blank wherever radar saw no water. That is **Under water in the
> rains** (`water-in-rains`), made by `pipeline/flood/rainy_seasons.py` and
> `pipeline/flood/water_in_rains.py`. `flood-frequency` and exposure stay `pending`. **Not done:**
> NDMA's own record of
> floods, beyond its list of September 2024, whose chiefdoms the radar does not tell from the
> others. **Known gap:** the bolilands are under water in every rainy season, and the grass that
> stands in it hides that from the radar.
>
> **For towns the map has what people reported.** No satellite that we checked shows such floods,
> so the owner chose, on 25 December 2026, to put the floods that news and aid reports name on the
> map as points. They are in `data/reported-floods.json`, with [a page about how the list was
> made](docs/methods/reported-floods.md). It is no layer, and nothing may be counted from it: most
> floods are not in it, and those of Freetown and of the last years are in it far more often.
> **Not done:** no person has checked the list, and a new flood is added by hand.

The bar set by the methods doc: compare against known August inundation in
**Kroo Bay, Susan's Bay, Culvert and Lumley**, plus whatever NDMA holds on 2017
and later events. Report agreement *and* disagreement.

This is also the publishable research contribution — validating global flood
products against local ground truth in a high-rainfall West African coastal
city is a real and unfilled gap, and Freetown is badly under-studied for its
rainfall and its exposure.

### 3.8 📄 Complete the methods page ◐

> **Done for the two maps of water**, each with a page of its own: [by
> Landsat](docs/methods/water-seen.md) and [by radar](docs/methods/water-in-rains.md).
> That of flood frequency has no record to describe now, and stays unfinished. `publish.py` and
> `site_layers.py` hold a layer back for as long as its page says so.

`## Processing` and `## Validation` both read "TO BE WRITTEN". Every threshold,
every mask, the minimum-observation rule, and the validation results.

### 3.9 🔧 Flip the manifest to `ready` ◐

> **Done for the two maps of water**, in the build of the site and not in the repository (2.2).

Set `url`, `updated`, `citation`; `status: "ready"`. The panel, legend and map
already handle a ready raster layer — no component changes, which is the
architecture working as designed.

---

## Phase 4 — Terrain susceptibility (HAND)

### 4.1 🔧 Acquire FABDEM ✅

> **Done.** `pipeline/terrain/fabdem.py` takes the eighteen tiles that Sierra Leone
> needs out of the University of Bristol's archives, by range request. What is
> made from them is CC BY-NC-SA 4.0, and `LICENSE-DATA`, the methods page and the
> credit on the map say so.

Copernicus GLO-30 with buildings and trees removed. The bare-earth correction
matters enormously in Freetown, where an uncorrected DEM reads dense roofscape
as terrain and puts settlements on phantom high ground. **Check the licence** —
FABDEM is CC BY-NC-SA for non-commercial use, which is compatible with this
project but *not* with the CC BY 4.0 the repo offers its own data under. Record
the distinction in `LICENSE-DATA`.

### 4.2 🔧 Implement HAND ✅

> **Done.** `pipeline/terrain/hand.py`, on compiled loops of our own in
> `kernels.py`, which are tested against the same rules written out slowly.
> `hand.py --sensitivity` prints the table on the methods page: with streams of
> 100 to 10,000 cells, the share of the country within 5 m of one goes from 44%
> to 24%. The streams were compared with those that people have mapped.
> **Known gap:** the heights have not been checked on the ground, and what has
> been built out into the sea since 2014 is not in them.

No file exists yet — create `pipeline/terrain/hand.py`. Derive flow
accumulation, threshold to a channel network, compute height above nearest
drainage. `HAND_ACCUMULATION_THRESHOLD = 1000` is already in `config.py` with
the warning that output is highly sensitive to it: publish a sensitivity
analysis rather than one number.

### 4.3 📄 Fill in the methods page ✅
Record the flow-accumulation cutoff, the DEM conditioning, and the resolution.

### 4.4 🔧 Keep the label honest ✅

> **Done, and to be kept.** The layer's own words on the map say that it is not a
> map of floods.

Manifest title is already "Low ground" / "Grɔn we lo". Never let it become
"flood risk" anywhere in the UI, the OG card, or a press description.

---

## Phase 5 — Population exposure

⛔ **Blocked on 3.7.** The gate is deliberate and is documented in the code.

### 5.1 ⛔ Do not start before flood validation passes
`exposure/zonal.py` raises `NotImplementedError` with the reason in the
docstring: publishing an exposure count on an unvalidated flood layer puts a
quotable number behind an unchecked one.

### 5.2 🔧 Implement with `exactextract`
Resample flood frequency to the WorldPop 100m grid, threshold at
`EXPOSURE_THRESHOLD = 0.20`, sum per admin unit. Requires Phase 1 complete —
the join key must be right.

### 5.3 ⚠️ Never emit a figure without its range
`EXPOSURE_SENSITIVITY = (0.10, 0.30)` exists for this. 20% is defensible, not
derived. Publish how the headline moves at 10% and 30%, or a reader cannot tell
how much weight the number carries.

### 5.4 🔧 Write `stats.json`
`manifest.stats.url` is null. At 190 chiefdoms a flat JSON file *is* the
database. Key by admin code, version it, and make it downloadable.

### 5.5 🔧 Show the uncertainty in the UI
The interface currently has no way to display a number with an interval. This
layer is `kind: "vector"` and the map paints it with a hard-coded blue ramp on
a `value` property. Build a proper readout: the figure, the range, the
threshold, and a link to the methods page — in the same visual unit, so the
number cannot be screenshotted away from its caveats.

---

## Phase 6 — Vegetation anomaly

It was to be the last, because it needed a cron of its own every ten days. It
does not any more: Digital Earth Africa publishes the mean greenness of every
month since 2017. The layer sets the newest month against the same month in the
years before it, and 6.1 to 6.4 were written for the plan before it.

### 6.1 ⚠️ The dekad definition drops days ✅

> **Done, then no longer needed.** The dekads were put right, and went with
> `vegetation/ndvi_anomaly.py` when the layer became a monthly one.

`doy_start = (dekad - 1) * 10 + 1` with `DEKADS_PER_YEAR = 36` covers days
1–360. Days 361–365 fall outside every dekad, and leap years shift the whole
calendar. Standard practice is month-based dekads (1–10, 11–20, 21–end), which
also makes the output comparable with CHIRPS and FEWS NET products. Pick one,
write it down, and handle the remainder explicitly.

### 6.2 ⚠️ State the baseline's weakness numerically ✅

> **Done, without a standard deviation.** Usual is the middle one of the earlier
> years since 2017, and a pixel needs five of them with two clear views in each, or
> it has no colour. The layer is the difference in NDVI, so there is no small
> divisor to blow it up. Digital Earth Africa's own baseline of 1984 to 2020 was
> tried first and left: they advise against it where it has fewer than 30 clear
> views, which in November is nine tenths of the country. The methods page has the
> comparison. **Known gap:** the years are few, and the recent ones come out
> greener, whether from the plants or from the way it is measured.

`NDVI_BASELINE_YEARS = (2019, 2024)` with `NDVI_MIN_BASELINE_OBS = 3`. Three
observations is a very thin basis for a standard deviation. `sd.max(0.01)`
floors the divisor to avoid dividing by zero, which is correct as far as it
goes — but where the baseline standard deviation is genuinely tiny, the floor
still permits enormous z-scores that look like a dramatic anomaly and are
really just a thin baseline. Publish the per-pixel baseline count alongside the
anomaly so a reader can see where the number is soft.

### 6.3 🔧 Build the dekadal cron ✅

> **Done, monthly.** The Pages workflow runs on the 8th of each month and takes up
> the new month when enough of the country could be seen in it, and again on the
> 22nd for a month that came late. From about May to October none can, and April
> stays up. The sixty days of 10.1 apply to it.

No workflow exists. Also handles 6.4's freshness.

### 6.4 🔧 Serve as COG, not PMTiles ✅

> **Decided the other way.** It is raster PMTiles like the rest. Drawing 34 MB
> again once a month takes a minute, and a second way to draw would have to be
> downloaded by every reader.

Per `docs/architecture.md`, rasters that update stay as COGs read directly by
the client. `MapView.tsx` only knows how to add `pmtiles://` sources — it needs
a COG path (`maplibre-cog-protocol` or equivalent) before this layer can
render at all.

---

## Phase 7 — Distribution: the features journalists use

### 7.1 🔧 Before/after slider
`docs/architecture.md` calls it *"the single most journalist-usable feature
here."* Not built. Needs a time dimension in the manifest — the architecture
doc's example URL already anticipates `&t=2025-08`, but `url-state.ts` has no
`t` parameter.

### 7.2 🔧 Render a real map in the OG card ✅

> **Done.** The card has the country on it, drawn from the committed boundaries
> with the district picked out, so there is no image per place to make in the
> pipeline. Every page names one. `/og/home.png` and one for each district are
> made at build time, so GitHub Pages serves them; `/api/og` draws one for any
> place where there is a server. On GitHub Pages every link into the map
> (`/?unit=…`) has the country's card, because a static page is the same file
> whatever follows the `?`. A district's own page has a card of its own.

`/api/og` produces a handsome typographic card with **no map in it**. A
static-map thumbnail, generated per place in the pipeline and composited here,
would be far more clickable. Also wire `openGraph.images` in `layout.tsx` —
currently the route exists but nothing references it, so shared links do not
use it.

### 7.3 🔧 Embeddable iframe ✅

> **Done.** `/embed` takes the same address as the map. "Put this map in your
> page" under the map's panel gives the code for what is on the screen. In a
> frame, two fingers or Ctrl move the map, so it does not trap somebody
> scrolling past it; the credit is always open, and links lead out to the full
> site.

A newsroom will want the map inside its own article. One route, fixed
dimensions, no chrome, attribution baked in.

### 7.4 🔧 Download buttons ◐

> **Done for what exists.** `/data` has the boundaries as GeoJSON and the
> districts and places as CSV, each with its source and licence inside the
> file. The chiefdoms' outlines carry the reason they are blocked, and no
> figure is given for anything smaller than a district. A layer's own files are
> listed there from the manifest once it is `ready`, and `publish.py` writes
> those entries. **Not done:** there is no layer yet, so that half has only run
> against a made-up one, in `tests/data-page.test.ts`.

`i18n.ts` has a `download` string with zero uses in the codebase (so do
`attribution` and `explore` — three strings translated for a UI that was never
built). Per-layer GeoTIFF, GeoJSON and CSV, with the licence and citation
attached to every download.

### 7.5 🌍 Instrument shares
`url-state.ts` notes that shares are the impact evidence a funder will ask for
and should be instrumented "from the first commit." Nothing is instrumented.
Cloudflare Web Analytics is cookieless, so no consent banner.

---

## Phase 8 — Credibility and publication

### 8.1 🤝 Mint a DOI via Zenodo
Wire Zenodo to GitHub Releases; every release gets a DOI automatically. Update
`CITATION.cff`. Until this exists, every methods page's `## Citation` section
reads "Pending first release" and researchers cannot cite the work.

### 8.2 🤝 Publish to Source Cooperative
Radiant Earth's Source Cooperative is free for open data, geo-native and
citable — built for exactly this. It also provides an institutional home that
outlives the project's funding.

### 8.3 🔧 Emit a STAC catalogue
Makes the data discoverable to the wider EO community at low cost, and is
increasingly expected of a published EO dataset.

### 8.4 📄 Finish every methods page ◐

> **Partly done.** The four layers on the map have complete pages. Flood frequency and
> population exposure still have "TO BE WRITTEN" sections, and are not on it.

Three of five had "TO BE WRITTEN" sections. `docs/methods/README.md` is
unambiguous: *"Every layer needs a page here before it ships. No exceptions, no
'we'll write it later.'"*

### 8.5 📄 Per-layer citations in the manifest ◐

> **Done for the four layers on the map.** It is `null` for the two that are not built.

Every layer's `citation` was `null`. `MapView.tsx` already passes it to MapLibre
as source attribution, so filling it in propagates to the map automatically.

### 8.6 📄 A sources and licence page ✅

> **Done**, as part of `/data`: every source in use and every one planned, its
> licence and the credit it asks for, and how to cite the site. Two terms to
> settle before their layers ship: FABDEM may not be used commercially, so the
> low-ground layer cannot be CC BY, and WorldPop's files made from
> OpenStreetMap are ODbL rather than CC BY.

`i18n.ts` has an `attribution` string — "Sources & licence" / "Usai di data
kɔmɔt" — that nothing renders. Upstream terms differ per layer (CC BY 4.0,
Copernicus open, ODbL, FABDEM's non-commercial clause); the user needs one page
that states them.

---

## Phase 9 — Language and audience

### 9.1 ⛔ Get the Krio reviewed by a native speaker

> **Not done, and ready to hand over.** `docs/krio-review.md` has every Krio
> phrase on one sheet, numbered, beside its English; a test keeps it in step
> with the site. A reader who chooses Krio is told that it is a draft, and
> there is an issue form for correcting it.

Flagged in three places in the codebase, and rightly. Every `kri` string in
`lib/i18n.ts` and `data/manifest.json` is machine-drafted and unreviewed.
Shipping broken Krio to a Sierra Leonean audience would undercut the entire
premise — a public tool that does not speak the language most people actually
use is just another expat dashboard. **This is a launch blocker, not a polish
item.** Budget for paid review, credit the reviewer.

### 9.2 🔧 Close the i18n gaps ◐

> **Partly done.** Everything on the map screen has both languages, the page
> declares which one it is in, and the choice is remembered. **Not done:** the
> units below, and the pages of text (districts, data, about, methods), which
> are in English only.

`LayerPanel.tsx` falls back to `l.title.en` when a Krio string is missing, but
`Legend.tsx` renders `layer.unit` — "% of observations", "metres above
drainage", "NDVI" — untranslated in both languages. Units need Krio
too, and they are the hardest strings to get right.

### 9.3 🔧 Design for the actual network ◐

> **Measured, and held.** Compressed, the front page with its scripts is
> 142 KB, the map library 276 KB and the districts 86 KB. The page can be read
> and searched before the map library arrives, and shows a drawing of the
> districts until then. `npm run check:export` fails when any of the three grows
> past its limit. The background map comes after all that, and once: on a phone
> 71 KB for the whole country and 139 KB for Kroo Bay, on a computer's screen
> 175 and 252 KB. **Not done:** timing it on a real 3G connection.

Measure and budget the first-load payload on a throttled 3G connection.
MapLibre plus the Protomaps basemap style is not small.

---

## Phase 10 — Operations and survival

The stated goal is a map that still works five years after the funding stops.
That is an operations problem, not an engineering one.

### 10.1 🌍 Defend against the 60-day cron death
`docs/hosting.md` names the trap: **scheduled GitHub Actions auto-disable after
60 days of repository inactivity.** For a project explicitly designed to outlive
its funding, this is *the* failure mode. Add a keepalive job and an alert if a
scheduled run has not completed in 45 days. The Pages workflow's run on the 8th
and the 22nd is the first schedule that this can happen to: the site stays up, and
its vegetation stops at the month it had.

### 10.2 🌍 Set spend caps on day one
Vercel and Cloudflare both offer spend management. A viral flood story is
exactly when a bill appears and exactly when you least want the site down.

### 10.3 🌍 Error monitoring and pipeline alerting
Sentry's free tier covers 5k events/month. Separately, a silent pipeline
failure is worse than a loud one — if a monthly run fails, someone must find
out that week, not next quarter.

### 10.4 🌍 Analytics without a consent banner
Cloudflare Web Analytics is cookieless. Track share events (7.5) and layer
usage; both are grant evidence.

### 10.5 🌍 Resolve the Vercel licence question early
Hobby is licensed non-commercial. Once grant money flows this is a grey area —
move to Pro or apply to the OSS programme. Do not discover this mid-grant.
The static export on GitHub Pages (`.github/workflows/pages.yml`) is a way out
that costs nothing, at the price of a rebuild per data update and the same card
for every link into the map — see `docs/hosting.md`.

### 10.6 🤝 Apply to credit programmes
**Cloudflare Project Galileo** (free enterprise protection for public-interest,
humanitarian and journalism projects — this plausibly qualifies today),
**Vercel OSS**, **AWS Open Data Sponsorship** (pays storage *and* egress; high
bar, apply once there is a track record), **GitHub Education**, and
**Digital Public Goods Alliance** registration, which is achievable and
strengthens grant applications.

### 10.7 📄 Write the runbook
How to rotate the Earth Engine key, re-run a failed month, roll back a bad
publish, and hand the project over. The bus factor is currently one.

### 10.8 🤝 Talk to NDMA and Statistics Sierra Leone
Institutional adoption is what turns this from a side project into
infrastructure — and COD-AB boundaries (1.1) are precisely what makes the data
joinable to theirs. Approach once one layer is validated and published, not
before: the conversation goes better with a working map than with a roadmap.

Separately, and not gated on a published layer: ask Statistics Sierra Leone,
the Electoral Commission and the Ministry of Local Government for chiefdom
boundaries covering all 190 chiefdoms, with p-codes. It is the only way to
unblock the chiefdom level (1.1) before OCHA's COD-AB carries the 190. The
December 2026 release may be about to: ask OCHA, through the contact on HDX,
whether its new p-codes are final and what its 209 units are.

---

## Critical path

```
0.1 build fix ─┬─ 0.2 gitignore ── 0.3 CI ──┐
               └─ 0.4 publish upload ───────┤
                                            ├── 1.1 COD-AB boundaries ──┐
                                 2.2 R2 bucket ──── 2.1 basemap ────────┤
                                                                        │
                        3.1 WOfS ── 3.2 export path ── 3.7 VALIDATION ──┤
                                                                        │
                                             5.x exposure ──────────────┤
                                                                        │
                                          9.1 Krio review ──────────────┴── LAUNCH
```

Everything in Phase 0 is small and unblocks everything else. **3.7 and 9.1 are
the two gates that cannot be rushed** — one is a research task with a real
validation burden, the other needs a person whose time you must arrange and pay
for. Start 9.1 now; it has the longest lead time and no engineering dependency.

---

## Risk register

| Risk | Likelihood | Impact | Mitigation |
|---|---|---|---|
| Service-account key committed to a public repo | **High** — no `.gitignore` today | Severe | 0.2, plus push protection |
| Wrong boundaries reach publication | Medium | **Severe** — silent, uncorrectable in downstream reporting | 1.1, 1.2 CI gate |
| Exposure figure quoted without its interval | Medium | Severe — reputational, and hard to walk back | 5.3, 5.5 |
| Flood layer under-detects urban flooding | **Certain** — inherent to SAR in built-up areas | High — under-counts exactly the settlements that matter | Publish as a known failure mode; validate against local ground truth |
| Scheduled Actions silently disable | High over 5 years | High | 10.1 |
| Krio ships unreviewed | Medium | High — undermines the project's premise | 9.1 |
| Earth Engine free tier withdrawn or reclassified | Low | Severe | Keep the DE Africa path viable as an alternative |
| Bus factor of one | **Current state** | Severe | 10.7, 8.2, 10.8 |

---

## Definition of done, per layer

No layer moves to `status: "ready"` until all seven hold:

1. Pipeline runs unattended on a schedule and fails loudly.
2. Output is a COG or PMTiles file on R2, served through the zero-egress domain.
3. `data/manifest.json` carries `url`, `updated` and `citation`.
4. The methods page has all six sections filled, **including known failure
   modes**.
5. Every threshold in the doc matches `config.py` exactly — machine-checked.
6. Validation is documented, with disagreements reported as plainly as
   agreements.
7. Titles and blurbs are reviewed in **both** English and Krio.

`docs/architecture.md` closes with the rule this list exists to enforce:

> Resist adding layers seven through fourteen. Four layers that are trustworthy
> and documented beat fourteen that nobody can source.

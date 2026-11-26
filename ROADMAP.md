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
the boundary rows updated 2026-11-25.

| Check | Result |
|---|---|
| `npm run typecheck` | ✅ clean |
| `npm run dev` | ✅ renders a live map |
| `npm run lint` | ✅ clean, zero disables |
| `npm test` | ✅ 160 passing, 2 expected failures |
| `npm run build` | ✅ clean |
| `ruff check .` | ✅ clean |
| `actionlint` | ✅ clean |
| `pytest` (light tier, `requirements-dev.txt`) | ✅ 675 passing, 8 expected failures |
| `SLMAP_REQUIRE_GEO=1 pytest pipeline/tests/geo` (`requirements-flood.txt`) | ✅ 218 passing |
| `python3 pipeline/boundaries/check_vintage.py` | ✅ provinces and districts current; chiefdoms blocked, and correctly declared |
| `python3 pipeline/publish.py --dry-run` | ✅ reports 0 ready, 4 pending |
| CI | ✅ `.github/workflows/ci.yml`, four jobs |
| Scheduled workflows | ⚠ `flood.yml` and `watchdog.yml` built, inert until `GEE_PROJECT` is set; never run |
| `.gitignore` | ✅ exists |
| Data layers published | **0 of 4** |

Phase 0 is complete. The honest summary is otherwise unchanged: the *shell* is
built and the *documentation* is unusually good, but nothing downstream of the
manifest has ever produced a pixel, and the architecture still has not been
tested by a single end-to-end run against real object storage. The flood
layer's unattended path (3.2, 3.6, 10.1, 10.3) is built and tested end to end
offline, against stand-ins for Earth Engine, Cloud Storage and R2; it waits on
the cloud setup and the first-run order in `docs/runbook.md`, and the layer
stays held at pending until 3.7–3.9 are done. Phase 1 is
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
| `NEXT_PUBLIC_BASEMAP_URL` | `lib/manifest.ts` | own basemap vs Protomaps demo |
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
> reported.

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

### 1.3 ⚠️ `places.ts` districts are also pre-2017 ◐

> **Partly done.** **Join test done, gazetteer not.** `apps/web/tests/places-
> join.test.ts` asserts every `Place.district` exists in the ADM2 file, reading
> either property spelling so it survives the geoBoundaries-to-COD-AB switch.
> All 27 resolve today. The coverage gap is recorded as a failing-on-purpose
> test: no seed place falls in Falaba or Karene. Fixing that belongs with 2.5,
> not with two more hand-typed coordinates. **Since COD-AB landed** all 27
> still resolve against its district names, character for character.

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

### 2.1 🔧 Build a Sierra Leone basemap
`basemapUrl()` falls back to `https://demo-bucket.protomaps.com/v4.pmtiles` —
a **whole-planet demo bucket with no availability guarantee**, fine for first
boot, unacceptable in production. Extract Sierra Leone from an OSM planet
extract with `planetiler`, producing a PMTiles file of roughly 50–150MB, and
publish it.

### 2.2 🌍 Stand up Cloudflare R2
Create the bucket, attach a custom domain so egress stays zero-rated, and
configure CORS to permit **HTTP range requests** — PMTiles is unusable without
them. Replace the `https://data.example.org` placeholder in
`data/manifest.json` and `config.py`. Set a spend cap the same day.

### 2.3 🔧 Point the app at the real basemap ◐

> **Partly done.** `NEXT_PUBLIC_BASEMAP_URL` is documented in
> `apps/web/.env.example`, `basemapUrl()` prefers a published basemap over the
> demo bucket automatically once the CDN is real, and `MapView` logs a loud
> warning when the demo planet is in use. The remaining half is 2.1 and 2.2:
> there is no basemap to point at yet.

Set `NEXT_PUBLIC_BASEMAP_URL`, keep the demo fallback for local development
only, and log a visible warning when the fallback is in use.

### 2.4 🔧 Make admin boundaries interactive ✅

> **Done.** Level switcher (none / province / district / chiefdom), hover via
> feature state, and a click-through readout carrying the unit's name, level
> and p-code. Both level and selected unit are URL state. Reads published
> PMTiles with `promoteId: "pcode"` when they exist, and falls back to
> `/api/boundaries/[level]` over the committed GeoJSON until 1.4 — behind a
> route, so a megabyte of chiefdom geometry is not bundled into everyone's
> JavaScript.

`MapView.tsx` renders the basemap and one data layer. It never adds the admin
source at all. Add boundary rendering, hover highlighting via feature state, a
click-through to per-unit statistics, and a level switcher for
province/district/chiefdom.

### 2.5 🔧 Replace the seed gazetteer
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
> by lightness, so the legend now prints an explicit sign. **Not done:** no
> testing with a real screen reader or a real handset.

The target user has a phone and patchy 3G, and the current layout is a fixed
sidebar beside a map. Needs: a mobile layout, keyboard navigation through the
layer panel, screen-reader descriptions for map state, a contrast audit of the
three palettes in `Legend.tsx`, and honest respect for `prefers-reduced-motion`
(`MapView` hard-codes a 900ms `flyTo`).

### 2.7 🔧 Offline and low-bandwidth ◐

> **Partly done — built the true half, corrected the claim.** The doc was wrong
> in a way worth spelling out: a PMTiles read is a Range request, the response
> is 206, and the Cache API refuses to store a 206 outright. Tiles do not cache
> cleanly in a service worker. `public/sw.js` now caches what genuinely is
> cacheable — the app shell, `/api/manifest` and `/api/boundaries/*` — with
> network-first navigation falling back to `/offline`, and passes through every
> cross-origin request, every range request and every non-GET. So the
> interface, the layer list and the district boundaries survive a tunnel; the
> basemap tiles do not, and the offline page says so. Range caching becomes
> worth writing once 2.1 and 2.2 put a basemap on our own domain with CORS —
> today it is a cross-origin opaque response with nothing readable to store. 12
> tests run the routing rules in a sandbox.

`docs/architecture.md` claims PMTiles "caches cleanly in a service worker,
which is what makes the offline story plausible for a user in Kenema on 3G."
No service worker exists. Either build it or drop the claim.

---

## Phase 3 — Flood frequency: the headline layer

The layer the project is for. Nothing here ships without validation.

### 3.1 🔧 Start from DE Africa WOfS, not Sentinel-1
`docs/methods/flood-frequency.md` names **Digital Earth Africa WOfS** as the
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
>
> **The download-and-repackage step is built, in code, and has never run
> against Earth Engine, Cloud Storage or R2.** `pipeline/flood/run.py` names
> each run for what it computes (its months and a hash of every setting that
> changes a pixel) and, once a day, decides one action from Earth Engine's
> operations, the staged files and a done-marker: start, wait, retry, collect,
> repackage or ask for a person. Collecting downloads exactly the generations
> it listed, proves the split export tiles one grid (`staging.py`), checks
> every pixel's numbers (`flood/qc.py`), and writes the download COG and the
> tiles (3.6) before anything reaches `pipeline/out/`; the staged export is
> deleted only after `publish.py` has published what was built from it.
> `.github/workflows/flood.yml` drives it, with the Earth Engine key and the
> R2 keys in separate jobs, and stays inert until the repository variable
> `GEE_PROJECT` is set. Every step is tested offline against stand-ins
> (`pipeline/tests/fakes.py`) and synthetic exports.
> **Not done:** the cloud setup and the first-run order (`docs/runbook.md`);
> a real month's GCS bill (`docs/hosting.md`); and what only a real run can
> show, Earth Engine's naming of split files first among it. Pinning the
> export to a 1-arc-second grid is **deferred** until the owner signs off: it
> would change the published resolution the methods page describes.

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

> **Partly done, in code.** `pipeline/rastertiles.py` renders a layer's
> download COG into 256 px RGBA PNG raster PMTiles with the pip `pmtiles`
> package, so the workflow needs neither tippecanoe (vector tiles only) nor
> the PMTiles CLI. rio-pmtiles is not used: it colours before downsampling
> and resamples bilinearly. Every pixel is coloured by
> `palettes.colour_array`, the legend's own rule, after averaging, never
> before. At z13 a pixel is the exported pixel under its centre; below it, the
> area-weighted mean of the valid exported pixels in its footprint, drawn only
> where they cover at least `OVERVIEW_MIN_VALID_FRACTION` of it. A value
> outside the manifest domain is refused, never clamped. The archive carries
> `palettes.render_contract`, which `publish.py` checks against the manifest
> legend, and every tile is read back and checked, with thousands of pixels
> re-derived independently, before anything reaches `pipeline/out/`. It runs
> in `flood.yml`'s `tick` job (3.2).
> **Not done:** a first real export through it; a look at the canary's tiles
> in the app itself before 3.9 — at the map's 0.75 opacity, overzoomed past
> z13 — since no test sees what MapLibre draws; and the methods page stating
> both resampling rules (3.8).

`docs/architecture.md` specifies static rasters as raster PMTiles. No packaging
step exists. Add it to the pipeline and install `tippecanoe` and the PMTiles
CLI in the workflow (`requirements.txt` notes they are not pip-installable).

### 3.7 ⛔ Validate before publishing
The bar set by the methods doc: compare against known August inundation in
**Kroo Bay, Susan's Bay, Culvert and Lumley**, plus whatever NDMA holds on 2017
and later events. Report agreement *and* disagreement.

This is also the publishable research contribution — validating global flood
products against local ground truth in a high-rainfall West African coastal
city is a real and unfilled gap, and Freetown is badly under-studied for its
rainfall and its exposure.

### 3.8 📄 Complete the methods page

> **Not done, and owed more now.** `docs/methods/flood-frequency.md` keeps
> TO BE WRITTEN, which is one of the reasons `publish.py` holds the layer at
> pending. The pipeline as built (3.2, 3.6) fixes what `## Processing` must
> state, besides the thresholds and masks already listed below:
>
> - that the export is written at 30 m — "exported at 30 m"; the table's
>   "10m (S1)" is wrong for this layer;
> - the permanent-water mask, pixels with "80% occurrence" or more in JRC
>   Global Surface Water;
> - that -1 is no-data and means three things: too few valid observations,
>   permanent water, or outside coverage;
> - that the most detailed zoom (z13) shows the exported pixel under each map
>   pixel's centre;
> - that lower zooms show the area-weighted mean of the valid exported pixels,
>   drawn only where they cover at least "50% of its footprint", so a small
>   hotspot is diluted when zoomed out;
> - that the map shows frequency × 100 as a percentage, while the download
>   keeps the 0–1 fraction;
> - the caveat that open sea outside JRC's coverage may be left unmasked and
>   read as always wet.
>
> `test_thresholds.py` turns the quoted phrases into hard checks against
> `config.py` the moment TO BE WRITTEN is removed. `## Validation` is 3.7's
> results.

`## Processing` and `## Validation` both read "TO BE WRITTEN". Every threshold,
every mask, the minimum-observation rule, and the validation results.

### 3.9 🔧 Flip the manifest to `ready`
Set `url`, `updated`, `citation`; `status: "ready"`. The panel, legend and map
already handle a ready raster layer — no component changes, which is the
architecture working as designed.

---

## Phase 4 — Terrain susceptibility (HAND)

### 4.1 🔧 Acquire FABDEM
Copernicus GLO-30 with buildings and trees removed. The bare-earth correction
matters enormously in Freetown, where an uncorrected DEM reads dense roofscape
as terrain and puts settlements on phantom high ground. **Check the licence** —
FABDEM is CC BY-NC-SA for non-commercial use, which is compatible with this
project but *not* with the CC BY 4.0 the repo offers its own data under. Record
the distinction in `LICENSE-DATA`.

### 4.2 🔧 Implement HAND
No file exists yet — create `pipeline/terrain/hand.py`. Derive flow
accumulation, threshold to a channel network, compute height above nearest
drainage. `HAND_ACCUMULATION_THRESHOLD = 1000` is already in `config.py` with
the warning that output is highly sensitive to it: publish a sensitivity
analysis rather than one number.

### 4.3 📄 Fill in the methods page
Record the flow-accumulation cutoff, the DEM conditioning, and the resolution.

### 4.4 🔧 Keep the label honest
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

Last, by design: it needs the dekadal cron working reliably before it means
anything.

### 6.1 ⚠️ The dekad definition drops days ✅

> **Done.** Month-based dekads (1–10, 11–20, 21–end), matching CHIRPS and
> FEWS NET. `tests/test_dekads.py` checks that every day of common and leap
> years falls in exactly one dekad. Written down in the methods page.

`doy_start = (dekad - 1) * 10 + 1` with `DEKADS_PER_YEAR = 36` covers days
1–360. Days 361–365 fall outside every dekad, and leap years shift the whole
calendar. Standard practice is month-based dekads (1–10, 11–20, 21–end), which
also makes the output comparable with CHIRPS and FEWS NET products. Pick one,
write it down, and handle the remainder explicitly.

### 6.2 ⚠️ State the baseline's weakness numerically ✅

> **Done in the pipeline.** `anomaly()` outputs `n_baseline` next to
> `ndvi_z`, and the methods page explains why. It counts acquisition days, not
> images: overlapping Sentinel-2 granules are mosaicked per day first, or one
> acquisition in an overlap would count up to four times. The cloud cut and the
> standard-deviation floor moved into `config.py` and the threshold check. Showing it in the interface
> belongs with 6.4, when the layer can render at all.

`NDVI_BASELINE_YEARS = (2019, 2024)` with `NDVI_MIN_BASELINE_OBS = 3`. Three
observations is a very thin basis for a standard deviation. `sd.max(0.01)`
floors the divisor to avoid dividing by zero, which is correct as far as it
goes — but where the baseline standard deviation is genuinely tiny, the floor
still permits enormous z-scores that look like a dramatic anomaly and are
really just a thin baseline. Publish the per-pixel baseline count alongside the
anomaly so a reader can see where the number is soft.

### 6.3 🔧 Build the dekadal cron
No workflow exists. Also handles 6.4's freshness.

### 6.4 🔧 Serve as COG, not PMTiles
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

### 7.2 🔧 Render a real map in the OG card
`/api/og` produces a handsome typographic card with **no map in it**. A
static-map thumbnail, generated per place in the pipeline and composited here,
would be far more clickable. Also wire `openGraph.images` in `layout.tsx` —
currently the route exists but nothing references it, so shared links do not
use it.

### 7.3 🔧 Embeddable iframe
A newsroom will want the map inside its own article. One route, fixed
dimensions, no chrome, attribution baked in.

### 7.4 🔧 Download buttons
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

### 8.4 📄 Finish every methods page
Three of five have "TO BE WRITTEN" sections. `docs/methods/README.md` is
unambiguous: *"Every layer needs a page here before it ships. No exceptions, no
'we'll write it later.'"*

### 8.5 📄 Per-layer citations in the manifest
Every layer's `citation` is `null`. `MapView.tsx` already passes it to MapLibre
as source attribution, so filling it in propagates to the map automatically.

### 8.6 📄 A sources and licence page
`i18n.ts` has an `attribution` string — "Sources & licence" / "Usai di data
kɔmɔt" — that nothing renders. Upstream terms differ per layer (CC BY 4.0,
Copernicus open, ODbL, FABDEM's non-commercial clause); the user needs one page
that states them.

---

## Phase 9 — Language and audience

### 9.1 ⛔ Get the Krio reviewed by a native speaker
Flagged in three places in the codebase, and rightly. Every `kri` string in
`lib/i18n.ts` and `data/manifest.json` is machine-drafted and unreviewed.
Shipping broken Krio to a Sierra Leonean audience would undercut the entire
premise — a public tool that does not speak the language most people actually
use is just another expat dashboard. **This is a launch blocker, not a polish
item.** Budget for paid review, credit the reviewer.

### 9.2 🔧 Close the i18n gaps
`LayerPanel.tsx` falls back to `l.title.en` when a Krio string is missing, but
`Legend.tsx` renders `layer.unit` — "% of observations", "metres above
drainage", "NDVI z-score" — untranslated in both languages. Units need Krio
too, and they are the hardest strings to get right.

### 9.3 🔧 Design for the actual network
Measure and budget the first-load payload on a throttled 3G connection.
MapLibre plus the Protomaps basemap style is not small.

---

## Phase 10 — Operations and survival

The stated goal is a map that still works five years after the funding stops.
That is an operations problem, not an engineering one.

### 10.1 🌍 Defend against the 60-day cron death ◐

> **Built, in code; not proven, because what decides it is GitHub's and
> cannot be tested offline.** The keepalive is layered
> (`pipeline/ops/watchdog.py`): `flood.yml` daily and `watchdog.yml` weekly
> re-enable each other; the weekly watchdog checks both workflows' state, the
> last successful scheduled flood run, and the live flood layer's `updated`
> against `STALE_AFTER_DAYS` (45) — the alert this item asks for, measured on
> what readers see, so it fires whatever the cause; an empty commit goes in
> through the API after 50 quiet days (`KEEPALIVE_COMMIT=false` turns it
> off); and an optional healthchecks.io check hears about GitHub running
> nothing at all. Both workflows are inert until `GEE_PROJECT` is set.
> **Not proven:** that re-enabling a workflow resets the 60-day timer, or that
> an API commit counts as activity — GitHub documents neither.
> `docs/runbook.md` says what to check after the first quiet stretch.

`docs/hosting.md` names the trap: **scheduled GitHub Actions auto-disable after
60 days of repository inactivity.** For a project explicitly designed to outlive
its funding, this is *the* failure mode. Add a keepalive job and an alert if a
scheduled run has not completed in 45 days.

### 10.2 🌍 Set spend caps on day one
Vercel and Cloudflare both offer spend management. A viral flood story is
exactly when a bill appears and exactly when you least want the site down.

### 10.3 🌍 Error monitoring and pipeline alerting ◐

> **The pipeline-alerting half is built, in code; Sentry is not.**
> `pipeline/ops/alert.py` keeps one GitHub issue per pipeline, labelled
> `pipeline-failure`: opened when a `flood.yml` or `watchdog.yml` run fails,
> commented on while it keeps failing, and closed only by a real recovery — a
> publish, or a DONE that only a publish can produce, never a WAIT or a dry
> run. It assigns and @mentions `ALERT_MENTION`, links the runbook section
> named after the issue, and the watchdog reminds weekly about any issue open
> longer than 7 days. A canary has its own issue. Never yet run against
> GitHub. **Not done:** Sentry for the app.

Sentry's free tier covers 5k events/month. Separately, a silent pipeline
failure is worse than a loud one — if a monthly run fails, someone must find
out that week, not next quarter.

### 10.4 🌍 Analytics without a consent banner
Cloudflare Web Analytics is cookieless. Track share events (7.5) and layer
usage; both are grant evidence.

### 10.5 🌍 Resolve the Vercel licence question early
Hobby is licensed non-commercial. Once grant money flows this is a grey area —
move to Pro or apply to the OSS programme. Do not discover this mid-grant.

### 10.6 🤝 Apply to credit programmes
**Cloudflare Project Galileo** (free enterprise protection for public-interest,
humanitarian and journalism projects — this plausibly qualifies today),
**Vercel OSS**, **AWS Open Data Sponsorship** (pays storage *and* egress; high
bar, apply once there is a track record), **GitHub Education**, and
**Digital Public Goods Alliance** registration, which is achievable and
strengthens grant applications.

### 10.7 📄 Write the runbook ◐

> **A stub, in `docs/runbook.md`.** What each alert means and what to do;
> re-running, pausing and rolling back a publish (by hand, until manifest
> history exists); rotating the Earth Engine key and the R2 token; the
> first-run order; what no offline test can prove; and handover. Written from
> the code: nothing in it has been done for real yet.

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
unblock the chiefdom level (1.1) before OCHA's COD-AB carries the 190.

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

> Resist adding layers six through fourteen. Four layers that are trustworthy
> and documented beat fourteen that nobody can source.

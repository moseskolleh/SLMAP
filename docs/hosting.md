# Hosting

Target: **~$10/year**, which is the domain. Everything else has a free tier that
this project should fit inside — the Earth Engine → GCS staging hop is the one
not yet measured; see [The staging hop](#the-staging-hop).

| Layer | Service | Free tier | Notes |
|---|---|---|---|
| Code | GitHub | Unlimited public repos | **Public repo → unlimited Actions minutes.** Use an org, not a personal account. |
| Pipeline compute | GitHub Actions | Unlimited (public) | 4 vCPU / 16GB / 14GB disk, 6h per job |
| EO compute | Google Earth Engine | Free, non-commercial + research | Register the project for non-commercial use |
| Export staging | Google Cloud Storage | Small free tier, region-limited | Earth Engine cannot export to R2, so rasters stage here first. **Unverified against the ~$10/year claim** — see below |
| EO compute (alt) | DE Africa Sandbox, MS Planetary Computer | Free | Hosted JupyterLab, archives pre-mounted |
| Published datasets | Source Cooperative (Radiant Earth) | Free for open data | Geo-native, citable. Built for exactly this. |
| Operational tiles | Cloudflare R2 | 10GB storage | **$0 egress, permanently.** Then ~$1.50/100GB/mo. |
| Web app | Vercel Hobby | 100GB bandwidth | Non-commercial licence — see warning below |
| Web app (alt) | GitHub Pages | 1GB site, 100GB/month soft limit | Static export, deployed by `.github/workflows/pages.yml` — see below. Needs a public repo, or a paid plan for a private one |
| CDN / WAF / analytics | Cloudflare | Free | Web Analytics is cookieless → no consent banner |
| Database | none in v1 | — | Static JSON is the database at 190 chiefdoms |
| Database (later) | Supabase or Neon | 500MB, PostGIS | Add when users submit things |
| DOI + archive | Zenodo | Free, 50GB/record | Wire to GitHub Releases, auto-mints a DOI per release |
| Errors | Sentry | 5k events/mo | |
| Domain | Cloudflare Registrar | ~$10/yr | Sold at cost, free WHOIS privacy |

## GitHub Pages

The app also builds as plain files (`npm run build:pages`, which sets
`SLMAP_STATIC_EXPORT=1`), and `.github/workflows/pages.yml` publishes them to
GitHub Pages on every push to `main`. It costs nothing, needs no account beyond
the repository, and has no licence question hanging over it.

One-time setup: **Settings → Pages → Source: GitHub Actions**. The site is then
at `https://<owner>.github.io/SLMAP/`. GitHub Pages needs a public repository,
or a paid plan for a private one — and even then the site itself is public.

With the other choice, "Deploy from a branch", the site is published too, but it
is gone for an hour and a half or more after every push. GitHub makes a page of its
own from the README, and within about a minute that takes the place of the whole
site. It stays until the Pages workflow has succeeded.

That takes so long because of the [data layers](#the-data-layers). The workflow
copies them from the site when they have not changed, and by then they are gone. So
are the counts of the rainy seasons, which are kept nowhere else. It makes all of
them again, and when a source cannot be reached there is no copy to fall back on. As
long as a push starts a run called "pages build and deployment" in the Actions tab,
this choice is still set.

What a static site gives up, against the server deployment:

| | Server (Vercel) | Static (GitHub Pages) |
|---|---|---|
| `/api/manifest` | re-fetches the published manifest hourly | fetched once, at build time |
| New data from the pipeline | reaches readers within the hour | needs a rebuild, which the Pages workflow does by itself twice a month |
| Link cards | one for the front page and one for each district, made at build time; `/api/og` draws one for any place on request | the same ones made at build time; no `/api/og` |
| Cache headers | set by `next.config.mjs` and the routes | whatever GitHub Pages sends |
| Everything else: the map, district and methods pages, downloads, embed, offline use | the same | the same |

The [background map](#the-background-map) and the [data layers](#the-data-layers)
are served with the site.

Two things the static build does that the server one does not need to:

- **A base path.** The site lives at `/SLMAP/`, not `/`. Next adds it to its own
  links and assets; every other root-relative URL goes through `withBase` in
  `apps/web/src/lib/base-path.ts`. `npm run check:export` fails the build if any
  link leads outside the base, to nothing, or through a redirect, and CI builds
  the export and tests it in a browser on every pull request.
- **A shared origin.** Every Pages project site of an owner is served from
  `<owner>.github.io`, so they share cookies, storage and the service worker's
  Cache Storage. `public/sw.js` therefore touches only URLs under its own base
  and deletes only caches named `slmap-*`.

## The background map

One PMTiles file, `sierra-leone-basemap.pmtiles`: 97 MB, all of Sierra Leone to
zoom 15. The Pages workflow makes it before every build, with
`pipeline/basemap/cut_basemap.py`, and it goes out with the site.

- **How old it is.** As old as the last deployment. Running the Pages workflow by
  hand, from the Actions tab, makes a new one of that day.
- **When Protomaps cannot be reached**, the copy that the site already has is
  carried over. If that fails too the site is published without a background map,
  the run says so in a warning, and the map draws the districts and the towns by
  itself.
- **What it weighs.** Of the 1 GB a Pages site may have, a tenth. A reader fetches
  70 to 300 KB of it for a view, and keeps that. The 100 GB a month that Pages is
  meant to send are more than 300,000 such views.
- **On a server instead of Pages**, run `npm run basemap` before the build, or put
  the file somewhere else and name it in `NEXT_PUBLIC_BASEMAP_URL`. That place has
  to answer range requests, and to send `ETag` and expose it to other origins:
  without an ETag it works, and is not kept for offline use.
- **Once there is a bucket** (ROADMAP 2.2), `cut_basemap.py` without `--out` writes
  the file where `publish.py` looks for it.

## The data layers

There is no bucket yet (ROADMAP 2.2). Until there is, the layers are made by the
Pages workflow and go out with the site, under `/layers/`.
`pipeline/site_layers.py` does it, before every build:

- **When nothing has changed, nothing is made.** The site keeps a list,
  `/layers/index.json`, with a digest of all that each layer was made from. If
  that is still what it would be made from today, the copy on the site is taken
  along. A push that has nothing to do with a layer costs a download.
- **A new month.** The workflow runs by itself on the 8th and on the 22nd. Digital
  Earth Africa usually has the last month out on the 5th, and now and then some
  weeks later. A month that comes late, or is made again, counts as a change too:
  the vegetation is then worked out anew, which takes six minutes or more, and shows
  the newest month that can be shown.
- **A new year.** The water record gets one each year: 2025 was made on 3 February 2026. The
  layer is then made again, which takes seven minutes or more.
- **A new rainy season.** Under water in the rains is made from counts, one for each
  season, and the workflow makes those as well, in a step before the layers:
  `pipeline/flood/rainy_seasons.py`. The counts lie on the site, under `/seasons/`, and
  nowhere else. Every deployment takes them along. On the 22nd of December the season
  that has ended is counted, which takes some minutes.
- **When the site does not give its counts**, for a quarter of an hour, the run stops
  there and nothing is published. The site stays as it is. A deployment without them
  would delete them, and a season that the bucket has lost pictures of could not be
  counted again. Run the workflow again when the site answers. After setting a domain of
  your own, wait until the site is there.
- **The first time all nine seasons are counted.** That is 77 GB of pictures. We expect
  it to take about an hour, and the site goes out after that. The step has two hours.
  When they are not enough, the layer is "not built yet" for now, the counts that are
  finished go out with the site, and the next run goes on from there. A push that comes in
  the meantime waits. For up to an hour after the site is out, GitHub may still tell somebody
  who looks that `/seasons/index.json` is not there. The next run asks in a way that gets round
  that.
- **When too many pictures of a season are missing** in the bucket, it is not counted. The
  map keeps the nine seasons that it has, and the run says so in a warning. In the west the
  seasons of 2027, 2030 and 2037 will have just as many passes as are asked for, so there one
  that fails is enough. The note beside `RAINS_MIN_PASSES` in `config.py` says what can be
  done then.
- **A changed setting**, in `config.py` or in the layer's legend, makes the layer
  again at the next push. So does a new outline of the country, in
  `data/sle-adm1.geojson`, and for the water record a new one of Freetown, in
  `data/sle-adm2.geojson`, or a new map of the towns in Digital Earth Africa's bucket.
  Low ground takes eight minutes or more. For the radar the settings that decide what is
  counted cost more than that: with a new one all nine seasons are read again. So they are
  with an outline that reaches into another square of 5.5 km. At 10 degrees north, where the
  border runs along the edge of such squares, a hair is enough for that.
- **When the source cannot be reached**, the copy on the site stays up, if it was
  made with the settings of today. If not, it goes: the methods page that goes out
  with it would give another number than the one it was made with. With no copy the
  layer is marked "Not built yet", and the run says so in a warning. The site goes
  out either way.
- **When the whole step breaks off**, because its ninety minutes ran out for one, the
  workflow runs `site_layers.py --keep`. That makes nothing. It takes along the
  layers that were finished by then, and for the others what the site has.
- **An older copy does not pass for a newer one.** The legend names the month. The
  manifest has the time of the run that made the site, `generated`, and a page
  that finds an older one in the reader's browser does not take it. A page that
  is open while the tiles are replaced asks for the manifest again.
- **When there is no new month for long**, the run says so in a warning, sixty
  days after the newest one ended. The source may have stopped, or moved to
  another folder, and the map would otherwise stay where it is without a word.
- **The checks come first.** The workflow runs the tests that hold every threshold
  to its methods page, and those of `site_layers.py` and `rainy_seasons.py`, before it
  makes a layer. If one fails nothing is published, and the site stays as it is.
- **The repository does not know.** In `data/manifest.json` as committed, every
  layer is `pending`. The workflow fills in what it has made, for that build. So
  `npm run dev` on a laptop shows no layers, unless you make them:
  `python pipeline/site_layers.py --site http://localhost:3000`, and do not commit
  the change to the manifest. Under water in the rains needs its counts there first. This
  takes them from the site, and counts nothing: `python pipeline/flood/rainy_seasons.py
  --site https://moseskolleh.github.io/SLMAP --keep`.

| | Size | From |
|---|---|---|
| Vegetation health, 90 m | 34 MB | 6 to 8 GB from Digital Earth Africa's bucket: the month, and the same month in every year since 2017. Less than 2 GB of it is on the disk at once |
| Where water has been seen, 30 m | 42 MB | 0.9 GB from the same bucket: two counts for every year since 2015. And 26 MB from another of theirs, for where the towns are |
| Under water in the rains, 22 m | 3 MB, and 33 MB for the counts | 77 GB from their bucket of radar pictures the first time, and 8 to 9 GB in every December after that. And 1.5 GB for what is left blank: rivers, towns, bare ground and slopes |
| Low ground, 30 m | 212 MB | 0.5 GB out of two archives at the University of Bristol |

With the background map that is about 420 MB of the 1 GB a Pages site may have. A
tile is some 30 KB, and a phone's screen shows four to eight.

**To take a layer off the map**, delete its line from `LAYERS` in
`pipeline/site_layers.py`. From the next deployment on it is neither made nor copied, and
the site has it as "Not built yet". README.md, CITATION.cff, the table of sources on the
page Data and some of the pages in `docs/` name the layers too, and have to be changed by
hand. For the radar's `git grep -ilE "in the rains|water-in-rains|rainy seasons"` finds them.
The two steps for the counts of the rainy seasons are better left as they are: counts that one
deployment does not take along are gone.

**Low ground is not in frames.** FABDEM may not be used commercially, and `/embed`
is meant for newspapers, whose pages are commercial. The layer says so in the
manifest, `"commercialUse": false`, and a frame that asks for it gets the map
without it. The code for a frame says why.

**GitHub stops the schedule** after sixty days without a commit in the repository,
and sends a mail first (ROADMAP 10.1). The site stays up, with the month it had.
Running the workflow by hand from the Actions tab brings it up to date, and the
button to start the schedule again is there too.

## The satellite pictures

"Satellite" and "Hybrid" are the only things on the map that the site does not
serve. They are [EOxCloudless](https://cloudless.eox.at): Sentinel-2 at 10 m, one
year of it with the clouds taken out, as tiles to zoom 14. A reader's browser
asks EOX for them once the reader has chosen one of the two, and not before.
`apps/web/src/lib/imagery.ts` has the address, the year and the credit.

- **It costs nothing, on a condition.** The
  [terms](https://cloudless.eox.at/license-non-commercial) let a site use the
  service directly for as long as that is not commercial and the credit is in
  sight. The [FAQ](https://cloudless.eox.at/documentation/faq) counts paid apps
  and *a government agency's internal use* as commercial. If Salone Watch starts
  to earn money, or an agency runs a copy of its own, these two views need a
  licence or have to go.
- **Not in frames.** `/embed` shows the map whatever its link says. It is meant
  for newspapers, and a newspaper's page is a commercial one.
- **No promises.** There is no uptime guarantee, and sudden traffic is slowed
  down or blocked. When the pictures do not come the map says so, and "Map" goes
  on working, because it has no part in this.
- **What it weighs.** 5 to 20 KB a tile. A phone's screen came to between 30 KB for
  the whole country and 100 KB for the middle of Freetown, of the reader's data
  and none of ours.
- **What a reader gives away.** EOX sees their address and what part of the
  country they are looking at, as with anything that is fetched from another
  site. With "Map" nobody but the host of the site does.

## The egress rule

The same 500GB month costs **$0 on R2** and about **$45 on S3**. Never put tiles
on S3. Never stream a raster through a Vercel function. Put a Cloudflare custom
domain in front of the R2 bucket so egress stays zero-rated.

## The staging hop

Earth Engine has no R2 target: its image exports out of Earth Engine go to
Google Cloud Storage or Drive, and direct pixel download is size-limited. So
every raster goes Earth Engine → a GCS staging bucket (`GCS_STAGING_BUCKET`) → downloaded by the
Actions job → repackaged → uploaded to R2 by `publish.py`. It is the one hop in
this design that is not zero-rated by construction: GCS bills storage and
internet egress, and its free tier applies only in certain US regions.

The intended use should fit, but that is an estimate, not a measurement. The
flood-frequency export covers the whole bounding box at 30m — about 139 million
pixels in two float32 bands, roughly 1.1 GB before GeoTIFF compression — and it
only needs to stay in the bucket until it has been copied to R2. Nothing deletes
it yet; the download step does not exist. Confirm the current GCS free tier, create the
bucket in a region it covers, set a lifecycle rule that deletes objects after a
few days, and record the first real month's bill here. ROADMAP 3.2.

## Traps

- **Git LFS is 1GB free.** Never put geodata in Git. Object storage only.
- **Scheduled Actions auto-disable after 60 days of repo inactivity.** A monthly
  commit or a keepalive job prevents the silent death.
- **Vercel Hobby is licensed non-commercial.** Once grant money is flowing you are
  in a grey area — move to Pro ($20/mo) or apply to their OSS programme. Don't
  discover this mid-grant.
- **Set a spend cap on day one.** Both Vercel and Cloudflare offer spend
  management. A viral flood story is exactly when a bill appears and exactly when
  you least want the site down.

## Credit programmes worth applying to

- **Cloudflare Project Galileo** — free enterprise protection for public-interest,
  humanitarian and journalism projects. This one plausibly qualifies.
- **Vercel OSS Program** — Pro credits for qualifying open source.
- **AWS Open Data Sponsorship** — AWS pays storage *and* egress for qualifying open
  datasets. High bar; apply once there's a track record.
- **GitHub Education** — any university affiliation unlocks Pro plus partner credits.
- **Digital Public Goods Alliance** registration — an achievable credential that
  strengthens grant applications.

Verify all tiers before committing. Pricing moves.

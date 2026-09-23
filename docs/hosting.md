# Hosting

Target: **~$10/year**, which is the domain. Everything else has a free tier that
this project should fit inside — the Earth Engine → GCS staging hop is the one
not yet measured; see [The staging hop](#the-staging-hop).

| Layer | Service | Free tier | Notes |
|---|---|---|---|
| Code | GitHub | Unlimited public repos | **Public repo → unlimited Actions minutes.** Use an org, not a personal account. |
| Pipeline compute | GitHub Actions | Unlimited (public) | 2 vCPU / 7GB / 14GB disk, 6h per job |
| EO compute | Google Earth Engine | Free, non-commercial + research | Register the project for non-commercial use |
| Export staging | Google Cloud Storage | Small free tier, region-limited | Earth Engine cannot export to R2, so rasters stage here first. **Unverified against the ~$10/year claim** — see below |
| EO compute (alt) | DE Africa Sandbox, MS Planetary Computer | Free | Hosted JupyterLab, archives pre-mounted |
| Published datasets | Source Cooperative (Radiant Earth) | Free for open data | Geo-native, citable. Built for exactly this. |
| Operational tiles | Cloudflare R2 | 10GB storage | **$0 egress, permanently.** Then ~$1.50/100GB/mo. |
| Web app | Vercel Hobby | 100GB bandwidth | Non-commercial licence — see warning below |
| CDN / WAF / analytics | Cloudflare | Free | Web Analytics is cookieless → no consent banner |
| Database | none in v1 | — | Static JSON is the database at 190 chiefdoms |
| Database (later) | Supabase or Neon | 500MB, PostGIS | Add when users submit things |
| DOI + archive | Zenodo | Free, 50GB/record | Wire to GitHub Releases, auto-mints a DOI per release |
| Errors | Sentry | 5k events/mo | |
| Domain | Cloudflare Registrar | ~$10/yr | Sold at cost, free WHOIS privacy |

## The egress rule

The same 500GB month costs **$0 on R2** and about **$45 on S3**. Never put tiles
on S3. Never stream a raster through a Vercel function. Put a Cloudflare custom
domain in front of the R2 bucket so egress stays zero-rated.

## The staging hop

Earth Engine has no R2 target: its batch exports out of Earth Engine go to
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

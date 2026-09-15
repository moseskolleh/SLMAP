# Hosting

Target: **~$10/year**, which is the domain. Everything else has a free tier that
this project fits inside.

| Layer | Service | Free tier | Notes |
|---|---|---|---|
| Code | GitHub | Unlimited public repos | **Public repo → unlimited Actions minutes.** Use an org, not a personal account. |
| Pipeline compute | GitHub Actions | Unlimited (public) | 2 vCPU / 7GB / 14GB disk, 6h per job |
| EO compute | Google Earth Engine | Free, non-commercial + research | Register the project for non-commercial use |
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

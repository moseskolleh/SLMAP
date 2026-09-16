# Administrative boundaries

**Status:** BLOCKED — do not publish per-unit statistics on the current file.

## The problem

`pipeline/boundaries/fetch_admin.py` used to pull geoBoundaries gbOpen SLE, and
what came back was the **pre-2017 administrative structure**. The files
currently in `data/` are still that vintage:

| Level | geoBoundaries returns | Sierra Leone actually has | Missing |
|---|---|---|---|
| ADM1 Province | 4 | 5 | North West Province |
| ADM2 District | 14 | 16 | Falaba, Karene |
| ADM3 Chiefdom | 165 | 190 | 25 chiefdoms |

Sierra Leone reorganised in 2017: **Falaba** was split from Koinadugu,
**Karene** from Bombali, and **North West Province** was created from part of
Northern Province. Chiefdom count rose from 149 to 190 across the same reform.

## Why this matters more than it looks

This is the join key for every statistic the project will ever publish. Get it
wrong and:

- **Falaba and Karene do not exist.** Two districts of real people report as
  part of their former parents. Any "district worst affected by flooding"
  ranking is wrong, and wrong in a way nobody can see from the map.
- **Population totals silently misallocate.** Exposure counts land in the wrong
  administrative unit — and that is the number most likely to be quoted.
- **It will not reconcile with government data.** Stats SL, NDMA and every
  ministry use the post-2017 structure. A dataset that cannot be joined to
  official figures is one a Sierra Leonean institution cannot use, which
  defeats the purpose.

A boundary error is quiet. Everything renders, every number computes, and the
map looks completely fine. That is what makes it dangerous.

## The fix

Use **OCHA Common Operational Datasets — Administrative Boundaries (COD-AB)**
for Sierra Leone, published on HDX. COD-AB is the humanitarian community's
reference boundary set, is maintained against the current structure, and is what
NDMA and the UN clusters already use — so the join to official data works by
construction.

`pipeline/boundaries/fetch_admin.py` pulls it from the ITOS feature service that
hosts COD-AB on OCHA's behalf. That route is chosen over the HDX shapefile
bundle because it is plain HTTP and JSON, so the fetcher stays stdlib-only and
runs before anyone has installed a GIS stack.

### P-codes are the actual fix

The count is the visible problem. The deeper one is that geoBoundaries has no
**p-code** — the stable identifier that government and humanitarian data is
keyed on. Its `shapeID` is not one, and a name is not a key: "Western Area
Urban" is spelled several ways across published Sierra Leone datasets, so any
join on a name is a join that silently drops rows.

Every feature written by the fetcher carries four properties and nothing else:

| Property | Meaning |
|---|---|
| `pcode` | The unit's p-code. **This is the join key.** |
| `name` | English name, for display only. Never join on it. |
| `parent` | The parent unit's p-code. `null` at ADM1. |
| `level` | `adm1`, `adm2` or `adm3`. |

COD-AB ships a column per language and per level; keeping all of it would
triple the file size for no benefit. The reduction is recorded in
`data/boundaries-provenance.json`, written on every fetch alongside the source
URL, the service layer ids and the fetch date.

### What is verified on arrival

The fetcher writes nothing unless all of the following hold. A partial write is
worse than no write, because it looks like success.

- Counts are exactly 5 / 16 / 190.
- A unit named **Falaba**, one named **Karene**, and a province matching
  **North West** are all present. Counting alone would accept a file with
  sixteen districts, none of them the right ones.
- Every p-code is present and unique.
- Every ADM2 points at an ADM1 that exists, and every ADM3 at an ADM2 that
  exists. A dangling parent breaks every roll-up from chiefdom to district,
  which is how every published statistic gets aggregated.
- Every feature has a geometry.

`.github/workflows/ci.yml` runs `pipeline/boundaries/check_vintage.py` on every
commit, which checks this, not a human. Its job is narrower and blunter: it
fails when the repository could publish a per-unit statistic on boundaries of
the wrong vintage — when the manifest's counts disagree with the files on disk,
or when the counts are wrong and the manifest does not declare itself
`blocked`. Wrong counts, honestly declared, pass with a warning, because a
permanently red build is one nobody reads. `publish.py` enforces the other
half by refusing to promote any layer carrying a per-unit number while the
manifest is blocked.

Keep geoBoundaries as the fallback only — `--source geoboundaries`, which
writes `pcode: null` on every feature rather than emitting a field that looks
like a key and is not — and only with the vintage stated on the face of the
map.

## Do not

Do not hand-patch the missing units by splitting existing polygons. The
boundaries of Falaba and Karene are legally defined; approximating them would
produce a file that looks authoritative and isn't.

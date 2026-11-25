# Administrative boundaries

**Status:** provinces and districts current; **chiefdoms BLOCKED** — no
per-chiefdom statistic may be published.

## The question

*Which administrative unit does this place belong to?*

Every per-unit number this project will ever publish — people in the flood
zone by district, a ranking of the worst-affected areas — is a join between a
raster and these polygons. Get the polygons wrong and the number lands in the
wrong place.

## Source

**OCHA Common Operational Datasets — Administrative Boundaries (COD-AB)** for
Sierra Leone, version 02, published on HDX by OCHA's Field Information Services
from boundaries supplied by the Government of Sierra Leone. Reviewed for
accuracy and completeness on 30 October 2025.

| Property | Value |
|---|---|
| Dataset | [Sierra Leone - Subnational Administrative Boundaries](https://data.humdata.org/dataset/cod-ab-sle) |
| File | `sle_admin_boundaries.geojson.zip` — the exact file landed is recorded by SHA-256 in `data/boundaries-provenance.json` |
| Licence | **CC BY-IGO** — attribute OCHA and the Government of Sierra Leone |
| Fetched by | `pipeline/boundaries/fetch_admin.py` |

COD-AB is the humanitarian community's reference boundary set and is what NDMA
and the UN clusters use, so a join to their figures works by construction.

## What landed, and what did not

| Level | Sierra Leone has | COD-AB v02 has | Status |
|---|---|---|---|
| ADM1 Province | 5 | 5 | ✅ current |
| ADM2 District | 16 | 16 | ✅ current |
| ADM3 Chiefdom | 190 | 167 | ⛔ **blocked** |

Sierra Leone reorganised in 2017: **Falaba** was split from Koinadugu,
**Karene** from Bombali, and **North West Province** was created from part of
Northern Province. The same reform restored 41 chiefdoms that colonial
administration had merged, taking the count from **149 to 190**.

COD-AB has the 2017 provinces and districts. Its third level does not have the
190 chiefdoms. It has 167 units: the 149 pre-2017 chiefdoms, re-parented into
the 2017 districts, plus city councils and the Western Area's rural districts
and urban wards. Counted per district, every province-side district holds its
pre-2017 chiefdoms.

So, as decided on 2026-11-25:

- **Provinces and districts land, unblocked.** Per-district statistics may be
  published on them.
- **Chiefdoms land, blocked.** The file is written — it is still the only
  chiefdom geometry with p-codes and a correct parent district — and the map
  can draw it for orientation, with a warning. Nothing may report a figure
  against it. The reason is in `data/manifest.json`, on the level itself.
- The blocked state follows the **count**, not a flag. The day COD-AB carries
  the 190, re-running the fetcher lands chiefdoms unblocked with no change to
  the fetcher. The tests that record today's blocked state then fail on
  purpose and must be updated in the same commit — see below.

A source with all 190 chiefdoms — Statistics Sierra Leone, the Electoral
Commission, or the Ministry of Local Government — is the way to unblock the
level sooner (ROADMAP 10.8). Do not build one by splitting COD-AB polygons.

## Processing

Every feature is reduced to four properties:

| Property | Meaning |
|---|---|
| `pcode` | The unit's p-code. **This is the join key.** |
| `name` | English name, for display only. Never join on it. |
| `parent` | The parent unit's p-code. `null` at ADM1. |
| `level` | `adm1`, `adm2` or `adm3`. |

COD-AB ships a column per language and per level, most of them empty for
Sierra Leone. They are dropped so that the p-code is the only key a consumer
can find. Keeping them would add under 1% to the province and district files
and about 5% to the chiefdoms.

**A spelling correction.** COD-AB spells Falaba District "Fabala". The
fetcher corrects it for display, keyed by p-code (`SL0206`) so the correction
can only ever touch that unit, and keeps the source spelling on the feature as
`source_name` and in the provenance file. If upstream fixes the spelling the
correction becomes a no-op and the fetcher says so.

**Coordinates are rounded to 6 decimal places** (about 0.1 m). COD-AB ships 15
— nanometres — and the rounding roughly halves every file. Neighbouring units
share identical source vertices, so their shared edges round identically and
stay coincident. The fetcher removes the zero-length edges rounding can
create, and refuses a file in which rounding has left a ring with fewer than
four positions, a repeated vertex, or no area. A vertex rounded onto another
edge of its own ring is not detected — that needs a segment test too slow for
pure Python on rings this size — and the landed files were checked for it once,
externally, and have none.

**The `_em` files are not used.** The bundle also carries an edge-matched
variant, clipped to agree with neighbouring countries for cartography. OCHA is
explicit that it does not replace the authoritative set.

The districts file is 0.86 MB of GeoJSON, against 0.32 MB for the simplified
geoBoundaries file it replaced. That is a real cost on 3G; the fix is vector
tiles (ROADMAP 1.4), not simplifying the geometry by hand.

## Validation

What is verified on arrival.

The fetcher writes nothing unless all of the following hold. A partial write is
worse than no write, because it looks like success.

- Provinces and districts are exactly 5 and 16. Chiefdoms at any other count
  than 190 land blocked, with the reason.
- A province matching **North West**, and districts named **Falaba** and
  **Karene**, are present. Counting alone would accept sixteen districts, none
  of them the right ones.
- Every p-code is present and unique.
- Every ADM2 points at an ADM1 that exists, and every ADM3 at an ADM2 that
  exists. A dangling parent breaks every roll-up from chiefdom to district.
- Every feature has a geometry, and no ring has collapsed to fewer than four
  positions, a repeated vertex, or zero area.
- A level that lands blocked has at least as many units as Sierra Leone had
  before 2017 (149 chiefdoms). Fewer is a broken file, not an older vintage,
  and is refused.
- Every archive member is a GeoJSON FeatureCollection, and the admin level ids
  in the manifest are unique.

`.github/workflows/ci.yml` runs `pipeline/boundaries/check_vintage.py` on every
commit. It fails when a level's count disagrees with the file on disk, or when a
level is the wrong vintage and neither the level nor the whole set is declared
`blocked` with a reason. `publish.py` refuses to promote a per-unit layer whose
`adminLevel` is blocked, or one that does not declare its `adminLevel` while
any level is.

## Known failure modes

- **Chiefdoms are pre-2017.** The central limitation, stated above. A
  chiefdom drawn on this map may since have been split in two.
- **Names are not keys.** "Western Area Urban" is spelled several ways across
  published Sierra Leone datasets; COD-AB itself misspells Falaba. Join on
  p-codes.
- **The Western Area is not chiefdoms.** At the third level it is rural
  districts and urban wards. A "per-chiefdom" table that includes them is
  comparing different kinds of unit.
- **Upstream can change under us.** HDX is versioned by date, not pinned by
  URL. The fetcher compares the file's SHA-256 with the one recorded last time
  and says loudly when it has changed; it does not refuse, because upstream
  corrections are the point of re-fetching. Review `git diff data/` before
  committing a changed landing.

## When COD-AB carries the 190

Re-run `python3 pipeline/boundaries/fetch_admin.py --write-manifest`. The
chiefdom level lands `ok` with no change to the fetcher. These tests pin
today's blocked state and must be updated in the same commit — they fail on
purpose so the change cannot be made by accident:

- `pipeline/tests/test_boundaries.py`: delete the strict-xfail on
  `test_chiefdoms_are_the_current_vintage`; update
  `test_chiefdoms_are_blocked_and_districts_are_not` and the `blocked_levels`
  assertion in `test_provenance_records_exactly_what_was_landed`.
- `pipeline/tests/test_manifest.py`: the "a level blocked with no
  explanation" case.
- `pipeline/tests/test_publish.py`: the tests that hold a layer on `adm3`.
- `apps/web/tests/manifest.test.ts`: "blocks chiefdoms and nothing else" and
  "rejects a level blocked with no explanation".

Then update this page, `MAY_LAND_BLOCKED`'s reason in `fetch_admin.py` if it
is still needed at all, and ROADMAP 1.1.

## Do not

Do not hand-patch the missing chiefdoms by splitting existing polygons. The
boundaries of the 2017 chiefdoms are legally defined; approximating them would
produce a file that looks authoritative and isn't.

## Citation

OCHA Field Information Services Section, *Sierra Leone - Subnational
Administrative Boundaries* (COD-AB v02), from the Government of Sierra Leone.
Humanitarian Data Exchange, CC BY-IGO. https://data.humdata.org/dataset/cod-ab-sle

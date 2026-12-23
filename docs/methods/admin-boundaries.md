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
- The blocked state follows the **count**, not a flag. A file with exactly 190
  units at that level lands unblocked with no change to the fetcher, and the
  tests that record today's blocked state then fail on purpose and must be
  updated in the same commit — see below.

A source with all 190 chiefdoms — Statistics Sierra Leone, the Electoral
Commission, or the Ministry of Local Government — is the way to unblock the
level sooner (ROADMAP 10.8). Do not build one by splitting COD-AB polygons.

## The December 2026 release, and why it has not landed

On 18 December 2026 HDX replaced the bundle, in place, with a different file
(SHA-256 `bf6a295e…22af0`). It may be the chiefdom set this project has been
waiting for. It has not landed, because it also changes the join key.

**What it changes**

- **Every p-code.** `SL0206` is now `SLE.002.004`. The old code survives only in
  a side column (`adm1_srcid`, `adm2_srcid`), and at chiefdom level that column
  is empty. Every shared link and every table keyed on the old codes would stop
  matching, and nothing would say so.
- **The third level.** 209 units: 17 are city councils and Western Area units,
  and 192 are chiefdoms. Two of the 192 are small remainders with the names of
  pre-2017 chiefdoms, beside the chiefdoms those were split into: *Gbendembu
  Ngowa* (11.6 km², Bombali) and *Bureh Kasseh Ma* (20.3 km², Port Loko). Set
  those aside and there are 190, which is the legal number. That is a count. The
  names have not been checked against an official list.
- **Some district borders.** Bombali loses 281 km² (4,000 to 3,718 km²), Karene
  gains 263 km² (5,522 to 5,786 km²) and Kambia gains 36 km². The other thirteen
  overlap their present outlines by 98.8% or more.
- **Names.** Falaba is spelled correctly. "Western Area Rural" and "Western Area
  Urban" have become "Western Rural" and "Western Urban".

**What is unclear.** HDX still describes the dataset as version 01, valid from 17
January 2023, and gives its source as "OCHA (SSL) revised by WFP".

**What stops it landing by accident.** `fetch_admin.py` refuses a file that drops
any p-code already in `data/`, and writes nothing. `--accept-new-pcodes`
overrides that.

**What adopting it would take**

1. Ask OCHA, through the contact on HDX, whether the new codes are final and
   whether the two remainders are meant to be there.
2. Check the 190 names against Statistics Sierra Leone, the Electoral Commission
   or the Ministry of Local Government (ROADMAP 10.8).
3. Decide the key. Keeping the old codes at province and district level, from the
   side columns, keeps every existing link working. Chiefdoms need the new ones:
   they are different units.
4. Say on this page that the district borders moved, and when.

## A second trap: population tables that reuse the codes

The official population tables on HDX (`cod-ps-sle`, 2020 projections) use the
fourteen districts from before 2017 and give them p-codes that look like these.
Some mean the same district and some do not:

| P-code | In `cod-ps-sle` | Here |
|---|---|---|
| `SL0201` | Bombali, before Karene was split from it | Bombali, after |
| `SL0203` | Koinadugu, before Falaba was split from it | Koinadugu, after |
| `SL0202` | Kambia | not used; Kambia is `SL0501` |
| `SL0204` | Port Loko | not used; Port Loko is `SL0503` |

Join the two on p-code and it runs. Most rows match, Bombali and Koinadugu are
quietly wrong, and four of today's districts (Falaba, Kambia, Karene and Port
Loko) get no figure. No population is published here for that reason.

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

**What the map draws is a smaller copy.** The districts file is 0.86 MB of
GeoJSON, 271 KB compressed, which is a real cost on 3G. The map is sent the
same lines as TopoJSON instead, 85 KB compressed: each shared border once
rather than twice, on a grid that moves a point by less than 3 m. The lines are
not simplified. The files to download are the full ones.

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
- **Upstream can change under us, and has.** HDX is versioned by date, not
  pinned by URL. The fetcher compares the file's SHA-256 with the one recorded
  last time and says loudly when it has changed. It does not refuse for that
  alone, because upstream corrections are the point of re-fetching; it does
  refuse a file that drops a p-code. Review `git diff data/` before committing a
  changed landing.

## When COD-AB carries the 190

Re-run `python3 pipeline/boundaries/fetch_admin.py --write-manifest`. A file with
exactly 190 units at chiefdom level lands `ok` with no change to the fetcher. The
December 2026 release does not qualify as it stands: its third level mixes the
chiefdoms with 17 city and Western Area units, so the count never reads 190. These
tests pin today's blocked state and must be updated in the same commit — they fail
on purpose so the change cannot be made by accident:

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

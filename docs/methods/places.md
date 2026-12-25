# Place names

**Status:** in use, for the search box and the towns on the map.

## The question

*What is this place called, where is it, and which district is it in?*

Every place carries the p-code of its district, so a list of villages can be
joined to any table that is kept by district.

## Source

| Places | Source | Licence |
|---|---|---|
| 8,732 settlements: 6 cities, 62 towns, 1,536 villages, 7,104 hamlets and 24 neighbourhoods of Freetown | [OpenStreetMap](https://www.openstreetmap.org/copyright), from the [Humanitarian OpenStreetMap Team's export on HDX](https://data.humdata.org/dataset/hotosm_sle_populated_places) | ODbL 1.0 |
| 38 neighbourhoods of Freetown | OCHA COD-AB, level 4 (see [administrative boundaries](admin-boundaries.md)) | CC BY-IGO |
| Freetown, Kroo Bay, Kissy and Wellington | US National Geospatial-Intelligence Agency, [GEOnet Names Server](https://geonames.nga.mil/geonames/GNSHome/index.html) | none required; credit asked |
| Culvert | [Sam-Mbomah and others, 2025](https://doi.org/10.4102/jamba.v17i1.1904), a study of settlements in Freetown | a fact; cite the study |

The exact files read are recorded by SHA-256 in `data/places-osm.json` and
`data/places-freetown.json`. They are two files because they carry two licences.
OpenStreetMap's is share-alike: merged, the whole would have to be ODbL. They
are joined in the reader's browser and nowhere else.

## Processing

`pipeline/places/build_gazetteer.py` does the following, in this order.

1. Keeps the OpenStreetMap places tagged city, town, village or hamlet that have
   a name. Isolated dwellings are left out: they are somebody's house. So are
   places the mapper describes as abandoned.
2. Works out the district from the position and the district boundaries in
   `data/`. The export has district columns of its own, which are not used: they
   follow whatever boundary file the exporter had. A place mapped up to 1 km
   outside every district is given the nearest one, because every source draws
   the coast differently. Further out it is dropped.
3. Keeps one entry where a place was mapped twice: the same name within 1 km.
   The larger kind wins. Against the Freetown list the distance is 5 km, since a
   section of the city is kilometres across.
4. Calls a place inside Freetown a neighbourhood, whatever it was tagged.
5. Lists a town mapped as "X Town" outside Freetown as X, and keeps the mapped
   name for the search. That is Lungi and Bumbuna.
6. Rounds positions to 4 decimal places, about 11 metres.

A build with fewer than 7,000 places is refused as a broken export. So is one
that would lose an id used in links people have already shared.

## Validation

The positions were compared with the GEOnet Names Server on 23 December 2026, by
looking for the same name within 10 km.

| Kind | Places | Same name found | Half are within | Nine in ten are within |
|---|---|---|---|---|
| Cities and towns | 68 | 57 | 0.6 km | 1.3 km |
| Villages | 1,536 | 637 | 0.7 km | 1.4 km |
| Hamlets | 7,104 | 6,080 | 0.6 km | 1.2 km |

One town is further out than 2 km: Tongo, at 3.4 km.

**This is a check on positions, not a second opinion on names.** Three in four
hamlets in OpenStreetMap give the same names server as their source, so agreement
there was to be expected. Where a village has no match, that may mean a different
spelling as easily as a mistake.

## Known failure modes

- **A place that is not on the map may well exist.** OpenStreetMap is what
  volunteers have mapped, so the number of villages in a district says as much
  about the mapping as about the district. Do not compare districts by it.
- **City, town, village and hamlet are a mapper's judgement**, not a population
  class and not a legal status.
- **Spelling varies.** The search forgives a letter or two. A list that is
  matched to another by name alone will miss places, and will confuse others:
  fifteen hamlets in Moyamba District are called Nyandehun.
- **Neighbourhood positions are a point inside the section**, not its centre or
  its main road.
- **A position can be wrong, and nothing shows it.** Culvert's was entered by hand and stood 3 km
  to the south-east of the settlement until 25 December 2026. OpenStreetMap now has a place of
  nearly that name, Colbot, 220 m from where the study puts it.
- **A place on a border may be given the wrong side of it.** Neither the lines
  nor the points are exact enough to settle that.

A mistake in OpenStreetMap can be corrected there, by anyone, and arrives here
with the next build.

## Citation

© OpenStreetMap contributors, ODbL 1.0, for the settlements. OCHA COD-AB and the
Government of Sierra Leone, CC BY-IGO, for the neighbourhoods of Freetown.

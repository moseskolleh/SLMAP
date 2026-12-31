# Reported floods in towns

**Status:** on the map, as marks that can be switched on over any layer. An AI model read the
reports and made the list, and others compared it with them, last on 30 December 2026. No person
has checked it yet.

## The question

*Which places in the towns of Sierra Leone were flooded, as news and aid reports say, and when?*

A flood in a town comes and goes within hours, under cloud and between houses. No satellite that
we checked shows it: neither [the ordinary pictures](../flood-check.md) nor
[the radar](../radar-check.md). So the towns are blank on both maps of water on this site. What
there is for them is what people have written down.

**The marks are reports, not a flood map.** Each stands for a place that at least one published
report names as flooded. It has a link to the report, and the day where the report gives it. A
place without a mark may flood just as well. It may be that nobody wrote about it, or that we did
not find what they wrote.

**More floods in the list do not mean more floods.** Kroo Bay has the most. It is also the place
that reporters and aid agencies go to first. The list cannot say which place floods most often,
nor whether floods are getting more frequent.

**It is not a warning.** All of these floods are over.

## Source

| Who published it | Reports used | Floods they name |
|---|---|---|
| Sierraloaded | 52 | 69 |
| Sierra Leone Telegraph | 11 | 44 |
| National Disaster Management Agency | 5 | 8 |
| Red Cross (IFRC) | 4 | 23 |
| FloodList | 4 | 4 |
| World Bank | 3 | 33 |
| United Nations (OCHA) | 2 | 6 |
| ACAPS | 1 | 3 |
| The New Humanitarian (IRIN) | 1 | 1 |
| UNICEF | 1 | 1 |

A report can name several places, and a flood can be in several reports, so the last column adds
up to more than there are floods. For five floods in six we have one publisher only.

| Property | Value |
|---|---|
| The list | [data/reported-floods.json](https://github.com/moseskolleh/SLMAP/blob/main/data/reported-floods.json), [as a page](https://moseskolleh.github.io/SLMAP/floods/) and [as a table](https://moseskolleh.github.io/SLMAP/data/) for a spreadsheet |
| Years | 2005 to 2026. Before 2014 there are six floods, all from the lists in a study of the World Bank |
| Positions | [OpenStreetMap](https://www.openstreetmap.org/copyright). One is from OCHA COD-AB, level 4 |
| Licence | ODbL 1.0, because the positions are OpenStreetMap's. The reports belong to those who wrote them. We took from them the place, the day and what was flooded, and no sentence |

**How we looked.** On 23 to 25 December 2026 we went through the archives of the news site
Sierraloaded (from March 2015), of the Sierra Leone Telegraph (from January 2012) and of the
National Disaster Management Agency (from August 2021). Their own search was asked for "flood",
for the words that go with it, such as downpour, submerged and overflow, and for the names of
towns and neighbourhoods. That gave 6,073 articles. All of them were searched again for words
about water, the headlines of the rainy months were all read, and about 240 articles were read in
full. On ReliefWeb we looked for the reports of the Red Cross, the United Nations and others, and
we looked at FloodList. All of that is in English.

## Processing

There is no program that finds floods in the news. An AI model read the reports one by one and
wrote down what they say, by these rules.

1. **What counts.** The report says that the named place was flooded, submerged or under water,
   that water ran through its homes or streets, or that people were cut off by water. It does not
   count when a report names only a landslide, mud, a fallen wall or a danger, or a place where
   help was given out.
2. **One entry is one flood at one place.** Several reports of it are one entry with several
   links. At least one of them names the place, though some spell it in another way. A few of the
   others only describe it, as "the city's port area" for Cline Town, or "Freetown's main hospital"
   for Connaught Hospital, or name only the town that it is in, as for Tombo Park in July 2024.
3. **The day** is the day of the flood, where the report says it or it follows from "yesterday" or
   "last Sunday". Where it does not, the entry says so: it has the day of the report, a month, or
   the days between which it was. The government's statement of 16 September 2015, which names most
   of the places of that flood, says "the past couple of days". For them we took 15 and 16
   September, the days that the United Nations' report has.
4. **What was flooded** is there only when the report says it of this place and this flood. Often
   the report says that a place flooded, and no more. Then the entry says no more either.
5. **The place** is the smallest one that the report names and that we could find on a map.
6. **Nothing about people.** The list itself has no names, no house numbers and no numbers of dead.
   The reports have them, and some have them in their web address too.

**Towns only.** The list has places in ground that the two maps of water leave blank, as Freetown,
another town or a large village. For villages and river plains those maps are the better record.

### How sure a position is

| The mark | What it means | Places |
|---|---|---|
| **The place** | The neighbourhood, the building or the landmark that the report names. The mark is a point in it, and not how far the water came | 50 |
| **Along a road** | The report names a road or a stream. The mark is a point on it, and does not show where along it the water was | 21 |
| **In a town** | The report names the town, or several parts of it that lie far apart or that we could not find. The mark is in the middle of the town, and in Kailahun at its market | 11 |

### The table

[The table](https://moseskolleh.github.io/SLMAP/data/) has the same list, with one row for each
flood at each place.

| Column | What is in it |
|---|---|
| `position` | `place`, `road` or `town`, as above. `none`: it is not on the map, and `position_note` says why |
| `date_kind` | `day`: the report gives the day. `month`: only the month. `between`: it was on one or more of these days. `reported`: the report does not say when, and `latest_day` is its own day |
| `earliest_day`, `latest_day` | The first and the last day on which the flood can have been. They do not say how long it lasted |
| `flooded` | What the report says was under water. `river`: a river came over its banks. `cut-off`: people were cut off by the water. Empty: the report does not say |
| `parts_named` | The streets or quarters of the place that the report names |

### Reported, but not on the map

These are in the list without a mark, because we could not tell where they are.

- **Not found on a map**, in Freetown: **Moyiba** (16 September 2015 and 2 August 2019), **Falcon
  Bridge** (15–16 September 2015), **Leone Oil facility, Kissy** (9–10 May 2023), **Metchem** (3
  August 2026), **Pentagon** (14 August 2017) and **Walter Street** (August 2019). And in Kenema
  District: **Coker Town, Kpetewoma Section** (June 2019). The report names the chiefdom, Nongowa,
  and no town.
- **Found, but too long for a mark:** **Cockerill Bay** and **Bai Bureh Road** (15–16 September
  2015). The reports do not say where along the bay, or along 10 km of road, the water was.
- **The highway between Freetown and Waterloo, from the PK Oil mill** (13 July 2014). We did not
  find the mill.

If you know where one of them is, please [tell
us](https://github.com/moseskolleh/slmap/issues/new?template=mistake.yml).

### Left out

- **Lists that mix floods and landslides** without saying which place had which. The longest is
  the Red Cross's of August 2022. For the same reason a list of 16 September 2015 does not count
  for Bonga Town, Congo Town, Dwarzark and Mabella.
- **Regent on 14 August 2017, for the landslide.** The World Bank's report says that homes in the
  lower part were flooded before the hillside came down, and that is what the list has.
- **Walls and houses that fell in the rain**, as at Spur Loop and Sea View on 11 September 2022,
  rubble and mud on a road, drains that overflowed, and a cemetery by the beach that was washed
  out.
- **Cline Town on 9–10 May 2023**, where a wall fell. One report says that flooding brought it
  down, and another that it was the rain.
- **Places that were only visited or only named as in danger**, such as Aberdeen Creek on 3 August
  2026, and five places on 8 July 2024.
- **Reports with no day, or with no place**, such as "streets in the city centre", floods with
  nothing but a year, and those that come "every year".
- **Rows that name only a district**, as many of 2015 do, and names that fit several places, such
  as Gbaima in Bo District in June 2019.
- **A later report with no day, when the flood may be in the list already.** One of 28 September
  2022 is about floods in Somalia Town and Tengbeh Town. Tengbeh Town has the flood of 28 August.
- **One report that we could not open**, of a flood in Kenema on 16 October 2023.

### Adding a flood

Copy an entry of the file that is like yours, and change it by the rules above. What each key
means is in `apps/web/src/lib/floods.ts`. `ref` is the place's number in OpenStreetMap, with `n`
before it for a node and `w` for a way. The report goes under `sources`, and the flood under its
place, the newest first. Leave `checked` as it is: that is the day on which the whole list was last
compared with its reports.

Then correct the figures on this page. In `apps/web`, run `npm run krio-sheet` if the entry has
words in Krio, and `npm test`. Those tests and the ones in
`pipeline/tests/test_reported_floods.py` find a day that cannot be, a place in the wrong district,
a word that the site does not have and nearly every figure here that no longer fits. Whether the
entry says what the report says, only a reader can tell.

## Validation

- **Read twice.** Other AI models, which had not made the list, compared its entries with each of
  their reports, in 179 pairs. 122 were right as they stood. In most of the others the entry said
  more than the report about what was flooded, or in which streets. Each was compared with the
  report once more and corrected or taken out.
- **Then again, the whole list.** Six others compared the corrected list with all of its reports,
  in 221 pairs. They found one entry that was wrong: a flood in several parts of Kailahun stood at
  its market. And they had 27 small points, such as a word that was missing or a day that was
  firmer than the report. We changed 20 of the 28 and left eight, where the report can be read in
  two ways. They named seven floods that might be missing. One of them, at Sulima in 2019, was
  added.
- **And a third time**, when the marks were on the map. Another AI model compared all 159 entries
  with their reports, and a second one went through what it had found. Every day was right, and
  every place is named in at least one of its reports. But a health centre stood in the list as a
  hospital, a flood at Tombo Park stood at Waterloo, and the United Nations' report was given for
  14 floods of September 2015 whose places it does not name. All of that is corrected. The 30
  entries that this changed were compared once more, and at three of them something was corrected
  again.
- **The positions** were compared with OpenStreetMap one by one. Of 75 places 20 were changed: a
  mark that stood on the wrong end of a road, one beside the place that the report means, or one
  that claimed to be a place and is a road.
- **Against the two maps of water.** Every place lies in ground that they leave blank, so the marks
  and the colours never speak about the same ground.

**No person has checked the list yet.** Nobody went to the places, and nobody asked the people who
live there.

## Known failure modes

- **Many floods are missing.** Most of them, probably. 2010, 2011, 2012, 2018 and 2020 have no
  entry at all: we found no report with both a place and a day or a month. That does not mean that
  those years were dry.
- **Four districts have no place in the list:** Bonthe, Falaba, Kambia and Karene.
- **Freetown has three quarters of the places.** Most of the news is written there.
- **Three in five of the reports are by one news site.** What we could search of it begins in March
  2015, has nothing of 2017 and 2018, and little of the years beside them.
- **Other newspapers, radio, videos and social media were not searched**, and nor was anything in
  Krio.
- **One flood can be in the list twice**, when one report has its day and another only its month
  or the day it was written. That may be so for Regent in July 2024, and for Wellington in August
  2019, which may be the flood of the 2nd at Bottom Oku. Hamilton has July and August 2019 out of
  one table, and that may be one flood too.
- **A day can be wrong by one.** Rain falls through the night, and a report may give the evening
  or the morning. Some reports contradict each other or the calendar. Then the entry has the day
  of the one that was there.
- **A report can be wrong.** We checked what the reports say, and not whether it was so. The least
  sure are Regent on 2 August 2019, which rests on four households in a table, Norenda in Bumbuna,
  and Portor on 23 July 2024, which the report calls hard hit by that day's rain.
- **A report can repeat an older one.** The one of 17 July 2024 about Tombo Park in Waterloo has a
  trader's words from August 2022. What it says of the market and the shops may be from then too.
- **Four positions are likely and not certain:** Dodo, which OpenStreetMap has as Upper Dodoo,
  Somalia Town, which it has as Sumalia Town, Lower Parsonage Street in Kissy, which the report
  calls Lower Personage, and Lower Kuntolor, which it does not have. That mark is on the road that
  it calls Kuntolor Main Junction.
- **One flood may have been in another town.** The report on Tombo Park of August 2022 speaks of
  "the Tombo Community", and Tombo is a town of its own.
- **Neighbourhoods have no exact borders.** A mark in Wellington says nothing about a street at the
  other end of it.

## Citation

Quote the report for what happened, and this list for where you found it. The positions are ©
OpenStreetMap contributors, ODbL 1.0. That of Malama and Kamayama is from OCHA COD-AB and the
Government of Sierra Leone, CC BY-IGO.

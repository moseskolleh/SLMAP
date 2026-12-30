# Does the radar show the floods?

**Status:** decided. Checked on 24 December 2026. On 25 December the project's owner chose C of
[the choices](#the-choices): the rainy seasons are counted, and the map of them is
[Under water in the rains](methods/water-in-rains.md). "Flood frequency" is still not built.

The radar is that of the satellite Sentinel-1, which sees through cloud. The layer "Flood
frequency", which the map lists as not built yet, was to be made from it.

## The answer

**In towns it does not show them. On wide open river plains it does, but not where rice stands in
the water.**

- **Freetown.** We know of floods on 15 days since 2018, and for 14 of them of a place that we
  could put on a map. When the satellite next came by, the radar had no water at any of those
  places. For two of the floods that was on the evening of the same day. On one of those evenings
  it was so stormy that the radar missed half of the sea as well.
- **Six other towns**, with 16 floods between them. No water in the middle of any of them, and
  none where houses stand close together.
- **River plains.** The flood of September 2024 is plain to see on the lower Scarcies: 41 km² of
  land under water, where 7 km² is usual, and nearly all of it along the Little Scarcies. On the
  lower Sewa and Waanje the four years with a flood that we looked for are among the five wettest
  of nine.
- **Narrower valleys.** At Taiama it shows some of the flood of September 2024. At Daru, where
  trees cover most of the low land, next to nothing.
- **The whole country.** September 2024, a month of floods all over, stands out as the wettest.
  But the radar does not tell the chiefdoms that the disaster agency named from the others.

So radar, read in this way, cannot say how often a town floods. Of open ground without standing
rice it can say in how many *years* it was under water, if the water stays for weeks.

## The choices

| | What a reader would be told | What could go wrong |
|---|---|---|
| **A. Leave "Flood frequency" as it is** | "Not built yet" | Nobody is misled. In how many years the river plains go under water is not on the map |
| **B. Publish the layer as it was planned** | "Under water in 3% of all pictures" | Every town reads 0%, and we know that to be false. A flood that comes once in years reads a few percent ([why](#how-to-count)) |
| **C. Count rainy seasons**, under another name | "Under water in 3 of the last 9 rainy seasons, July to November". Where the radar cannot tell: "Not known" | Most of the floods that people report are not on it, and most of the country is blank. Water that is gone within twelve days is mostly missed, and so is water in standing rice. A screenshot leaves the warning behind |

**We recommend C.** It says in how many years the ground of the river plains was under water, and
nothing on the map says that now. [Where water has been seen](methods/water-seen.md) has most of
that ground as wet at some time. But most of its clear pictures are from the dry season, and it
does not tell one year from another. These two maps show what C would look like:

[![Two maps in blue: in how many of nine rainy seasons the radar saw the ground under water, on the lower Scarcies and on the lower Sewa and Waanje. Most of the land is white, for not known](radar-check/years.png)](radar-check/years.png)

**Most of it is blank.** "No water" means nothing where the radar could not have seen any: in
towns, beside houses, under trees, and where Landsat has seen water and the radar has not, or only
once in a season. On the lower Scarcies that last kind, such as the rice swamps round Mambolo,
comes to 108 km², and the ground that would be blue to 49 km². In all, two thirds of the land on
these two plains is blank. In the whole country trees and mangroves alone cover about as much. The
100 m along the rivers, the lakes and the sea are white too, because the shore itself moves there.
They are left out of all the square kilometres that this page gives for the river plains.

**So are the villages.** By their points in OpenStreetMap, not one of the 171 villages on these
two plains would have a colour. If the ground beside houses were not blank, 82 of them would read
"not seen twice in a season", as if they did not flood. So the 50 m beside a house are blank as
well.

**Not every flood is blue.** Blue is ground that was water in two pictures of the same season, as
a rule twelve days apart ([why](#how-to-count)). Of the water of 10 September 2024 on the Scarcies
a fifth is not blue, and as much of that of 4 September 2022 on the Sewa and Waanje.

The word "flood" should again be in neither the name nor the legend, as it is not in those of
"Where water has been seen". "Under water in the rains" would do.

What each of them takes:

- **A** takes nothing.
- **B** is written already, as [draft pull request #8](https://github.com/moseskolleh/SLMAP/pull/8),
  and has never run. It is from November and conflicts with what the project is now, so it has to
  be brought up to date first. From the owner it needs a project with Google Earth Engine, an
  account for the program there, and storage with Google and with Cloudflare.
- **C** needs no account, but has still to be built. The pictures of the nine years come to some
  260 GB, and have to be read once. We expect that to take a few hours. The run that makes the
  site's layers stops after 90 minutes, so it has to be done apart from that. After that it is
  once a year, for the season that has ended. The layer can be taken off the map at any time.

With A or C, pull request #8 is not needed as it is. Merging it would publish nothing by itself.
With C, "Flood frequency" stays on the list as "Not built yet".

**What was done for C.** `pipeline/flood/rainy_seasons.py` counts the seasons, and
`pipeline/flood/water_in_rains.py` makes the map from them. Its [methods
page](methods/water-in-rains.md) has the numbers. Four things are not as they are above:

- **The sand colour of the two maps is gone.** "Not seen twice in a season" is blank, like all
  other ground where the radar saw no water. It would have been on 18% of the country, and two
  fifths of that lies less than 2 m above a stream. Much of it is in the bolilands, which are
  [flooded in the rainy season](https://www.cbd.int/doc/world/sl/sl-nr-05-en.pdf). The grass
  stands out of the water there and hides it from the radar, and a colour would have said that
  this ground stays dry.
- **The three blues with their numbers are one blue**, which gets darker from one season to nine,
  as in the legends of the other layers. From afar a point of the map is the mean of many pixels,
  and that falls between the numbers. So the map tells few seasons from many, but not three from
  four.
- **What is as smooth as water is blank**, also where the radar has water: built-up and bare ground
  and 50 m around it, the airfields of Lungi and Bonthe, and ground that slopes. The runway of
  Lungi would have a colour along most of its length, and so would some hillsides in Kono.
- **It is less to read than we thought:** 77 GB, because only the pieces that lie on the country
  are read. So it is a step of the run that makes the site, before the layers. The first time it
  took 17 minutes.

**The floods that people report are on the map too, as points.** For the towns the reports are the
better record. That was a choice of its own, and the owner made it on 25 December 2026. We had 30
floods in towns for this check. The [list that is on the map](methods/reported-floods.md) has some
150 at 80 places. The disaster agency will know of many more.

**"People in the flood zone" stays blocked, whatever is chosen.** People live in towns and
villages, and there neither satellite sees the water.

## What was checked

The rule is the one of `pipeline/flood/wofs.py`, which was written for the pictures of the
radar satellite Sentinel-1. Still water is a mirror. It throws the radar's beam away from the
satellite, and looks dark. The rule calls ground water where it is darker than −16 decibels.
That program needs an account with Google Earth Engine and has never been run there. We ran
the same rule on Digital Earth Africa's
[copy of the pictures](https://docs.digitalearthafrica.org/en/latest/data_specs/Sentinel-1_specs.html),
which needs none.

A *pass* is once that the satellite comes by. That is every 12 days as a rule, at about seven
in the evening, and in 2026 more often. Cloud does not matter to it. A pixel is 22 m by 22 m.
The pictures begin in January 2018, so the floods of 2015 and 2017 are not in them.

**The rule does find water.** Over all the passes it has 97% of the sea around Freetown as
water. Wind is what spoils it: a rough sea is no mirror. On the stormy evening of 28 August
2022 it has only 48%.

Where this page has a height above a river or a stream, it is from the Alaska Satellite Facility's
[GLO-30 HAND](https://glo-30-hand.s3.amazonaws.com/readme.html). That is made from a model of the
ground that still has the trees and the roofs on it.

## Freetown

We searched the news and the reports of the disaster agency and the Red Cross for floods since
2018 with a day. We found 15, and opened and read each report. One, of
[14 July 2020](https://reliefweb.int/report/sierra-leone/acaps-anticipatory-briefing-note-sierra-leone-floods-4-august-2020),
does not say where in the city, and is not in the table. The places of the others are those that
we could put on a map. The rule was read for the land within 500 m of each.

| Flood | Where | The next pass | Water there | In all of Freetown (¹) |
|---|---|---|---|---|
| [2 August 2019](https://www.thesierraleonetelegraph.com/freetown-hit-by-massive-rainfall-is-another-deadly-mudslide-imminent/), early morning | Kroo Bay, Cline Town, and [Culvert, Kaningo](https://reliefweb.int/attachments/9015a58f-c0ae-3eb6-9eba-f610400caaa6/MDRSL008do.pdf), [Susan's Bay, Wellington](https://reliefweb.int/attachments/46399aa5-6a6f-3575-adf8-1833dc3ee2c5/MDRSL008dfr.pdf) | 6 days later | none | 0 |
| [9 July 2022](https://sierraloaded.sl/news/heavy-rain-floods-easter-part-freetown/) | Brima Lane | 2 days later | none | 17 |
| [14 August 2022](https://www.thesierraleonetelegraph.com/torrential-rains-in-freetown/) | Kroo Bay, Culvert | 2 days later | none | 0 |
| [15 August 2022](https://sierraloaded.sl/news/karafilo-looses-properties-flooding/), night | Congo Town | the next evening | none | 0 |
| [28 August 2022](https://sierraloaded.sl/news/mudslide-disaster-people-reported-dead/) | Kroo Bay, and [Culvert](https://sierraloaded.sl/news/freetown-cheshire-home-supports-flood-victims/), [Kaningo, Dundas Street](https://sierraloaded.sl/opinion/flooding-mudslides-crisis-late-sierra-leone/), [Tengbeh Town, Kanikay](https://sierraloaded.sl/news/updates-received-from-national-situation-room-ons/), [Susan's Bay](https://sierraloaded.sl/news/caritas-freetown-food-items-flood-victims-communities-freetown/) | **the same evening** | none | 7 |
| [10 May 2023](https://sierraloaded.sl/news/breaking-flooding-freetown/), morning | Pademba Road | 9 days later | none | 23 |
| [14 August 2023](https://sierraloaded.sl/local/part-connaught-hospital-floods/) | Connaught Hospital | 9 days later | none | 0 |
| [22 April 2024](https://sierraloaded.sl/news/freetown-faces-floods-pollution-first-rain-season-hits/), early morning | [Portee](https://www.thesierraleonetelegraph.com/freetown-city-council-responds-to-the-arrival-of-early-rainy-season-havoc/) | 9 days later | none | 7 |
| [21 July 2024](https://sierraloaded.sl/news/aki-sawyerr-flood-mitigation-efforts-heavy-rainfall-freetown/) | Pademba Road at Dundas Street | 3 days later | none | 0 |
| [24 October 2024](https://ndma.gov.sl/2024/10/30/4335-pehymh/) | Old Road: Texaco, and Upper Mellon Street | 4 days later | none | 13 |
| [23 July 2025](https://ndma.gov.sl/2025/07/28/4595-dzsfpe/), evening | New England Ville | 8 days later | none | 0 |
| [31 July 2025](https://sierraloaded.sl/local/flooding-kroo-bay-community-properties-damage/), early morning | Kroo Bay | **the same evening** | none | 0 |
| [23 May 2026](https://sierraloaded.sl/local/rain-floods-susans-bay-gutter-overflows-homes/), morning | Susan's Bay | 4 days later | none | 7 |
| [3 August 2026](https://sierraloaded.sl/news/ndma-three-dead-two-missing-300-houses-flood/), early morning | The Portor community at Juba, and [Bonga Town, Cain Water](https://reliefweb.int/attachments/c34f5c34-6c97-4101-a3ed-8fd8bc32d134/MDRSL022do.pdf) | 5 days later | none | 0 |

(¹) Pixels that the rule calls water, of about 149,600 on land and more than 100 m from
permanent water. The 100 m along the sea and the creeks are not counted here, because the shore
itself moves there. Within 500 m of these places there was no water on that strip either.

[![Two maps of Freetown on the evenings of 28 August 2022 and 31 July 2025: no water on the land at any of the places that were flooded](radar-check/freetown.png)](radar-check/freetown.png)

**Why nothing? There are three reasons, and for most of these floods we cannot tell them apart.**

1. **The water may have gone.** After two floods the satellite came on the same evening, after
   one on the next, and after the others 2 to 9 days later. But some reports have water for
   longer. The one that has parts of Kroo Bay under water came out at 18:25 on 28 August 2022.
   One that has [streets of Regent](https://sierraloaded.sl/local/rainfall-floods-regent-vehicles-pedestrians/)
   under water, with the rain still falling, came out at 19:04 on 31 July 2025. On both evenings
   the satellite came at 19:08. Those are the hours at which the articles came out, and not those
   at which the water was seen. And of the flood of 2 August 2019 an aid briefing said on the
   7th, a day before the satellite came, that it had [still to
   recede](flood-check.md#why-it-misses-them). A journalist had written on the 3rd that it had.
2. **Houses hide it.** A wall and the ground before it throw the beam straight back. Kroo Bay
   and the others are some ten decibels brighter than the threshold, which is ten times as
   bright. Water between the houses makes that brighter, if anything, and not darker. On those two
   evenings the places were 1.4 to 2.6 decibels brighter than usual. But so was the rest of the
   city, by 1.9, probably from the rain. Another threshold would not have helped: with any from
   −16 to −8 decibels the places have no more water on those evenings than usual, but for a few
   pixels at Kaningo.
3. **Many of these floods were small.** Eight of the 14 were a street, a gutter, a compound, a
   room in a hospital, or a torrent down a slope. A pixel is 22 m wide, and the rule goes by the
   middle value within 50 m of it. So it finds only water that covers more than half of a circle
   100 m wide. The better tests are the floods of 2 August 2019, of 14 and 15 August 2022, of 31
   July 2025 and of 3 August 2026. That of 28 August 2022 was a great one too. But on that stormy
   evening the radar had only 36% of the sea within 2 km of Kroo Bay as water, and 21% by Susan's
   Bay. After the other floods it had 78% or more by every place that is near the sea.

Of one flood we know that the water was there when the satellite came. Parts of
[Easton Street](https://sierraloaded.sl/local/residents-drainage-clearance-flooding/), by the Hill
Side Bye-Pass, were under water for two weeks up to 12 June 2026, because the gutters were
blocked. It is not in the table, because the report gives no first day. The satellite came by on 3
and on 8 June, and the radar had no water there. This one was no wider than the street.

This is known of radar. A [study of five cities](https://doi.org/10.1111/jfr3.70246) writes that
ways of finding floods in these pictures "often fail in urban areas". Its own way compares pictures
from the time of a flood with pictures from a normal time, adds the lie of the land, and lets a
program learn from both. It did better, though least well among dense houses. We have not tried
that. With a pass every 12 days it would still miss most floods that last hours. The European
Union's own flood service works from the same satellite, and
[marks towns, and ground under dense plants](https://doi.org/10.5194/egusphere-egu26-20728), as
ground that it cannot judge.

**As a layer it would be the same false zero as before.** Over all the 281 passes, 148,940 of
the 149,612 pixels of Freetown were never water.

## Six other towns

These are the 16 floods of [the first check](flood-check.md#six-other-towns), which has a source
for each. The rule was read for the ground that the map leaves blank as a town.

| Town | Floods | The next pass | Pixels of water then |
|---|---|---|---|
| **Makeni** | 4 | 1, 1, 8 and 11 days later | 2 of 65,207 on one of them, none on the others |
| **Waterloo** | 4 | 1, 4 and 7 days later, and 11 days after a report that gives no day (¹) | 6 to 76 of 49,047, and none of them where houses stand close together. None within 500 m of the middle of the town, on these or on any other of 281 passes |
| **Regent** | 4 | twice the same evening, 4 and 11 days later | none |
| **Bo** | 1 | 11 days later | none |
| **Kailahun** (²) | 2 | 8 and 10 days later | none |
| **Koidu** | 1 | 10 days later | none |

(¹) The report is of 17 August 2022, and does not say on which day it flooded. The satellite had
come by on the evening before. The radar has 238 pixels of water then, more than on any other
pass from July to November. They are open ground in a valley by Campbell Town, about 4 km from
the middle of Waterloo. We found no report that names that place.

(²) OpenStreetMap has its point for Kailahun beside the town. What was counted is the blank
ground within 3 km of it, which is the town.

## Open ground

### The lower Scarcies, September 2024

On 23 September 2024 the disaster agency
[listed 27 floods](https://ndma.gov.sl/2024/09/24/4259-zsqong/) all over the country, among them
in Mambolo and Samu, and blamed rain that had come down the rivers from Guinea. The radar has
41 km² of land under water on 10 September and 31 km² on the 22nd. In the same month of other
years it is 7 km² in the middle of 16 passes, and 11 or less on nine in ten. The most was 32, on
1 September 2019.

[![Two maps of the lower Scarcies: on 10 September 2024 much of the land along the Little Scarcies is under water, and hardly any along the Great Scarcies. In a usual September little is along either](radar-check/scarcies.png)](radar-check/scarcies.png)

**Nearly all of it lies along the Little Scarcies, below Mange.** Part of that is in Mambolo, part
in the north of the old Lokomasama, and part in Maforki and Bureh Kasseh Maconteh, which the list
does not name. It does name Kamasondo, which was a part of Lokomasama. But that has Pepel, some
25 km to the south, and we do not know whether it reaches this far. The one report that we found
from there that month is of [an
island](https://sierraloaded.sl/local/flooding-submerges-island-port-loko-district/).

Along the Great Scarcies, past Rokupr and in Samu, there is next to none. That ground may have been
dry, or [rice may have hidden the water](#radar-and-landsat-side-by-side).

[![Chart of every pass from July to November: in 2024 the water rose from late August and stayed until October](radar-check/passes.png)](radar-check/passes.png)

- **It lies where water can lie.** On the eight wettest days, 98% or more of it is less than 2 m
  above the nearest river or stream. Of the land as a whole, 39% is.
- **The tide is in it too.** In the four days before a new or a full moon the tide is high when
  the satellite comes by, and twice as much land is under water. We leave those passes out.
- **One other pass is as high:** 28 August 2022, the day of the great flood in Freetown. We found
  no report from the Scarcies for that day.

### The lower Sewa and Waanje

| Reported flood | Land under water, km² | The same months of the five years without a flood in this table, km² |
|---|---|---|
| [6 to 8 August 2019](https://reliefweb.int/report/sierra-leone/wfp-sierra-leone-country-brief-august-2019), Pujehun, and [August 2019](https://reliefweb.int/report/sierra-leone/findings-sierra-leone-january-2020-food-security-monitoring), Bonthe | 71 on 3 August, 39 on the 15th, 31 on the 27th | 16 on the middle one of 15 passes, 26 or less on nine in ten |
| [3 to 5 September 2022](https://ndma.gov.sl/2022/09/20/ndma-responds-to-bonthe-district-flood-victims-assesses-impact-on-livelihoods-and-infrastructure/), Bonthe | 60 on 4 September | 16, and 31 or less |
| September 2024, [Bonthe and Pujehun](https://ndma.gov.sl/2024/09/24/4259-zsqong/) | 13 on 5 September, 35 on the 17th | the same |
| [31 August to 5 September 2025](https://reliefweb.int/report/sierra-leone/sierra-leone-floods-2025-dref-operation-mdrsl019), Bonthe and six other districts | 30 on 31 August | 16, and 26 or less |

The numbers are for the plains of Bonthe and Pujehun together. The reports of 2022 and 2025 do not
name Pujehun. In the part that is in Bonthe it was 31 km² on 4 September 2022, and 7 km² on 31
August 2025, where 4 is usual.

In 2019 the water stood highest three days before the first day that a report gives. Two other
passes had about as much: 66 km² on 14 July 2025 and 71 on 16 July 2026. We found no report of a
flood there for those days.

On 4 September 2022 Landsat came by as well. Through the cloud it saw 2% of the ground that was
under water by the radar that day and is dry in most other rains. Nine tenths of what it saw was
water.

Some of this plain is under water in every rainy season. What tells the years apart is how much
of it.

[![Bar charts by year: the years with a flood that we looked for are among the wettest](radar-check/wettest.png)](radar-check/wettest.png)

Four warnings:

- For 2019 and 2025 the reports name only the districts.
- For 2020 [a table of the Ministry of Finance](https://reliefweb.int/report/sierra-leone/sierra-leone-crisis-and-disaster-risk-finance-diagnostic)
  has floods in Bonthe, in a village of Pujehun, and at Yeliboya at the mouth of the Scarcies, but
  no month. That year is only the sixth wettest of the nine here.
- The disaster agency wrote in 2024 of [massive floods in Bonthe in
  2021/2022](https://ndma.gov.sl/2024/03/11/4147-hreort/). 2022 is in the table, and 2021 is the
  driest of the nine here.
- A year without a report is not a year without a flood. 2026 has the fourth most water here. A
  [report of 22 August that year](https://sierraloaded.sl/local/kallon-supports-flood-victims-soliama/)
  has flood victims in Soliama and five more places near the coast of Pujehun. We could not find
  any of them on a map, and did not look for that flood: the coast of their chiefdom, Sorogbema,
  is south of this plain.

### Narrower valleys

**At Taiama on the Taia it shows some of it.** On 20 August 2024 the disaster agency wrote of
[250 hectares of farmland under water](https://ndma.gov.sl/2024/08/20/4239-ahlcpc/) in Kori
chiefdom, and on 12 September the news named
[flooded villages along the river](https://sierraloaded.sl/local/farmers-kori-chiefdom-assistance-severe/).
The radar has about 1 km² on 24 August and 5 September, 5 km² on the 17th and 4 km² on the 29th.
Usual is 0.3, and nine passes in ten have less than 3. Most of it lies along the river, north of
the town, where two of those villages are. Single passes of three other years have more, 6 to
7 km²: 4 September 2022, 12 September 2025 and 16 July 2026. By the next pass nearly all of that
was gone. In 2024 it stayed. No other year has as much ground that was water at two passes or more:
4.4 km², where the others have 0.1 to 2.2. Kori was flooded in 2022 too, says [a report of
2024](https://sierraloaded.sl/news/minister-planning-flood-victims-nerica-seed-items-moyamba-district/),
which gives no day.

**At Daru on the Moa it shows next to nothing:** 0.4 km² on 17 September 2024, where 0.2 is usual.
The flood had come [on the 13th](https://sierraloaded.sl/local/flooding-leaves-many-homeless-kailahun/),
and on the 22nd the news still had the water "receding slowly". In August 2019, when
[Daru was flooded too](https://reliefweb.int/report/sierra-leone/sierra-leone-crisis-and-disaster-risk-finance-diagnostic),
it is 0.3 km² at most. Trees cover 75% of the low land there, and at Taiama 12%. Radar of this kind
[works well in the open but not under trees](https://doi.org/10.1111/jfr3.12744).

### The whole country in September 2024

The disaster agency's list has 27 floods and hardly a village. It names chiefdoms. So this is a
rougher test: for each chiefdom we asked whether it had more open water in September 2024 than in
September of any other year since 2018, and at least half a square kilometre more than usual. The
Western Area, which is on the list too, is left out.

- **The month stands out.** It was the wettest September in 25 of 154 chiefdoms and towns, and in
  no other year is it more than 10. Of the 25, 24 are in the north. That fits the rain from Guinea
  that the agency blamed.
- **The radar does not tell the chiefdoms on the list from the others.** Of the 154 the list names
  25, and for 3 of them that was the wettest September: Mambolo, Tonko Limba and Bombali Sebora. So
  it was for 22 of the 129 others. A heavy shower can make one wet picture, so we also asked by the
  second wettest of the month, or by the only one where there is no second. Then 23 stand out, and
  in no other year more than 7. They are 4 of those on the list and 19 of the others, about the
  same share of each.

So the radar knows that there was a great flood, and does not know where people reported it. It
sees wide open water. The agency counted people, fallen buildings and hectares of farmland, and
its list has what its regional teams mapped.

We print no number for any one chiefdom, because our borders of the chiefdoms are those of before
2017 ([why that matters](methods/admin-boundaries.md)). Six of the names on the list are newer,
and one is a town. For those we took the chiefdom that the place was in then.

## Radar and Landsat side by side

[The first check](flood-check.md) was of Landsat, which takes ordinary pictures and cannot see
through cloud. This is what the two make of the same ground:

| Ground | Landsat | Radar |
|---|---|---|
| Towns | dry, which is false | dry, which is false |
| The sea, wide rivers, lakes | water | water |
| The plain of the lower Waanje, under water in the rains | water in 5 to 20% of clear views | sees it too, and more often: on 22% of all passes, and on half of those from August to October |
| The rice swamps round Mambolo | water in 5 to 20% of clear views | 0.2%. Rice stands in the water, and [that hides it](https://docs.digitalearthafrica.org/en/latest/sandbox/notebooks/Real_world_examples/Radar_water_detection.html) |
| A river flood that comes once in years | mostly cloud while the water is high. On the Scarcies its four pictures from 31 August to 24 September 2024 show 2% of the flooded ground at best, and that of 2 October 15%. On the lower Sewa that of 20 September 2022, sixteen days after the radar's, had a clear view of half of it, and water on over a third of that | sees it, where the ground is open |
| Smooth bare ground in the dry season | dry | takes some of it for water: at Torma Bum 6% in March |
| Narrow valleys with trees, as at Daru | next to nothing | next to nothing |

So neither replaces the other. Radar adds the rare flood on open ground. It loses the rice
swamps, and it should be counted from July to November only.

## How to count

The layer was planned to say on what share of all passes ground was water. Take the 41 km² that
were under water on the Scarcies on 10 September 2024. Half of that was water on 7% or less of the
passes from July to November, and on less still of those of the whole year, which the layer was to
count. "People in the flood zone" was to begin at 20%. At most about a quarter of the 41 km²
reaches that, and most of that is ground which is under water in most years anyway. On the lower
Sewa and Waanje half of the ground of the four floods reads 8 to 38% or less, because part of that
plain is under water in every rainy season. There the layer would have a colour, but could not tell
a flood from a usual season.

Counted by years, 78% of the 41 km² is blue on the two maps [above](#the-choices). So is 78% of the
60 km² that were under water on the lower Sewa and Waanje on 4 September 2022. But of the 26 km²
among them that are dry in most other rains, only half is. On the map that was made from this it is
77% of each, and half of the 26 km² as well.

This is the land that was water on two passes or more from July to November, in how many of the
nine years. On the Scarcies the high tides are left out. In 2026 the satellite came twice as often,
and only every twelfth day is counted.

| Years of nine | The lower Scarcies, km² | The lower Sewa and Waanje, km² |
|---|---|---|
| 1 | 22 | 36 |
| 2 to 4 | 15 | 28 |
| 5 to 8 | 8 | 15 |
| all 9 | 4 | 13 |

Two passes and not one, because a heavy shower can look like water too. On 23 September 2023 the
rule has 4.7 km² of water near Daru, most of it under trees, where radar can see none, and 0.2 at
the passes before and after. By [NASA's record of rain](https://doi.org/10.5067/GPM/IMERG/3B-HH/07)
it was raining there in that half hour. The price is that water which stands for less than 12 days
is mostly missed, and some that stands for less than 24 days too.

## What this check cannot say

- **How much of a flood the radar misses.** Nobody has walked the edge of one of these floods for
  us to compare with.
- **What a map of the years would show in the rest of the country.** We have looked closely at
  four stretches of river, which are about a twelfth of it.
- **Whether every report is right.** Most floods have one source. We found the reports by
  searching in English, and there will be others. Of the 30 floods in towns 29 are from 2022 or
  later, so for the years before that "no report" says little. The longer list that was made
  afterwards goes back further. The radar has not been checked against what is new in it.
- **What Earth Engine would give to the last digit.** Its pixels are 10 m and not 22 m, and it
  allows for slopes in another way.

## How to repeat the check

```
python3 pipeline/flood/check_radar.py --country --figures docs/radar-check
```

That prints the counts on this page and draws the pictures again. It does not print the sizes and
times that are given here and under C, the two shares under "What was done for C", or those of the
map that was made from this. Nor does it print where the water lies on the Scarcies, at Taiama and
at Waterloo, or in how many years the wettest ground on the Scarcies is under water. For
23 September 2023 at Daru it does not print the trees, the rain, or the passes before and after.
Those were worked out beside it.

It needs what the pipeline needs, matplotlib, and 5 GB of memory. The first run reads some 40 GB,
keeps 2 GB of that in `pipeline/work`, and takes about an hour. Most of it is for `--country`,
which fetches whole pictures: without it, it is some 10 GB and 20 minutes. Later runs take about a
quarter of an hour.

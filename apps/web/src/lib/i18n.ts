/**
 * English and Krio.
 *
 * ⚠️  EVERY KRIO STRING BELOW IS MACHINE-DRAFTED AND UNREVIEWED, including the
 *     ones added since. It is placeholder text, and `krioDraft` says so on
 *     screen to anyone who switches to Krio.
 * Get a native speaker to correct every string below before this goes in front
 * of anyone. Shipping broken Krio to a Sierra Leonean audience would undercut
 * the entire premise of the project — a public tool that doesn't speak the
 * language most people actually use is just another expat dashboard.
 * docs/krio-review.md is the sheet to give a reviewer; `npm run krio-sheet`
 * writes it from this file.
 *
 * `{name}` in a string is filled in by the third argument to `tr`.
 */
export type Lang = "en" | "kri";

export const LANGS: { id: Lang; label: string; native: string }[] = [
  { id: "en", label: "English", native: "English" },
  { id: "kri", label: "Krio", native: "Krio" },
];

export const t = {
  wordmark: { en: "Salone Watch", kri: "Salone Watch" },
  tagline: {
    en: "Open environmental evidence for Sierra Leone",
    kri: "Opin infɔmeshɔn bɔt di land ɛn wata na Salone",
  },
  language: { en: "Language", kri: "Langwej" },
  krioDraft: {
    en: "The Krio on this site was drafted by a machine and has not been checked by a Krio speaker. If something reads wrong, please tell us.",
    kri: "Na mashin rayt di Krio na dis sayt, ɛn nɔbɔdi we de tɔk Krio nɔ chɛk am yet. If sɔntin nɔ rayt, duya tɛl wi.",
  },
  krioCorrect: { en: "Correct the Krio", kri: "Kɔrɛkt di Krio" },

  // --- search ------------------------------------------------------------
  searchLabel: { en: "Search for a place", kri: "Luk fɔ wan ples" },
  searchPlaceholder: {
    en: "Town, village or district",
    kri: "Tɔŋ, vilej ɔ distrikt",
  },
  searchResults: { en: "Places found", kri: "Di ples dɛn we wi si" },
  searchNone: {
    en: "Nothing called “{q}” is in the list. Try another spelling, or the nearest town.",
    kri: "Natin nɔ de we nem “{q}”. Tray ɔda we fɔ rayt am, ɔ di tɔŋ we de nia.",
  },
  searchSimilar: {
    en: "Nothing is called “{q}”. These names are close to it.",
    kri: "Natin nɔ de we nem “{q}”. Dɛn nem ya de nia am.",
  },
  searchMore: {
    en: "{n} more. Type more of the name, or the district after it.",
    kri: "{n} mɔ de. Rayt mɔ pan di nem, ɔ put di distrikt biɛn am.",
  },
  searchLoading: { en: "Loading the villages…", kri: "Di vilej dɛn de kam…" },
  searchFailed: {
    en: "The villages could not be loaded, so only towns and districts are listed.",
    kri: "Di vilej dɛn nɔ ebul fɔ kam. Na tɔŋ ɛn distrikt nɔmɔ de ya.",
  },
  kmFrom: { en: "{km} km from {town}", kri: "{km} km frɔm {town}" },
  city: { en: "City", kri: "Siti" },
  town: { en: "Town", kri: "Tɔŋ" },
  neighbourhood: { en: "Neighbourhood", kri: "Eria" },
  village: { en: "Village", kri: "Vilej" },
  hamlet: { en: "Hamlet", kri: "Smɔl vilej" },
  inDistrict: { en: "{name} District", kri: "{name} Distrikt" },

  // --- layers ------------------------------------------------------------
  layers: { en: "Layers", kri: "Di map dɛn" },
  layersPending: {
    en: "None of these is published yet. Each page says how the layer will be made and where it can be wrong.",
    kri: "Wi nɔ pul ɛni wan pan dɛn yet. Ɛvri pej de tɛl aw wi go mek am, ɛn usai i kin mek mistek.",
  },
  methods: { en: "How this was made", kri: "Aw wi mek dis" },
  methodsPending: { en: "How it will be made", kri: "Aw wi go mek am" },
  comingSoon: { en: "Not built yet", kri: "Nɔ dɔn bil yet" },
  noDataTitle: { en: "No observation", kri: "Wi nɔ si natin" },
  noDataBody: {
    en: "A satellite passes every week or two. Water that arrives and drains between passes is never seen. No observation is not the same as no flooding.",
    kri: "Di satɛlayt kin pas ɛvri wan ɔ tu wik. If wata kam ɛn go bifo i pas, wi nɔ go si am. If wi nɔ si wata, dat nɔ min se flod nɔ bin de.",
  },
  /** The months, for the one that a layer shows. */
  months: {
    en: "January February March April May June July August September October November December",
    kri: "Janwari Fɛbwari Mach Epril Me Jun Julay Ɔgɔst Sɛptɛmba Ɔktoba Novɛmba Disɛmba",
  },
  blankTitle: { en: "Where there is no colour", kri: "Usai nɔ gɛt kɔlɔ" },
  notAForecast: {
    en: "This shows what satellites have observed. It is not a forecast and not a flood model.",
    kri: "Dis de sho wetin satɛlayt dɔn si. I nɔ to fɔkas, ɛn i nɔ to flod mɔdel.",
  },

  // --- what lies under everything ------------------------------------------
  background: { en: "Background", kri: "Wetin de biɛn" },
  bgMap: { en: "Map", kri: "Map" },
  bgSatellite: { en: "Satellite", kri: "Satɛlayt" },
  bgHybrid: { en: "Hybrid", kri: "Ɔl tu" },
  imageryNote: {
    en: "The clearest views of {year}, put together. Not a picture of today, and too coarse to show a house.",
    kri: "Na di klia pikchɔ dɛn fɔ {year}, we dɛn put togɛda. I nɔ to pikchɔ fɔ tide, ɛn i nɔ go sho wan os.",
  },
  imageryFailed: {
    en: "Some of the satellite picture could not be loaded.",
    kri: "Sɔm pan di satɛlayt pikchɔ nɔ ebul fɔ kam.",
  },

  // --- floods in towns that reports name (ROADMAP 3.7) ---------------------
  reportedFloods: { en: "Reported floods", kri: "Flod dɛn we dɛn ripɔt" },
  showFloods: {
    en: "Show floods reported in towns",
    kri: "Sho di flod dɛn we dɛn ripɔt na tɔŋ",
  },
  floodsBlurb: {
    en: "Past floods, {years}, from news and aid reports. Many are missing. This is not a warning.",
    kri: "Flod dɛn we dɔn pas, {years}, frɔm nyuz ɛn ɛd ripɔt dɛn. Bɔku nɔ de ya. Dis nɔ to wɔnin.",
  },
  goToFlood: { en: "Go to a reported place", kri: "Go na wan ples we dɛn ripɔt" },
  chooseFlood: { en: "Choose a place", kri: "Pik wan ples" },
  floodsFreetown: { en: "Freetown", kri: "Fritɔŋ" },
  floodsWesternArea: { en: "The rest of the Western Area", kri: "Di ɔda say dɛn na Western Area" },
  floodsElsewhere: { en: "Other towns", kri: "Ɔda tɔŋ dɛn" },
  readFloods: { en: "Read the reports: {name}", kri: "Rid di ripɔt dɛn: {name}" },
  allFloods: { en: "See the list, with sources", kri: "Si di list, wit usai i kɔmɔt" },
  floodMark: { en: "Flood reported, {years}", kri: "Dɛn ripɔt flod, {years}" },
  floodNear: { en: "Somewhere near", kri: "Sɔmsay nia ya" },
  /** The one sentence that must not be missed. "Ebul fɔ" is "can"; "kin" would
   *  say that it happens often. */
  floodsNote: {
    en: "Not a warning. A place with no mark may flood too.",
    kri: "I nɔ to wɔnin. Flod ebul fɔ apin bak na ples we nɔ gɛt mak.",
  },
  // It may be a road or a stream, and a report may name a junction or two of it, so
  // neither "the whole road" nor "the reports do not say".
  floodAlong: {
    en: "The mark stands for all of it. It does not show where along it the water was.",
    kri: "Di mak na fɔ ɔl am. I nɔ de sho usai pan am di wata bin de.",
  },
  floodInTown: {
    en: "The mark stands for the whole town. It does not show where in it the water was.",
    kri: "Di mak na fɔ di ol tɔŋ. I nɔ de sho usai na di tɔŋ di wata bin de.",
  },
  floodThere: {
    en: "The mark shows the place, and not how far the water came.",
    kri: "Di mak de sho di ples, i nɔ de sho aw fa di wata rich.",
  },
  floodReportedOn: { en: "Reported on {day}, day not given", kri: "Dɛn ripɔt am {day}, dɛn nɔ tɔk di de" },
  floodEitherDay: { en: "{from} or {to}", kri: "{from} ɔ {to}" },
  floodBetween: { en: "Between {from} and {to}", kri: "Bitwin {from} ɛn {to}" },
  floodedWhat: { en: "Flooded: {what}.", kri: "Wata bin de na: {what}." },
  // They follow that colon, or a comma.
  flooded_homes: { en: "homes", kri: "os dɛn" },
  flooded_shops: { en: "shops or businesses", kri: "shɔp ɔ biznɛs dɛn" },
  flooded_market: { en: "a market", kri: "makit" },
  flooded_school: { en: "a school", kri: "skul" },
  flooded_hospital: { en: "a hospital", kri: "ɔspitul" },
  flooded_health_centre: { en: "a health centre", kri: "ɛlt sɛnta" },
  flooded_church: { en: "a church", kri: "chɔch" },
  flooded_mosque: { en: "a mosque", kri: "mɔski" },
  flooded_offices: { en: "offices", kri: "ɔfis dɛn" },
  flooded_port: { en: "the port", kri: "di pɔt" },
  flooded_streets: { en: "streets", kri: "strit dɛn" },
  flooded_river: { en: "The river came over its banks.", kri: "Di riva bin ful ɛn pas in bank." },
  flooded_cut_off: { en: "People were cut off by the water.", kri: "Di wata bin lɔk pipul dɛn rod." },
  floodedNoMore: {
    en: "No details of what was flooded.",
    kri: "Dɛn nɔ tɔk wetin di wata bin kɔba.",
  },
  floodedWhere: { en: "Named in the reports: {where}.", kri: "Di ripɔt dɛn kɔl: {where}." },
  reportedBy: { en: "Reported by", kri: "Na dɛn ripɔt am:" },
  // Not "we found no other reports". Some were left out, and the methods page says why.
  otherFloods: {
    en: "The list has no other floods under this name. There may have been more.",
    kri: "Di list nɔ gɛt ɔda flod wit dis nem. Ɔda flod dɛn bin ebul fɔ de.",
  },
  /** Before the names of places, on the card of the town that they are in. */
  floodParts: { en: "Also in the list, in {name}:", kri: "Na di list bak, na {name}:" },
  /** Only where there are several. */
  longerList: {
    en: "A longer list does not mean that a place floods more often. Some places are in the news more.",
    kri: "If di list lɔng, dat nɔ min se di ples de flod mɔ. Sɔm ples dɛn de na nyuz mɔ.",
  },
  floodInList: { en: "{name} in the list", kri: "{name} na di list" },
  floodCard: {
    en: "{name}: the reports are in the card on the map.",
    kri: "{name}: di ripɔt dɛn de na di kad na di map.",
  },

  // --- administrative boundaries (ROADMAP 2.4) ---------------------------
  boundaries: { en: "Boundaries", kri: "Di badas dɛn" },
  boundariesOff: { en: "None", kri: "Nɔn" },
  adm1: { en: "Province", kri: "Provins" },
  adm2: { en: "District", kri: "Distrikt" },
  adm3: { en: "Chiefdom", kri: "Chifdɔm" },
  goToDistrict: { en: "Go to a district", kri: "Go na wan distrikt" },
  chooseDistrict: { en: "Choose a district", kri: "Pik wan distrikt" },
  aboutDistrict: { en: "About this district", kri: "Bɔt dis distrikt" },
  noStats: {
    en: "No figure is published for this area yet.",
    kri: "Wi nɔ pul no nɔmba yet fɔ dis ples.",
  },
  boundaryWarning: {
    en: "These boundaries are the wrong vintage and are shown for orientation only. No figure may be reported against them.",
    kri: "Dɛn badas ya nɔ rayt igen. Dɛn de ya jɔs fɔ ɛp yu si usai yu de. Nɔ rɛpɔt no nɔmba pan dɛn.",
  },
  close: { en: "Close", kri: "Klos" },

  // --- the map -----------------------------------------------------------
  mapLabel: {
    en: "Map of Sierra Leone. Use the arrow keys to move it and plus and minus to zoom.",
    kri: "Map fɔ Salone. Yuz di aro ki dɛn fɔ muv am, ɛn plɔs ɛn maynɔs fɔ mek am big ɔ smɔl.",
  },
  zoomIn: { en: "Zoom in", kri: "Mek am big" },
  zoomOut: { en: "Zoom out", kri: "Mek am smɔl" },
  findMe: { en: "Show where I am", kri: "Sho usai a de" },
  wholeCountry: { en: "Show the whole country", kri: "Sho di ol kɔntri" },
  noMap: {
    en: "This browser cannot draw the map. The district pages and the downloads work without it.",
    kri: "Dis brawza nɔ ebul fɔ drɔ di map. Di distrikt pej dɛn ɛn di data stil de wok.",
  },
  mapFailed: {
    en: "The map could not be loaded.",
    kri: "Di map nɔ ebul fɔ kam.",
  },
  basemapFailed: {
    en: "The background map is not loading. Districts, towns and search still work.",
    kri: "Di map we de biɛn nɔ de kam. Di distrikt dɛn, di tɔŋ dɛn ɛn di sach stil de wok.",
  },
  layerFailed: {
    en: "This layer could not be loaded.",
    kri: "Dis map nɔ ebul fɔ kam.",
  },
  outlinesFailed: {
    en: "The boundaries could not be loaded.",
    kri: "Di badas dɛn nɔ ebul fɔ kam.",
  },
  tryAgain: { en: "Try again", kri: "Tray bak" },
  offline: {
    en: "You are offline. This is what was saved on this device.",
    kri: "Yu nɔ de na intanɛt. Na dis bin sev na dis fon.",
  },
  unknownInLink: {
    en: "The link you opened names “{what}”, which is not on this map.",
    kri: "Di link we yu opin kɔl “{what}”, bɔt i nɔ de na dis map.",
  },

  placeFailed: {
    en: "The place this link names could not be loaded.",
    kri: "Di ples we de na dis link nɔ ebul fɔ kam.",
  },

  // --- sharing -----------------------------------------------------------
  share: { en: "Copy link", kri: "Kɔpi di link" },
  shareNative: { en: "Share", kri: "Shia" },
  copied: { en: "Link copied", kri: "Di link dɔn kɔpi" },
  copyFailed: {
    en: "This browser would not copy the link. Copy it from here:",
    kri: "Dis brawza nɔ gri kɔpi di link. Kɔpi am frɔm ya:",
  },

  // --- the map in somebody else's page -----------------------------------
  embed: { en: "Put this map on your own page", kri: "Put dis map na yu yon pej" },
  embedHelp: {
    en: "Paste this into your article. It opens on the view you have now.",
    kri: "Put dis insay yu atikul. I go opin na di sem ples we yu de luk naw.",
  },
  embedNoPictures: {
    en: "It has the map behind it, not the satellite picture, which we may not show on other people's pages.",
    kri: "Na di map go de biɛn am, nɔ to di satɛlayt pikchɔ. Wi nɔ gɛt rayt fɔ sho dat na ɔda pipul dɛn pej.",
  },
  embedNoLayer: {
    en: "{name} is not in it. What that is made from may not be used by a business, and many pages are one.",
    kri: "{name} nɔ de insay. Di tin we dɛn yuz fɔ mek am, biznɛs nɔ gɛt rayt fɔ yuz am, ɛn bɔku pej na biznɛs.",
  },
  copyCode: { en: "Copy the code", kri: "Kɔpi di kod" },
  codeCopied: { en: "Code copied", kri: "Di kod dɔn kɔpi" },
  openFullMap: { en: "Open the full map", kri: "Opin di big map" },
  twoFingers: {
    en: "Use two fingers to move the map",
    kri: "Yuz tu finga fɔ muv di map",
  },
  ctrlScroll: {
    en: "Hold Ctrl and scroll to zoom the map",
    kri: "Ol Ctrl ɛn skrol fɔ mek di map big",
  },
  cmdScroll: {
    en: "Hold ⌘ and scroll to zoom the map",
    kri: "Ol ⌘ ɛn skrol fɔ mek di map big",
  },

  // --- the rest of the site ----------------------------------------------
  more: { en: "More", kri: "Mɔ" },
  districts: { en: "The sixteen districts", kri: "Di sikstin distrikt dɛn" },
  download: { en: "Download the data", kri: "Pul di data" },
  attribution: { en: "Sources & licence", kri: "Usai di data kɔmɔt" },
  allMethods: { en: "How everything is made", kri: "Aw wi mek ɔltin" },
  about: { en: "About this site", kri: "Bɔt dis sayt" },

  // --- something wrong with the manifest -----------------------------------
  headsUp: { en: "Heads up", kri: "Tek tɛm" },
  bundled: {
    en: "Showing the version built into this page, not the latest one published.",
    kri: "Dis na di wan we bin de insay dis pej. I nɔ to di las wan we wi pul.",
  },
} as const;

export type Key = keyof typeof t;

export function tr(key: Key, lang: Lang, fill?: Record<string, string | number>): string {
  const s: string = t[key][lang] ?? t[key].en;
  return fill ? s.replace(/\{(\w+)\}/g, (whole, name) => String(fill[name] ?? whole)) : s;
}

/** "2026-11" as "November 2026", "2010-2014" as "2010–2014", and "2021" as it is. */
export function periodName(period: string, lang: Lang): string {
  const [year, second] = period.split("-");
  if (!second) return year;
  if (second.length === 4) return `${year}–${second}`;
  return `${tr("months", lang).split(" ")[Number(second) - 1]} ${year}`;
}

/** "2025-07-31" as "31 July 2025". */
export function dayName(day: string, lang: Lang): string {
  return `${Number(day.slice(8))} ${periodName(day.slice(0, 7), lang)}`;
}

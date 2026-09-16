/**
 * English and Krio.
 *
 * ⚠️  EVERY KRIO STRING BELOW IS MACHINE-DRAFTED AND UNREVIEWED, including the
 *     ones added since. It is placeholder text.
 * Get a native speaker to correct every string below before this goes in front
 * of anyone. Shipping broken Krio to a Sierra Leonean audience would undercut
 * the entire premise of the project — a public tool that doesn't speak the
 * language most people actually use is just another expat dashboard.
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
  searchPlaceholder: {
    en: "Search a place — Kroo Bay, Bo, Lumley…",
    kri: "Luk fɔ wan ples — Kroo Bay, Bo, Lumley…",
  },
  layers: { en: "Layers", kri: "Di map dɛn" },
  methods: { en: "How this was made", kri: "Aw wi mek dis" },
  download: { en: "Download the data", kri: "Pul di data" },
  share: { en: "Copy link", kri: "Kɔpi di link" },
  copied: { en: "Link copied", kri: "Di link dɔn kɔpi" },
  comingSoon: { en: "Not built yet", kri: "Nɔ dɔn bil yet" },
  noDataTitle: { en: "No observation", kri: "Wi nɔ si natin" },
  noDataBody: {
    en: "A satellite passes every few days. Water that arrives and drains between passes is never seen. No observation is not the same as no flooding.",
    kri: "Di satɛlayt kin pas ɛvri fyu de. If wata kam ɛn go bifo i pas, wi nɔ go si am. If wi nɔ si wata, dat nɔ min se flod nɔ bin de.",
  },
  notAForecast: {
    en: "This shows what satellites have observed. It is not a forecast and not a flood model.",
    kri: "Dis de sho wetin satɛlayt dɔn si. I nɔ to fɔkas, ɛn i nɔ to flod mɔdel.",
  },
  attribution: { en: "Sources & licence", kri: "Usai di data kɔmɔt" },
  explore: { en: "Explore the data", kri: "Luk di data" },

  // --- administrative boundaries (ROADMAP 2.4) ---------------------------
  boundaries: { en: "Boundaries", kri: "Di badas dɛn" },
  boundariesOff: { en: "None", kri: "Nɔn" },
  adm1: { en: "Province", kri: "Provins" },
  adm2: { en: "District", kri: "Distrikt" },
  adm3: { en: "Chiefdom", kri: "Chifdɔm" },
  selectPrompt: {
    en: "Tap an area on the map to see what is published for it.",
    kri: "Tɔch wan ples na di map fɔ si wetin de fɔ am.",
  },
  noStats: {
    en: "No figure is published for this area yet. Every layer is still being built.",
    kri: "Wi nɔ pul no nɔmba yet fɔ dis ples. Wi de bil ɔl di map dɛn stil.",
  },
  boundaryWarning: {
    en: "These boundaries are the wrong vintage and are shown for orientation only. No figure may be reported against them.",
    kri: "Dɛn badas ya nɔ rayt igen. Dɛn de ya jɔs fɔ ɛp yu si usai yu de. Nɔ rɛpɔt no nɔmba pan dɛn.",
  },
  close: { en: "Close", kri: "Klos" },
} as const;

export type Key = keyof typeof t;

export function tr(key: Key, lang: Lang): string {
  return t[key][lang] ?? t[key].en;
}

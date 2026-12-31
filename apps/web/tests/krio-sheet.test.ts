/**
 * docs/krio-review.md: every Krio phrase on the site beside its English, for a
 * Krio speaker to correct. ROADMAP 9.1. `npm run krio-sheet` writes it again
 * from the phrases themselves, and until someone does, this fails.
 */
import { expect, it } from "vitest";

import { t } from "@/lib/i18n";
import { bundledManifest } from "@/lib/manifest";
import { floodFile } from "@/lib/server-data";
import { KRIO_ISSUES } from "@/lib/site";

const ofLayers = bundledManifest.layers.flatMap((l) => [
  l.title,
  l.blurb,
  ...Object.values(l.legend ?? {}),
]);

/** The parts of a place that a report names, where they are more than names. */
const file = floodFile();
const ofFloods = new Map(
  [...file.places, ...file.not_on_map]
    .flatMap((p) => p.floods)
    .flatMap((f) => (f.where_kri ? [[f.where!, { en: f.where!, kri: f.where_kri }] as const] : [])),
);

const changed = (p: { en: string; kri: string }) => p.en !== p.kri;
const ours = Object.values(t).filter(changed);
const layers = ofLayers.filter(changed);
const phrases = [...ours, ...layers, ...ofFloods.values()];

const cell = (s: string) => s.replace(/\|/g, "\\|");

const sheet = `# The Krio, for review

A machine drafted every Krio phrase on this site. No Krio speaker has checked
any of them yet, and the site says so to whoever switches to Krio.

**If you speak Krio,** please read down the list and say where it is wrong.

- Write what you would say yourself. It does not have to follow the English.
- Keep the words in braces, such as \`{name}\` and \`{n}\`. The site fills them in.
- Send corrections [on this form](${KRIO_ISSUES}).
  The number of the phrase and your version of it are enough. GitHub asks you
  to sign in first; an account is free.

**If you are putting corrections in,** the first ${ours.length} phrases are in
\`apps/web/src/lib/i18n.ts\`, the next ${layers.length} in \`data/manifest.json\`, and the last ${ofFloods.size} are the
\`where_kri\` in \`data/reported-floods.json\`. Change them there, and run \`npm run krio-sheet\`
in \`apps/web\`, which writes this page from them.

| | English | Krio now |
|---|---|---|
${phrases.map((p, i) => `| ${i + 1} | ${cell(p.en)} | ${cell(p.kri)} |`).join("\n")}
`;

it("has every phrase as it is on the site today", async () => {
  await expect(sheet).toMatchFileSnapshot("../../../docs/krio-review.md");
});

it("fills in the same blanks in both languages", () => {
  const blanks = (s: string) => (s.match(/\{\w+\}/g) ?? []).sort();
  for (const p of phrases) expect(blanks(p.kri), p.en).toEqual(blanks(p.en));
});

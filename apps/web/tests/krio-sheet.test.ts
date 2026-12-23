/**
 * docs/krio-review.md: every Krio phrase on the site beside its English, for a
 * Krio speaker to correct. ROADMAP 9.1. `npm run krio-sheet` writes it again
 * from the phrases themselves, and until someone does, this fails.
 */
import { expect, it } from "vitest";

import { t } from "@/lib/i18n";
import { bundledManifest } from "@/lib/manifest";
import { KRIO_ISSUES } from "@/lib/site";

const ofLayers = bundledManifest.layers.flatMap((l) => [
  l.title,
  l.blurb,
  ...(l.legend ? [l.legend.low, l.legend.high, l.legend.blank] : []),
]);

const phrases = [
  ...Object.values(t),
  ...ofLayers,
].filter((p) => p.en !== p.kri);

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

**If you are putting corrections in,** change the phrases in
\`apps/web/src/lib/i18n.ts\` and, for the last ${ofLayers.length}, in \`data/manifest.json\`. Then run
\`npm run krio-sheet\` in \`apps/web\`, which writes this page from them.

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

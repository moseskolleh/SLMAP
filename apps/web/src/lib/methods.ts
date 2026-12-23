/** The pages in docs/methods: what each layer is, how it is made and where it
 *  is wrong. Server only. */
import fs from "node:fs";
import path from "node:path";

import { bundledManifest } from "./manifest";

const DOCS = path.join(process.cwd(), "..", "..", "docs", "methods");

export interface MethodsPage {
  slug: string;
  title: string;
  /** What the layer is called on the map, where people have seen it. */
  onMap?: string;
  /** The layer it describes is not published yet. */
  pending: boolean;
  /** The question the layer answers, in one sentence. */
  question: string;
  body: string;
}

/** The layers in the order of the map's panel, then what they are drawn on. */
export function methodsPages(): MethodsPage[] {
  const { layers } = bundledManifest;
  const rank = ({ slug }: MethodsPage) => {
    const at = layers.findIndex((l) => l.methods === slug);
    return at < 0 ? layers.length : at;
  };
  return fs
    .readdirSync(DOCS)
    .filter((f) => f.endsWith(".md") && f !== "README.md")
    .map((f): MethodsPage => {
      const body = fs.readFileSync(path.join(DOCS, f), "utf8");
      const slug = f.replace(/\.md$/, "");
      const layer = layers.find((l) => l.methods === slug);
      return {
        slug,
        title: /^# (.+)$/m.exec(body)?.[1] ?? f,
        onMap: layer?.title.en,
        pending: layer !== undefined && layer.status !== "ready",
        question: /^## The question\s+\*([^*]+)\*/m.exec(body)?.[1].replace(/\s+/g, " ") ?? "",
        body,
      };
    })
    .sort((a, b) => rank(a) - rank(b) || a.title.localeCompare(b.title));
}

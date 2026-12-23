/** CITATION.cff, which GitHub and Zenodo read too, so that the site cannot
 *  give another name, author or version than they do. Server only. */
import fs from "node:fs";
import path from "node:path";

const file = fs.readFileSync(path.join(process.cwd(), "..", "..", "CITATION.cff"), "utf8");

const field = (name: string): string | undefined =>
  new RegExp(`^(?:  - |    )?${name}: *"?([^"\\n]+)"?$`, "m").exec(file)?.[1].trim();

export const CITATION = {
  title: field("title")!,
  author: `${field("given-names")} ${field("family-names")}`,
  version: field("version")!,
  doi: field("doi"),
};

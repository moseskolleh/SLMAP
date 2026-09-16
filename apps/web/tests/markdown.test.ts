/**
 * Regression tests for the renderer that took the build down. ROADMAP 0.1, 0.9.
 *
 * `next build` used to die with an out-of-memory error while prerendering
 * /methods/admin-boundaries, because renderMarkdown could enter a branch that
 * consumed no input and looped forever. Every test here runs under the 5s
 * suite timeout, so a re-introduced non-terminating branch fails as a timeout
 * rather than by exhausting CI's memory.
 */
import { describe, expect, it } from "vitest";
import fs from "node:fs";
import path from "node:path";
import { renderMarkdown } from "@/lib/markdown";

const DOCS = path.join(__dirname, "..", "..", "..", "docs", "methods");
const docs = fs.readdirSync(DOCS).filter((f) => f.endsWith(".md"));

describe("renderMarkdown over the real methods docs", () => {
  it("finds the docs directory", () => {
    // If this ever fails, the paths moved and every test below is vacuous.
    expect(docs.length).toBeGreaterThan(0);
  });

  it.each(docs)("renders %s and terminates", (file) => {
    const md = fs.readFileSync(path.join(DOCS, file), "utf8");
    const html = renderMarkdown(md);
    expect(html.length).toBeGreaterThan(0);
    // The infinite loop emitted nothing but empty paragraphs before it died.
    expect(html).not.toMatch(/(<p><\/p>\s*){3,}/);
  });

  it("renders admin-boundaries.md, the document that broke the build", () => {
    const md = fs.readFileSync(path.join(DOCS, "admin-boundaries.md"), "utf8");
    const html = renderMarkdown(md);
    expect(html).toContain("Administrative boundaries");
    // Line 7 opens with a single backtick. That is the exact trigger.
    expect(html).toContain("<code>pipeline/boundaries/fetch_admin.py</code>");
  });
});

describe("lines that used to consume no input", () => {
  // Each of these enters the paragraph branch and matches the block-start
  // regex, which is the combination that used to hang.
  const hostile: [string, string][] = [
    ["a single backtick", "`code.py` does a thing"],
    ["a pipe that is not a table", "| not a table at all"],
    ["a blockquote marker mid-document", "> quoted"],
    ["five hashes", "##### deep heading"],
    ["a hash with no space", "#nospace"],
    ["six hashes", "###### deepest heading"],
  ];

  it.each(hostile)("terminates on %s", (_label, line) => {
    const html = renderMarkdown(`Intro paragraph.\n\n${line}\n\nOutro.`);
    expect(html).toContain("Intro paragraph.");
    expect(html).toContain("Outro.");
  });

  it("keeps a paragraph whose first line starts with a code span in one <p>", () => {
    const html = renderMarkdown("`fetch_admin.py` pulls geoBoundaries, and what\ncomes back is wrong.");
    const paragraphs = html.match(/<p>/g) ?? [];
    expect(paragraphs).toHaveLength(1);
    expect(html).toContain("comes back is wrong.");
  });

  it("does not hang on a file that is nothing but hostile lines", () => {
    const md = hostile.map(([, line]) => line).join("\n");
    expect(renderMarkdown(md).length).toBeGreaterThan(0);
  });
});

describe("the constructs the methods docs actually use", () => {
  it("renders headings at every depth", () => {
    expect(renderMarkdown("# One")).toBe("<h1>One</h1>");
    expect(renderMarkdown("#### Four")).toBe("<h4>Four</h4>");
    expect(renderMarkdown("###### Six")).toBe("<h6>Six</h6>");
  });

  it("renders a table", () => {
    const html = renderMarkdown("| A | B |\n|---|---|\n| 1 | 2 |");
    expect(html).toContain("<th>A</th>");
    expect(html).toContain("<td>2</td>");
  });

  it("renders lists, quotes and fences", () => {
    expect(renderMarkdown("- one\n- two")).toContain("<li>one</li>");
    expect(renderMarkdown("1. one\n2. two")).toContain("<ol>");
    expect(renderMarkdown("> quoted")).toContain("<blockquote>");
    expect(renderMarkdown("```\nraw <b>\n```")).toContain("raw &lt;b&gt;");
  });

  it("escapes HTML in prose", () => {
    expect(renderMarkdown("a <script> tag")).toContain("&lt;script&gt;");
  });

  it("handles an empty document", () => {
    expect(renderMarkdown("")).toBe("");
    expect(renderMarkdown("\n\n\n")).toBe("");
  });
});

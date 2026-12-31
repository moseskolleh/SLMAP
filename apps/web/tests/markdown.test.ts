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
    expect(html).toContain("<code>pipeline/boundaries/fetch_admin.py</code>");
  });

  it.each(docs)("renders every bullet of %s whole, with nothing leaking out", (file) => {
    // The bug: a bullet wrapped onto an indented line ended at the wrap, the
    // rest became a stray paragraph, and the next bullet opened a new list.
    // In the source, an indented continuation line never starts a paragraph.
    const md = fs.readFileSync(path.join(DOCS, file), "utf8");
    const html = renderMarkdown(md);
    // A continuation that leaked out of its list item keeps its indent, so it
    // opens a paragraph with whitespace. Checked to fail on the old renderer
    // for five of the methods pages and to pass on this one.
    // (A paragraph between two lists is legitimate Markdown, so the split is
    // detected by the leftover indent, not by the shape of the HTML around it.)
    expect(html, "an indented continuation became its own paragraph").not.toMatch(/<p>\s/);
  });

  it.each(docs)("finds no list within a list in %s, which would run together", (file) => {
    const md = fs.readFileSync(path.join(DOCS, file), "utf8");
    expect(md).not.toMatch(/^[ \t]+([-*]|\d+\.)\s/m);
  });
});

describe("wrapped list items", () => {
  it("joins an indented continuation onto its bullet", () => {
    const html = renderMarkdown("- **Dense urban.** SAR backscatter in built-up areas\n  is unreliable.\n- Next.");
    expect(html).toBe(
      "<ul><li><strong>Dense urban.</strong> SAR backscatter in built-up areas is unreliable.</li><li>Next.</li></ul>",
    );
  });

  it("joins continuations in a numbered list too", () => {
    const html = renderMarkdown("1. First item\n   continues here.\n2. Second.");
    expect(html).toBe("<ol><li>First item continues here.</li><li>Second.</li></ol>");
  });

  it("still ends the list at a blank line", () => {
    const html = renderMarkdown("- One\n  two.\n\nA paragraph.");
    expect(html).toBe("<ul><li>One two.</li></ul>\n<p>A paragraph.</p>");
  });

  it("does not treat an unindented line after a bullet as part of it", () => {
    const html = renderMarkdown("- One.\nNot indented.");
    expect(html).toBe("<ul><li>One.</li></ul>\n<p>Not indented.</p>");
  });
});

describe("a sentence that wraps onto an inline code span", () => {
  it("stays one paragraph", () => {
    // Only a three-backtick fence opens a block. The single-backtick rule
    // split docs/methods/vegetation-anomaly.md mid-sentence.
    const html = renderMarkdown("Where the baseline count\n`n_baseline` is low, it is soft.");
    expect(html).toBe("<p>Where the baseline count <code>n_baseline</code> is low, it is soft.</p>");
  });

  it("still ends a paragraph at a code fence", () => {
    const html = renderMarkdown("Some text\n```\ncode\n```");
    expect(html).toBe("<p>Some text</p>\n<pre><code>code</code></pre>");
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
    expect(renderMarkdown("| | B |\n|---|---|\n| 1 | 2 |")).toContain("<tr><td></td><th>B</th></tr>");
  });

  it("gives each table a name of its own, for whoever goes from one to the next", () => {
    const table = "| A |\n|---|\n| 1 |\n";
    const html = renderMarkdown(`## Source\n\n${table}\n${table}\n## Other\n\n${table}`);
    const names = [...html.matchAll(/aria-label="([^"]+)"/g)].map(([, name]) => name);
    expect(names).toEqual(["Table: Source", "Table 2: Source", "Table: Other"]);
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

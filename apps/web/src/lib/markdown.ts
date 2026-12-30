/**
 * A deliberately tiny Markdown renderer for the methods pages.
 *
 * Those documents are written by us and live in the repo, so there is no
 * untrusted input here and no need for a parser dependency. It handles exactly
 * what docs/methods/ uses: headings, tables, lists, blockquotes, code spans,
 * bold, italics and links. If you start needing more, install a real parser.
 */
const esc = (s: string) =>
  s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");

/** Turns the address in a link into the one to publish. */
type Follow = (href: string) => string;

const inlineWith = (follow: Follow) => (s: string): string =>
  esc(s)
    .replace(/`([^`]+)`/g, "<code>$1</code>")
    .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
    .replace(/(^|\W)\*([^*]+)\*/g, "$1<em>$2</em>")
    .replace(/\[([^\]]+)\]\(([^)]+)\)/g, (_, text, href) => `<a href="${follow(href)}">${text}</a>`)
    // An address on its own, as the citations have them.
    .replace(/(^|[\s(])(https:\/\/[^\s<)]*[^\s<).,;:])/g, '$1<a href="$2">$2</a>');

/**
 * Lines that end a paragraph because they open a block of their own: a heading,
 * a blockquote, a table row, a code fence, a bullet or a numbered item.
 * Only ever applied to CONTINUATION lines — see the paragraph branch below.
 *
 * A fence is three backticks, not one. A wrapped sentence whose next line
 * happens to start with an inline code span is still the same sentence; the
 * single-backtick rule used to split it into two paragraphs.
 */
const BLOCK_START = /^(#|>|\||```)|^[-*]\s|^\d+\.\s/;

/** A wrapped list item's continuation: indented, and not blank. */
const CONTINUATION = /^\s{2,}\S/;

/**
 * One list item: its first line plus any indented continuation lines, joined.
 * Returns the item text and the index of the next unconsumed line. Always
 * consumes at least the first line, so a caller looping on it terminates.
 */
function listItem(lines: string[], i: number, marker: RegExp): [string, number] {
  const buf = [lines[i].replace(marker, "")];
  i++;
  while (i < lines.length && CONTINUATION.test(lines[i])) {
    buf.push(lines[i].trim());
    i++;
  }
  return [buf.join(" "), i];
}

export function renderMarkdown(md: string, follow: Follow = (href) => href): string {
  const inline = inlineWith(follow);
  const out: string[] = [];
  /** The heading we are under, which is what a table here is about, and how many
   *  tables each has had. */
  let topic = "";
  const tables = new Map<string, number>();
  const lines = md.split("\n");
  let i = 0;

  while (i < lines.length) {
    const line = lines[i];

    // table
    if (line.startsWith("|") && lines[i + 1]?.match(/^\|[\s:|-]+\|$/)) {
      const head = line.split("|").slice(1, -1).map((c) => c.trim());
      i += 2;
      const rows: string[][] = [];
      while (i < lines.length && lines[i].startsWith("|")) {
        rows.push(lines[i].split("|").slice(1, -1).map((c) => c.trim()));
        i++;
      }
      // On a phone it is wider than the page, so it scrolls by itself. That
      // makes it a stop for the keyboard, and a stop needs a name of its own.
      const nth = (tables.get(topic) ?? 0) + 1;
      tables.set(topic, nth);
      const name = `Table${nth > 1 ? ` ${nth}` : ""}: ${topic}`;
      out.push(
        `<div class="table-scroll" role="region" tabindex="0" aria-label="${esc(name)}">` +
          "<table><thead><tr>" +
          // The corner over the names of the rows is empty, and heads nothing.
          head.map((h) => (h ? `<th>${inline(h)}</th>` : "<td></td>")).join("") +
          "</tr></thead><tbody>" +
          rows
            .map((r) => "<tr>" + r.map((c) => `<td>${inline(c)}</td>`).join("") + "</tr>")
            .join("") +
          "</tbody></table></div>",
      );
      continue;
    }

    // heading
    const h = line.match(/^(#{1,6})\s+(.*)$/);
    if (h) {
      const n = h[1].length;
      topic = h[2];
      out.push(`<h${n}>${inline(h[2])}</h${n}>`);
      i++;
      continue;
    }

    // list
    if (/^[-*]\s+/.test(line)) {
      const items: string[] = [];
      while (i < lines.length && /^[-*]\s+/.test(lines[i])) {
        const [text, next] = listItem(lines, i, /^[-*]\s+/);
        items.push(`<li>${inline(text)}</li>`);
        i = next;
      }
      out.push(`<ul>${items.join("")}</ul>`);
      continue;
    }

    // ordered list
    if (/^\d+\.\s+/.test(line)) {
      const items: string[] = [];
      while (i < lines.length && /^\d+\.\s+/.test(lines[i])) {
        const [text, next] = listItem(lines, i, /^\d+\.\s+/);
        items.push(`<li>${inline(text)}</li>`);
        i = next;
      }
      out.push(`<ol>${items.join("")}</ol>`);
      continue;
    }

    // blockquote
    if (line.startsWith(">")) {
      const buf: string[] = [];
      while (i < lines.length && lines[i].startsWith(">")) {
        buf.push(lines[i].replace(/^>\s?/, ""));
        i++;
      }
      out.push(`<blockquote>${inline(buf.join(" "))}</blockquote>`);
      continue;
    }

    // fenced code
    if (line.startsWith("```")) {
      i++;
      const buf: string[] = [];
      while (i < lines.length && !lines[i].startsWith("```")) {
        buf.push(lines[i]);
        i++;
      }
      i++;
      out.push(`<pre><code>${esc(buf.join("\n"))}</code></pre>`);
      continue;
    }

    // paragraph
    if (line.trim()) {
      // Take the first line unconditionally. By elimination it IS a paragraph
      // line: every block branch above has already declined it. Only
      // continuation lines are tested against BLOCK_START.
      //
      // Consuming that first line before the inner loop is also what makes this
      // function terminate. The previous version tested the first line too, so
      // a non-blank line that matched BLOCK_START — `docs/methods/
      // admin-boundaries.md:7` opens with a single backtick — entered the
      // branch, consumed nothing, and `continue`d back into it forever, pushing
      // empty <p></p> strings until the heap died. That is what broke
      // `next build`. See ROADMAP task 0.1.
      const buf: string[] = [lines[i]];
      i++;
      while (i < lines.length && lines[i].trim() && !BLOCK_START.test(lines[i])) {
        buf.push(lines[i]);
        i++;
      }
      out.push(`<p>${inline(buf.join(" "))}</p>`);
      continue;
    }

    i++;
  }

  return out.join("\n");
}

/**
 * Serves out/ the way GitHub Pages serves it, for the browser tests: under the
 * base path, with a redirect to the trailing slash, the Content-Type taken
 * from the extension, byte ranges, and 404.html for anything missing. A plain
 * static server hides the mistakes that only show up there.
 *
 * Run after `npm run build:pages`, with the same NEXT_PUBLIC_BASE_PATH.
 */
import fs from "node:fs";
import http from "node:http";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { gzipSync } from "node:zlib";

const OUT = path.join(path.dirname(fileURLToPath(import.meta.url)), "..", "out");
const BASE = process.env.NEXT_PUBLIC_BASE_PATH ?? "";
const PORT = Number(process.env.PORT ?? 4173);

const TYPES = {
  ".html": "text/html; charset=utf-8",
  ".js": "application/javascript; charset=utf-8",
  ".css": "text/css; charset=utf-8",
  ".json": "application/json; charset=utf-8",
  ".webmanifest": "application/manifest+json; charset=utf-8",
  ".csv": "text/csv; charset=utf-8",
  ".txt": "text/plain; charset=utf-8",
  ".xml": "application/xml",
  ".svg": "image/svg+xml",
  ".png": "image/png",
  ".ico": "image/vnd.microsoft.icon",
};

const isFile = (p) => fs.existsSync(p) && fs.statSync(p).isFile();

if (!isFile(path.join(OUT, "index.html"))) {
  console.error(`No export at ${OUT}. Run \`npm run build:pages\` first.`);
  process.exit(1);
}

http
  .createServer((req, res) => {
    const { pathname, search } = new URL(req.url, "http://localhost");
    const inside = pathname === BASE || pathname.startsWith(`${BASE}/`);
    const rel = decodeURIComponent(pathname.slice(BASE.length));
    const full = path.join(OUT, rel);
    if (!inside || !full.startsWith(OUT)) {
      res.writeHead(404, { "Content-Type": "text/plain" });
      return res.end("not this site");
    }

    let file = full;
    let status = 200;
    if (isFile(path.join(full, "index.html"))) {
      if (!pathname.endsWith("/")) {
        res.writeHead(301, { Location: `${pathname}/${search}` });
        return res.end();
      }
      file = path.join(full, "index.html");
    } else if (!isFile(full)) {
      if (isFile(`${full}.html`)) file = `${full}.html`;
      else [file, status] = [path.join(OUT, "404.html"), 404];
    }

    const body = fs.readFileSync(file);
    const type = TYPES[path.extname(file)] ?? "application/octet-stream";
    const headers = {
      "Content-Type": type,
      "Cache-Control": "max-age=600",
      "Accept-Ranges": "bytes",
      "Access-Control-Allow-Origin": "*",
    };
    const range = /^bytes=(\d+)-(\d*)$/.exec(req.headers.range ?? "");
    if (range && status === 200) {
      const [start, end] = [Number(range[1]), Number(range[2] || body.length - 1)];
      res.writeHead(206, {
        ...headers,
        "Content-Range": `bytes ${start}-${Math.min(end, body.length - 1)}/${body.length}`,
      });
      return res.end(body.subarray(start, end + 1));
    }
    if (/text|json|javascript|xml/.test(type)) {
      res.writeHead(status, { ...headers, "Content-Encoding": "gzip" });
      return res.end(gzipSync(body, { level: 1 }));
    }
    res.writeHead(status, headers);
    res.end(body);
  })
  .listen(PORT, () => console.log(`out/ at http://localhost:${PORT}${BASE}/`));

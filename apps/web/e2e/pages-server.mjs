/**
 * Serves out/ the way GitHub Pages serves it, for the browser tests: under the
 * base path, with a redirect to the trailing slash, the Content-Type taken
 * from the extension, byte ranges, and 404.html for anything missing. A plain
 * static server hides the mistakes that only show up there.
 *
 * Run after `npm run build:pages`, with the same NEXT_PUBLIC_BASE_PATH. With
 * SMALL_BASEMAP=1 it has the background map of the tests in place of a real
 * one, whether or not there is one in out/.
 */
import fs from "node:fs";
import http from "node:http";
import path from "node:path";
import { Readable } from "node:stream";
import { fileURLToPath } from "node:url";
import { gzipSync } from "node:zlib";

import { smallMap } from "./small-map.mjs";

const SMALL = process.env.SMALL_BASEMAP === "1" ? smallMap() : null;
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
    const small = rel === "/sierra-leone-basemap.pmtiles" ? SMALL : null;
    if (small) {
      // Not from out/.
    } else if (isFile(path.join(full, "index.html"))) {
      if (!pathname.endsWith("/")) {
        res.writeHead(301, { Location: `${pathname}/${search}` });
        return res.end();
      }
      file = path.join(full, "index.html");
    } else if (!isFile(full)) {
      if (isFile(`${full}.html`)) file = `${full}.html`;
      else [file, status] = [path.join(OUT, "404.html"), 404];
    }

    const type = TYPES[path.extname(file)] ?? "application/octet-stream";
    const { size, mtimeMs } = small ? { size: small.length, mtimeMs: 0 } : fs.statSync(file);
    const headers = {
      "Content-Type": type,
      "Cache-Control": "max-age=600",
      "Accept-Ranges": "bytes",
      "Access-Control-Allow-Origin": "*",
      // From the time of the deployment, so it changes when the file does not.
      ETag: `"${Math.floor(mtimeMs / 1000).toString(16)}-${size.toString(16)}"`,
    };
    const range = /^bytes=(\d+)-(\d*)$/.exec(req.headers.range ?? "");
    if (range && status === 200) {
      const start = Number(range[1]);
      const end = Math.min(Number(range[2] || size - 1), size - 1);
      if (start > end) {
        res.writeHead(416, { ...headers, "Content-Range": `bytes */${size}` });
        return res.end();
      }
      res.writeHead(206, {
        ...headers,
        "Content-Range": `bytes ${start}-${end}/${size}`,
        "Content-Length": end - start + 1,
      });
      const part = small
        ? Readable.from([small.subarray(start, end + 1)])
        : fs.createReadStream(file, { start, end });
      return part.pipe(res);
    }
    if (/text|json|javascript|xml/.test(type)) {
      res.writeHead(status, { ...headers, "Content-Encoding": "gzip" });
      return res.end(gzipSync(fs.readFileSync(file), { level: 1 }));
    }
    res.writeHead(status, { ...headers, "Content-Length": size });
    (small ? Readable.from([small]) : fs.createReadStream(file)).pipe(res);
  })
  .listen(PORT, () => console.log(`out/ at http://localhost:${PORT}${BASE}/`));

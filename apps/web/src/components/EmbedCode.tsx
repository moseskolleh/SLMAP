"use client";

import { useEffect, useRef, useState } from "react";

import { withBase } from "@/lib/base-path";
import { tr, type Lang } from "@/lib/i18n";
import type { Layer } from "@/lib/manifest";

/**
 * The HTML that puts the view on screen into somebody else's page. ROADMAP 7.3.
 * The code is there to be read as well as copied: whoever pastes it into an
 * article wants to see the height and change it.
 */
export default function EmbedCode({
  lang,
  query,
  pictures,
  without,
}: {
  lang: Lang;
  query: string;
  /** Whether satellite pictures are on screen, which the frame will not have. */
  pictures: boolean;
  /** The layer on screen, if the frame will not have it. */
  without: Layer | undefined;
}) {
  // The address of this copy of the site, which only the browser knows.
  const [address, setAddress] = useState("");
  const [copied, setCopied] = useState(false);
  const field = useRef<HTMLTextAreaElement>(null);

  useEffect(() => setAddress(window.location.origin + withBase("/embed/")), []);
  useEffect(() => setCopied(false), [query]);

  const src = `${address}${query && `?${query}`}`.replace(/&/g, "&amp;");
  const code =
    `<iframe src="${src}" title="Map of Sierra Leone, Salone Watch" ` +
    'width="100%" height="480" style="border:0" loading="lazy"></iframe>';

  async function copy() {
    try {
      await navigator.clipboard.writeText(code);
      setCopied(true);
    } catch {
      // It is on screen already. Selected, it is one keystroke away.
      field.current?.select();
    }
  }

  return (
    <details className="embed-code">
      <summary>{tr("embed", lang)}</summary>
      <label>
        {tr("embedHelp", lang)}
        {pictures && ` ${tr("embedNoPictures", lang)}`}
        {without && ` ${tr("embedNoLayer", lang, { name: without.title[lang] ?? without.title.en })}`}
        <textarea ref={field} readOnly rows={5} value={code} onFocus={(e) => e.target.select()} />
      </label>
      <button type="button" className="share" onClick={copy}>
        {tr(copied ? "codeCopied" : "copyCode", lang)}
      </button>
      <span role="status" className="sr-only">
        {copied && tr("codeCopied", lang)}
      </span>
    </details>
  );
}

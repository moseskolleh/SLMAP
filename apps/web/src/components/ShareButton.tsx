"use client";

import { useEffect, useId, useRef, useState } from "react";

import { tr, type Lang } from "@/lib/i18n";

/**
 * Hands the reader the address of what they are looking at.
 *
 * On a phone, that is the phone's own share sheet: the link goes to WhatsApp
 * in two taps. Elsewhere it is the clipboard. Some browsers refuse both (an
 * embedded one inside another app, or a page without permission), and then
 * the link is put where it can be copied by hand. It used to fail silently.
 */
export default function ShareButton({ lang }: { lang: Lang }) {
  const [state, setState] = useState<"idle" | "copied" | "refused">("idle");
  // Decided after the first render, which has to match the one on the server.
  const [native, setNative] = useState(false);
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const field = useId();

  useEffect(() => {
    setNative(Boolean(navigator.share) && matchMedia("(pointer: coarse)").matches);
    return () => clearTimeout(timer.current);
  }, []);

  async function share() {
    const url = window.location.href;
    if (native) {
      try {
        await navigator.share({ title: document.title, url });
        return;
      } catch (e) {
        // They closed the sheet. That is an answer, not a failure.
        if (e instanceof DOMException && e.name === "AbortError") return;
      }
    }
    try {
      await navigator.clipboard.writeText(url);
      setState("copied");
      clearTimeout(timer.current);
      timer.current = setTimeout(() => setState("idle"), 2500);
    } catch {
      setState("refused");
    }
  }

  return (
    <div className="share-wrap">
      <button type="button" className="share" onClick={share}>
        {tr(state === "copied" ? "copied" : native ? "shareNative" : "share", lang)}
      </button>
      <span role="status" className="sr-only">
        {state === "copied" && tr("copied", lang)}
      </span>
      {state === "refused" && (
        <div className="share-by-hand">
          <label htmlFor={field}>{tr("copyFailed", lang)}</label>
          <input
            id={field}
            readOnly
            autoFocus
            value={window.location.href}
            onFocus={(e) => e.target.select()}
          />
          <button type="button" className="unit-close" onClick={() => setState("idle")} aria-label={tr("close", lang)}>
            ×
          </button>
        </div>
      )}
    </div>
  );
}

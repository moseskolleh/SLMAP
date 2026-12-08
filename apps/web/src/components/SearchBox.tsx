"use client";

import { useState, useRef, useEffect } from "react";
import { searchPlaces, type Place } from "@/lib/places";
import { tr } from "@/lib/i18n";
import type { Lang } from "@/lib/i18n";

export default function SearchBox({
  lang,
  onPick,
}: {
  lang: Lang;
  onPick: (p: Place) => void;
}) {
  const [q, setQ] = useState("");
  const [open, setOpen] = useState(false);
  const [cursor, setCursor] = useState(0);
  const box = useRef<HTMLDivElement>(null);
  const results = searchPlaces(q);

  useEffect(() => {
    const away = (e: MouseEvent) => {
      if (box.current && !box.current.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", away);
    return () => document.removeEventListener("mousedown", away);
  }, []);

  function pick(p: Place) {
    onPick(p);
    setQ(p.name);
    setOpen(false);
  }

  return (
    <div className="search" ref={box}>
      <input
        type="search"
        value={q}
        placeholder={tr("searchPlaceholder", lang)}
        aria-label={tr("searchPlaceholder", lang)}
        onChange={(e) => {
          setQ(e.target.value);
          setOpen(true);
          setCursor(0);
        }}
        onFocus={() => setOpen(true)}
        onKeyDown={(e) => {
          if (!results.length) return;
          if (e.key === "ArrowDown") {
            e.preventDefault();
            setCursor((c) => (c + 1) % results.length);
          } else if (e.key === "ArrowUp") {
            e.preventDefault();
            setCursor((c) => (c - 1 + results.length) % results.length);
          } else if (e.key === "Enter") {
            e.preventDefault();
            pick(results[cursor]);
          } else if (e.key === "Escape") {
            setOpen(false);
          }
        }}
      />
      {open && results.length > 0 && (
        // Card and scroller are separate elements, for the same reason as the
        // unit readout's: see .search-results in globals.css.
        <div className="search-results">
          <ul role="listbox">
            {results.map((p, i) => (
              <li key={p.id}>
                <button
                  type="button"
                  className={i === cursor ? "active" : ""}
                  onMouseEnter={() => setCursor(i)}
                  onClick={() => pick(p)}
                >
                  <span className="place-name">{p.name}</span>
                  <span className="place-district">{p.district}</span>
                </button>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}

"use client";

import { useDeferredValue, useId, useMemo, useState } from "react";

import { fullPlace } from "@/lib/floods";
import { tr, type Lang } from "@/lib/i18n";
import type { Place } from "@/lib/places";
import { nearestTown, type Hit, type Search } from "@/lib/search";
import type { Unit } from "@/lib/units";
import type { Loading } from "@/lib/use-villages";

const nameOf = (hit: Hit): string =>
  hit.type === "unit"
    ? hit.unit.name
    : hit.type === "flood"
      ? fullPlace(hit.flood)
      : hit.place.name;

const keyOf = (hit: Hit): string =>
  hit.type === "unit"
    ? hit.unit.pcode
    : hit.type === "flood"
      ? `floods-${hit.flood.id}`
      : hit.place.id;

/**
 * A combobox, in the sense the ARIA practices guide gives it: the text field
 * keeps the focus, and the arrow keys move a highlight through the list that
 * a screen reader is told about.
 */
export default function SearchBox({
  lang,
  search,
  districts,
  towns,
  villages,
  onType,
  onPick,
}: {
  lang: Lang;
  search: Search;
  /** District by p-code, to say where a place is. */
  districts: Map<string, Unit>;
  towns: Place[];
  /** Whether the villages have arrived: the list is incomplete until then. */
  villages: Loading;
  onType: () => void;
  onPick: (hit: Hit) => void;
}) {
  const [q, setQ] = useState("");
  const [open, setOpen] = useState(false);
  const [cursor, setCursor] = useState(0);
  const id = useId();

  // Typing stays quick on a slow phone: the list catches up when it can.
  const asked = useDeferredValue(q).trim();
  const { hits, more, similarOnly } = useMemo(() => search(asked), [search, asked]);
  const active = Math.min(cursor, hits.length - 1);

  function pick(hit: Hit) {
    onPick(hit);
    setQ(nameOf(hit));
    setOpen(false);
  }

  function describe(hit: Hit): string {
    if (hit.type === "unit") {
      const parent = hit.unit.level === "adm2" ? ` · ${hit.unit.pcode}` : "";
      return tr(hit.unit.level, lang) + parent;
    }
    const within = (pcode: string) => {
      const district = districts.get(pcode);
      return district ? [tr("inDistrict", lang, { name: district.name })] : [];
    };
    if (hit.type === "flood") {
      return [tr("reportedFloods", lang), ...within(hit.flood.district)].join(" · ");
    }
    const { place } = hit;
    const parts = [tr(place.kind, lang), ...within(place.district)];
    if (place.kind === "village" || place.kind === "hamlet") {
      // There are fifteen Nyandehuns in Moyamba District. This is what tells
      // one from the next.
      const near = nearestTown(place, towns);
      if (near) parts.push(tr("kmFrom", lang, { km: Math.max(1, Math.round(near.km)), town: near.name }));
    }
    return parts.join(" · ");
  }

  const notes: string[] = [];
  if (hits.length) {
    if (similarOnly) notes.push(tr("searchSimilar", lang, { q: asked }));
    else if (more) notes.push(tr("searchMore", lang, { n: more.toLocaleString("en") }));
  } else if (villages !== "loading") {
    // Not while the villages are on their way: it may be one of them.
    notes.push(tr("searchNone", lang, { q: asked }));
  }
  if (villages === "loading") notes.push(tr("searchLoading", lang));
  if (villages === "failed") notes.push(tr("searchFailed", lang));
  const show = open && asked !== "";

  return (
    <div
      className="search"
      onBlur={(e) => {
        if (!e.currentTarget.contains(e.relatedTarget)) setOpen(false);
      }}
    >
      <input
        type="search"
        role="combobox"
        value={q}
        placeholder={tr("searchPlaceholder", lang)}
        aria-label={tr("searchLabel", lang)}
        aria-expanded={show && hits.length > 0}
        aria-controls={`${id}-list`}
        aria-autocomplete="list"
        aria-activedescendant={show && hits.length ? `${id}-${active}` : undefined}
        autoComplete="off"
        autoCorrect="off"
        spellCheck={false}
        enterKeyHint="search"
        onChange={(e) => {
          setQ(e.target.value);
          setOpen(true);
          setCursor(0);
          onType();
        }}
        onFocus={(e) => {
          e.target.select();
          setOpen(true);
        }}
        onKeyDown={(e) => {
          if (e.key === "Escape" && show) {
            // The first Escape closes the list; the next is the browser's, and
            // empties the field.
            e.preventDefault();
            setOpen(false);
          } else if (e.key === "ArrowDown" || e.key === "ArrowUp") {
            if (!hits.length) return;
            e.preventDefault();
            if (!open) return setOpen(true);
            const step = e.key === "ArrowDown" ? 1 : -1;
            setCursor((active + step + hits.length) % hits.length);
          } else if (e.key === "Enter" && show && hits.length) {
            e.preventDefault();
            pick(hits[active]);
          }
        }}
      />
      {show && (
        // Card and scroller are separate elements, for the same reason as the
        // unit readout's: see .search-results in globals.css.
        <div className="search-results">
          <ul
            role="listbox"
            id={`${id}-list`}
            aria-label={tr("searchResults", lang)}
            hidden={!hits.length}
          >
            {hits.map((hit, i) => (
              <li
                key={keyOf(hit)}
                id={`${id}-${i}`}
                role="option"
                aria-selected={i === active}
                ref={i === active ? (el) => el?.scrollIntoView({ block: "nearest" }) : undefined}
                // Keep the focus in the text field, or its blur closes the list
                // before the click arrives.
                onMouseDown={(e) => e.preventDefault()}
                onMouseMove={() => setCursor(i)}
                onClick={() => pick(hit)}
              >
                <span className="place-name">{nameOf(hit)}</span>
                <span className="place-where">{describe(hit)}</span>
              </li>
            ))}
          </ul>
          <div role="status" className="search-note">
            {notes.map((note) => (
              <p key={note}>{note}</p>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}

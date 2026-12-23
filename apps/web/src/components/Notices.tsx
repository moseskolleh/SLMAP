"use client";

import Link from "./Link";
import type { ReactNode } from "react";

import { tr, type Lang } from "@/lib/i18n";
import type { MapTrouble } from "./MapView";

/** Something in the link that opened this page came to nothing. */
export type LinkProblem = { type: "unknown"; what: string } | { type: "failed" };

/**
 * What is not working, said on the map where it shows. A reader looking at a
 * blank map cannot tell a slow connection from a broken site from a country
 * with nothing in it.
 */
export default function Notices({
  lang,
  offline,
  trouble,
  link,
  newTab,
  onRetry,
  onDismissLink,
}: {
  lang: Lang;
  offline: boolean;
  trouble: MapTrouble;
  link: LinkProblem | null;
  /** Where links go, when not here. */
  newTab?: "_blank";
  onRetry: () => void;
  onDismissLink: () => void;
}) {
  const retry = (
    <button type="button" className="link" onClick={onRetry}>
      {tr("tryAgain", lang)}
    </button>
  );
  const notes: [string, ReactNode][] = [];
  if (trouble.map) {
    notes.push([
      "map",
      <>
        {tr("noMap", lang)}{" "}
        <Link href="/districts" target={newTab}>
          {tr("districts", lang)} →
        </Link>
      </>,
    ]);
  }
  // Being offline explains everything after it, and one "Try again" tries all
  // of them, so only the first is said. But of what is on the map only the
  // background is kept on the device, and a layer that was chosen is missed.
  if (offline) {
    const layer = trouble.layer && ` ${tr("layerFailed", lang)}`;
    notes.push(["offline", <>{tr("offline", lang)}{layer}</>]);
  } else if (trouble.script) notes.push(["script", <>{tr("mapFailed", lang)} {retry}</>]);
  else if (trouble.layer) notes.push(["layer", <>{tr("layerFailed", lang)} {retry}</>]);
  else if (trouble.outlines) notes.push(["outlines", <>{tr("outlinesFailed", lang)} {retry}</>]);
  else if (trouble.imagery) notes.push(["imagery", <>{tr("imageryFailed", lang)} {retry}</>]);
  else if (trouble.basemap) notes.push(["basemap", <>{tr("basemapFailed", lang)} {retry}</>]);
  if (link) {
    notes.push([
      "link",
      <>
        {link.type === "failed"
          ? tr("placeFailed", lang)
          : tr("unknownInLink", lang, { what: link.what })}{" "}
        <button type="button" className="link" onClick={onDismissLink}>
          {tr("close", lang)}
        </button>
      </>,
    ]);
  }

  return (
    <div className="notices" role="status">
      {notes.map(([key, note]) => (
        <p key={key}>{note}</p>
      ))}
    </div>
  );
}

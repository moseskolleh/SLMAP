import { Fragment } from "react";

import { reports, what, when, type Flood, type FloodList } from "@/lib/floods";
import { dayName, tr, type Lang } from "@/lib/i18n";

/** The floods of one place, each with who reported it: on the card over the map
 *  and on the page with the whole list. */
export default function Floods({
  floods,
  sources,
  lang,
  dated = false,
  newTab,
}: {
  floods: Flood[];
  sources: FloodList["sources"];
  lang: Lang;
  /** With the day of each report, where there is room for it. */
  dated?: boolean;
  newTab?: "_blank";
}) {
  return (
    <ul className="floods">
      {floods.map((f) => (
        <li key={when(f, "en")}>
          <strong>{when(f, lang)}.</strong> {what(f, lang)}{" "}
          <span className="by">
            {tr("reportedBy", lang)}{" "}
            {reports(f, sources).map((r, i) => (
              <Fragment key={r.url}>
                {i > 0 && ", "}
                <a href={r.url} target={newTab}>
                  {r.name}
                </a>
                {dated && ` (${dayName(r.date, lang)})`}
              </Fragment>
            ))}
          </span>
        </li>
      ))}
    </ul>
  );
}

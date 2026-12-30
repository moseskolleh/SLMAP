import type { ReactNode } from "react";

import Floods from "@/components/Floods";
import Link from "@/components/Link";
import TextPage from "@/components/TextPage";
import { withBase } from "@/lib/base-path";
import { districts } from "@/lib/districts";
import { downloads } from "@/lib/downloads";
import { byArea, fullPlace, years, type Position } from "@/lib/floods";
import { dayName, tr } from "@/lib/i18n";
import { floodFile } from "@/lib/server-data";
import { ISSUES, pageMeta } from "@/lib/site";
import { fullName } from "@/lib/units";
import { ALL_FLOODS, mapLink } from "@/lib/url-state";

/*
 * The whole list, for reading. The cards on the map lead here, and it needs
 * neither a map nor JavaScript.
 */
export const metadata = pageMeta({
  // All that many a chat shows of a link. Without the years it would read as today's news.
  title: `Past floods in the towns of Sierra Leone, ${allYears()}`,
  description:
    "Place by place, from news and aid reports: when it was, what was flooded where the report says so, and a link to the report. Many floods are missing. This is not a warning.",
  path: "/floods",
});

const WHERE: Record<Position, string | null> = {
  place: null,
  road: tr("floodAlong", "en"),
  town: tr("floodInTown", "en"),
};

/** From the first flood on the map to the last. */
function allYears(): string {
  return years(floodFile().places.flatMap((p) => p.floods));
}

/** One place. Those that are on no map have no id to be linked by. */
function Place({ name, id, children }: { name: string; id?: string; children: ReactNode }) {
  return (
    <>
      <h3 id={id}>{name}</h3>
      {children}
    </>
  );
}

export default function ReportedFloods() {
  const file = floodFile();
  const areas = byArea(file.places);
  const nameOf = new Map(districts().map((d) => [d.unit.pcode, fullName(d.unit)]));
  const table = downloads().find((d) => d.href.endsWith("/reported-floods.csv"))!;

  const onMap = (p: (typeof file.places)[number]) => (
    <p className="about-file">
      {p.town !== "Freetown" && (
        <>
          <Link href={`/districts/${p.district}`}>{nameOf.get(p.district)}</Link>.{" "}
        </>
      )}
      <Link href={mapLink({ floods: p.id })} aria-label={`${fullPlace(p)} on the map`}>
        On the map
      </Link>
      . {WHERE[p.position]} {p.note}
    </p>
  );

  return (
    <TextPage section="/floods">
      <h1>Floods reported in towns</h1>
      <p className="lede">
        Places in towns that a news site, the disaster agency or an aid agency says were flooded,{" "}
        {allYears()}, with a link to the report, and with the day where the report gives it.
      </p>
      <p className="note">
        Many floods are missing. A place that is not here may flood too. More entries do not mean
        more risk: some places are written about more than others. This is not a warning and not a
        forecast.
      </p>
      <p>
        <Link className="button" href={mapLink({ floods: ALL_FLOODS })}>
          See them on the map
        </Link>
      </p>
      <p>
        <a href={withBase(table.href)} download={table.saveAs}>
          Take the list as a table
        </a>
        , or read <Link href="/methods/reported-floods">how it was made</Link>. The satellites that
        we checked do not show floods in towns, so{" "}
        <Link href="/methods/water-seen">the maps of water leave towns blank</Link>.
      </p>

      <h2 id="places">The places</h2>
      {areas.map(({ area, places }) => (
        <section key={area}>
          <h3>{tr(area, "en")}</h3>
          <ul className="places">
            {places.map((p) => (
              <li key={p.id}>
                <a href={`#${p.id}`}>{fullPlace(p)}</a>
              </li>
            ))}
          </ul>
        </section>
      ))}

      {areas.map(({ area, places }) => (
        <section key={area}>
          <h2>{tr(area, "en")}</h2>
          {places.map((p) => (
            <Place key={p.id} id={p.id} name={fullPlace(p)}>
              <Floods floods={p.floods} sources={file.sources} lang="en" dated />
              {onMap(p)}
            </Place>
          ))}
        </section>
      ))}

      <h2 id="not-on-the-map">Reported, but not on the map</h2>
      <p>
        These have no mark, because we could not tell where they are. Where we give no other reason,
        the name is not on OpenStreetMap and not in the official list of places. If you know where
        one of them is, <a href={ISSUES}>tell us</a>.
      </p>
      {file.not_on_map.map((p) => (
        <Place key={p.name} name={p.town ? `${p.name}, ${p.town}` : p.name}>
          <Floods floods={p.floods} sources={file.sources} lang="en" dated />
          {p.why && <p className="about-file">{p.why}</p>}
        </Place>
      ))}

      <h2>Is something missing or wrong?</h2>
      <p>
        AI models read the reports and checked the list against them, last on{" "}
        {dayName(file.checked, "en")}. No person has gone through it yet. If your place is not
        here, or something about it is wrong, <a href={ISSUES}>tell us on this form</a>: which
        place, which day, and how you know. The form is on GitHub and needs an account there.
        Everyone can read it, so please leave out the names of people.
      </p>
    </TextPage>
  );
}

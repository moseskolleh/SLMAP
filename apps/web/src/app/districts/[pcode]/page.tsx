import type { Metadata } from "next";
import { notFound } from "next/navigation";

import DistrictMap from "@/components/DistrictMap";
import Link from "@/components/Link";
import TextPage from "@/components/TextPage";
import { districts, listed, thousands, type District } from "@/lib/districts";
import { bundledManifest } from "@/lib/manifest";
import type { Place } from "@/lib/places";
import { pageMeta } from "@/lib/site";
import { fullName } from "@/lib/units";
import { mapLink } from "@/lib/url-state";

/** There are sixteen, and an address that is not one of them is a 404. */
export const dynamicParams = false;

export const generateStaticParams = () => districts().map((d) => ({ pcode: d.unit.pcode }));

type Props = { params: Promise<{ pcode: string }> };

const find = async ({ params }: Props) => {
  const { pcode } = await params;
  return districts().find((d) => d.unit.pcode === pcode);
};

export async function generateMetadata(props: Props): Promise<Metadata> {
  const d = await find(props);
  if (!d) return {};
  const { pcode } = d.unit;
  return pageMeta({
    title: `${fullName(d.unit)}, Sierra Leone`,
    description:
      `${fullName(d.unit)} (${pcode}) is in ${fullName(d.province)}, Sierra Leone. ` +
      `${thousands(d.areaKm2)} km², beside ${listed(d.neighbours.map((n) => n.name))}. ` +
      "Map, towns and open data.",
    path: `/districts/${pcode}`,
    image: `/og/${pcode}.png`,
  });
}

function PlaceLinks({ places }: { places: Place[] }) {
  return (
    <ul className="places">
      {places.map((p) => (
        <li key={p.id}>
          <Link href={mapLink({ place: p.id })}>{p.name}</Link>
        </li>
      ))}
    </ul>
  );
}

const plural = (n: number, one: string) => `${thousands(n)} ${one}${n === 1 ? "" : "s"}`;

function Towns({ d }: { d: District }) {
  const towns = d.places.filter((p) => p.kind !== "neighbourhood");
  const areas = d.places.filter((p) => p.kind === "neighbourhood");
  const { city, town } = d.count;
  const heading =
    city > 0 && town > 0 ? "Cities and towns" : `${city ? "City" : "Town"}${city + town > 1 ? "s" : ""}`;
  return (
    <>
      <h2>{heading}</h2>
      <PlaceLinks places={towns} />
      {areas.length > 0 && (
        <>
          <h3>{areas.length > 1 ? "Neighbourhoods" : "Neighbourhood"} of Freetown</h3>
          <PlaceLinks places={areas} />
        </>
      )}
      <p>
        The map also has {plural(d.count.village, "village")} and {plural(d.count.hamlet, "hamlet")}{" "}
        here. Search for any of them by name. <Link href="/methods/places">Where the names come from</Link>.
      </p>
    </>
  );
}

export default async function DistrictPage(props: Props) {
  const d = await find(props);
  if (!d) notFound();
  const { unit, province } = d;
  const ready = bundledManifest.layers.filter((l) => l.status === "ready");
  const pending = bundledManifest.layers.filter((l) => l.status === "pending");

  return (
    <TextPage section="/districts">
      <Link className="back" href="/districts">
        ← The sixteen districts
      </Link>
      <h1>{fullName(unit)}</h1>

      <div className="district wide">
        <DistrictMap here={unit.pcode} />
        <div>
          <dl className="facts">
            <dt>Province</dt>
            <dd>{fullName(province)}</dd>
            <dt>P-code</dt>
            <dd>
              <code>{unit.pcode}</code>
            </dd>
            <dt>Area</dt>
            <dd>{thousands(d.areaKm2)} km²</dd>
            <dt>Neighbours</dt>
            <dd>
              <ul className="places">
                {d.neighbours.map((n) => (
                  <li key={n.pcode}>
                    <Link href={`/districts/${n.pcode}`}>{n.name}</Link>
                  </li>
                ))}
              </ul>
            </dd>
          </dl>
          <Link className="button" href={mapLink({ unit: unit.pcode })}>
            Open it on the map
          </Link>
        </div>
      </div>

      <Towns d={d} />

      <h2>What has been measured here</h2>
      {ready.length > 0 && (
        <ul>
          {ready.map((l) => (
            <li key={l.id}>
              <Link href={mapLink({ unit: unit.pcode, layer: l.id })}>{l.title.en}</Link>:{" "}
              {l.blurb.en}
            </li>
          ))}
        </ul>
      )}
      {pending.length > 0 && (
        <>
          <p>
            {ready.length > 0 ? "Not published yet:" : "Nothing is published yet. Being built:"}
          </p>
          <ul>
            {pending.map((l) => (
              <li key={l.id}>
                <Link href={`/methods/${l.methods}`}>{l.title.en}</Link>: {l.blurb.en}
              </li>
            ))}
          </ul>
        </>
      )}
      <p>
        There is no figure for population here, on purpose. The official tables still count the
        fourteen districts there were before 2017, under codes that look like these.{" "}
        <Link href="/methods/admin-boundaries">More about that</Link>.
      </p>
    </TextPage>
  );
}

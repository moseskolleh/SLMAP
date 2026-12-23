import type { ReactNode } from "react";

import Link from "@/components/Link";
import TextPage from "@/components/TextPage";
import { withBase } from "@/lib/base-path";
import { CITATION } from "@/lib/citation";
import { CC_BY_IGO, downloads, ODBL, size, sizeOf } from "@/lib/downloads";
import { IMAGERY_HOME, IMAGERY_LICENCE, IMAGERY_YEAR } from "@/lib/imagery";
import { bundledManifest, cdnUrl } from "@/lib/manifest";
import { pageMeta, pageUrl, REPO, SITE_URL } from "@/lib/site";
import { COUNTRY } from "@/lib/url-state";

const DESCRIPTION =
  "The districts and provinces of Sierra Leone and the names of its towns and villages, as GeoJSON and CSV, with where they come from, their licences and how to cite them.";

export const metadata = pageMeta({
  title: "Download the data",
  description: DESCRIPTION,
  path: "/data",
});

interface Source {
  name: string;
  url: string;
  use: ReactNode;
  licence: ReactNode;
}

const link = (l: { name: string; url: string }) => <a href={l.url}>{l.name}</a>;
const CC_BY = { name: "CC BY 4.0", url: "https://creativecommons.org/licenses/by/4.0/" };

const IN_USE: Source[] = [
  {
    name: "OCHA COD-AB",
    url: "https://data.humdata.org/dataset/cod-ab-sle",
    use: "The borders, their p-codes, and the neighbourhoods of Freetown. Credit OCHA and the Government of Sierra Leone.",
    licence: link(CC_BY_IGO),
  },
  {
    name: "OpenStreetMap",
    url: "https://www.openstreetmap.org/copyright",
    use: "Towns and villages, and the background map, which is drawn from it by Protomaps. Credit “© OpenStreetMap contributors”.",
    licence: <>{link(ODBL)}. What you make from it carries the same licence</>,
  },
  {
    name: "GEOnet Names Server",
    url: "https://geonames.nga.mil/geonames/GNSHome/index.html",
    use: "The positions of Freetown, Kroo Bay, Kissy and Wellington. Credit the US National Geospatial-Intelligence Agency.",
    licence: "None needed",
  },
  {
    name: "EOxCloudless",
    url: IMAGERY_HOME,
    use: `The satellite pictures behind the map, by EOX from Copernicus Sentinel-2 data of ${IMAGERY_YEAR}. They come from EOX when you choose them, and are not among the files here.`,
    licence: (
      <>{link({ name: "CC BY-NC-SA 4.0", url: IMAGERY_LICENCE })}. Not for commercial use</>
    ),
  },
];

const PLANNED: Source[] = [
  {
    name: "Digital Earth Africa, Water Observations from Space",
    url: "https://docs.digitalearthafrica.org/en/latest/data_specs/Landsat_WOfS_specs.html",
    use: "Flood frequency",
    licence: link(CC_BY),
  },
  {
    name: "Copernicus Sentinel-1 and Sentinel-2",
    url: "https://sentinels.copernicus.eu/documents/247904/690755/Sentinel_Data_Legal_Notice",
    use: "Flood frequency in the rains, and vegetation health",
    licence: "Free and open. Credit “Contains modified Copernicus Sentinel data” with the year",
  },
  {
    name: "WorldPop",
    url: "https://www.worldpop.org/faq/",
    use: "People in the flood zone",
    licence: <>{link(CC_BY)}, but ODbL for its files that are made from OpenStreetMap</>,
  },
  {
    name: "FABDEM",
    url: "https://data.bris.ac.uk/data/dataset/s5hqmjcdj8yo2ibzi9b4ew3sn",
    use: "Low ground",
    licence: "Not for commercial use, so the layer made from it cannot be CC BY either",
  },
];

function Sources({ of, label }: { of: Source[]; label: string }) {
  return (
    <div className="table-scroll" role="region" tabIndex={0} aria-label={label}>
      <table>
        <thead>
          <tr>
            <th scope="col">Source</th>
            <th scope="col">Used for</th>
            <th scope="col">Licence</th>
          </tr>
        </thead>
        <tbody>
          {of.map((s) => (
            <tr key={s.name}>
              <th scope="row">
                <a href={s.url}>{s.name}</a>
              </th>
              <td>{s.use}</td>
              <td>{s.licence}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** What Google's Dataset Search reads. */
function structuredData(): string {
  const [w, s, e, n] = COUNTRY;
  const person = { "@type": "Person", name: CITATION.author };
  return JSON.stringify({
    "@context": "https://schema.org",
    "@type": "Dataset",
    name: "Districts, provinces and place names of Sierra Leone",
    description: DESCRIPTION,
    url: pageUrl("/data"),
    isAccessibleForFree: true,
    creator: person,
    license: [CC_BY_IGO.url, ODBL.url],
    keywords: ["Sierra Leone", "administrative boundaries", "p-code", "districts", "gazetteer"],
    spatialCoverage: {
      "@type": "Place",
      name: "Sierra Leone",
      geo: { "@type": "GeoShape", box: `${s} ${w} ${n} ${e}` },
    },
    distribution: downloads().map((d) => ({
      "@type": "DataDownload",
      name: d.title,
      encodingFormat: d.format === "CSV" ? "text/csv" : "application/geo+json",
      contentUrl: SITE_URL + d.href,
      license: d.licence.url,
      creditText: d.credit,
    })),
    // The one character that could end the script element early.
  }).replace(/</g, "\\u003c");
}

export default function Data() {
  const published = bundledManifest.layers.filter((l) => l.status === "ready" && l.downloads?.length);
  return (
    <TextPage section="/data">
      <script
        type="application/ld+json"
        dangerouslySetInnerHTML={{ __html: structuredData() }}
      />
      <h1>Download the data</h1>
      <p className="lede">
        What the map is drawn from, as files. CSV opens in a spreadsheet and GeoJSON in QGIS. All of
        it is free to use, for business as well, if you give the credit it asks for.
      </p>

      <h2>Files</h2>
      <ul className="entries">
        {downloads().map((d) => (
          <li key={d.href}>
            <h3>
              <a href={withBase(d.href)} download={d.saveAs}>
                {d.title}
              </a>
            </h3>
            <p>{d.about}</p>
            {d.warning && <p className="note">{d.warning}</p>}
            <p className="about-file">
              {d.format}, {sizeOf(d)}. {link(d.licence)}, credit “{d.credit}”.
            </p>
          </li>
        ))}
      </ul>

      <h2>The layers from satellites</h2>
      {published.length > 0 ? (
        published.map((l) => (
          <section key={l.id}>
            <h3>{l.title.en}</h3>
            <ul>
              {l.downloads!.map((f) => (
                <li key={f.url}>
                  <a href={cdnUrl(bundledManifest, f.url)!}>{f.format}</a>, {size(f.bytes)},{" "}
                  {f.licence}. SHA-256 <code>{f.sha256}</code>
                </li>
              ))}
            </ul>
            <p>
              <Link href={`/methods/${l.methods}`}>How it was made</Link>
              {l.citation && <>. Cite as: {l.citation}</>}
            </p>
          </section>
        ))
      ) : (
        <p>
          None is published yet, so there is nothing to download. Each will have its files here,
          with its licence and its citation. <Link href="/methods">How they are being made</Link>.
        </p>
      )}

      <h2>Join your own table on the p-code</h2>
      <p>
        Every file has it: Falaba is <code>SL0206</code>. Names are spelled several ways, and a row
        whose name finds no match disappears from the result without a word.
      </p>
      <p>
        Look at the codes in your own table first. Tables from before 2017 use codes that look the
        same and mean other areas, and files OCHA has published since December 2026 use new ones.{" "}
        <Link href="/methods/admin-boundaries">Both are explained here</Link>.
      </p>

      <h2 id="sources">Sources and licences</h2>
      <Sources of={IN_USE} label="Sources in use" />
      <h3>For the layers that are not built yet</h3>
      <Sources of={PLANNED} label="Sources for the layers that are not built yet" />
      <p>
        Data this project makes itself will be {link(CC_BY)}, except where a source does not allow
        it. The code is <a href={`${REPO}/blob/main/LICENSE`}>MIT</a>. The full text is in{" "}
        <a href={`${REPO}/blob/main/LICENSE-DATA`}>LICENSE-DATA</a>.
      </p>

      <h2 id="cite">How to cite this</h2>
      <blockquote className="citation">
        {CITATION.author}. {CITATION.title}. Version {CITATION.version}.{" "}
        {CITATION.doi ? `https://doi.org/${CITATION.doi}` : REPO}
      </blockquote>
      <p>
        {!CITATION.doi && "There is no DOI yet: one comes with the first release. "}
        Add the day you downloaded the file, and credit the source of the file as well.
      </p>
    </TextPage>
  );
}

import type { ReactNode } from "react";

import Link from "@/components/Link";
import TextPage from "@/components/TextPage";
import { withBase } from "@/lib/base-path";
import { CITATION } from "@/lib/citation";
import { CC_BY_IGO, downloads, ODBL, size, sizeOf } from "@/lib/downloads";
import { periodName } from "@/lib/i18n";
import { IMAGERY_HOME, IMAGERY_LICENCE, IMAGERY_YEAR } from "@/lib/imagery";
import { bundledManifest, cdnUrl, getLayer, readyLayers, type Layer } from "@/lib/manifest";
import { pageMeta, pageUrl, REPO, SITE_URL } from "@/lib/site";
import { COUNTRY } from "@/lib/url-state";

const DESCRIPTION =
  "The districts and provinces of Sierra Leone, the names of its towns and villages, and the floods reported in towns, as GeoJSON and CSV, with their sources and licences and how to cite them.";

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
const CC_BY_NC_SA = {
  name: "CC BY-NC-SA 4.0",
  url: "https://creativecommons.org/licenses/by-nc-sa/4.0/",
};
const CC_BY = { name: "CC BY 4.0", url: "https://creativecommons.org/licenses/by/4.0/" };
const COPERNICUS = {
  name: "Free and open",
  url: "https://sentinels.copernicus.eu/documents/247904/690755/Sentinel_Data_Legal_Notice",
};

/** What the U.S. Geological Survey asks for, where Landsat is behind it. */
const LANDSAT = "Landsat data courtesy of the U.S. Geological Survey";

/** Copernicus asks for the years of its data: from 2017, the first of the years
 *  that a month is compared with, to the year of the month on the map. */
function VegetationCredit() {
  const year = getLayer(bundledManifest, "vegetation-anomaly")?.period?.slice(0, 4);
  return year ? (
    <>
      “Contains modified Copernicus Sentinel data 2017-{year}, and {LANDSAT}”
    </>
  ) : (
    <>
      “Contains modified Copernicus Sentinel data”, with the years from 2017 to the one shown, and
      “{LANDSAT}”
    </>
  );
}

/** And of the radar, those that the map adds up. */
function RadarCredit() {
  const years = getLayer(bundledManifest, "water-in-rains")?.period;
  return years ? (
    <>“Contains modified Copernicus Sentinel data {years}”</>
  ) : (
    <>“Contains modified Copernicus Sentinel data”, with the years on the map</>
  );
}

// Once a source is in use, its row moves from PLANNED to IN_USE, with the
// credit it asks for.
const IN_USE: Source[] = [
  {
    name: "OCHA COD-AB",
    url: "https://data.humdata.org/dataset/cod-ab-sle",
    use: "The borders, their p-codes, the neighbourhoods of Freetown, and the position of Malama among the reported floods. Credit OCHA and the Government of Sierra Leone.",
    licence: link(CC_BY_IGO),
  },
  {
    name: "OpenStreetMap",
    url: "https://www.openstreetmap.org/copyright",
    use: "Towns and villages, where the reported floods are, and the background map, which is drawn from it by Protomaps. Credit “© OpenStreetMap contributors”.",
    licence: <>{link(ODBL)}. What you make from it carries the same licence</>,
  },
  {
    name: "News sites, the disaster agency and aid agencies",
    url: pageUrl("/floods"),
    use: "The floods reported in towns: the place, the day and what was flooded, as far as the reports say. Each flood in the list has the links to its reports.",
    licence: "Each report belongs to those who wrote it",
  },
  {
    name: "GEOnet Names Server",
    url: "https://geonames.nga.mil/geonames/GNSHome/index.html",
    use: "The positions of Freetown, Kroo Bay, Kissy and Wellington. Credit the US National Geospatial-Intelligence Agency.",
    licence: "None needed",
  },
  {
    name: "Sam-Mbomah and others (2025)",
    url: "https://doi.org/10.4102/jamba.v17i1.1904",
    use: "The position of Culvert, in Freetown. Cite the study.",
    licence: "None needed for a position",
  },
  {
    name: "EOxCloudless",
    url: IMAGERY_HOME,
    use: `The satellite pictures behind the map, by EOX from Copernicus Sentinel-2 data of ${IMAGERY_YEAR}. They come from EOX when you choose them, and are not among the files here.`,
    licence: (
      <>{link({ ...CC_BY_NC_SA, url: IMAGERY_LICENCE })}. Not for commercial use</>
    ),
  },
  {
    name: "Digital Earth Africa, Water Observations from Space",
    url: "https://docs.digitalearthafrica.org/en/latest/data_specs/Landsat_WOfS_specs.html",
    use: `Where water has been seen, and what is a river, a lake or the sea in “Under water in the rains”. Credit Digital Earth Africa, and add “${LANDSAT}”.`,
    licence: link(CC_BY),
  },
  {
    name: "Digital Earth Africa, Sentinel-1",
    url: "https://docs.digitalearthafrica.org/en/latest/data_specs/Sentinel-1_specs.html",
    use: (
      <>
        Under water in the rains. Credit Digital Earth Africa, and add <RadarCredit />.
      </>
    ),
    licence: link(COPERNICUS),
  },
  {
    name: "World Settlement Footprint 2019",
    url: "https://geoservice.dlr.de/web/datasets/wsf_2019",
    use: "Which ground is a town, and so left blank on both maps of water. It is read from the copy that Digital Earth Africa keeps. Credit DLR, the German space agency.",
    licence: link(CC_BY),
  },
  {
    name: "ESA WorldCover 2021",
    url: "https://esa-worldcover.org",
    use: "Which ground is bare or built up, and so left blank in “Under water in the rains”. Credit “ESA WorldCover project 2021 / Contains modified Copernicus Sentinel data (2021) processed by ESA WorldCover consortium”.",
    licence: link(CC_BY),
  },
  {
    name: "Digital Earth Africa, NDVI Anomaly",
    url: "https://docs.digitalearthafrica.org/en/latest/data_specs/NDVI_Anomaly_specs.html",
    use: (
      <>
        Vegetation health. Rivers are left out of it with the Water Observations from Space of the
        same source. Credit Digital Earth Africa, and add <VegetationCredit />.
      </>
    ),
    licence: link(CC_BY),
  },
  {
    name: "FABDEM V1-2",
    url: "https://data.bris.ac.uk/data/dataset/s5hqmjcdj8yo2ibzi9b4ew3sn",
    use: "Low ground. Credit Hawker et al. (2022) and the University of Bristol, and add “Produced using Copernicus WorldDEM-30 © DLR e.V. 2010-2014 and © Airbus Defence and Space GmbH 2014-2018 provided under COPERNICUS by the European Union and ESA; all rights reserved”.",
    licence: <>{link(CC_BY_NC_SA)}. Not for commercial use, and nor is the layer made from it</>,
  },
];

const PLANNED: Source[] = [
  {
    name: "WorldPop",
    url: "https://www.worldpop.org/faq/",
    use: "People in the flood zone",
    licence: <>{link(CC_BY)}, but ODbL for its files that are made from OpenStreetMap</>,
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

/** A layer that is on the map. Not every one has a file here, and one that has
 *  none has to say where its numbers are. */
function OnTheMap({ layer: l }: { layer: Layer }) {
  const methods = `/methods/${l.methods}`;
  return (
    <section>
      <h3>{l.title.en}</h3>
      <p>
        {l.blurb.en}
        {l.period && <> The map shows {periodName(l.period, "en")}.</>}
        {l.commercialUse === false && (
          <> It is {link(CC_BY_NC_SA)}: not for commercial use, and not in maps on other sites.</>
        )}
      </p>
      {l.downloads?.length ? (
        <>
          <ul>
            {l.downloads.map((f) => (
              <li key={f.url}>
                <a href={cdnUrl(bundledManifest, f.url)!}>{f.format}</a>, {size(f.bytes)},{" "}
                {f.licence}. SHA-256 <code>{f.sha256}</code>
              </li>
            ))}
          </ul>
          <p>
            <Link href={methods}>How it was made</Link>.
          </p>
        </>
      ) : (
        <p>
          There is no file of it here: what the map has is a picture.{" "}
          <Link href={methods}>The page about how it was made</Link> says where to get the numbers
          behind it.
        </p>
      )}
      {l.citation && <p>Cite as: {l.citation}</p>}
    </section>
  );
}

const listed = (layers: Layer[]) =>
  new Intl.ListFormat("en-GB").format(layers.map((l) => l.title.en));

/** What Google's Dataset Search reads. */
function structuredData(): string {
  const [w, s, e, n] = COUNTRY;
  const person = { "@type": "Person", name: CITATION.author };
  return JSON.stringify({
    "@context": "https://schema.org",
    "@type": "Dataset",
    name: "Districts, place names and reported town floods of Sierra Leone",
    description: DESCRIPTION,
    url: pageUrl("/data"),
    isAccessibleForFree: true,
    creator: person,
    license: [CC_BY_IGO.url, ODBL.url],
    keywords: ["Sierra Leone", "administrative boundaries", "p-code", "districts", "gazetteer", "floods"],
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
  const ready = readyLayers(bundledManifest);
  const pending = bundledManifest.layers.filter((l) => l.status === "pending");
  return (
    <TextPage section="/data">
      <script
        type="application/ld+json"
        dangerouslySetInnerHTML={{ __html: structuredData() }}
      />
      <h1>Download the data</h1>
      <p className="lede">
        What the map is drawn from, as files. CSV opens in a spreadsheet and GeoJSON in QGIS. Every
        file here is free to use, for business as well, if you give the credit it asks for.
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
      {ready.length === 0 && (
        <p>
          None is published yet. Each will be here once it is, with how to cite it and where to get
          its numbers.
        </p>
      )}
      {ready.map((l) => (
        <OnTheMap key={l.id} layer={l} />
      ))}
      {pending.length > 0 && (
        <p>
          Not built yet: {listed(pending)}. <Link href="/methods">How they would be made</Link>.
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
      <p>
        For flood frequency there is none yet. Two satellites were checked, and{" "}
        <Link href="/methods/flood-frequency">neither shows the floods of towns</Link>.
      </p>
      <Sources of={PLANNED} label="Sources for the layers that are not built yet" />
      <p>
        Data this project makes itself is {link(CC_BY)}, except where a source does not allow it, as
        with low ground.
        The code is <a href={`${REPO}/blob/main/LICENSE`}>MIT</a>. The full text is in{" "}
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

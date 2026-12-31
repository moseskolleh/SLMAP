import Link from "@/components/Link";
import TextPage from "@/components/TextPage";
import { CITATION } from "@/lib/citation";
import { bundledManifest, readyLayers } from "@/lib/manifest";
import { whatTheyShow } from "@/lib/shows";
import { ISSUES, KRIO_ISSUES, pageMeta, REPO } from "@/lib/site";

export const metadata = pageMeta({
  title: "About",
  description:
    "Salone Watch is an open map of environmental evidence for Sierra Leone: what it shows, what it does not, who makes it and how to correct it.",
  path: "/about",
});

const checked = (page: string) => `${REPO}/blob/main/docs/${page}.md`;

/** What the maps of water leave out: those of the two that are ready. Neither is
 *  a map of floods, and whoever reads nothing else should know that. */
function Water({ seen, rains }: { seen: boolean; rains: boolean }) {
  if (seen && rains) {
    return (
      <>
        It shows where satellites have seen water, on two maps. One is made from ordinary pictures
        of any month. They are taken about once a week, and cannot see through cloud. The other is
        made from radar in the rains, which sees through cloud but comes by every twelve days. So
        floods in towns, and floods that are over within days, are mostly missing from both. We
        looked for floods of Freetown and six other towns, and they are on neither. So towns are
        left blank.
        Ground that was never seen wet, and a place with nothing on the map, may still flood. How
        that was checked, <a href={checked("flood-check")}>in the pictures</a> and{" "}
        <a href={checked("radar-check")}>by radar</a>.
      </>
    );
  }
  if (seen) {
    return (
      <>
        It shows where satellites have seen water. They pass about once a week and cannot
        see through cloud, so floods in towns, and floods that last hours, are mostly missing.
        We looked in the pictures for floods of Freetown and six other towns, and they are not
        there. So towns are left blank. Ground that was never seen wet, and a place with
        nothing on the map, may still flood.{" "}
        <a href={checked("flood-check")}>How that was checked</a>.
      </>
    );
  }
  if (rains) {
    return (
      <>
        It shows in how many of the last rainy seasons radar saw the ground under water. The
        satellite comes by every twelve days, so floods that are over within days are mostly
        missing, and so are floods in towns. We looked for floods of Freetown and six other towns,
        and they are not there. So towns are left blank, and a place with nothing on the map may
        still flood.{" "}
        <a href={checked("radar-check")}>How that was checked</a>.
      </>
    );
  }
  return (
    <>
      Where satellites have seen water is not on it yet, and a place with nothing on the map may
      still flood.
    </>
  );
}

export default function About() {
  const ready = readyLayers(bundledManifest);
  const pending = bundledManifest.layers.filter((l) => l.status === "pending");
  const isReady = (id: string) => ready.some((l) => l.id === id);
  return (
    <TextPage section="/about">
      <h1>About Salone Watch</h1>
      <p className="lede">
        An open map of environmental evidence for Sierra Leone.
        {ready.length > 0 && <> It shows {whatTheyShow(ready)}.</>}
        {pending.length > 0 && (
          <>
            {" "}
            Once {ready.length > 0 ? "the other layers are" : "its layers are"} built, it will show{" "}
            {whatTheyShow(pending)}.
          </>
        )}{" "}
        It is for the public, the press and researchers.
      </p>

      <h2>Why it exists</h2>
      <p>
        The data is there. Satellites have covered Sierra Leone for years, and what they see is
        free. But using it takes special software, downloads of many gigabytes and training, while
        the people who need it have a phone and a weak signal. And when a project ends, its map
        usually ends with it.
      </p>
      <p>
        So this one is made to be small, to work on a phone, and to cost about ten dollars a year to
        keep running.
      </p>

      <h2>What it is not</h2>
      <p>
        It is not a forecast, and it is not a flood model.{" "}
        <Water seen={isReady("water-seen")} rains={isReady("water-in-rains")} /> For towns there is a
        list of <Link href="/floods">floods that news sites and aid agencies reported</Link>. They
        can be switched on over the map. Many are missing there too.
        {isReady("terrain-susceptibility") && (
          <>
            {" "}
            The layer of low ground does not say where water was seen, or where it will flood. Water
            collects where it is low.
          </>
        )}
      </p>
      <p>
        And a place that looks empty on the map may well be lived in. The background is drawn by the
        volunteers of OpenStreetMap, and in December 2026 some four in ten of the villages had not a
        single house on it yet.
      </p>

      {pending.length > 0 && (
        <>
          <h2>How far it has come</h2>
          <p>
            It is early. The districts, the place names and the downloads are there to use.{" "}
            {ready.length === 0
              ? "None of the layers from satellites is published yet."
              : "Not all of the layers from satellites are published yet."}{" "}
            These are not built yet:
          </p>
          <ul>
            {pending.map((l) => (
              <li key={l.id}>
                <Link href={`/methods/${l.methods}`}>{l.title.en}</Link>
              </li>
            ))}
          </ul>
          <p>
            A layer is published when its page says what it was checked against and where it is
            wrong, and not before.
          </p>
        </>
      )}

      <h2>Who makes it</h2>
      <p>
        {CITATION.author}. The <a href={REPO}>code and the data</a> are open, and{" "}
        <Link href="/data#cite">this is how to cite them</Link>.
      </p>

      <h2>Help to correct it</h2>
      <ul>
        <li>
          <a href={ISSUES}>Report a mistake</a> in a border, a name or a sentence.
        </li>
        <li>
          <a href={KRIO_ISSUES}>Correct the Krio</a>. A machine drafted it, and no Krio speaker has
          checked it yet. <a href={`${REPO}/blob/main/docs/krio-review.md`}>Every phrase is on this
          sheet</a>.
        </li>
        <li>
          <a href={ISSUES}>Tell us of a flood in a town</a> that is not in{" "}
          <Link href="/floods">the list</Link>, or is wrong there: which place, which day, and how you
          know.
        </li>
        <li>
          Add a village that is missing, or its houses.{" "}
          <a href="https://www.openstreetmap.org/">OpenStreetMap</a>, where both come from, can be
          edited by anyone.
        </li>
      </ul>
    </TextPage>
  );
}

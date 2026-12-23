import DistrictMap from "@/components/DistrictMap";
import Link from "@/components/Link";
import TextPage from "@/components/TextPage";
import { districts, thousands } from "@/lib/districts";
import { pageMeta } from "@/lib/site";
import { fullName } from "@/lib/units";

export const metadata = pageMeta({
  title: "The sixteen districts of Sierra Leone",
  description:
    "Every district with its province, p-code and area, and a page of its own: where it is, what it borders and which towns are in it.",
  path: "/districts",
});

export default function Districts() {
  return (
    <TextPage section="/districts">
      <h1>The sixteen districts</h1>
      <p className="lede">
        Each has a page: where it is, what it borders, which towns are in it, and what has been
        measured there.
      </p>

      <DistrictMap names />

      <h2>All districts</h2>
      <div className="table-scroll">
        <table>
          <thead>
            <tr>
              <th scope="col">District</th>
              <th scope="col">Province</th>
              <th scope="col">P-code</th>
              <th scope="col" className="number">
                Area, km²
              </th>
            </tr>
          </thead>
          <tbody>
            {districts().map((d) => (
              <tr key={d.unit.pcode}>
                <th scope="row">
                  <Link href={`/districts/${d.unit.pcode}`}>{d.unit.name}</Link>
                </th>
                <td>{fullName(d.province).replace(/ Province$/, "")}</td>
                <td>
                  <code>{d.unit.pcode}</code>
                </td>
                <td className="number">{thousands(d.areaKm2)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p>
        A p-code is the code that aid agencies and official tables use for an area. Join your own
        table to it on the p-code and never on the name, which is spelled several ways. The table
        above is on the <Link href="/data">data page</Link> as a file.
      </p>
      <p>
        These are the districts as they have been since 2017, when Falaba was split from Koinadugu
        and Karene from Bombali. <Link href="/methods/admin-boundaries">Where the borders come from</Link>.
      </p>
    </TextPage>
  );
}

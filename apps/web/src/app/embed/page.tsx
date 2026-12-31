import type { Metadata } from "next";

import Explorer from "@/components/Explorer";
import { corePlaces, floodList, unitIndex } from "@/lib/server-data";

/** The same map with nothing around it, for an iframe in somebody else's page.
 *  ROADMAP 7.3. It is part of that page and not one of ours to find. */
export const metadata: Metadata = {
  title: "Map of Sierra Leone",
  robots: { index: false },
  alternates: { canonical: "/" },
};

export default function Embed() {
  return <Explorer embed units={unitIndex()} places={corePlaces()} floods={floodList()} />;
}

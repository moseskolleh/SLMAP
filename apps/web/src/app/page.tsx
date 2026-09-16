import { Suspense } from "react";
import Explorer from "@/components/Explorer";

export const dynamic = "force-dynamic";

export default function Home() {
  return (
    <Suspense fallback={<div className="map map-loading" />}>
      <Explorer />
    </Suspense>
  );
}

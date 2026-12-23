/**
 * The share pictures, one for the site and one for each district, drawn once
 * at build time. ROADMAP 7.2. The name ends in .png because GitHub Pages picks
 * the Content-Type from it.
 */
import { NextResponse } from "next/server";

import { ogCard } from "@/lib/og-card";
import { unitIndex } from "@/lib/server-data";
import { fullName } from "@/lib/units";

export const dynamic = "force-static";
/** Nothing here depends on a request, so an unknown name has no picture. */
export const dynamicParams = false;

const HOME = "home.png";

export function generateStaticParams() {
  const districts = unitIndex().filter((u) => u.level === "adm2");
  return [HOME, ...districts.map((d) => `${d.pcode}.png`)].map((file) => ({ file }));
}

export async function GET(
  _req: Request,
  { params }: { params: Promise<{ file: string }> },
): Promise<Response> {
  const { file } = await params;
  if (file === HOME) {
    return ogCard({
      heading: "Sierra Leone",
      sub: "Open environmental evidence",
      caption: "A map of what satellites have seen",
    });
  }
  const units = unitIndex();
  const unit = units.find((u) => u.level === "adm2" && file === `${u.pcode}.png`);
  if (!unit) return NextResponse.json({ error: `no picture "${file}"` }, { status: 404 });
  const parent = units.find((u) => u.pcode === unit.parent);
  return ogCard({
    heading: unit.name,
    sub: parent ? `District, ${fullName(parent)}` : "District",
    caption: "Boundaries, places and open data",
    highlight: unit.pcode,
  });
}

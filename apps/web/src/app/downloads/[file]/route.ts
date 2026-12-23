/**
 * The tables a reader can take away, as CSV. ROADMAP 7.4. The maps, which are
 * GeoJSON, are at /api/boundaries.
 */
import { downloads } from "@/lib/downloads";

export const dynamic = "force-static";
export const dynamicParams = false;

const PATH = "/downloads/";

export const generateStaticParams = () =>
  downloads()
    .filter((d) => d.href.startsWith(PATH))
    .map((d) => ({ file: d.href.slice(PATH.length) }));

export async function GET(_req: Request, { params }: { params: Promise<{ file: string }> }) {
  const { file } = await params;
  const found = downloads().find((d) => d.href === PATH + file);
  if (!found) return new Response("There is no such file.\n", { status: 404 });
  return new Response(found.body, { headers: { "Content-Type": "text/csv; charset=utf-8" } });
}

/**
 * The site's icon in every size that is asked for: the country in white on
 * blue. Drawn from the committed borders, like every other picture of it here.
 */
import { ImageResponse } from "next/og";

import { locator } from "@/lib/locator";

export const dynamic = "force-static";
export const dynamicParams = false;

const BLUE = "#0369a1";

/** `fills`: how much of the square the country takes. `corner`: how round the
 *  square is. A phone that cuts icons to a shape of its own wants none. */
function drawing({ fills, corner }: { fills: number; corner: number }): string {
  const { width, height, districts } = locator(9);
  const scale = (512 * fills) / Math.max(width, height);
  const x = (512 - width * scale) / 2;
  const y = (512 - height * scale) / 2;
  return (
    `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512">` +
    `<rect width="512" height="512" rx="${corner}" fill="${BLUE}"/>` +
    `<path transform="translate(${x.toFixed(1)} ${y.toFixed(1)}) scale(${scale.toFixed(4)})" ` +
    // The outline closes the hairlines between one district and the next.
    `fill="#fff" stroke="#fff" stroke-width="6" stroke-linejoin="round" ` +
    `d="${districts.map((d) => d.path).join("")}"/></svg>`
  );
}

const PNG: Record<string, { size: number; fills: number; corner: number }> = {
  "icon-192.png": { size: 192, fills: 0.74, corner: 112 },
  "icon-512.png": { size: 512, fills: 0.74, corner: 112 },
  // Android keeps the middle four fifths and cuts the rest to any shape.
  "maskable-512.png": { size: 512, fills: 0.56, corner: 0 },
  "apple-touch-icon.png": { size: 180, fills: 0.7, corner: 0 },
};

export const generateStaticParams = () =>
  ["icon.svg", ...Object.keys(PNG)].map((file) => ({ file }));

export async function GET(_req: Request, { params }: { params: Promise<{ file: string }> }) {
  const { file } = await params;
  if (file === "icon.svg") {
    return new Response(drawing({ fills: 0.78, corner: 96 }), {
      headers: { "Content-Type": "image/svg+xml; charset=utf-8" },
    });
  }
  const png = PNG[file];
  if (!png) return new Response("There is no such icon.\n", { status: 404 });
  const { size } = png;
  const src = `data:image/svg+xml;base64,${Buffer.from(drawing(png)).toString("base64")}`;
  return new ImageResponse(
    // eslint-disable-next-line @next/next/no-img-element -- this one is drawn into a PNG
    <img src={src} width={size} height={size} alt="" />,
    { width: size, height: size },
  );
}

/**
 * The picture a shared link unfurls into. ROADMAP 7.2.
 *
 * It has the place on it: a name in a large font over a dark rectangle says
 * nothing about where Falaba is, and someone scrolling past a link in a
 * WhatsApp group decides on the picture.
 *
 * Self-contained: no external fetches, no remote fonts.
 */
import { ImageResponse } from "next/og";

import type { Position } from "./geo";
import { locator } from "./locator";

export const OG_SIZE = { width: 1200, height: 630 };

export function ogCard({
  heading,
  sub,
  caption,
  highlight,
  at,
}: {
  heading: string;
  sub: string;
  caption: string;
  /** p-code of a district to pick out. */
  highlight?: string;
  /** A point to mark. */
  at?: Position;
}): ImageResponse {
  const map = locator();
  const dot = at && map.at(at);
  const mapHeight = 524;

  return new ImageResponse(
    (
      <div
        style={{
          width: "100%",
          height: "100%",
          display: "flex",
          background: "#0d1117",
          color: "#e6edf3",
          fontFamily: "sans-serif",
        }}
      >
        <div
          style={{
            display: "flex",
            flexDirection: "column",
            justifyContent: "space-between",
            width: 610,
            padding: "60px 0 60px 60px",
          }}
        >
          <div style={{ display: "flex", alignItems: "center", gap: 14 }}>
            <div style={{ width: 14, height: 14, borderRadius: 999, background: "#38bdf8" }} />
            <div style={{ fontSize: 27, letterSpacing: 1.5, color: "#a9b6c2" }}>SALONE WATCH</div>
          </div>

          <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
            <div
              style={{
                fontSize: heading.length > 16 ? 66 : 84,
                letterSpacing: -2,
                lineHeight: 1.05,
              }}
            >
              {heading}
            </div>
            <div style={{ fontSize: 33, color: "#a9b6c2" }}>{sub}</div>
          </div>

          <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
            <div style={{ fontSize: 28, color: "#38bdf8" }}>{caption}</div>
            <div style={{ fontSize: 23, color: "#8b98a5" }}>Not a forecast. Free to use and cite.</div>
          </div>
        </div>

        <div
          style={{ display: "flex", flex: 1, alignItems: "center", justifyContent: "center" }}
        >
          <svg
            width={(mapHeight * map.width) / map.height}
            height={mapHeight}
            viewBox={`-4 -4 ${map.width + 8} ${map.height + 8}`}
          >
            {map.districts.map((d) => (
              <path
                key={d.pcode}
                d={d.path}
                fill={d.pcode === highlight ? "#38bdf8" : "#22303d"}
                stroke="#5f7183"
                strokeWidth={3}
                strokeLinejoin="round"
              />
            ))}
            {dot && (
              <circle cx={dot[0]} cy={dot[1]} r={22} fill="#38bdf8" stroke="#0d1117" strokeWidth={7} />
            )}
          </svg>
        </div>
      </div>
    ),
    OG_SIZE,
  );
}

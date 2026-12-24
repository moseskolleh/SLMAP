import type { Metadata, Viewport } from "next";
import "./globals.css";
import ServiceWorker from "@/components/ServiceWorker";
import { withBase } from "@/lib/base-path";
import { bundledManifest, readyLayers } from "@/lib/manifest";
import { whatTheyShow } from "@/lib/shows";
import { SITE_URL } from "@/lib/site";

/** What is on the map today, and not what will be. */
const shown = whatTheyShow(readyLayers(bundledManifest)) || "its districts, towns and villages";

export const metadata: Metadata = {
  metadataBase: new URL(SITE_URL),
  applicationName: "Salone Watch",
  title: {
    default: "Salone Watch — open environmental evidence for Sierra Leone",
    template: "%s · Salone Watch",
  },
  description: `A map of Sierra Leone that shows ${shown}. Open data, free to use and cite.`,
  // Every other page sets its own, with pageMeta.
  openGraph: {
    type: "website",
    siteName: "Salone Watch",
    locale: "en_SL",
    images: [{ url: "/og/home.png", width: 1200, height: 630, alt: "" }],
  },
  twitter: { card: "summary_large_image" },
  icons: {
    icon: [
      { url: withBase("/icons/icon.svg"), type: "image/svg+xml" },
      { url: withBase("/icons/icon-192.png"), type: "image/png", sizes: "192x192" },
    ],
    apple: withBase("/icons/apple-touch-icon.png"),
  },
};

/** The browser's own bars, in the colour of ours: --bg in globals.css. */
export const viewport: Viewport = {
  themeColor: [
    { media: "(prefers-color-scheme: light)", color: "#ffffff" },
    { media: "(prefers-color-scheme: dark)", color: "#0d1117" },
  ],
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>
        {children}
        <ServiceWorker />
      </body>
    </html>
  );
}

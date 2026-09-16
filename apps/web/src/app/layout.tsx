import type { Metadata } from "next";
import "./globals.css";
import ServiceWorker from "@/components/ServiceWorker";

const SITE = process.env.NEXT_PUBLIC_SITE_URL ?? "http://localhost:3000";

export const metadata: Metadata = {
  metadataBase: new URL(SITE),
  title: {
    default: "Salone Watch — open environmental evidence for Sierra Leone",
    template: "%s · Salone Watch",
  },
  description:
    "Where water has been observed, how vegetation is doing, and who lives in the flood zone. Open data for Sierra Leone, free to use and cite.",
  openGraph: {
    type: "website",
    siteName: "Salone Watch",
    locale: "en_SL",
  },
  twitter: { card: "summary_large_image" },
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

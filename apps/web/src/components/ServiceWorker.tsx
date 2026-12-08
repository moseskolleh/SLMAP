"use client";

import { useEffect } from "react";
import { withBase } from "@/lib/base-path";

/**
 * Registers the service worker. ROADMAP 2.7.
 *
 * Deliberately after load: on the connection this is built for, competing with
 * the map for the first few hundred kilobytes would make the first visit worse
 * in order to make the second one better.
 *
 * Development is excluded. A service worker serving a stale shell during
 * `next dev` is a debugging tar pit.
 *
 * The worker lives at the base path, so its default scope is the base path:
 * on a GitHub Pages project site it controls /SLMAP/ and nothing else on the
 * owner's github.io origin.
 */
export default function ServiceWorker() {
  useEffect(() => {
    if (process.env.NODE_ENV !== "production") return;
    if (!("serviceWorker" in navigator)) return;

    const register = () => {
      navigator.serviceWorker.register(withBase("/sw.js")).catch((e: unknown) => {
        // A failed registration must never break the page — the app works
        // without it, it is just less resilient.
        console.warn("[slmap] service worker registration failed", e);
      });
    };

    if (document.readyState === "complete") register();
    else {
      window.addEventListener("load", register);
      return () => window.removeEventListener("load", register);
    }
  }, []);

  return null;
}

"use client";

import { useEffect } from "react";

/**
 * Registers the service worker. ROADMAP 2.7.
 *
 * Deliberately after load: on the connection this is built for, competing with
 * the map for the first few hundred kilobytes would make the first visit worse
 * in order to make the second one better.
 *
 * Development is excluded. A service worker serving a stale shell during
 * `next dev` is a debugging tar pit.
 */
export default function ServiceWorker() {
  useEffect(() => {
    if (process.env.NODE_ENV !== "production") return;
    if (!("serviceWorker" in navigator)) return;

    const register = () => {
      navigator.serviceWorker.register("/sw.js").catch((e: unknown) => {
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

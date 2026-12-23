"use client";

import { useEffect } from "react";
import { withBase } from "@/lib/base-path";

/**
 * Tells the worker what this page has loaded, so that it can keep it: on a
 * first visit everything arrives before the worker is there to see it, and
 * when a new version of the worker takes over it starts with nothing. So the
 * whole list goes to each worker that takes charge of the page, and again
 * when it has grown. What of it is worth keeping is the worker's business.
 * Returns the function that stops it.
 */
function reportLoaded(): () => void {
  const site = window.location.origin + withBase("/");
  const loaded = new Set<string>();
  // To the worker that is active, whether or not it has charge of this page. One
  // that opens just as the first worker starts is passed over when that takes
  // charge of the others, and the map it has loaded would not be kept.
  const send = async () => {
    const { active } = await navigator.serviceWorker.ready;
    if (loaded.size) active?.postMessage({ keep: [...loaded] });
  };
  const observer = new PerformanceObserver((list) => {
    for (const { name } of list.getEntries()) {
      if (name.startsWith(site)) loaded.add(name);
    }
    void send();
  });
  // `buffered` is what was loaded before anyone was watching.
  observer.observe({ type: "resource", buffered: true });
  navigator.serviceWorker.addEventListener("controllerchange", send);
  return () => {
    observer.disconnect();
    navigator.serviceWorker.removeEventListener("controllerchange", send);
  };
}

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
    // In a frame, the browser keeps a separate copy of everything for each
    // site that shows one. Nobody opens an article to have that.
    if (window.self !== window.top) return;

    const register = () => {
      navigator.serviceWorker.register(withBase("/sw.js")).catch((e: unknown) => {
        // A failed registration must never break the page — the app works
        // without it, it is just less resilient.
        console.warn("[slmap] service worker registration failed", e);
      });
    };

    const stop = reportLoaded();
    if (document.readyState === "complete") register();
    else window.addEventListener("load", register);
    return () => {
      stop();
      window.removeEventListener("load", register);
    };
  }, []);

  return null;
}

"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { withBase } from "./base-path";
import { newerOf, type ResolvedManifest } from "./manifest";
import { BUNDLED } from "./manifest-context";

/** How long to wait before asking again for a manifest that has to be there. */
const WAITS_MS = [3000, 10_000, 30_000, 120_000];

async function fetchManifest(): Promise<ResolvedManifest> {
  // Whatever the browser has of it, the server is asked whether that is still
  // the one. When it is, the answer is a few hundred bytes.
  const res = await fetch(withBase("/api/manifest"), { cache: "no-cache" });
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  return (await res.json()) as ResolvedManifest;
}

/**
 * The manifest to draw from. ROADMAP 0.5.
 *
 * It starts with the copy built into the page, so that the first paint is
 * instant and a fresh clone works offline. Then it is what /api/manifest says,
 * unless that is older: see `newerOf`. If the fetch fails we keep what we have,
 * for a stale map beats a blank one, and the banner says so.
 *
 * `layerRead` is to be called when the start of a layer's file has been read. A
 * page can stay open for a month. By then the file is another one, under the
 * same name, and the manifest that this page has is not about it.
 */
export function useLiveManifest(): {
  resolved: ResolvedManifest;
  /** @param replaced Whether it was read before, and is another file now. */
  layerRead: (replaced: boolean) => void;
} {
  const [resolved, setResolved] = useState<ResolvedManifest>(BUNDLED);
  const inUse = useRef(resolved);

  const use = useCallback((next: ResolvedManifest) => {
    inUse.current = next;
    setResolved(next);
  }, []);

  /** Resolves to whether there was a newer one. */
  const ask = useCallback(async () => {
    const fetched = await fetchManifest();
    const next = newerOf(inUse.current, fetched);
    const isNews = next !== inUse.current;
    use(next);
    return isNews;
  }, [use]);

  const complain = useCallback(
    (e: unknown) => {
      // Offline, the page says so already, and this adds nothing to it.
      if (!navigator.onLine) return;
      const problem = `Could not load the live manifest (${e instanceof Error ? e.message : String(e)}).`;
      const { problems } = inUse.current;
      if (!problems.includes(problem)) {
        use({ ...inUse.current, problems: [...problems, problem] });
      }
    },
    [use],
  );

  useEffect(() => {
    ask().catch(complain);
  }, [ask, complain]);

  const layerRead = useCallback(
    async (replaced: boolean) => {
      for (const wait of WAITS_MS) {
        const isNews = await ask().catch(() => null);
        // A file that was replaced came with a newer manifest. If this is not
        // it, it is on its way, or the worker gave us the one it had saved.
        if (isNews || (isNews === false && !replaced)) return;
        await new Promise((done) => setTimeout(done, wait));
      }
      await ask().catch(complain);
    },
    [ask, complain],
  );

  return { resolved, layerRead };
}

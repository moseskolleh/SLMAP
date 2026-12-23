"use client";

import { useCallback, useRef, useState } from "react";

import { withBase } from "./base-path";
import { unpackPlaces, type PackedPlaces, type Place } from "./places";

export type Loading = "idle" | "loading" | "ready" | "failed";

const NONE: Place[] = [];

/**
 * The villages and hamlets, once someone asks for them. `load` can be called
 * on every keystroke: it does something the first time, and again only after
 * a failure.
 */
export function useVillages(): {
  villages: Place[];
  status: Loading;
  /** Resolves to null when they could not be fetched. */
  load: () => Promise<Place[] | null>;
} {
  const [villages, setVillages] = useState<Place[]>(NONE);
  const [status, setStatus] = useState<Loading>("idle");
  const request = useRef<Promise<Place[] | null> | null>(null);

  const load = useCallback(() => {
    request.current ??= (async () => {
      setStatus("loading");
      try {
        const res = await fetch(withBase("/api/places.json"));
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const all = unpackPlaces((await res.json()) as PackedPlaces);
        setVillages(all);
        setStatus("ready");
        return all;
      } catch (e) {
        console.warn("[slmap] the villages did not load", e);
        request.current = null;
        setStatus("failed");
        return null;
      }
    })();
    return request.current;
  }, []);

  return { villages, status, load };
}

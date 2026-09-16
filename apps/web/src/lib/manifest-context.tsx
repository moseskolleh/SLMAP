"use client";

/**
 * Makes the resolved manifest available to the client tree.
 *
 * Components used to import the manifest module directly, which meant the
 * manifest was frozen into the JavaScript bundle at build time: every pipeline
 * run needed a Vercel redeploy before a reader could see new data. That
 * contradicts the decoupling the whole design rests on — see
 * docs/architecture.md and ROADMAP 0.5.
 *
 * Now the bundled copy is only the initial value. `Explorer` fetches
 * /api/manifest on mount, which serves the live manifest from the CDN, and
 * swaps it in. A CDN outage, or a fresh clone with no cloud account, keeps the
 * bundled copy and says so.
 */
import { createContext, useContext } from "react";
import {
  bundledManifest,
  manifestProblems,
  type Manifest,
  type ResolvedManifest,
} from "./manifest";

export const BUNDLED: ResolvedManifest = {
  manifest: bundledManifest,
  source: "bundled",
  problems: manifestProblems(bundledManifest),
};

const Ctx = createContext<ResolvedManifest>(BUNDLED);

export function ManifestProvider({
  value,
  children,
}: {
  value: ResolvedManifest;
  children: React.ReactNode;
}) {
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

/** The resolved manifest, plus where it came from and what is wrong with it. */
export const useResolvedManifest = (): ResolvedManifest => useContext(Ctx);

/** Shorthand for the common case. */
export const useManifest = (): Manifest => useContext(Ctx).manifest;

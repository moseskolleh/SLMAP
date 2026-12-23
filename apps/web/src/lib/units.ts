/**
 * The administrative units, without their outlines: what the interface needs
 * to name one, search for it and zoom to it. Read from data/ at build time by
 * server-data.ts and handed to the page, so a shared link to a district can
 * show its name before any boundary has been downloaded.
 */
import type { Bounds, Position } from "./geo";
import type { AdminLevelId } from "./url-state";

export interface Unit {
  pcode: string;
  name: string;
  level: AdminLevelId;
  /** p-code of the unit this one is in; null for a province. */
  parent: string | null;
  bounds: Bounds;
  /** Where its name goes. Inside it, always. */
  at: Position;
}

/**
 * The name as it is said in a sentence. The boundary file gives "Kailahun" and
 * "Eastern"; people say Kailahun District and Eastern Province. The Western
 * Area is not a province, and the units inside it are not chiefdoms.
 */
export function fullName(u: Unit): string {
  if (u.level === "adm1") return u.name === "Western" ? "Western Area" : `${u.name} Province`;
  if (u.level === "adm2") return `${u.name} District`;
  return u.parent?.startsWith("SL04") ? u.name : `${u.name} Chiefdom`;
}

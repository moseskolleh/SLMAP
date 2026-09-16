/**
 * Structural validation of a manifest against `data/manifest.schema.json`.
 *
 * SERVER ONLY. It is used by the /api/manifest route to vet a manifest fetched
 * from the CDN before the app is allowed to draw anything from it. Keeping it
 * out of the client bundle keeps Ajv out of the client bundle.
 *
 * The schema file is shared with CI, which runs the same document through
 * Python's `jsonschema` (ROADMAP 0.3). One schema, two consumers, nothing to
 * drift apart.
 */
import Ajv2020, { type ErrorObject } from "ajv/dist/2020";
import schema from "../../../../data/manifest.schema.json";

// `format` here is documentation — the date-time and uri annotations are
// checked by the Python side in CI, which has a format checker available.
// Ajv without ajv-formats cannot enforce them, and pretending otherwise would
// be worse than saying so.
const ajv = new Ajv2020({ allErrors: true, strict: false, validateFormats: false });
const validate = ajv.compile(schema);

function describe(e: ErrorObject): string {
  const where = e.instancePath || "(root)";
  return `${where} ${e.message ?? "is invalid"}`;
}

/** Empty array means valid. */
export function validateManifest(value: unknown): string[] {
  return validate(value) ? [] : (validate.errors ?? []).map(describe);
}

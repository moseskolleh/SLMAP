import { dirname } from "node:path";
import { fileURLToPath } from "node:url";
import { FlatCompat } from "@eslint/eslintrc";

const compat = new FlatCompat({ baseDirectory: dirname(fileURLToPath(import.meta.url)) });

/**
 * `package.json` has defined "lint": "next lint" since the first commit with no
 * config and no eslint dependency, so the three
 * `// eslint-disable-next-line react-hooks/exhaustive-deps` comments in the
 * codebase suppressed nothing at all — and two of them sat on effects where
 * stale-closure bugs live. ROADMAP 0.8.
 */
const config = [
  ...compat.extends("next/core-web-vitals", "next/typescript"),
  {
    rules: {
      // A stale closure in a map effect is a silent wrong-data bug, not a
      // style issue. Every remaining disable in this codebase is justified in
      // a comment on the line above it.
      "react-hooks/exhaustive-deps": "error",
      "@typescript-eslint/no-unused-vars": [
        "error",
        { argsIgnorePattern: "^_", varsIgnorePattern: "^_" },
      ],
    },
  },
  {
    ignores: [".next/**", "out/**", "node_modules/**", "next-env.d.ts"],
  },
];

export default config;

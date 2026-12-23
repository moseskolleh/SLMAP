import { defineConfig } from "vitest/config";
import { fileURLToPath } from "node:url";

export default defineConfig({
  resolve: {
    alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) },
  },
  // tsconfig.json leaves JSX for Next to compile. Here nothing else will.
  oxc: { jsx: { runtime: "automatic" } },
  test: {
    environment: "node",
    include: ["tests/**/*.test.ts"],
    // Every test in this suite is pure computation over small inputs. A test
    // that takes longer than this is not slow, it is stuck — which is the
    // failure mode the markdown suite exists to catch. ROADMAP 0.1.
    testTimeout: 5000,
  },
});

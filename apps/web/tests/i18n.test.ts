import { expect, it } from "vitest";

import { periodName } from "@/lib/i18n";

it("names the month, the year or the years that a layer shows", () => {
  expect(periodName("2026-11", "en")).toBe("November 2026");
  expect(periodName("2026-01", "en")).toBe("January 2026");
  expect(periodName("2021", "en")).toBe("2021");
  expect(periodName("2010-2014", "en")).toBe("2010–2014");
  expect(periodName("2010-2014", "kri")).toBe("2010–2014");
  expect(periodName("2026-11", "kri")).toContain("2026");
});

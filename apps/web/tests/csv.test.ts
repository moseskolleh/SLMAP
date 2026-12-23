import { describe, expect, it } from "vitest";

import { csv } from "@/lib/csv";

describe("csv", () => {
  it("begins with the mark that makes Excel read it as UTF-8", () => {
    expect(csv(["name"], [["Tolokouré"]])).toBe("\uFEFFname\r\nTolokouré\r\n");
  });

  it("quotes what would otherwise break a row", () => {
    expect(csv(["a", "b"], [['say "hi"', "one, two"], ["line\nbreak", ""]])).toBe(
      '\uFEFFa,b\r\n"say ""hi""","one, two"\r\n"line\nbreak",\r\n',
    );
  });

  it.each(["=1+1", "+232", "-A1", "@SUM(A1)", "\tx"])(
    "does not hand a spreadsheet the formula %j",
    (name) => {
      // Anyone can name a village on OpenStreetMap.
      expect(csv(["name"], [[name]])).toContain(`'${name}`);
    },
  );

  it("leaves a negative number a number", () => {
    expect(csv(["lng"], [[-13.2342]])).toContain("\r\n-13.2342\r\n");
  });
});

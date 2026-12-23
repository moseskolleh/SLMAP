import { card, expect, found, openMap, query, searchBox, test } from "./fixtures";

test("finds a place, says where it is, and goes there", async ({ page }) => {
  await openMap(page);
  await searchBox(page).fill("kroo b");
  const first = found(page).first();
  await expect(first).toContainText("Kroo Bay");
  await expect(first).toContainText("Neighbourhood · Western Area Urban District");
  await first.click();

  await expect(card(page).getByRole("heading")).toHaveText("Kroo Bay");
  await expect(page.locator(".pin")).toHaveText("Kroo Bay");
  await expect(page.getByRole("listbox")).toBeHidden();
  expect(query(page)).toEqual({ place: "kroo-bay" });
});

test("finds a district, and tells it from the town of the same name", async ({ page }) => {
  await openMap(page);
  await searchBox(page).fill("falaba");
  await expect(found(page).first()).toHaveText(/^Falaba\s*Town · Falaba District$/);
  await found(page).filter({ hasText: "District · SL0206" }).click();
  await expect(card(page).getByRole("heading")).toHaveText("Falaba");
  expect(query(page)).toEqual({ unit: "SL0206" });

  await searchBox(page).fill("western area rural");
  await searchBox(page).press("Enter");
  await expect(card(page).getByRole("heading")).toHaveText("Western Area Rural");
  expect(query(page)).toEqual({ unit: "SL0401" });
});

test("fetches the villages when someone starts to type, and not before", async ({ page }) => {
  const fetched: string[] = [];
  page.on("request", (r) => r.url().includes("/api/places.json") && fetched.push(r.url()));
  await openMap(page);
  expect(fetched).toEqual([]);
  await searchBox(page).pressSequentially("nyandehun moyamba", { delay: 10 });
  await expect(found(page).first()).toContainText(/km from/);
  expect(fetched).toHaveLength(1);
  await expect(page.getByRole("status").filter({ hasText: "more. Type more" })).toBeVisible();
});

test("works from the keyboard, and tells a screen reader where it is", async ({ page }) => {
  await openMap(page);
  const input = searchBox(page);
  await expect(input).toHaveAttribute("aria-expanded", "false");
  await input.fill("bo");
  await expect(input).toHaveAttribute("aria-expanded", "true");
  const selected = page.locator('[role="option"][aria-selected="true"]');
  const pointsAt = async () =>
    expect(await input.getAttribute("aria-activedescendant")).toBe(await selected.getAttribute("id"));

  await expect(selected).toHaveCount(1);
  await pointsAt();
  const first = await selected.innerText();
  await input.press("ArrowDown");
  expect(await selected.innerText()).not.toBe(first);
  await pointsAt();
  // Up from the first goes round to the last.
  await input.press("ArrowUp");
  await input.press("ArrowUp");
  await expect(found(page).last()).toHaveAttribute("aria-selected", "true");

  await input.press("Escape");
  await expect(input).toHaveAttribute("aria-expanded", "false");
  await expect(input).toHaveValue("bo");
  await input.press("ArrowDown");
  await expect(input).toHaveAttribute("aria-expanded", "true");
});

test("says so when there is nothing, or only something close", async ({ page }) => {
  await openMap(page);
  await searchBox(page).fill("xyzzyx");
  await expect(page.getByText("Nothing called “xyzzyx” is in the list")).toBeVisible();
  await searchBox(page).fill("sussans bay");
  await expect(found(page).first()).toContainText("Susan's Bay");
  await expect(page.getByText("Nothing is called “sussans bay”")).toBeVisible();
});

test("still finds towns when the villages do not arrive, and says what is missing", async ({ page }) => {
  await page.route("**/api/places.json", (route) => route.abort());
  await openMap(page);
  await searchBox(page).fill("makeni");
  await expect(found(page).first()).toContainText("Makeni");
  await expect(page.getByText("The villages could not be loaded")).toBeVisible();
});

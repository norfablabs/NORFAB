import { expect, test } from "@playwright/test";

// Run against a disposable fabric with 51 get_version broadcasts to two DummyService workers.
const port = process.env.NFWEB_TEST_JOBS_PORT;
test.skip(!port, "Requires a seeded local Jobs test fabric");

test("filters bounded worker history and opens the right result for a shared UUID", async ({ page }) => {
  await page.goto(`http://127.0.0.1:${Number(port)}/#jobs`);
  const rows = page.locator("tbody tr");
  await expect(rows).toHaveCount(100);
  const times = (await rows.locator("td:nth-child(2)").allTextContents()).map(Date.parse);
  expect(times.every((time, index) => !index || time <= times[index - 1])).toBeTruthy();

  const pending = await page.request.get(
    `http://127.0.0.1:${port}/api/v1/jobs?status=Pending&task=get_version`,
  );
  expect((await pending.json()).rows).toEqual([]);

  const filters = page.getByRole("tab", { name: "Filters" });
  const submit = page.getByRole("button", { name: "Submit" });
  await filters.click();
  await page.getByPlaceholder("All services").click();
  await page.getByRole("option", { name: "DummyService" }).click();
  await page.keyboard.press("Escape");
  await page.getByLabel("Task", { exact: true }).fill("get_version");
  await page.locator("label").filter({ hasText: "Status" }).click();
  await page.getByRole("option", { name: "Pending" }).click();
  await page.keyboard.press("Escape");
  await submit.click();
  await expect(rows).toHaveCount(100);
  await expect(rows.first()).toContainText("get_version");
  const uuid = await rows.first().getByRole("link").innerText();
  await filters.click();
  await page.getByLabel("Job UUID").fill(uuid);
  await expect(page.getByLabel("Task", { exact: true })).toBeDisabled();
  await submit.click();
  await expect(rows).toHaveCount(2);

  for (const worker of ["dummy-a", "dummy-b"]) {
    await rows.filter({ hasText: worker }).getByRole("link").click();
    const code = page.locator("pre code");
    await expect(code).toBeVisible();
    const json = await code.innerText();
    expect(JSON.parse(json)).toMatchObject({ uuid, worker });
    expect((await page.locator("pre span").innerText()).split("\n").length).toEqual(json.split("\n").length);
    await page.getByRole("link", { name: "Back to jobs" }).click();
    await expect(rows).toHaveCount(2);
  }
});

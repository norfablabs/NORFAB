import { expect, test } from "@playwright/test";

// Use only a disposable local NFWeb instance with two available CLI sessions.
const port = process.env.NFWEB_TEST_CLI_PORT;
test.skip(!port, "Requires a running NFWeb test broker");
test.use({ trace: "off", video: "off", screenshot: "off", viewport: { width: 1440, height: 1200 } });

test("CLI tabs retain separate clients on one broker and close independently", async ({ page }) => {
  test.setTimeout(120_000);
  // Some browser contexts report plain HTTP as insecure even on localhost.
  await page.addInitScript(() => Object.defineProperty(window, "isSecureContext", { value: false }));
  await page.goto(`http://localhost:${Number(port)}/#cli`);
  await expect(page.getByLabel("CLI access token")).toHaveCount(0);
  await page.getByRole("button", { name: "Connect", exact: true }).click();

  const output = page.getByRole("tabpanel").locator(".xterm-rows");
  const clients: string[] = [];
  const brokers: string[] = [];
  for (let index = 0; index < 2; index++) {
    if (index) await page.getByRole("button", { name: "New tab" }).click();
    await expect(output).toContainText("nf#", { timeout: 45000 });
    await page.keyboard.type("show norfab client statistics");
    await page.keyboard.press("Enter");
    await expect(output).toContainText(/broker:\s+tcp:/);
    const text = await output.innerText();
    clients.push(text.match(/nfweb-cli-[a-f0-9]{32}/)![0]);
    brokers.push(text.match(/tcp:\/\/[^\s]+/)![0]);
  }
  expect(clients[0]).not.toBe(clients[1]);
  expect(brokers[0]).toBe(brokers[1]);

  await page.getByRole("tab", { name: "CLI 1" }).click();
  await expect(output).toContainText(clients[0]);
  await page.getByRole("button", { name: "Close tab" }).click();
  await expect(output).toContainText(clients[1]);
  await page.keyboard.type("show norfab broker version");
  await page.keyboard.press("Enter");
  await expect(output).toContainText("norfab:");
  await page.getByRole("button", { name: "Close tab" }).click();
  await expect(page.getByRole("button", { name: "Connect", exact: true })).toBeVisible();
});

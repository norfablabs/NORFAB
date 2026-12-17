import { expect, test } from "@playwright/test";

// Disposable local NFWeb with the limited profile from test_ai.py.
const port = process.env.NFWEB_TEST_CHAT_PORT;
test.skip(!port, "Requires a local NFWeb guardrail test profile");

test("Chat preserves a turn across navigation and resets on New chat", async ({ page }) => {
  await page.goto(`http://127.0.0.1:${Number(port)}/#chat`);
  await expect(page.getByRole("complementary").getByRole("button").first()).toHaveText("AI");
  const input = page.getByRole("textbox", { name: "Message" });
  await expect(input).toBeEnabled({ timeout: 30000 });
  await input.fill("hello");
  await input.press("Shift+Enter");
  await input.pressSequentially("**plain text**");
  await expect(input).toHaveValue("hello\n**plain text**");
  await input.press("Enter");
  const log = page.getByRole("log", { name: "Conversation" });
  await expect(log).toContainText("guardrail max_input_chars exceeded", { timeout: 30000 });
  await expect(log).toContainText("**plain text**");
  await expect(log.getByRole("button", { name: "Copy message" })).toBeVisible();
  await input.fill("draft");
  await page.getByRole("link", { name: "NFCLI" }).click();
  await page.getByRole("link", { name: "Agents" }).click();
  await expect(input).toHaveValue("draft");
  await expect(log).toContainText("hello");
  await page.getByRole("button", { name: "New chat" }).click();
  await expect(input).toHaveValue("");
  await expect(input).toBeEnabled();
  await expect(log).not.toContainText("hello");
  await page.setViewportSize({ width: 375, height: 720 });
  await expect(page.getByRole("button", { name: "Send" })).toBeInViewport();
});

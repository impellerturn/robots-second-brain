import { test } from "@playwright/test";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const OUT = path.resolve(
  path.dirname(fileURLToPath(import.meta.url)),
  "../../../docs/images"
);

async function shot(page, name) {
  fs.mkdirSync(OUT, { recursive: true });
  const card = page.locator("robots-second-brain-card");
  await card.screenshot({ path: path.join(OUT, name) });
}

test("public card screenshots from the synthetic map", async ({ page }) => {
  test.skip(!process.env.RSB_SCREENSHOTS, "set RSB_SCREENSHOTS=1 to write docs/images");
  await page.goto("/harness/");
  await page.waitForFunction(
    () => window.__harness && customElements.get("robots-second-brain-card")
  );
  const payload = await page.evaluate(async () => {
    const res = await fetch("/harness/showcase-payload.json");
    if (!res.ok) throw new Error("showcase payload missing");
    return res.json();
  });
  await page.evaluate((data) => {
    const mount = document.getElementById("mount");
    mount.style.maxWidth = "1080px";
    mount.style.margin = "0 auto";
    window.__harness.mount({ payload: data });
    const card = document.querySelector("robots-second-brain-card");
    card._selected = "room_b";
    card._draw();
    card._updateChrome();
  }, payload);
  await page.waitForTimeout(400);
  await shot(page, "card-overlay.png");

  await page.evaluate(() => {
    const card = document.querySelector("robots-second-brain-card");
    const btn = [...card.shadowRoot.querySelectorAll("#viewbar button")].find(
      (b) => b.textContent.trim() === "Reference map"
    );
    btn.click();
  });
  await page.waitForTimeout(250);
  await shot(page, "card-golden.png");

  await page.evaluate(() => {
    const card = document.querySelector("robots-second-brain-card");
    const btn = [...card.shadowRoot.querySelectorAll("#viewbar button")].find(
      (b) => b.textContent.trim() === "Live"
    );
    btn.click();
  });
  await page.waitForTimeout(250);
  await shot(page, "card-live.png");
});

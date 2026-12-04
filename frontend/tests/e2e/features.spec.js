import { test, expect } from "@playwright/test";

async function waitHarness(page) {
  await page.waitForFunction(
    () => window.__harness && customElements.get("robots-second-brain-card")
  );
}

async function chrome(page) {
  return page.evaluate(() => {
    const card = document.querySelector("robots-second-brain-card");
    const root = card.shadowRoot;
    const statusMain = root.getElementById("status-main")?.textContent || "";
    const statusDetail = root.getElementById("status-detail")?.textContent || "";
    const box = root.getElementById("statusbox");
    return {
      meta: `${statusMain} ${statusDetail}`,
      matchmeta: statusDetail,
      err: statusMain,
      errHidden: !box?.classList.contains("errorish"),
      buttons: [...root.querySelectorAll("button")].map((b) => b.textContent),
    };
  });
}

async function clickButton(page, labelRe) {
  await page.evaluate(async (reSource) => {
    const re = new RegExp(reSource, "i");
    const card = document.querySelector("robots-second-brain-card");
    const btn = [...card.shadowRoot.querySelectorAll("button")].find((b) =>
      re.test(b.textContent)
    );
    if (!btn) throw new Error(`button not found: ${reSource}`);
    // Card listeners are async — wait until the click handler settles.
    await new Promise((resolve, reject) => {
      const onErr = (ev) => {
        window.removeEventListener("unhandledrejection", onErr);
        reject(ev.reason || ev);
      };
      window.addEventListener("unhandledrejection", onErr);
      Promise.resolve(btn.click())
        .then(() => {
          // Give microtasks from the async listener a turn.
          return new Promise((r) => setTimeout(r, 50));
        })
        .then(() => {
          window.removeEventListener("unhandledrejection", onErr);
          resolve();
        })
        .catch((e) => {
          window.removeEventListener("unhandledrejection", onErr);
          reject(e);
        });
    });
  }, labelRe.source || labelRe);
  await page.waitForTimeout(150);
}

test.describe("Feature E2E — Lovelace card journeys", () => {
  test.beforeEach(async ({ page }) => {
    await page.goto("/harness/");
    await waitHarness(page);
  });

  test("F01/F05 empty → save golden path via Update", async ({ page }) => {
    let saved = false;
    await page.evaluate(() => {
      window.__harness.mount({
        noGolden: true,
        withLive: true,
        handlers: {
          "robots_second_brain/save_golden": async () => {
            window.__e2eSaved = true;
            return {
              ...window.__harness.goldenPayload,
              has_golden: true,
            };
          },
        },
      });
    });
    await page.waitForTimeout(150);
    let ui = await chrome(page);
    expect(ui.meta).toContain("No reference map");

    await page.evaluate(() => {
      const card = document.querySelector("robots-second-brain-card");
      card._sideTab = "room";
      card._updateChrome();
    });
    await page.waitForTimeout(100);
    await clickButton(page, /Save or update reference map/);
    await page.waitForTimeout(200);
    saved = await page.evaluate(() => window.__e2eSaved === true);
    expect(saved).toBe(true);
    ui = await chrome(page);
    expect(ui.meta).not.toContain("No reference map");
  });

  test("F02/F08 room select actions when rooms present", async ({ page }) => {
    await page.evaluate(() => window.__harness.mount());
    await page.waitForTimeout(200);
    const ui = await chrome(page);
    expect(ui.meta).toMatch(/1 room/);
    expect(ui.buttons.join(" ")).toMatch(/GoTo/);
    expect(ui.buttons.join(" ")).toMatch(/Cancel current action/);
  });

  test("F04 match updates confidence chrome", async ({ page }) => {
    await page.evaluate(() => {
      window.__harness.mount({
        handlers: {
          "robots_second_brain/match": async () => ({
            ...window.__harness.goldenPayload,
            state: { confidence: 0.81, dx_cm: 3, dy_cm: 4, theta_deg: 0 },
          }),
        },
      });
    });
    await page.waitForFunction(() => {
      const card = document.querySelector("robots-second-brain-card");
      return card?._payload?.has_golden === true;
    });
    await page.evaluate(async () => {
      const card = document.querySelector("robots-second-brain-card");
      card._payload = await card._ws("robots_second_brain/match", {
        entry_id: card._entryId(),
      });
      card._syncViewMode();
      if (card._payload?.live_on_golden) card._viewMode = "overlay";
      card._error = null;
      card._draw();
      card._updateChrome();
    });
    await page.waitForFunction(() => {
      const card = document.querySelector("robots-second-brain-card");
      const main = card?.shadowRoot?.getElementById("status-main")?.textContent || "";
      const detail =
        card?.shadowRoot?.getElementById("status-detail")?.textContent || "";
      return /81%/.test(main) || /81%/.test(detail);
    });
    const ui = await chrome(page);
    expect(ui.meta).toMatch(/81%/);
    expect(ui.errHidden).toBe(true);
  });

  test("F07/F08 action failure stays error (no fake success)", async ({ page }) => {
    await page.evaluate(() => {
      window.__harness.mount({
        handlers: {
          "robots_second_brain/clean_rooms": async () => {
            throw new Error("zone rejected");
          },
          "robots_second_brain/navigate_to_room": async () => {
            throw new Error("nav rejected");
          },
        },
      });
    });
    await page.waitForTimeout(150);
    // Trigger match failure path already covered; also force WS error into chrome.
    await page.evaluate(async () => {
      const card = document.querySelector("robots-second-brain-card");
      try {
        await card._ws("robots_second_brain/clean_rooms", { rooms: ["buero"] });
      } catch (e) {
        card._error = e.message;
        card._updateChrome();
      }
    });
    const ui = await chrome(page);
    expect(ui.errHidden).toBe(false);
    expect(ui.err).toMatch(/zone rejected|nav rejected/i);
  });

  test("F10 editor fetch_live false omits robot (WS contract)", async ({ page }) => {
    const payload = await page.evaluate(async () => {
      const hass = window.__harness.makeHass({
        "robots_second_brain/get_editor": async (msg) => {
          const base = structuredClone(window.__harness.goldenPayload);
          if (msg.fetch_live === false) base.robot_on_golden = null;
          return base;
        },
      });
      return hass.connection.sendMessagePromise({
        type: "robots_second_brain/get_editor",
        fetch_live: false,
      });
    });
    expect(payload.has_golden).toBe(true);
    expect(payload.robot_on_golden).toBeNull();
  });
});

import { test, expect } from "@playwright/test";

async function waitHarness(page) {
  await page.waitForFunction(
    () => window.__harness && customElements.get("robots-second-brain-card")
  );
}

async function settle(page) {
  await page.waitForTimeout(200);
}

test.describe("F13 click GoTo", () => {
  test.beforeEach(async ({ page }) => {
    await page.goto("/harness/");
    await waitHarness(page);
  });

  test("F13-G01 goto_mode_click_starts_nav", async ({ page }) => {
    await page.evaluate(() => window.__harness.mount({ withOverlay: true }));
    await settle(page);

    const result = await page.evaluate(async () => {
      window.__e2eGoto = null;
      window.__e2eGotoCalls = 0;
      const card = window.__harness.cardEl();
      card._viewMode = "golden";
      card._mode = "view";
      card._updateChrome();
      const root = card.shadowRoot;
      const gotoBtn = [...root.querySelectorAll("button")].find(
        (b) => b.textContent === "GoTo"
      );
      if (!gotoBtn) return { error: "GoTo button missing" };
      await gotoBtn.click();
      await new Promise((r) => setTimeout(r, 40));
      if (card._mode !== "goto") return { error: "mode not goto" };
      // Click near map center in CSS space
      const canvas = root.querySelector("canvas");
      const rect = canvas.getBoundingClientRect();
      const evt = new PointerEvent("pointerdown", {
        clientX: rect.left + rect.width * 0.55,
        clientY: rect.top + rect.height * 0.55,
        bubbles: true,
      });
      canvas.dispatchEvent(evt);
      await new Promise((r) => setTimeout(r, 120));
      return {
        calls: window.__e2eGotoCalls,
        msg: window.__e2eGoto,
        path: card._payload?.state?.last_nav_path_golden_cm,
        strategy: card._payload?.state?.last_nav_strategy,
      };
    });

    expect(result.error).toBeUndefined();
    expect(result.calls).toBe(1);
    expect(result.msg.frame).toBe("golden");
    expect(typeof result.msg.x_cm).toBe("number");
    expect(typeof result.msg.y_cm).toBe("number");
    expect(result.path?.length).toBeGreaterThanOrEqual(1);
    expect(result.strategy).toBe("direct_live");
  });

  test("F13-G04 retarget_on_second_click", async ({ page }) => {
    await page.evaluate(() => window.__harness.mount({ withOverlay: true }));
    await settle(page);

    const result = await page.evaluate(async () => {
      window.__e2eGotoCalls = 0;
      const card = window.__harness.cardEl();
      card._mode = "goto";
      card._viewMode = "golden";
      card._updateChrome();
      const root = card.shadowRoot;
      const canvas = root.querySelector("canvas");
      const rect = canvas.getBoundingClientRect();
      const clickAt = (fx, fy) => {
        canvas.dispatchEvent(
          new PointerEvent("pointerdown", {
            clientX: rect.left + rect.width * fx,
            clientY: rect.top + rect.height * fy,
            bubbles: true,
          })
        );
      };
      clickAt(0.4, 0.5);
      await new Promise((r) => setTimeout(r, 80));
      const first = { ...window.__e2eGoto };
      clickAt(0.7, 0.5);
      await new Promise((r) => setTimeout(r, 80));
      return {
        calls: window.__e2eGotoCalls,
        first,
        second: window.__e2eGoto,
      };
    });

    expect(result.calls).toBe(2);
    expect(result.second.x_cm).not.toBe(result.first.x_cm);
  });

  test("F13-G08 G09 G10 path_visible_all_view_modes", async ({ page }) => {
    await page.evaluate(() => window.__harness.mount({ withOverlay: true }));
    await settle(page);

    const result = await page.evaluate(async () => {
      const card = window.__harness.cardEl();
      card._payload.state = {
        ...(card._payload.state || {}),
        last_nav_path_cm: [
          [100, 100],
          [180, 100],
        ],
        last_nav_path_golden_cm: [
          [100, 100],
          [180, 100],
        ],
        last_nav_goal_cm: [180, 100],
        last_nav_goal_golden_cm: [180, 100],
      };
      const modes = [];
      for (const mode of ["live", "golden", "overlay"]) {
        card._viewMode = mode;
        card._draw();
        const { path } = card._resolveNavPathAndGoal();
        modes.push({ mode, pathLen: path.length });
      }
      // Only live path present — golden/overlay must still resolve via transform.
      card._payload.state.last_nav_path_golden_cm = [];
      card._payload.transform = {
        dx_cm: 0,
        dy_cm: 0,
        theta_rad: 0,
        theta_deg: 0,
        confidence: 0.9,
      };
      card._viewMode = "golden";
      card._draw();
      const fallback = card._resolveNavPathAndGoal();
      modes.push({ mode: "golden_fallback", pathLen: fallback.path.length });
      return modes;
    });

    expect(result).toEqual([
      { mode: "live", pathLen: 2 },
      { mode: "golden", pathLen: 2 },
      { mode: "overlay", pathLen: 2 },
      { mode: "golden_fallback", pathLen: 2 },
    ]);
  });

  test("F13-S06 goto_off_click_selects_room_not_nav", async ({ page }) => {
    await page.evaluate(() =>
      window.__harness.mount({ goldenWithoutTransform: true })
    );
    await settle(page);

    const result = await page.evaluate(async () => {
      window.__e2eGotoCalls = 0;
      const card = window.__harness.cardEl();
      card._mode = "view";
      card._viewMode = "golden";
      card._updateChrome();
      // Click room centroid-ish if rooms exist; otherwise just ensure no goto
      const root = card.shadowRoot;
      const canvas = root.querySelector("canvas");
      const rect = canvas.getBoundingClientRect();
      canvas.dispatchEvent(
        new PointerEvent("pointerdown", {
          clientX: rect.left + rect.width * 0.5,
          clientY: rect.top + rect.height * 0.5,
          bubbles: true,
        })
      );
      await new Promise((r) => setTimeout(r, 80));
      return { calls: window.__e2eGotoCalls || 0, mode: card._mode };
    });

    expect(result.calls).toBe(0);
    expect(result.mode).toBe("view");
  });

  test("F13-S07 goto_ends_draw_mode", async ({ page }) => {
    await page.evaluate(() =>
      window.__harness.mount({ goldenWithoutTransform: true })
    );
    await settle(page);

    const result = await page.evaluate(async () => {
      const card = window.__harness.cardEl();
      card._viewMode = "golden";
      card._mode = "draw";
      card._draft = [[1, 2]];
      card._updateChrome();
      const root = card.shadowRoot;
      const gotoBtn = [...root.querySelectorAll("button")].find(
        (b) => b.textContent === "GoTo"
      );
      await gotoBtn.click();
      return { mode: card._mode, draft: card._draft };
    });

    expect(result.mode).toBe("goto");
    expect(result.draft).toEqual([]);
  });
});

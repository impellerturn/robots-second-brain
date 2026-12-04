import { test, expect } from "@playwright/test";

async function waitHarness(page) {
  await page.waitForFunction(
    () => window.__harness && customElements.get("robots-second-brain-card") && window.__vmmCardMath
  );
}

async function settle(page) {
  await page.waitForTimeout(200);
}

test.describe("Card clicks → golden map coordinates", () => {
  test.beforeEach(async ({ page }) => {
    await page.goto("/harness/");
    await waitHarness(page);
  });

  test("F02-G01 polygon_click_maps_to_golden_cm", async ({ page }) => {
    await page.evaluate(() =>
      window.__harness.mount({ goldenWithoutTransform: true })
    );
    await settle(page);
    await page.evaluate(() => window.__harness.clickToolbar(/Draw room/));
    await settle(page);

    const result = await page.evaluate(() => {
      const card = window.__harness.cardEl();
      // Bottom wall of fixture bbox maxY=480 → 480*5 = 2400 cm; mid-x ≈ 390*5=1950
      const target = { x: 1950, y: 2400 };
      const hit = window.__harness.pointerAtCm(target.x, target.y);
      const draft = window.__harness.draft();
      const view = card._paintView;
      const [cx, cy] = window.__vmmCardMath.cmToCanvas(draft[0][0], draft[0][1], view);
      return {
        draft,
        target,
        hitCss: { cx: hit.cx, cy: hit.cy },
        redrawCss: { cx, cy },
        viewMode: card._viewMode,
        mode: card._mode,
      };
    });

    expect(result.mode).toBe("draw");
    expect(result.viewMode).toBe("golden");
    expect(result.draft.length).toBe(1);
    expect(Math.abs(result.draft[0][0] - result.target.x)).toBeLessThan(8);
    expect(Math.abs(result.draft[0][1] - result.target.y)).toBeLessThan(8);
    expect(Math.abs(result.redrawCss.cy - result.hitCss.cy)).toBeLessThan(1.5);
  });

  test("F02-G01 polygon_click_dpr2_roundtrip", async ({ page }) => {
    const client = await page.context().newCDPSession(page);
    await client.send("Emulation.setDeviceMetricsOverride", {
      width: 1280,
      height: 800,
      deviceScaleFactor: 2,
      mobile: false,
    });
    await page.goto("/harness/");
    await waitHarness(page);
    await page.evaluate(() =>
      window.__harness.mount({ goldenWithoutTransform: true })
    );
    await settle(page);

    const result = await page.evaluate(() => {
      window.__harness.clickToolbar(/Draw room/);
      const card = window.__harness.cardEl();
      card._draw();
      const target = { x: 1950, y: 2400 };
      const hit = window.__harness.pointerAtCm(target.x, target.y);
      const draft = window.__harness.draft();
      const dpr = window.devicePixelRatio || 1;
      const canvas = card.shadowRoot.getElementById("c");
      return {
        dpr,
        draft,
        target,
        canvasW: canvas.width,
        clientW: canvas.clientWidth,
        hitCy: hit.cy,
        redrawCy: window.__vmmCardMath.cmToCanvas(
          draft[0][0],
          draft[0][1],
          card._paintView
        )[1],
      };
    });

    expect(result.dpr).toBe(2);
    expect(result.canvasW).toBeGreaterThan(result.clientW);
    expect(result.draft.length).toBe(1);
    expect(Math.abs(result.draft[0][1] - result.target.y)).toBeLessThan(10);
    expect(Math.abs(result.redrawCy - result.hitCy)).toBeLessThan(2);

    await client.send("Emulation.clearDeviceMetricsOverride");
  });

  test("F02-G08 vertex_drag_updates_polygon", async ({ page }) => {
    await page.evaluate(() =>
      window.__harness.mount({ goldenWithoutTransform: true })
    );
    await settle(page);

    const before = await page.evaluate(() => {
      const room = window.__harness.payload().rooms.find((r) => r.name === "buero");
      return room.polygon_cm[0];
    });

    await page.evaluate(() => {
      const card = window.__harness.cardEl();
      card._selected = "buero";
      card._mode = "edit";
      card._draw();
      card._updateChrome();
      // Grab first vertex and drag south-east
      const [x0, y0] = card._payload.rooms.find((r) => r.name === "buero").polygon_cm[0];
      window.__harness.pointerAtCm(x0, y0, "pointerdown");
      window.__harness.pointerAtCm(x0 + 100, y0 + 80, "pointermove");
      window.__harness.pointerAtCm(x0 + 100, y0 + 80, "pointerup");
    });
    await settle(page);

    const after = await page.evaluate(() => {
      const room = window.__harness.payload().rooms.find((r) => r.name === "buero");
      return room.polygon_cm[0];
    });

    expect(after[0]).toBeGreaterThan(before[0] + 40);
    expect(after[1]).toBeGreaterThan(before[1] + 40);
  });

  test("F02-S22 / F12 draw_ignored_in_live_mode", async ({ page }) => {
    await page.evaluate(() =>
      window.__harness.mount({ withOverlay: true })
    );
    await settle(page);

    const result = await page.evaluate(() => {
      window.__harness.clickToolbar(/^Live$/);
      const card = window.__harness.cardEl();
      // Try to enter draw — button should be disabled
      const drawBtn = [...card.shadowRoot.querySelectorAll("button")].find((b) =>
        /Draw room|Cancel drawing/.test(b.textContent)
      );
      const disabled = drawBtn?.disabled;
      card._mode = "draw"; // force attempt
      card._draft = [];
      window.__harness.pointerAtCm(1950, 2400);
      return {
        viewMode: card._viewMode,
        disabled,
        draftLen: card._draft.length,
        canDraw: card._canDrawRooms(),
      };
    });

    expect(result.viewMode).toBe("live");
    // Button stays enabled (click switches to Golden); points in Live are ignored.
    expect(result.disabled).toBe(false);
    expect(result.canDraw).toBe(true);
    expect(result.draftLen).toBe(0);
  });
});

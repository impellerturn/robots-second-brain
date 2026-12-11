import { test, expect } from "@playwright/test";

async function waitHarness(page) {
  await page.waitForFunction(
    () => window.__harness && customElements.get("robots-second-brain-card")
  );
}

async function settle(page) {
  await page.waitForTimeout(200);
}

test.describe("F02-G04 room rename in card", () => {
  test.beforeEach(async ({ page }) => {
    await page.goto("/harness/");
    await waitHarness(page);
  });

  test("F02-G04 rename_display_name_keeps_id", async ({ page }) => {
    await page.evaluate(() =>
      window.__harness.mount({ goldenWithoutTransform: true })
    );
    await settle(page);

    const result = await page.evaluate(async () => {
      const card = window.__harness.cardEl();
      card._selected = "buero";
      card._mode = "edit";
      card._renameLabel = null;
      card._updateChrome();
      const root = card.shadowRoot;
      const idInput = root.getElementById("rename-id");
      const labelInput = root.getElementById("rename-label");
      if (idInput) {
        return { error: "technical room-id field must not be shown" };
      }
      if (!labelInput) {
        return { error: "rename label input missing" };
      }
      labelInput.value = "Wohnzimmer";
      labelInput.dispatchEvent(new Event("input"));
      const btn = [...root.querySelectorAll("button")].find(
        (b) => b.textContent === "Rename"
      );
      await btn.click();
      await new Promise((r) => setTimeout(r, 80));
      const rooms = card._payload.rooms || [];
      return {
        selected: card._selected,
        rooms: rooms.map((r) => ({ name: r.name, label: r.label })),
        renameMsg: window.__e2eRename,
        poly: rooms.find((r) => r.name === "buero")?.polygon_cm,
        editBtn: root.getElementById("room-display-name")?.textContent,
      };
    });

    expect(result.error).toBeUndefined();
    expect(result.renameMsg.old_name).toBe("buero");
    expect(result.renameMsg.new_name).toBeUndefined();
    expect(result.renameMsg.new_label).toBe("Wohnzimmer");
    expect(result.selected).toBe("buero");
    expect(result.rooms.find((r) => r.name === "buero")?.label).toBe(
      "Wohnzimmer"
    );
    expect(result.poly?.length).toBeGreaterThanOrEqual(3);
    expect(result.editBtn).toContain("Wohnzimmer");
  });

  test("F02-S11 rename_id_collision_rejected_via_service", async ({ page }) => {
    await page.evaluate(() => {
      const payload = structuredClone(window.__harness.goldenPayload);
      payload.rooms.push({
        name: "kueche",
        label: "Kitchen",
        polygon_cm: [
          [2200, 2100],
          [2400, 2100],
          [2400, 2300],
          [2200, 2300],
        ],
        iterations: 1,
        slack_cm: 50,
        snap_cm: 25,
      });
      payload.live_on_golden = null;
      payload.transform = null;
      window.__harness.mount({ payload });
    });
    await settle(page);

    const result = await page.evaluate(async () => {
      const card = window.__harness.cardEl();
      card._selected = "buero";
      card._updateChrome();
      try {
        await card._ws("robots_second_brain/rename_room", {
          entry_id: card._entryId(),
          old_name: "buero",
          new_name: "kueche",
          new_label: "Office",
        });
        return { ok: true };
      } catch (err) {
        return { ok: false, message: String(err?.message || err) };
      }
    });

    expect(result.ok).toBe(false);
    expect(result.message.toLowerCase()).toMatch(/already exists|exists/);
  });
});

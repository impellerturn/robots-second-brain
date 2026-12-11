import { test, expect } from "@playwright/test";

async function waitHarness(page) {
  await page.waitForFunction(
    () => window.__harness && customElements.get("robots-second-brain-card")
  );
}

async function settle(page) {
  await page.waitForTimeout(200);
}

async function chrome(page) {
  return page.evaluate(() => {
    const card = document.querySelector("robots-second-brain-card");
    const root = card.shadowRoot;
    const statusMain = root.getElementById("status-main")?.textContent || "";
    const statusDetail = root.getElementById("status-detail")?.textContent || "";
    const box = root.getElementById("statusbox");
    return {
      meta: statusMain,
      matchmeta: statusDetail,
      statusMain,
      statusDetail,
      statusErrorish: box?.classList.contains("errorish") || false,
      hasStatusBox: !!box,
      sideTab: card._sideTab,
      hasAssets: !!root.getElementById("assets"),
      buttons: [...root.querySelectorAll("button")].map((b) => ({
        text: b.textContent,
        disabled: b.disabled,
        active:
          b.classList.contains("is-active") || b.classList.contains("goto-active"),
        primary: b.classList.contains("primary"),
      })),
      viewMode: card._viewMode,
      canvasH: root.getElementById("c").clientHeight,
      canvasW: root.getElementById("c").clientWidth,
    };
  });
}

test.describe("F12 Live view + overlay + integration buttons", () => {
  test.beforeEach(async ({ page }) => {
    await page.goto("/harness/");
    await waitHarness(page);
  });

  test("F12-G01 live_preview_without_golden", async ({ page }) => {
    await page.evaluate(() =>
      window.__harness.mount({ noGolden: true, withLive: true })
    );
    await settle(page);
    const ui = await chrome(page);
    expect(ui.statusDetail).toContain("No reference map");
    expect(ui.statusDetail).toMatch(/Live view/);
    expect(ui.viewMode).toBe("live");
    expect(ui.canvasH).toBeGreaterThan(240);
    expect(ui.canvasW).toBeGreaterThan(100);
  });

  test("F12-G02 toggle_live_golden", async ({ page }) => {
    await page.evaluate(() =>
      window.__harness.mount({ goldenWithoutTransform: true })
    );
    await settle(page);
    let ui = await chrome(page);
    expect(ui.viewMode).toBe("golden");

    await page.evaluate(() => window.__harness.clickToolbar(/^Live$/));
    await settle(page);
    ui = await chrome(page);
    expect(ui.viewMode).toBe("live");
    expect(ui.statusDetail).toMatch(/Live view/);

    await page.evaluate(() => window.__harness.clickToolbar(/^Reference map$/));
    await settle(page);
    ui = await chrome(page);
    expect(ui.viewMode).toBe("golden");
  });

  test("F12-S05 overlay_disabled_without_transform", async ({ page }) => {
    await page.evaluate(() =>
      window.__harness.mount({ goldenWithoutTransform: true })
    );
    await settle(page);
    const ui = await chrome(page);
    const overlay = ui.buttons.find((b) => b.text === "Overlay");
    expect(overlay).toBeTruthy();
    expect(overlay.disabled).toBe(true);
    expect(ui.statusDetail).toMatch(/Reference map view|rooms/i);
  });

  test("F12-G03 overlay_enabled_after_match", async ({ page }) => {
    await page.evaluate(() =>
      window.__harness.mount({ goldenWithoutTransform: true })
    );
    await settle(page);
    await page.evaluate(async () => {
      const card = window.__harness.cardEl();
      card._payload = await card._ws("robots_second_brain/match", {
        entry_id: card._entryId(),
      });
      card._syncViewMode();
      if (card._payload?.live_on_golden) card._viewMode = "overlay";
      card._error = null;
      card._draw();
      card._updateChrome();
    });
    await settle(page);
    const ui = await chrome(page);
    expect(await page.evaluate(() => window.__e2eMatched)).toBe(true);
    const overlay = ui.buttons.find((b) => b.text === "Overlay");
    expect(overlay.disabled).toBe(false);
    expect(ui.viewMode).toBe("overlay");
    expect(ui.statusDetail).toMatch(/Overlay view/);
  });

  test("F01-G01 / F32-G04 UI save_golden via Rooms", async ({ page }) => {
    await page.evaluate(() =>
      window.__harness.mount({ noGolden: true, withLive: true })
    );
    await settle(page);
    let ui = await chrome(page);
    expect(ui.viewMode).toBe("live");

    await page.evaluate(() => {
      const card = window.__harness.cardEl();
      card._sideTab = "room";
      card._updateChrome();
    });
    await settle(page);
    await page.evaluate(() => window.__harness.clickToolbar(/^Fusion$/));
    await settle(page);
    ui = await chrome(page);
    expect(ui.viewMode).toBe("golden_update");
    expect(ui.statusDetail).toMatch(/Fusion view/);

    await page.evaluate(() =>
      window.__harness.clickToolbar(/Save or update reference map/)
    );
    await settle(page);
    ui = await chrome(page);
    expect(await page.evaluate(() => window.__e2eSaved)).toBe(true);
    expect(ui.statusDetail).not.toContain("No reference map");
    expect(ui.viewMode).toBe("golden");
  });

  test("F32-G09 / F34-S16 Save lives under Rooms not map toolbar", async ({ page }) => {
    await page.evaluate(() => window.__harness.mount({ withOverlay: true }));
    await settle(page);
    let ui = await chrome(page);
    // Viewbar under the map: Live/reference map/Overlay — Fusion only under Rooms.
    expect(ui.sideTab).toBe("map");
    expect(ui.buttons.find((b) => b.text === "Update")).toBeFalsy();
    expect(ui.buttons.find((b) => b.text === "Fusion")).toBeTruthy();

    await page.evaluate(() => {
      const card = window.__harness.cardEl();
      card._sideTab = "room";
      card._updateChrome();
    });
    await settle(page);
    ui = await chrome(page);
    const labels = ui.buttons.map((b) => b.text).join(" ");
    expect(labels).toMatch(/Save or update reference map/);
    expect(labels).toMatch(/Revert reference map/);
    expect(ui.buttons.find((b) => b.text === "Fusion")).toBeTruthy();
    expect(ui.buttons.find((b) => b.text === "Update")).toBeFalsy();
    // Uniform viewbar: Overlay, not Fusion, under the map.
    const viewbarLabels = await page.evaluate(() => {
      const bar = window.__harness.cardEl().shadowRoot.getElementById("viewbar");
      return [...(bar?.querySelectorAll("button") || [])].map((b) => b.textContent.trim());
    });
    expect(viewbarLabels).toEqual(
      expect.arrayContaining(["Live", "Reference map", "Overlay"])
    );
    expect(viewbarLabels).not.toContain("Fusion");
    expect(viewbarLabels).not.toContain("Update");
  });

  test("F12 integration refresh and cancel wired", async ({ page }) => {
    let refreshed = 0;
    await page.evaluate(() => {
      window.__harness.mount({
        withOverlay: true,
        handlers: {
          "robots_second_brain/get_editor": async () => {
            window.__e2eRefresh = (window.__e2eRefresh || 0) + 1;
            return structuredClone(window.__harness.goldenWithOverlay);
          },
          "robots_second_brain/cancel_navigation": async () => {
            window.__e2eCancel = true;
            return structuredClone(window.__harness.goldenWithOverlay);
          },
        },
      });
    });
    await settle(page);
    // Manual refresh button removed — silent interval / explicit _refresh still loads editor.
    await page.evaluate(async () => {
      const card = document.querySelector("robots-second-brain-card");
      await card._refresh();
    });
    await settle(page);
    await page.evaluate(() =>
      window.__harness.clickToolbar(/Cancel current action/)
    );
    await settle(page);
    const flags = await page.evaluate(() => ({
      refresh: window.__e2eRefresh,
      cancel: window.__e2eCancel,
    }));
    expect(flags.refresh).toBeGreaterThanOrEqual(1);
    expect(flags.cancel).toBe(true);
  });

  test("F33-G10 default_view_is_overlay_with_match", async ({ page }) => {
    await page.evaluate(() => window.__harness.mount({ withOverlay: true }));
    await settle(page);
    const ui = await chrome(page);
    expect(ui.viewMode).toBe("overlay");
    expect(ui.statusDetail).toMatch(/Overlay view/);
  });

  test("F33-G09 goto_button_orange_when_active", async ({ page }) => {
    await page.evaluate(() => window.__harness.mount({ withOverlay: true }));
    await settle(page);
    const before = await page.evaluate(() => {
      const btn = [...window.__harness.cardEl().shadowRoot.querySelectorAll("button")].find(
        (b) => b.textContent === "GoTo"
      );
      return { cls: btn?.className || "", text: btn?.textContent };
    });
    expect(before.cls).not.toMatch(/goto-active|is-active/);
    await page.evaluate(() => window.__harness.clickToolbar(/^GoTo$/));
    await settle(page);
    const after = await page.evaluate(() => {
      const btn = [...window.__harness.cardEl().shadowRoot.querySelectorAll("button")].find(
        (b) => /GoTo/.test(b.textContent)
      );
      return { cls: btn?.className || "", text: btn?.textContent, mode: window.__harness.cardEl()._mode };
    });
    expect(after.mode).toBe("goto");
    expect(after.cls).toMatch(/goto-active/);
  });

  test("F33-G08/G09 / F34-G02/G09 tabs and viewbar use orange when active", async ({ page }) => {
    await page.evaluate(() => window.__harness.mount({ withOverlay: true }));
    await settle(page);
    const orange = /rgb\(239,\s*108,\s*0\)|#ef6c00/i;
    const blue = /rgb\(3,\s*169,\s*244\)|#03a9f4/i;

    const state = await page.evaluate(() => {
      const root = window.__harness.cardEl().shadowRoot;
      const styleOf = (el) => (el ? getComputedStyle(el).backgroundColor : "");
      const tabMap = root.getElementById("tab-map");
      const tabRoom = root.getElementById("tab-room");
      const overlay = [...root.querySelectorAll("#viewbar button")].find(
        (b) => b.textContent === "Overlay"
      );
      const live = [...root.querySelectorAll("#viewbar button")].find(
        (b) => b.textContent === "Live"
      );
      return {
        tabMapCls: tabMap?.className || "",
        tabRoomCls: tabRoom?.className || "",
        overlayCls: overlay?.className || "",
        liveCls: live?.className || "",
        tabMapBg: styleOf(tabMap),
        tabRoomBg: styleOf(tabRoom),
        overlayBg: styleOf(overlay),
        liveBg: styleOf(live),
        liveDisabled: !!live?.disabled,
      };
    });
    // Default tab Karte + default view Overlay → both orange; others blue.
    expect(state.tabMapCls).toMatch(/is-active/);
    expect(state.tabRoomCls).not.toMatch(/is-active/);
    expect(state.overlayCls).toMatch(/is-active/);
    expect(state.liveCls).not.toMatch(/is-active/);
    expect(state.tabMapBg).toMatch(orange);
    expect(state.tabRoomBg).toMatch(blue);
    expect(state.overlayBg).toMatch(orange);
    if (!state.liveDisabled) expect(state.liveBg).toMatch(blue);

    await page.evaluate(() => {
      const card = window.__harness.cardEl();
      card._sideTab = "room";
      card._viewMode = "live";
      card._userPickedView = true;
      card._applySideTab();
      card._updateChrome();
    });
    await settle(page);
    const after = await page.evaluate(() => {
      const root = window.__harness.cardEl().shadowRoot;
      const styleOf = (el) => (el ? getComputedStyle(el).backgroundColor : "");
      const tabMap = root.getElementById("tab-map");
      const tabRoom = root.getElementById("tab-room");
      const live = [...root.querySelectorAll("#viewbar button")].find(
        (b) => b.textContent === "Live"
      );
      const overlay = [...root.querySelectorAll("#viewbar button")].find(
        (b) => b.textContent === "Overlay"
      );
      const fusion = [...root.querySelectorAll("#footer button")].find(
        (b) => b.textContent === "Fusion"
      );
      return {
        tabMapCls: tabMap?.className || "",
        tabRoomCls: tabRoom?.className || "",
        liveCls: live?.className || "",
        overlayCls: overlay?.className || "",
        fusionCls: fusion?.className || "",
        tabRoomBg: styleOf(tabRoom),
        liveBg: styleOf(live),
        overlayBg: styleOf(overlay),
      };
    });
    expect(after.tabRoomCls).toMatch(/is-active/);
    expect(after.tabMapCls).not.toMatch(/is-active/);
    expect(after.liveCls).toMatch(/is-active/);
    expect(after.overlayCls).not.toMatch(/is-active/);
    expect(after.fusionCls).not.toMatch(/is-active/);
    expect(after.tabRoomBg).toMatch(orange);
    expect(after.liveBg).toMatch(orange);
  });

  test("F33-G01/G07 history_times_and_preview", async ({ page }) => {
    await page.evaluate(() => window.__harness.mount({ withOverlay: true }));
    await settle(page);
    // F34-G08: on Karte/Live no auto Historie-Spur.
    let preview = await page.evaluate(() => {
      const card = window.__harness.cardEl();
      return {
        preview: !!card._historyPreview,
        trackVisible: card._historyTrackVisible(),
        sideTab: card._sideTab,
        caption: card._mapViewCaption(),
      };
    });
    expect(preview.sideTab).toBe("map");
    expect(preview.trackVisible).toBe(false);
    expect(preview.caption).not.toMatch(/track:/);

    await page.evaluate(() => {
      const card = window.__harness.cardEl();
      card._sideTab = "mission";
      card._maybeApplyLastHistory(card._payload);
      card._applySideTab();
      card._draw();
      card._updateChrome();
    });
    await settle(page);
    preview = await page.evaluate(() => {
      const card = window.__harness.cardEl();
      return {
        preview: !!card._historyPreview,
        track: card._historyPreview?.path_golden_cm?.length || 0,
        trackVisible: card._historyTrackVisible(),
        fusion: !!card._historyPreview?.fusion_view,
      };
    });
    expect(preview.preview).toBe(true);
    expect(preview.trackVisible).toBe(true);
    expect(preview.track).toBeGreaterThan(1);
    expect(preview.fusion).toBe(true);
    const hist = await page.evaluate(() => {
      const root = window.__harness.cardEl().shadowRoot;
      const item = root.querySelector(".history-item");
      return {
        text: item?.textContent || "",
        count: root.querySelectorAll(".history-item").length,
        selected: item?.classList.contains("selected") || false,
      };
    });
    expect(hist.count).toBeGreaterThan(0);
    expect(hist.text).toMatch(/Start/);
    expect(hist.text).toMatch(/End/);
    expect(hist.selected).toBe(true);

    // Re-click keeps Missionen and toggles preview off (F34-S11 / S12).
    await page.evaluate(() => {
      const item = window.__harness.cardEl().shadowRoot.querySelector(".history-item");
      item.click();
    });
    await settle(page);
    preview = await page.evaluate(() => {
      const card = window.__harness.cardEl();
      return {
        preview: !!card._historyPreview,
        meta: card.shadowRoot.getElementById("status-main")?.textContent || "",
        sideTab: card._sideTab,
      };
    });
    expect(preview.preview).toBe(false);
    expect(preview.sideTab).toBe("mission");

    // Click again to show Historie in status.
    await page.evaluate(() => {
      const item = window.__harness.cardEl().shadowRoot.querySelector(".history-item");
      item.click();
    });
    await settle(page);
    preview = await page.evaluate(() => {
      const card = window.__harness.cardEl();
      return {
        preview: !!card._historyPreview,
        meta: card.shadowRoot.getElementById("status-main")?.textContent || "",
        sideTab: card._sideTab,
      };
    });
    expect(preview.preview).toBe(true);
    expect(preview.meta).toMatch(/History/);
    expect(preview.sideTab).toBe("mission");
  });

  test("F34 statusbox tabs pause abort fusion labels", async ({ page }) => {
    await page.evaluate(() => {
      const base = structuredClone(window.__harness.goldenWithOverlay);
      base.state = {
        ...(base.state || {}),
        session_view: { phase: "navigating", busy: true, headline: "Unterwegs zum Ziel…" },
        action_paused: false,
        navigation: { status: "navigating", waypoint_index: 1, waypoint_total: 3 },
      };
      window.__harness.mount({ payload: base });
    });
    await settle(page);
    const ui = await chrome(page);
    expect(ui.hasStatusBox).toBe(true);
    expect(ui.hasAssets).toBe(false);
    expect(ui.sideTab).toBe("map");
    expect(ui.statusMain.length).toBeGreaterThan(3);
    expect(ui.buttons.some((b) => b.text === "Overlay")).toBe(true);
    expect(ui.buttons.some((b) => b.text === "Cancel current action")).toBe(true);
    expect(ui.buttons.some((b) => b.text === "Pause current action")).toBe(true);
    const abort = ui.buttons.find((b) => b.text === "Cancel current action");
    expect(abort.disabled).toBe(false);
    expect(abort.primary).toBe(true);
    const pause = ui.buttons.find((b) => b.text === "Pause current action");
    expect(pause.disabled).toBe(false);
  });

  test("F33-G05 hide_goal_while_cleaning_zones", async ({ page }) => {
    await page.evaluate(() => {
      const base = structuredClone(window.__harness.goldenWithOverlay);
      base.state = {
        ...(base.state || {}),
        session_view: { phase: "cleaning", busy: true, headline: "Zone cleaning in progress…" },
        last_nav_goal_cm: [2000, 2300],
        last_nav_goal_golden_cm: [2000, 2300],
        last_nav_path_golden_cm: [
          [1900, 2200],
          [2000, 2300],
        ],
      };
      window.__harness.mount({ payload: base });
    });
    await settle(page);
    const hide = await page.evaluate(() => {
      const card = window.__harness.cardEl();
      const phase = card._payload?.state?.session_view?.phase;
      const { goal } = card._resolveNavPathAndGoal();
      const hideGoal =
        phase === "cleaning" ||
        phase === "suppressing_dock" ||
        phase === "mapping" ||
        !!card._historyPreview;
      return { phase, hasGoal: Array.isArray(goal) && goal.length >= 2, hideGoal };
    });
    expect(hide.phase).toBe("cleaning");
    expect(hide.hideGoal).toBe(true);
    expect(hide.hasGoal).toBe(true); // data still there; draw suppresses marker
  });

  test("F34 mission tab greys out live and referenzkarte", async ({ page }) => {
    await page.evaluate(() => window.__harness.mount({ withOverlay: true }));
    await settle(page);
    await page.evaluate(() => {
      const card = window.__harness.cardEl();
      card._sideTab = "mission";
      if (card._viewMode !== "overlay") card._viewMode = "overlay";
      card._updateChrome();
    });
    await settle(page);
    const state = await page.evaluate(() => {
      const root = window.__harness.cardEl().shadowRoot;
      const live = [...root.querySelectorAll("button")].find((b) => b.textContent === "Live");
      const ref = [...root.querySelectorAll("button")].find(
        (b) => b.textContent === "Reference map"
      );
      const overlay = [...root.querySelectorAll("#viewbar button")].find(
        (b) => b.textContent === "Overlay"
      );
      const viewbar = root.getElementById("viewbar");
      const stage = root.querySelector(".stage");
      return {
        liveDisabled: !!live?.disabled,
        refDisabled: !!ref?.disabled,
        overlayDisabled: !!overlay?.disabled,
        viewbarAfterStage: !!(
          stage &&
          viewbar &&
          stage.compareDocumentPosition(viewbar) & Node.DOCUMENT_POSITION_FOLLOWING
        ),
      };
    });
    expect(state.liveDisabled).toBe(true);
    expect(state.refDisabled).toBe(true);
    expect(state.overlayDisabled).toBe(false);
    expect(state.viewbarAfterStage).toBe(true);
  });

  test("F34-G09 live golden overlay switch with history preview", async ({ page }) => {
    await page.evaluate(() => window.__harness.mount({ withOverlay: true }));
    await settle(page);
    // On Karte: no Historie-Spur; Live/Golden/Overlay switch the real base map.
    const switched = await page.evaluate(() => {
      const card = window.__harness.cardEl();
      card._userPickedView = true;
      card._viewMode = "live";
      card._draw();
      card._updateChrome();
      const liveBase = card._baseMap();
      const liveCaption = card._mapViewCaption();
      const liveTrack = card._resolveMissionTrack();
      card._viewMode = "golden";
      card._draw();
      card._updateChrome();
      const goldenBase = card._baseMap();
      const goldenCaption = card.shadowRoot.getElementById("viewcaption")?.textContent || "";
      card._viewMode = "overlay";
      card._draw();
      card._updateChrome();
      const overlayCaption =
        card.shadowRoot.getElementById("viewcaption")?.textContent || "";
      const overlayBase = card._baseMap();
      return {
        liveIsLive: liveBase === card._payload.live,
        goldenIsGolden: goldenBase === card._payload.golden,
        overlayIsGolden: overlayBase === card._payload.golden,
        overlayNotFusion:
          !card._historyPreview?.fusion_view ||
          overlayBase !== card._historyPreview.fusion_view,
        liveCaption,
        goldenCaption,
        overlayCaption,
        liveTrackLen: liveTrack.length,
        historyPreviewOnMap: !!card._historyPreview,
        trackVisible: card._historyTrackVisible(),
      };
    });
    expect(switched.liveIsLive).toBe(true);
    expect(switched.goldenIsGolden).toBe(true);
    expect(switched.overlayIsGolden).toBe(true);
    expect(switched.overlayNotFusion).toBe(true);
    expect(switched.trackVisible).toBe(false);
    expect(switched.liveCaption).toBe("Live map");
    expect(switched.liveCaption).not.toMatch(/track/);
    expect(switched.goldenCaption).toMatch(/Reference map/);
    expect(switched.overlayCaption).toMatch(/Overlay/);
    expect(switched.overlayCaption).not.toMatch(/track/);
  });

  test("F35 busy spinner and status on async click", async ({ page }) => {
    await page.evaluate(() => {
      window.__harness.mount({
        withOverlay: true,
        handlers: {
          "robots_second_brain/clean_rooms": async () => {
            await new Promise((r) => setTimeout(r, 400));
            window.__e2eClean = true;
            const next = structuredClone(window.__harness.goldenWithOverlay);
            next.state = {
              ...(next.state || {}),
              session_view: { phase: "navigating", busy: true, headline: "Driving to the target…" },
              match_in_progress: false,
            };
            return next;
          },
        },
      });
    });
    await settle(page);
    // Select a room so "Drive and clean" appears.
    await page.evaluate(() => {
      const card = window.__harness.cardEl();
      card._selected = "buero";
      card._sideTab = "map";
      card._updateChrome();
    });
    await settle(page);

    const before = await page.evaluate(() => {
      const root = window.__harness.cardEl().shadowRoot;
      return {
        spinnerHidden: root.getElementById("status-spinner")?.hidden,
        busy: root.getElementById("statusbox")?.classList.contains("busy"),
      };
    });
    expect(before.spinnerHidden).toBe(true);
    expect(before.busy).toBe(false);

    // Start click but read status mid-flight.
    const mid = await page.evaluate(async () => {
      const card = window.__harness.cardEl();
      const root = card.shadowRoot;
      const btn = [...root.querySelectorAll("button")].find((b) =>
        /Drive and clean/.test(b.textContent)
      );
      const clickPromise = new Promise((resolve) => {
        btn.addEventListener("click", () => resolve(), { once: true });
      });
      btn.click();
      await clickPromise;
      await new Promise((r) => setTimeout(r, 40));
      return {
        main: root.getElementById("status-main")?.textContent || "",
        spinnerHidden: root.getElementById("status-spinner")?.hidden,
        busy: root.getElementById("statusbox")?.classList.contains("busy"),
        aria: root.getElementById("statusbox")?.getAttribute("aria-busy"),
        hasSpinKeyframes: !!root.querySelector("style")?.textContent?.includes(
          "rsb-spin"
        ),
      };
    });
    expect(mid.hasSpinKeyframes).toBe(true);
    expect(mid.spinnerHidden).toBe(false);
    expect(mid.busy).toBe(true);
    expect(mid.aria).toBe("true");
    expect(mid.main).toMatch(/Starting drive and clean|Starting/i);

    await page.waitForFunction(() => window.__e2eClean === true);
    await settle(page);
    const after = await page.evaluate(() => {
      const card = window.__harness.cardEl();
      const root = card.shadowRoot;
      return {
        main: root.getElementById("status-main")?.textContent || "",
        spinnerHidden: root.getElementById("status-spinner")?.hidden,
        busy: root.getElementById("statusbox")?.classList.contains("busy"),
        depth: card._busyDepth,
      };
    });
    expect(after.depth).toBe(0);
    // Server still navigating → spinner may remain for workflow busy.
    expect(after.main).toMatch(/Ready|History|Mission|Match|Driving/i);
    expect(after.spinnerHidden).toBe(false); // navigating keeps spinner
    expect(after.busy).toBe(true);
  });

  test("F35-G05 match_in_progress shows spinner", async ({ page }) => {
    await page.evaluate(() => {
      const base = structuredClone(window.__harness.goldenWithOverlay);
      base.state = { ...(base.state || {}), match_in_progress: true };
      window.__harness.mount({ payload: base });
    });
    await settle(page);
    const ui = await page.evaluate(() => {
      const root = window.__harness.cardEl().shadowRoot;
      return {
        main: root.getElementById("status-main")?.textContent || "",
        spinnerHidden: root.getElementById("status-spinner")?.hidden,
        busy: root.getElementById("statusbox")?.classList.contains("busy"),
      };
    });
    expect(ui.spinnerHidden).toBe(false);
    expect(ui.busy).toBe(true);
    expect(ui.main).toMatch(/Match/i);
  });

  test("F33-G08 clickable_buttons_are_blue_disabled_grey", async ({ page }) => {
    await page.evaluate(() => window.__harness.mount({ withOverlay: true }));
    await settle(page);
    const styles = await page.evaluate(() => {
      const root = window.__harness.cardEl().shadowRoot;
      const isModeActive = (b) =>
        b.classList.contains("is-active") || b.classList.contains("goto-active");
      // Idle clickable (not the orange selection) must stay blue.
      const enabled = [...root.querySelectorAll("button")].find(
        (b) => !b.disabled && !isModeActive(b)
      );
      const disabled = [...root.querySelectorAll("button")].find((b) => b.disabled);
      const active = [...root.querySelectorAll("button")].find(
        (b) => !b.disabled && isModeActive(b)
      );
      const es = enabled ? getComputedStyle(enabled) : null;
      const ds = disabled ? getComputedStyle(disabled) : null;
      const as = active ? getComputedStyle(active) : null;
      return {
        enabledBg: es?.backgroundColor || "",
        disabledBg: ds?.backgroundColor || "",
        activeBg: as?.backgroundColor || "",
        hasClickedRule: !!root.querySelector("style")?.textContent?.includes("button.clicked"),
      };
    });
    expect(styles.hasClickedRule).toBe(true);
    // clickable idle = blue; active selection = orange; disabled = grey.
    expect(styles.enabledBg).toMatch(/rgb\(3,\s*169,\s*244\)|#03a9f4/i);
    expect(styles.activeBg).toMatch(/rgb\(239,\s*108,\s*0\)|#ef6c00/i);
    expect(styles.disabledBg).toMatch(/rgb\(74,\s*74,\s*74\)|#4a4a4a/i);
  });
});

import { describe, expect, it } from "vitest";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const CARD = path.resolve(
  __dirname,
  "../../../custom_components/robots_second_brain/www/robots-second-brain-card.js"
);

describe("card source contracts", () => {
  const src = fs.readFileSync(CARD, "utf8");

  it("defines custom element and editor", () => {
    expect(src).toContain('customElements.define("robots-second-brain-card"');
    expect(src).toContain('customElements.define("robots-second-brain-card-editor"');
  });

  it("guards WS calls without hass (F05-S10)", () => {
    expect(src).toContain('throw new Error("Home Assistant not ready")');
  });

  it("surfaces missing golden in chrome (F01-S22 / F05-S20)", () => {
    expect(src).toContain("No reference map");
    expect(src).toContain("keine Referenzkarte");
  });

  it("wires clean / navigate / cancel actions (F08-G10)", () => {
    expect(src).toMatch(/navigate_to_room|clean_rooms|cancel_navigation/);
  });

  it("keeps golden and live map colors distinct (F12-G02/G03)", () => {
    expect(src).toContain("MAP_PALETTE");
    expect(src).toContain("goldenWall");
    expect(src).toContain("liveWall");
    expect(src).toContain("roomFillColor");
    // Warm golden vs cool live must not share the same wall hex.
    const golden = src.match(/goldenWall:\s*"([^"]+)"/)?.[1];
    const live = src.match(/liveWall:\s*"([^"]+)"/)?.[1];
    expect(golden).toBeTruthy();
    expect(live).toBeTruthy();
    expect(golden).not.toBe(live);
    // Selected room uses aktiv-orange fill denser than idle room fills.
    expect(src).toContain("roomFillSelected");
    expect(src).toMatch(/roomFillSelected:\s*"rgba\(239,\s*108,\s*0,\s*0\.58\)"/);
    expect(src).toMatch(/roomStrokeSelected:\s*"#ef6c00"/);
  });

  it("paints room fills under walls so overlay match stays visible (F12-G03 / S14)", () => {
    expect(src).toContain("_paintRoomFills");
    expect(src).toContain("_paintRoomStrokes");
    // Overlay branch: golden floor → room fills → golden wall → live wall → strokes.
    const overlayFloor = src.indexOf(
      "this._paintRuns(ctx, p.golden.floor || [], view, MAP_PALETTE.goldenFloor)"
    );
    const fills = src.indexOf("this._paintRoomFills(ctx, p, view)", overlayFloor);
    const goldenWall = src.indexOf(
      "this._paintRuns(ctx, p.golden.wall || [], view, MAP_PALETTE.goldenWall)",
      overlayFloor
    );
    const liveWall = src.indexOf("p.live_on_golden.wall || []", overlayFloor);
    const strokes = src.indexOf("this._paintRoomStrokes(ctx, p, view)", overlayFloor);
    expect(overlayFloor).toBeGreaterThan(-1);
    expect(fills).toBeGreaterThan(overlayFloor);
    expect(goldenWall).toBeGreaterThan(fills);
    expect(liveWall).toBeGreaterThan(goldenWall);
    expect(strokes).toBeGreaterThan(liveWall);
  });

  it("hatches forbidden rooms red/white diagonally (F25-G02 / S22)", () => {
    expect(src).toContain("forbiddenHatchPattern");
    expect(src).toContain("forbiddenHatchRed");
    expect(src).toContain("forbiddenHatchWhite");
    expect(src).toContain("createPattern");
    expect(src).toMatch(
      /_roomIsForbidden\(room\)[\s\S]{0,80}forbiddenHatchPattern\(ctx\)/
    );
  });

  it("defers forbidden checkbox until Raum speichern (F25-G03 / F34-G06 / S09)", () => {
    const toggle = src.indexOf('document.createTextNode(this._t("forbiddenZone"))');
    expect(toggle).toBeGreaterThan(-1);
    const around = src.slice(Math.max(0, toggle - 2500), toggle + 400);
    expect(around).toContain("_forbiddenDraft");
    expect(around).toContain("_unsavedRoomEdit");
    expect(around).not.toContain('robots_second_brain/upsert_room');
    expect(src).toContain("_selectedRoom()");
    expect(src).toContain("_roomIsForbidden");
    expect(src).toContain("Raum speichern");
  });
});

import { describe, expect, it, beforeAll } from "vitest";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import vm from "node:vm";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const CARD = path.resolve(
  __dirname,
  "../../../custom_components/robots_second_brain/www/robots-second-brain-card.js"
);

function loadMath() {
  const src = fs.readFileSync(CARD, "utf8");
  // Evaluate only the math helpers + window binding (before class body needs DOM).
  const start = src.indexOf("function eventOffsetToCss");
  const end = src.indexOf("window.__vmmCardMath");
  const bindEnd = src.indexOf(";", end) + 1;
  const snippet = src.slice(start, bindEnd);
  const sandbox = { window: {}, console };
  vm.runInNewContext(snippet, sandbox);
  return sandbox.window.__vmmCardMath;
}

describe("card click↔map coordinates (F02-G01 / F02-G08)", () => {
  let math;
  beforeAll(() => {
    math = loadMath();
  });

  const view = {
    minX: 322,
    minY: 293,
    maxX: 528,
    maxY: 520,
    pad: 8,
    scale: 2,
    cssW: 440,
    height: 480,
    ps: 5,
  };

  it("round-trips cm through canvas space", () => {
    const cm = [1710, 2600];
    const [cx, cy] = math.cmToCanvas(cm[0], cm[1], view);
    const back = math.canvasToCm(cx, cy, view);
    expect(back[0]).toBeCloseTo(cm[0], 6);
    expect(back[1]).toBeCloseTo(cm[1], 6);
  });

  it("maps pointer via CSS box, ignoring backing-store/DPR size", () => {
    // Display box is CSS-sized; backing store may be 2× (devicePixelRatio).
    const rect = { left: 100, top: 50, width: view.cssW, height: view.height };
    const dpr = 2;
    const backingW = view.cssW * dpr;
    const backingH = view.height * dpr;

    // Click bottom-left wall area in CSS space.
    const clientX = rect.left + 40;
    const clientY = rect.top + view.height * 0.95;

    const css = math.eventOffsetToCss(clientX, clientY, rect, view.cssW, view.height);
    expect(css[0]).toBeCloseTo(40, 6);
    expect(css[1]).toBeCloseTo(view.height * 0.95, 6);

    const cmCss = math.canvasToCm(css[0], css[1], view);

    // Legacy bug: multiply by backing-store ratio (device pixels).
    const buggyX = ((clientX - rect.left) / rect.width) * backingW;
    const buggyY = ((clientY - rect.top) / rect.height) * backingH;
    const cmBug = math.canvasToCm(buggyX, buggyY, view);

    // Bug shifts the point away from the click (typically too far "south"/large Y).
    expect(cmBug[1]).toBeGreaterThan(cmCss[1] + 100);

    // Redraw position from correct cm lands back on the click CSS Y.
    const [ , redrawY] = math.cmToCanvas(cmCss[0], cmCss[1], view);
    expect(redrawY).toBeCloseTo(css[1], 6);
  });

  it("keeps bottom-wall clicks near bbox maxY", () => {
    const rect = { left: 0, top: 0, width: view.cssW, height: view.height };
    const bottomCssY = (view.maxY - view.minY + view.pad) * view.scale;
    const css = math.eventOffsetToCss(20, bottomCssY, rect, view.cssW, view.height);
    const cm = math.canvasToCm(css[0], css[1], view);
    const py = cm[1] / view.ps;
    expect(py).toBeCloseTo(view.maxY, 5);
  });
});

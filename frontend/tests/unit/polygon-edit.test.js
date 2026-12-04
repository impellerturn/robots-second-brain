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
  const start = src.indexOf("function eventOffsetToCss");
  const end = src.indexOf("window.__vmmCardMath");
  const bindEnd = src.indexOf(";", end) + 1;
  const sandbox = { window: {}, console };
  vm.runInNewContext(src.slice(start, bindEnd), sandbox);
  return sandbox.window.__vmmCardMath;
}

const SQUARE = [
  [0, 0],
  [10, 0],
  [10, 10],
  [0, 10],
];

describe("polygon vertex edit (F20)", () => {
  let math;
  beforeAll(() => {
    math = loadMath();
  });

  it("selects the nearest vertex inside the grab distance", () => {
    const hit = math.nearestPolygonHit(SQUARE, 0.2, 0.1, 1);
    expect(hit.kind).toBe("vertex");
    expect(hit.index).toBe(0);
  });

  it("offers an insert on the nearest edge", () => {
    const hit = math.nearestPolygonHit(SQUARE, 5, 0.2, 1);
    expect(hit.kind).toBe("edge");
    expect(hit.insertAt).toBe(1);
    expect(hit.y).toBeCloseTo(0, 5);
  });

  it("ignores a click in the middle of the room", () => {
    expect(math.nearestPolygonHit(SQUARE, 5, 5, 1)).toBeNull();
  });

  it("refuses to delete below three points", () => {
    expect(math.removePolygonVertex(SQUARE.slice(0, 3), 0)).toBeNull();
    expect(math.removePolygonVertex(SQUARE, -1)).toBeNull();
    expect(math.removePolygonVertex(SQUARE, 4)).toBeNull();
  });

  it("removes the chosen vertex and keeps the others", () => {
    const next = math.removePolygonVertex(SQUARE, 1);
    expect(next).toEqual([
      [0, 0],
      [10, 10],
      [0, 10],
    ]);
    expect(SQUARE).toHaveLength(4);
  });
});

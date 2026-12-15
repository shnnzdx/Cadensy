import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

test("circular timeline keeps time, activity, and drag previews as distinct objects", async () => {
  const [canvas, styles, gesture] = await Promise.all([
    readFile(new URL("../../trip/src/final/plan-feature/ItineraryCanvas.jsx", import.meta.url), "utf8"),
    readFile(new URL("../../trip/src/final/plan-feature/itinerary-canvas.css", import.meta.url), "utf8"),
    readFile(new URL("../../trip/src/final/plan-feature/useItineraryCanvas.js", import.meta.url), "utf8"),
  ]);

  assert.match(canvas, /className="timeEditButton timeNodeStart"/);
  assert.match(canvas, /className="activityStartTime(?: independentTimeInput)?"/);
  assert.match(canvas, /className="timeNodeEnd"/);
  assert.match(canvas, /className="canvasActivityIndex"/);
  assert.match(canvas, /<details className="canvasDetails">/);
  assert.match(canvas, /className="dragPreviewTimeNode"/);
  assert.match(canvas, /className="dragPreviewActivityCard"/);
  assert.match(canvas, /className="dragPreviewCardActions"/);
  assert.match(canvas, /<details className="canvasDetails">[\s\S]*<div className="canvasFacts">/);
  assert.doesNotMatch(canvas, /canvasTimelineNode/);

  assert.match(styles, /\.timeBlock\{[\s\S]*border-radius:50%/);
  assert.doesNotMatch(styles, /\.canvasTimelineNode\{/);
  assert.doesNotMatch(styles, /\.activityStartTime\{[\s\S]*opacity:0/);
  assert.match(styles, /\.activityStartTime:focus-visible\{[\s\S]*outline:2px/);
  assert.match(styles, /\.independentTimeCard\.isSource\.is-time \.timeBlock[\s\S]*opacity:\.42/);
  assert.match(styles, /\.dragOverlay\.is-time[\s\S]*background:transparent/);
  assert.match(styles, /\.dragPreviewActivityCard[\s\S]*box-shadow/);
  assert.match(styles, /\.canvasActivity\.drop-swap[\s\S]*box-shadow/);
  assert.match(styles, /@media \(max-width:720px\)[\s\S]*\.timeBlock\{[\s\S]*border-radius:50%/);

  assert.match(gesture, /const interactive = event\.target\.closest\?\.\('input, textarea, select, summary, a, button'\)/);
});

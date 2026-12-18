import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import test from 'node:test';

test('timeline keeps independent cards aligned and previews separate', async () => {
  const [canvas, styles] = await Promise.all([
    readFile(new URL('../../trip/src/final/plan-feature/ItineraryCanvas.jsx', import.meta.url), 'utf8'),
    readFile(new URL('../../trip/src/final/plan-feature/itinerary-canvas.css', import.meta.url), 'utf8'),
  ]);
  assert.match(canvas, /className="timeEditButton timeNodeStart"/);
  assert.match(canvas, /className="activityStartTime(?: independentTimeInput)?"/);
  assert.match(canvas, /className="timeNodeEnd"/);
  assert.match(canvas, /className="timeCardLane"/);
  assert.match(canvas, /className="activityCardLane"/);
  assert.match(canvas, /<details className="canvasDetails">[\s\S]*?<div className="canvasFacts">/);
  assert.match(canvas, /className="dragPreviewTimeNode"/);
  assert.match(canvas, /className="dragPreviewActivityCard"/);
  assert.match(canvas, /className="dragPreviewCardActions"/);
  assert.doesNotMatch(canvas, /canvasTimelineNode/);
  assert.match(styles, /\.timeCardLane,\.activityCardLane\{display:contents\}/);
  assert.match(styles, /\.timeBlock\{[^}]*border-radius:8px/);
  assert.match(styles, /\.canvasActivityBody\{[^}]*overflow-wrap:anywhere/);
  assert.match(styles, /@media \(max-width:720px\)[\s\S]*?\.canvasStop\{grid-column:1/);
  assert.match(styles, /\.dragPreviewActivityCard\{[^}]*box-shadow/);
  assert.match(styles, /\.canvasActivity\.drop-swap[\s\S]*?box-shadow/);
});

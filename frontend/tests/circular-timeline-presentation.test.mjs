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
  assert.doesNotMatch(canvas, /timeNodeEnd|endTimeFor/);
  assert.match(canvas, /className="timeCardLane"/);
  assert.match(canvas, /className="activityCardLane"/);
  assert.match(canvas, /<details className="canvasDetails">[\s\S]*?<div className="canvasFacts">/);
  assert.match(canvas, /nativeSetDragImage\(card\.dataset\.cwCardType === 'time' \? card\.querySelector\('\.timeBlock'\)/);
  assert.match(canvas, /className="dragPreviewActivityCard"/);
  assert.match(canvas, /className="dragPreviewCardActions"/);
  assert.doesNotMatch(canvas, /canvasTimelineNode/);
  assert.match(styles, /\.timeCardLane,\.activityCardLane\{display:contents\}/);
  assert.match(styles, /\.timeBlock\{[^}]*min-height:44px[^}]*border-radius:8px/);
  assert.match(styles, /grid-template-columns: 96px minmax\(0, 1fr\)/);
  assert.match(styles, /\.canvasTitleLine\{[^}]*justify-content:flex-start/);
  assert.match(styles, /\.canvasActivityBody\{[^}]*overflow-wrap:anywhere/);
  assert.match(styles, /@media \(max-width:720px\)[\s\S]*?\.canvasStop\{grid-column:1/);
  assert.match(styles, /\.dragPreviewActivityCard\{[^}]*box-shadow/);
  assert.match(styles, /\.canvasActivity\.drop-swap[\s\S]*?box-shadow/);
});

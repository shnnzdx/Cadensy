import assert from "node:assert/strict";
import { mkdir } from "node:fs/promises";
import path from "node:path";
import test from "node:test";
import { chromium } from "playwright";

const baseUrl = process.env.CADENSY_PUBLIC_E2E_BASE_URL;
const artifactDir = process.env.CADENSY_PUBLIC_E2E_ARTIFACT_DIR;

test("public Create a trip controls enter the supported workspace create route", { skip: !baseUrl }, async () => {
  if (artifactDir) await mkdir(artifactDir, { recursive: true });
  const browser = await chromium.launch({ headless: true });
  try {
    const page = await browser.newPage({ viewport: { width: 1440, height: 980 } });
    await page.goto(baseUrl, { waitUntil: "networkidle" });
    const createLinks = page.getByRole("link", { name: /create a trip/i });
    assert.ok(await createLinks.count() > 0, "landing page must expose Create a trip");
    const hrefs = await createLinks.evaluateAll(links => links.map(link => link.getAttribute("href")));
    assert.ok(hrefs.every(href => href === "/signup?next=%2Ftrip-app%2Findex.html%23%2Fcreate"));
    if (artifactDir) await page.screenshot({ path: path.join(artifactDir, "public-acquisition-desktop.png"), fullPage: true });

    await page.setViewportSize({ width: 390, height: 844 });
    await page.reload({ waitUntil: "networkidle" });
    if (artifactDir) await page.screenshot({ path: path.join(artifactDir, "public-acquisition-mobile.png"), fullPage: true });

    const signedIn = await browser.newPage({ viewport: { width: 1440, height: 980 } });
    await signedIn.goto(baseUrl, { waitUntil: "networkidle" });
    await signedIn.evaluate(() => window.localStorage.setItem("tripsync:authToken", "browser-fixture-token"));
    await signedIn.reload({ waitUntil: "networkidle" });
    const signedInHrefs = await signedIn.getByRole("link", { name: /create a trip/i }).evaluateAll(links => links.map(link => link.getAttribute("href")));
    assert.ok(signedInHrefs.every(href => href === "/trip-app/index.html#/create"));
  } finally {
    await browser.close();
  }
});

import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

import { isSafeInternalReturnPath } from "../../shared/trip-navigation-policy/invite-auth-return.js";
import { serializeWorkspaceRoute } from "../../shared/trip-navigation-route/index.js";
import { buildTripPreviewFrameSrc } from "../../shared/tripsync-preview-contract.js";

const publicCtaSources = [
  "../app/CreateTripLink.tsx",
  "../app/FeatureStory.tsx",
  "../app/Header.tsx",
  "../app/HeroStory.tsx",
  "../app/faq/page.tsx",
  "../app/how-it-works/page.tsx",
  "../app/not-found.tsx",
  "../app/page.tsx",
  "../app/privacy/page.tsx",
  "../app/SiteHeader.tsx",
  "../app/site-shell.tsx",
];

test("public Create a trip uses the canonical workspace create route after authentication", async () => {
  const workspaceCreatePath = serializeWorkspaceRoute({ kind: "create-trip" });
  const workspaceCreateHref = buildTripPreviewFrameSrc(workspaceCreatePath);

  assert.equal(workspaceCreatePath, "/create");
  assert.equal(workspaceCreateHref, "/trip-app/index.html#/create");
  assert.equal(isSafeInternalReturnPath(workspaceCreateHref), workspaceCreateHref);

  const sources = await Promise.all(
    publicCtaSources.map((source) => readFile(new URL(source, import.meta.url), "utf8")),
  );
  for (const source of sources) {
    assert.doesNotMatch(source, /\/trips\/new/);
  }

  const createTripLink = sources[0];
  assert.match(createTripLink, /serializeWorkspaceRoute\(\{ kind: "create-trip" \}\)/);
  assert.match(createTripLink, /buildTripPreviewFrameSrc\(workspaceCreatePath\)/);
  assert.match(createTripLink, /signedInHref=\{workspaceCreateHref\}/);
});

import assert from "node:assert/strict";
import test from "node:test";

import {
  requestInviteWithTokenFallback,
  resetInviteTokenTransport,
  shouldFallbackInviteTokenTransport,
} from "../../trip/src/final/inviteTokenTransport.js";

test("invite token transport sends the body route first and keeps the token out of the URL", async () => {
  resetInviteTokenTransport();
  const token = "secret-token";
  const urls = [];
  const result = await requestInviteWithTokenFallback({
    token,
    bodyRequest: (value) => {
      const url = "/api/invites/preview";
      urls.push(url);
      assert.equal(url.includes(value), false);
      return { ok: true, presented: value };
    },
    pathRequest: (value) => {
      urls.push(`/api/invites/${value}`);
      return { path: true };
    },
  });
  assert.deepEqual(result, { ok: true, presented: token });
  assert.deepEqual(urls, ["/api/invites/preview"]);
  assert.equal(urls.some((url) => url.includes(token)), false);

  const missing = Object.assign(new Error("Not Found"), { status: 404 });
  resetInviteTokenTransport();
  const fallbackUrls = [];
  const fallback = await requestInviteWithTokenFallback({
    token,
    bodyRequest: (value) => {
      const url = "/api/invites/join";
      fallbackUrls.push(url);
      assert.equal(url.includes(value), false);
      throw missing;
    },
    pathRequest: (value) => {
      fallbackUrls.push(`/api/invites/${value}/join`);
      return { fallback: true };
    },
  });
  assert.deepEqual(fallback, { fallback: true });
  assert.deepEqual(fallbackUrls, ["/api/invites/join", `/api/invites/${token}/join`]);

  const stickyUrls = [];
  await requestInviteWithTokenFallback({
    token,
    bodyRequest: () => {
      stickyUrls.push("/api/invites/join");
      return { body: true };
    },
    pathRequest: (value) => {
      stickyUrls.push(`/api/invites/${value}/join`);
      return { sticky: true };
    },
  });
  assert.deepEqual(stickyUrls, [`/api/invites/${token}/join`]);
  resetInviteTokenTransport();
});

test("invite token transport does not fall back on known invite results", async () => {
  resetInviteTokenTransport();
  for (const [status, message] of [
    [404, "invite_invalid"],
    [404, "Invite not found"],
    [410, "invite_expired"],
    [410, "invite_revoked"],
    [410, "invite_closed"],
    [401, "Login required"],
    [403, "invite_join_forbidden"],
    [409, "membership_change_pending_decision"],
    [422, "token is required"],
  ]) {
    const error = Object.assign(new Error(message), { status });
    assert.equal(shouldFallbackInviteTokenTransport(error), false);
    await assert.rejects(
      () => requestInviteWithTokenFallback({
        token: "secret-token",
        bodyRequest: () => { throw error; },
        pathRequest: () => ({ used: true }),
      }),
      (caught) => caught === error,
    );
  }
  const method = Object.assign(new Error("Method Not Allowed"), { status: 405 });
  assert.equal(shouldFallbackInviteTokenTransport(method), true);
  resetInviteTokenTransport();
});

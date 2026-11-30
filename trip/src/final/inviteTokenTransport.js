/**
 * New clients send the invite token in the JSON body and X-Invite-Token.
 * The path form is only a fallback for an old backend that has no body
 * route: 405, or 404 whose detail is not a known invite error. That
 * fallback is once per page load and is never the first attempt.
 *
 * A known invalid, expired, revoked, or closed invite, and 410, 401, 403,
 * 409, or 422, are not retried on the path.
 */

const KNOWN_INVITE_DETAILS = new Set([
  "invite_invalid",
  "invite_revoked",
  "invite_expired",
  "invite_closed",
  "Invite not found",
])

let pathTransportEnabled = false

export function resetInviteTokenTransport() {
  pathTransportEnabled = false
}

export function inviteTokenTransportUsesPath() {
  return pathTransportEnabled
}

export function shouldFallbackInviteTokenTransport(error) {
  if (pathTransportEnabled || !error) return false
  if (error.status === 405) return true
  if (error.status === 404 && !KNOWN_INVITE_DETAILS.has(error.message)) return true
  return false
}

export async function requestInviteWithTokenFallback({ pathRequest, bodyRequest, token }) {
  if (pathTransportEnabled) return pathRequest(token)
  try {
    return await bodyRequest(token)
  } catch (error) {
    if (!shouldFallbackInviteTokenTransport(error)) throw error
    pathTransportEnabled = true
    return pathRequest(token)
  }
}

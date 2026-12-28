import { resolveApiUrl } from "../api";

const STORAGE_KEY = "safeguard_active_journey_session";

async function parseJson(res) {
  const data = await res.json().catch(() => {
    throw new Error(`Expected JSON response from Safe Journey API (HTTP ${res.status}).`);
  });
  if (!res.ok) {
    const err = new Error(data.message || `Journey request failed (${res.status}).`);
    err.status = res.status;
    throw err;
  }
  return data;
}

function journeyHeaders(ownerToken, json = true) {
  const headers = {};
  if (json) headers["Content-Type"] = "application/json";
  if (ownerToken) headers["X-Journey-Token"] = ownerToken;
  return headers;
}

/** Store only the current tab's active journey session in sessionStorage (never localStorage). */
export function saveJourneySession(session) {
  try {
    sessionStorage.setItem(STORAGE_KEY, JSON.stringify(session));
  } catch {}
}

export function loadJourneySession() {
  try {
    const raw = sessionStorage.getItem(STORAGE_KEY);
    return raw ? JSON.parse(raw) : null;
  } catch {
    return null;
  }
}

export function clearJourneySession() {
  try {
    sessionStorage.removeItem(STORAGE_KEY);
  } catch {}
}

export async function createJourney(payload) {
  const res = await fetch(resolveApiUrl("/api/journeys"), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  return parseJson(res);
}

export async function fetchJourneyState(journeyId, ownerToken) {
  const res = await fetch(resolveApiUrl(`/api/journeys/${encodeURIComponent(journeyId)}`), {
    headers: journeyHeaders(ownerToken, false),
    cache: "no-store",
  });
  return parseJson(res);
}

export async function postJourneyLocation(journeyId, ownerToken, location) {
  const res = await fetch(resolveApiUrl(`/api/journeys/${encodeURIComponent(journeyId)}/location`), {
    method: "POST",
    headers: journeyHeaders(ownerToken),
    body: JSON.stringify(location),
  });
  return parseJson(res);
}

export async function fetchJourneyRisk(journeyId, ownerToken) {
  const res = await fetch(resolveApiUrl(`/api/journeys/${encodeURIComponent(journeyId)}/risk`), {
    headers: journeyHeaders(ownerToken, false),
    cache: "no-store",
  });
  return parseJson(res);
}

export async function submitJourneyCheckIn(journeyId, ownerToken, response, note = "") {
  const res = await fetch(resolveApiUrl(`/api/journeys/${encodeURIComponent(journeyId)}/check-in`), {
    method: "POST",
    headers: journeyHeaders(ownerToken),
    body: JSON.stringify({ response, note: note || undefined }),
  });
  return parseJson(res);
}

export async function triggerJourneySOS(journeyId, ownerToken, payload) {
  const res = await fetch(resolveApiUrl(`/api/journeys/${encodeURIComponent(journeyId)}/sos`), {
    method: "POST",
    headers: journeyHeaders(ownerToken),
    body: JSON.stringify(payload),
  });
  return parseJson(res);
}

export async function completeJourney(journeyId, ownerToken, reason = "arrived") {
  const res = await fetch(resolveApiUrl(`/api/journeys/${encodeURIComponent(journeyId)}/complete`), {
    method: "POST",
    headers: journeyHeaders(ownerToken),
    body: JSON.stringify({ reason }),
  });
  return parseJson(res);
}

export async function cancelJourney(journeyId, ownerToken) {
  const res = await fetch(resolveApiUrl(`/api/journeys/${encodeURIComponent(journeyId)}/cancel`), {
    method: "POST",
    headers: journeyHeaders(ownerToken, false),
  });
  return parseJson(res);
}

export async function revokeJourneyContact(journeyId, ownerToken, contactId) {
  const res = await fetch(
    resolveApiUrl(`/api/journeys/${encodeURIComponent(journeyId)}/contacts/${encodeURIComponent(contactId)}/revoke`),
    {
      method: "POST",
      headers: journeyHeaders(ownerToken, false),
    }
  );
  return parseJson(res);
}

export async function simulateJourneyScenario(journeyId, ownerToken, scenario) {
  const res = await fetch(resolveApiUrl(`/api/journeys/${encodeURIComponent(journeyId)}/simulate`), {
    method: "POST",
    headers: journeyHeaders(ownerToken),
    body: JSON.stringify({ scenario }),
  });
  return parseJson(res);
}

export async function fetchSharedJourney(sharingToken) {
  const res = await fetch(resolveApiUrl(`/api/shared/journeys/${encodeURIComponent(sharingToken)}`), {
    cache: "no-store",
  });
  return parseJson(res);
}

const RAW_BASE =
  import.meta.env.PROD && import.meta.env.VITE_API_BASE
    ? import.meta.env.VITE_API_BASE.replace(/\/$/, "")
    : "";
const backend = /^https?:\/\/(localhost|127\.0\.0\.1)(:|\/|$)/i.test(RAW_BASE) ? "" : RAW_BASE;
const API_BASE = backend ? (backend.endsWith("/api") ? backend : `${backend}/api`) : "/api";

async function parseJsonResponse(res) {
  const data = await res.json().catch(() => {
    throw new Error(`Expected a JSON response from the SafeGuard API (HTTP ${res.status}). Check the backend URL.`);
  });
  if (!res.ok) {
    const err = new Error(data.message || `Request failed (${res.status})`);
    err.status = res.status;
    err.errors = data.errors || [];
    throw err;
  }
  return data;
}

export async function fetchPresets() {
  const res = await fetch(`${API_BASE}/places/presets`);
  return parseJsonResponse(res);
}

export async function searchPlaces(query, remote = false) {
  const q = encodeURIComponent(query || "");
  const res = await fetch(`${API_BASE}/places/search?q=${q}&limit=6&remote=${remote ? 1 : 0}`);
  return parseJsonResponse(res);
}

export async function calculateRoutes({ origin, destination, preferredRanking = "safest", nightMode = true }) {
  const res = await fetch(`${API_BASE}/routes/calculate`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      origin: { latitude: origin.latitude, longitude: origin.longitude },
      destination: { latitude: destination.latitude, longitude: destination.longitude },
      profile: "walking",
      alternatives: true,
      preferred_ranking: preferredRanking,
      night_mode: nightMode,
    }),
  });
  const data = await parseJsonResponse(res);
  if (data.query?.profile !== "walking" || data.query.is_demo !== false) {
    throw new Error("A live pedestrian route is required.");
  }
  return data;
}

export async function compareExactRoutes({ routes, preferredRanking = "safest", nightMode = true }) {
  const res = await fetch(`${API_BASE}/routes/compare`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ routes, preferred_ranking: preferredRanking, night_mode: nightMode }),
  });
  return parseJsonResponse(res);
}

export async function fetchReports(status = "all") {
  const res = await fetch(`${API_BASE}/reports?status=${encodeURIComponent(status)}`);
  return parseJsonResponse(res);
}

export async function fetchModeratorReports(key) {
  const res = await fetch(`${API_BASE}/admin/reports`, {
    headers: key ? { "X-Admin-Key": key } : {},
    cache: "no-store",
  });
  return parseJsonResponse(res);
}

export async function fetchReportSummary(key) {
  const res = await fetch(`${API_BASE}/admin/reports/summary`, {
    headers: key ? { "X-Admin-Key": key } : {},
    cache: "no-store",
  });
  return parseJsonResponse(res);
}

export async function checkAdminAccess(adminKey = "") {
  const headers = {};
  if (adminKey.trim()) headers["X-Admin-Key"] = adminKey.trim();
  const res = await fetch(`${API_BASE}/admin/check`, { headers });
  return parseJsonResponse(res);
}

export async function submitReport({
  category,
  description,
  latitude,
  longitude,
  severity = 2,
  image_data = null,
  reporter = null,
  clerkUserId = null,
}) {
  const headers = { "Content-Type": "application/json" };
  if (clerkUserId) headers["X-Clerk-User-Id"] = clerkUserId;

  const body = { category, description, latitude, longitude, severity };
  if (image_data) body.image_data = image_data;
  if (reporter) body.reporter = reporter;

  const res = await fetch(`${API_BASE}/reports`, {
    method: "POST",
    headers,
    body: JSON.stringify(body),
  });
  return parseJsonResponse(res);
}

export async function reviewReport({ reportId, status, category, severity, adminKey = "" }) {
  const headers = { "Content-Type": "application/json" };
  if (adminKey.trim()) headers["X-Admin-Key"] = adminKey.trim();
  const res = await fetch(`${API_BASE}/reports/${encodeURIComponent(reportId)}/review`, {
    method: "PATCH",
    headers,
    body: JSON.stringify({ status, category, severity }),
  });
  return parseJsonResponse(res);
}

// ── Rewards & Leaderboard ───────────────────────────────────────────────────

export async function fetchLeaderboard(limit = 20) {
  const res = await fetch(`${API_BASE}/leaderboard?limit=${limit}`);
  return parseJsonResponse(res);
}

export async function fetchMyRewards(clerkUserId) {
  if (!clerkUserId) return null;
  const res = await fetch(`${API_BASE}/rewards/me`, {
    headers: { "X-Clerk-User-Id": clerkUserId },
  });
  return parseJsonResponse(res);
}

export async function claimCoupon(clerkUserId) {
  const res = await fetch(`${API_BASE}/rewards/claim-coupon`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "X-Clerk-User-Id": clerkUserId,
    },
    body: JSON.stringify({}),
  });
  return parseJsonResponse(res);
}

export async function syncUser({ clerkUserId, displayName, email, avatarUrl }) {
  if (!clerkUserId) return null;
  const res = await fetch(`${API_BASE}/users/sync`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      clerk_user_id: clerkUserId,
      display_name: displayName || "SafeGuard User",
      email: email || "",
      avatar_url: avatarUrl || "",
    }),
  });
  return parseJsonResponse(res);
}

export function getEventsUrl() {
  return `${API_BASE}/events`;
}

const RAW_BASE =
  import.meta.env.PROD && import.meta.env.VITE_API_BASE
    ? import.meta.env.VITE_API_BASE.replace(/\/$/, "")
    : "";
const API_BASE = RAW_BASE ? (RAW_BASE.endsWith("/api") ? RAW_BASE : `${RAW_BASE}/api`) : "/api";
const API_ORIGIN = RAW_BASE ? RAW_BASE.replace(/\/api$/, "") : "";

/** Resolve a backend-relative `/api/...` path against the configured API origin. */
export function resolveApiUrl(path) {
  if (!path || typeof path !== "string") return "";
  if (!path.startsWith("/")) return path;
  return `${API_ORIGIN}${path}`;
}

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

export async function searchPlaces(query, { signal } = {}) {
  const q = encodeURIComponent(query || "");
  const res = await fetch(`${API_BASE}/places/search?q=${q}&limit=6`, { signal });
  return parseJsonResponse(res);
}

let lastWarmMs = 0;

/** Fire a lightweight non-blocking health ping (max once per 60 s) to wake cold hosts early. */
export function warmBackend() {
  const now = Date.now();
  if (now - lastWarmMs < 60_000) return;
  lastWarmMs = now;
  fetch(`${API_BASE}/health`, { method: "GET", cache: "no-store" }).catch(() => {});
}

export async function calculateRoutes({
  origin,
  destination,
  preferredRanking = "safest",
  nightMode = true,
  weights = null,
  signal,
}) {
  const payload = {
    origin: { latitude: origin.latitude, longitude: origin.longitude },
    destination: { latitude: destination.latitude, longitude: destination.longitude },
    profile: "walking",
    alternatives: true,
    preferred_ranking: preferredRanking,
    night_mode: nightMode,
  };
  if (weights) payload.weights = weights;

  const res = await fetch(`${API_BASE}/routes/calculate`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
    signal,
  });
  const data = await parseJsonResponse(res);
  if (data.query?.profile !== "walking" || data.query.is_demo !== false) {
    throw new Error("A live pedestrian route is required.");
  }
  return data;
}

export async function compareExactRoutes({
  routes,
  preferredRanking = "safest",
  nightMode = true,
  weights = null,
  signal,
}) {
  const payload = { routes, preferred_ranking: preferredRanking, night_mode: nightMode };
  if (weights) payload.weights = weights;
  const res = await fetch(`${API_BASE}/routes/compare`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
    signal,
  });
  return parseJsonResponse(res);
}

export async function fetchReports(status = "all", { authToken = null } = {}) {
  const headers = {};
  if (authToken) headers.Authorization = `Bearer ${authToken}`;
  const res = await fetch(`${API_BASE}/reports?status=${encodeURIComponent(status)}`, { headers });
  return parseJsonResponse(res);
}

export async function fetchPublicSummary() {
  const res = await fetch(`${API_BASE}/reports/summary`);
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

export async function submitReport(
  {
    category,
    description,
    latitude,
    longitude,
    severity = 2,
    image_data = null,
  },
  { authToken = null } = {}
) {
  const body = { category, description, latitude, longitude, severity };
  if (image_data) body.image_data = image_data;
  const headers = { "Content-Type": "application/json" };
  if (authToken) headers.Authorization = `Bearer ${authToken}`;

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

export function getEventsUrl() {
  return `${API_BASE}/events`;
}

export async function voteOnReport(reportId, vote, { authToken = null } = {}) {
  const headers = { "Content-Type": "application/json" };
  if (authToken) headers.Authorization = `Bearer ${authToken}`;
  const res = await fetch(`${API_BASE}/reports/${encodeURIComponent(reportId)}/vote`, {
    method: "POST",
    headers,
    body: JSON.stringify({ vote }),
  });
  return parseJsonResponse(res);
}

export async function classifyReportText(description, { signal } = {}) {
  const res = await fetch(`${API_BASE}/reports/classify`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ description }),
    signal,
  });
  return parseJsonResponse(res);
}

export async function fetchCityCrimeStats({ sortBy = "total_crime_rate_2024", order = "desc" } = {}) {
  const params = new URLSearchParams({ sort_by: sortBy, order });
  const res = await fetch(`${API_BASE}/crime-stats/cities?${params.toString()}`);
  return parseJsonResponse(res);
}

export async function fetchStateCrimeStats({ ut = null, sortBy = "total_crime_rate_2024", order = "desc" } = {}) {
  const params = new URLSearchParams({ sort_by: sortBy, order });
  if (ut !== null) params.set("ut", String(ut));
  const res = await fetch(`${API_BASE}/crime-stats/states?${params.toString()}`);
  return parseJsonResponse(res);
}

export async function fetchNearestCrimeContext(lat, lon, maxKm = 60) {
  const params = new URLSearchParams({ lat: String(lat), lon: String(lon), max_km: String(maxKm) });
  const res = await fetch(`${API_BASE}/crime-stats/nearest?${params.toString()}`);
  return parseJsonResponse(res);
}

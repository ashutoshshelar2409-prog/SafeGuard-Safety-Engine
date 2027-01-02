import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import L from "leaflet";
import {
  AlertTriangle,
  ArrowLeft,
  Check,
  Copy,
  KeyRound,
  Lock,
  LogOut,
  RefreshCw,
  RotateCcw,
  Search,
  ShieldCheck,
  Sparkles,
  UserCheck,
  XCircle,
} from "lucide-react";
import {
  checkAdminAccess,
  fetchModeratorReports,
  fetchReportSummary,
  resolveApiUrl,
  reviewReport,
} from "../api";
import { STREET_TILES, popup } from "../mapPresentation";
import { formatRelativeAge } from "../safetyColors";
import {
  Button,
  ConfirmDialog,
  EmptyState,
  ErrorState,
  LoadingState,
} from "./ui/Primitives";

const STATUS_TABS = [
  { id: "pending", label: "Pending" },
  { id: "verified", label: "Verified" },
  { id: "duplicate", label: "Duplicate" },
  { id: "rejected", label: "Dismissed" },
  { id: "all", label: "All" },
];

const CATEGORY_OPTIONS = [
  { value: "poor_lighting", label: "Poor lighting" },
  { value: "road_hazard", label: "Road hazard" },
  { value: "harassment", label: "Harassment" },
  { value: "suspicious_activity", label: "Suspicious activity" },
  { value: "infrastructure_problem", label: "Infrastructure" },
  { value: "other", label: "Other" },
];

const CATEGORY_LABEL_MAP = Object.fromEntries(CATEGORY_OPTIONS.map((c) => [c.value, c.label]));

function formatTime(isoString) {
  if (!isoString) return "Time unknown";
  const d = new Date(isoString);
  if (Number.isNaN(d.getTime())) return isoString;
  return d.toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    hour: "numeric",
    minute: "2-digit",
  });
}

function EvidencePhoto({ url, adminKey }) {
  const [photo, setPhoto] = useState("");
  const [error, setError] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    let objectUrl;
    setPhoto("");
    setError(false);

    async function load() {
      try {
        if (!/^\/api\/uploads\/rep_[a-zA-Z0-9]+\.(jpg|png|webp)$/.test(url)) {
          throw new Error("Invalid upload path");
        }
        const response = await fetch(resolveApiUrl(url), {
          headers: adminKey ? { "X-Admin-Key": adminKey } : {},
          cache: "no-store",
          redirect: "error",
          signal: controller.signal,
        });
        if (!response.ok) throw new Error("Fetch failed");
        const blob = await response.blob();
        if (!controller.signal.aborted) {
          objectUrl = URL.createObjectURL(blob);
          setPhoto(objectUrl);
        }
      } catch {
        if (!controller.signal.aborted) setError(true);
      }
    }
    load();
    return () => {
      controller.abort();
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [url, adminKey]);

  if (error) {
    return (
      <p className="hint" role="status">
        Evidence photo could not be loaded.
      </p>
    );
  }
  return photo ? (
    <img
      src={photo}
      alt="Moderator-only evidence attached to this report"
      className="admin-evidence-img"
    />
  ) : null;
}

function AdminMapPreview({ reports, selectedReportId, onSelectReport, theme }) {
  const containerRef = useRef(null);
  const mapRef = useRef(null);
  const layerRef = useRef(null);
  const onSelectRef = useRef(onSelectReport);

  useEffect(() => {
    onSelectRef.current = onSelectReport;
  }, [onSelectReport]);

  useEffect(() => {
    if (!containerRef.current || mapRef.current) return undefined;
    const map = L.map(containerRef.current, {
      center: [12.974, 77.597],
      zoom: 13,
      zoomControl: false,
    });
    L.control.zoom({ position: "bottomright" }).addTo(map);
    L.tileLayer(STREET_TILES, {
      attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
      maxZoom: 19,
    }).addTo(map);
    const layer = L.layerGroup().addTo(map);
    mapRef.current = map;
    layerRef.current = layer;

    let observer;
    if (typeof ResizeObserver !== "undefined") {
      observer = new ResizeObserver(() => map.invalidateSize({ animate: false }));
      observer.observe(containerRef.current);
    }

    return () => {
      observer?.disconnect();
      map.remove();
      mapRef.current = null;
    };
  }, []);

  useEffect(() => {
    const map = mapRef.current;
    const layer = layerRef.current;
    if (!map || !layer) return;

    layer.clearLayers();
    const bounds = [];
    let selectedCoords = null;

    reports.forEach((rep) => {
      if (rep.latitude == null || rep.longitude == null) return;
      const ll = [rep.latitude, rep.longitude];
      bounds.push(ll);

      const isSelected = rep.report_id === selectedReportId;
      if (isSelected) selectedCoords = ll;

      const colorMap = {
        pending: "#a34d00",
        verified: "#157347",
        rejected: "#4f626e",
        duplicate: "#b42318",
      };
      const fillColor = colorMap[rep.review_status] || "#a34d00";

      const marker = L.circleMarker(ll, {
        radius: isSelected ? 10 : 6,
        color: isSelected ? "#0d7377" : "#ffffff",
        weight: isSelected ? 3 : 1.5,
        fillColor,
        fillOpacity: isSelected ? 1 : 0.88,
      })
        .bindPopup(popup(rep.category_label || rep.category, rep.description))
        .addTo(layer);

      marker.on("click", () => {
        if (onSelectRef.current) onSelectRef.current(rep.report_id);
      });
    });

    if (selectedCoords) {
      map.setView(selectedCoords, Math.max(map.getZoom(), 15), { animate: true });
    } else if (bounds.length >= 1) {
      map.fitBounds(bounds, { padding: [36, 36], maxZoom: 14 });
    }
  }, [reports, selectedReportId]);

  return (
    <div
      ref={containerRef}
      className="admin-map-canvas"
      data-map-theme={theme}
      aria-label="Submitted report locations map"
    />
  );
}

export default function AdminPortal({
  theme,
  onNavigateHome,
  onVerificationEvent,
}) {
  const [adminKey, setAdminKey] = useState(
    () => sessionStorage.getItem("safeguard_admin_key") || ""
  );
  const [keyInput, setKeyInput] = useState("");
  const [authorized, setAuthorized] = useState(null); // null | true | false
  const [authChecking, setAuthChecking] = useState(false);
  const [authError, setAuthError] = useState("");
  const [devModeOpen, setDevModeOpen] = useState(false);

  const [reports, setReports] = useState([]);
  const [duplicateClusters, setDuplicateClusters] = useState([]);
  const [summary, setSummary] = useState(null);
  const [loading, setLoading] = useState(false);
  const [loadError, setLoadError] = useState("");
  const [busyId, setBusyId] = useState(null);
  const [actionError, setActionError] = useState("");
  const [lastEvent, setLastEvent] = useState(null);
  const [sessionActivity, setSessionActivity] = useState([]);

  const [activeStatusTab, setActiveStatusTab] = useState("pending");
  const [categoryFilter, setCategoryFilter] = useState("all");
  const [searchQuery, setSearchQuery] = useState("");
  const [selectedReportId, setSelectedReportId] = useState(null);
  const [corrections, setCorrections] = useState({});
  const [pendingConfirm, setPendingConfirm] = useState(null); // { reportId, status, title, description, confirmLabel }

  const tabRefs = useRef({});

  const loadPortalData = useCallback(async (key) => {
    setLoading(true);
    setLoadError("");
    try {
      const [repRes, sumRes] = await Promise.all([
        fetchModeratorReports(key),
        fetchReportSummary(key),
      ]);
      const list = repRes.reports || [];
      setReports(list);
      setDuplicateClusters(repRes.duplicate_clusters || []);
      setSummary(sumRes.summary || null);
      setSelectedReportId((prev) =>
        list.some((r) => r.report_id === prev) ? prev : list[0]?.report_id || null
      );
    } catch (err) {
      if (err.status === 401 || err.status === 503) {
        setAuthorized(false);
        setAuthError(err.message || "Moderator authorization failed.");
      } else {
        setLoadError(err.message || "Could not load community reports.");
      }
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    let mounted = true;
    (async () => {
      try {
        await checkAdminAccess(adminKey);
        if (!mounted) return;
        setAuthorized(true);
        setDevModeOpen(!adminKey);
        await loadPortalData(adminKey);
      } catch (err) {
        if (!mounted) return;
        setAuthorized(false);
        if (err.status === 503) {
          setAuthError(err.message);
        }
      }
    })();
    return () => {
      mounted = false;
    };
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const handleUnlock = async (e) => {
    e.preventDefault();
    if (authChecking) return;
    setAuthError("");
    setAuthChecking(true);
    const candidate = keyInput.trim();
    try {
      await checkAdminAccess(candidate);
      sessionStorage.setItem("safeguard_admin_key", candidate);
      setAdminKey(candidate);
      setDevModeOpen(!candidate);
      setAuthorized(true);
      setKeyInput("");
      await loadPortalData(candidate);
    } catch (err) {
      setAuthError(
        err.message || "Invalid moderator key. Access denied by server."
      );
    } finally {
      setAuthChecking(false);
    }
  };

  const handleLock = () => {
    sessionStorage.removeItem("safeguard_admin_key");
    setAdminKey("");
    setAuthorized(false);
    setReports([]);
    setSummary(null);
    setDuplicateClusters([]);
    setLastEvent(null);
    setSessionActivity([]);
    setAuthError("");
  };

  const changeField = (id, field, value) => {
    setCorrections((old) => ({ ...old, [id]: { ...old[id], [field]: value } }));
  };

  const executeReviewAction = async (reportId, status) => {
    setActionError("");
    setBusyId(reportId);
    try {
      const res = await reviewReport({
        reportId,
        status,
        adminKey,
        ...(status === "verified" ? corrections[reportId] : {}),
      });
      if (res.verification_event) {
        setLastEvent(res.verification_event);
        sessionStorage.setItem(
          "safeguard_last_verification_event",
          JSON.stringify(res.verification_event)
        );
        if (onVerificationEvent) {
          onVerificationEvent(res.verification_event);
        }
      }
      setSessionActivity((prev) => [
        {
          id: `${reportId}-${Date.now()}`,
          reportId,
          status,
          summary: res.verification_event?.summary || `Updated ${reportId} to ${status}`,
          at: new Date().toISOString(),
        },
        ...prev,
      ].slice(0, 8));
      await loadPortalData(adminKey);
    } catch (err) {
      if (err.status === 401 || err.status === 503) {
        setAuthorized(false);
        setAuthError(err.message);
      } else {
        setActionError(err.message || "Failed to update report status.");
      }
    } finally {
      setBusyId(null);
      setPendingConfirm(null);
    }
  };

  const requestReviewAction = (report, status) => {
    if (status === "rejected") {
      setPendingConfirm({
        reportId: report.report_id,
        status,
        title: "Dismiss this report?",
        description: `Report ${report.report_id} will be hidden from public safety scores and maps. You can re-open it later if needed.`,
        confirmLabel: "Dismiss report",
      });
      return;
    }
    if (status === "duplicate") {
      setPendingConfirm({
        reportId: report.report_id,
        status,
        title: "Mark as duplicate?",
        description: `Report ${report.report_id} will be marked duplicate so it does not double-count against nearby routes.`,
        confirmLabel: "Mark duplicate",
      });
      return;
    }
    executeReviewAction(report.report_id, status);
  };

  const statusCounts = useMemo(() => {
    const counts = { pending: 0, verified: 0, duplicate: 0, rejected: 0, all: reports.length };
    reports.forEach((r) => {
      if (r.review_status in counts) counts[r.review_status] += 1;
    });
    return counts;
  }, [reports]);

  const filteredReports = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return reports.filter((rep) => {
      if (activeStatusTab !== "all" && rep.review_status !== activeStatusTab) return false;
      if (categoryFilter !== "all" && rep.category !== categoryFilter) return false;
      if (q) {
        const hay = `${rep.description} ${rep.category_label || ""} ${rep.report_id}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }, [reports, activeStatusTab, categoryFilter, searchQuery]);

  const selectTab = (tabId) => {
    setActiveStatusTab(tabId);
    tabRefs.current[tabId]?.scrollIntoView?.({ block: "nearest", inline: "nearest" });
  };

  const handleTabKeyDown = (e, idx) => {
    let nextIdx = null;
    if (e.key === "ArrowRight") nextIdx = (idx + 1) % STATUS_TABS.length;
    else if (e.key === "ArrowLeft") nextIdx = (idx - 1 + STATUS_TABS.length) % STATUS_TABS.length;
    else if (e.key === "Home") nextIdx = 0;
    else if (e.key === "End") nextIdx = STATUS_TABS.length - 1;
    if (nextIdx !== null) {
      e.preventDefault();
      const targetTab = STATUS_TABS[nextIdx];
      selectTab(targetTab.id);
      tabRefs.current[targetTab.id]?.focus();
    }
  };

  return (
    <div className="page-container admin-page">
      <div className="admin-top-row">
        <div>
          <span className="eyebrow">Moderator Workspace</span>
          <h1 className="page-title">Admin Portal</h1>
          <p className="page-subtitle">
            Review submitted street reports, resolve duplicate clusters, and keep public safety signals accurate.
          </p>
        </div>

        <div className="admin-top-actions">
          {devModeOpen && authorized && (
            <span className="status-pill pending">Local dev bypass active</span>
          )}
          <Button variant="secondary" size="sm" onClick={onNavigateHome}>
            <ArrowLeft size={14} aria-hidden="true" />
            Back to Explore
          </Button>
          {authorized && !devModeOpen && (
            <Button variant="secondary" size="sm" onClick={handleLock}>
              <LogOut size={14} aria-hidden="true" />
              Lock portal
            </Button>
          )}
        </div>
      </div>

      {authorized === null ? (
        <div className="surface-card admin-gate-card-wrap">
          <LoadingState label="Checking server-side moderator access..." />
        </div>
      ) : authorized === false ? (
        <div className="admin-gate-wrap">
          <form className="surface-card admin-gate-card" onSubmit={handleUnlock}>
            <div className="admin-gate-head">
              <div className="admin-lock-badge" aria-hidden="true">
                <Lock size={20} />
              </div>
              <div>
                <h2 className="section-title-sm">Moderator access required</h2>
                <p className="dialog-sub">
                  This area is protected by server-side authorization (`X-Admin-Key`). Ordinary users cannot
                  view pending reports or evidence photos.
                </p>
              </div>
            </div>

            <div className="field">
              <label htmlFor="portal-admin-key" className="field-label">
                Moderator Key
              </label>
              <span id="portal-key-hint" className="hint">
                Validated against `SAFEGUARD_ADMIN_KEY` on the server. Stored only in this browser tab&apos;s
                session memory and cleared when you lock or close the tab.
              </span>
              <input
                id="portal-admin-key"
                type="password"
                required
                autoFocus
                aria-describedby="portal-key-hint"
                placeholder="Enter moderator key"
                value={keyInput}
                onChange={(e) => setKeyInput(e.target.value)}
              />
            </div>

            {authError && (
              <div className="form-error-banner" role="alert">
                {authError}
              </div>
            )}

            <div className="dialog-footer">
              <Button variant="secondary" onClick={onNavigateHome}>
                Return home
              </Button>
              <Button type="submit" variant="primary" disabled={authChecking}>
                <KeyRound size={14} aria-hidden="true" />
                {authChecking ? "Verifying..." : "Unlock Portal"}
              </Button>
            </div>
          </form>
        </div>
      ) : (
        <div className="admin-workspace">
          {duplicateClusters.length > 0 && (
            <div className="alert-banner warning" role="alert">
              <AlertTriangle size={17} aria-hidden="true" />
              <div>
                <strong>
                  {duplicateClusters.length} duplicate cluster{duplicateClusters.length > 1 ? "s" : ""} detected
                </strong>{" "}
                —{" "}
                {duplicateClusters
                  .map((c) => `${c.count} nearby "${c.category_label}" reports (${c.report_ids.join(", ")})`)
                  .join(" · ")}
              </div>
            </div>
          )}

          {/* Overview Metrics (real backend summary + queue counts) */}
          <section className="admin-stats-grid" aria-label="Moderation summary metrics">
            <div className="surface-card stat-tile">
              <span className="stat-label">Pending review</span>
              <strong className="stat-value stat-amber">
                {summary?.status_breakdown?.pending ?? statusCounts.pending}
              </strong>
              <span className="stat-sub">Awaiting human check</span>
            </div>
            <div className="surface-card stat-tile">
              <span className="stat-label">Verified active</span>
              <strong className="stat-value stat-green">
                {summary?.verification_summary?.verified_count ?? statusCounts.verified}
              </strong>
              <span className="stat-sub">Visible on public routes</span>
            </div>
            <div className="surface-card stat-tile">
              <span className="stat-label">Duplicates / Dismissed</span>
              <strong className="stat-value">
                {(summary?.verification_summary?.duplicate_count ?? statusCounts.duplicate) +
                  (summary?.verification_summary?.rejected_count ?? statusCounts.rejected)}
              </strong>
              <span className="stat-sub">Excluded from scores</span>
            </div>
            <div className="surface-card stat-tile">
              <span className="stat-label">Past 24 hours</span>
              <strong className="stat-value">
                {summary?.time_window_breakdown?.past_24_hours ?? 0}
              </strong>
              <span className="stat-sub">New submissions</span>
            </div>
          </section>

          {lastEvent && (
            <div className="alert-banner success" role="status">
              <ShieldCheck size={17} aria-hidden="true" />
              <div className="alert-banner-grow">
                <strong>Moderation update saved:</strong> {lastEvent.summary}
                <div className="hint">Live SSE updates pushed to active walker views. Reporter details remain moderator-only.</div>
              </div>
              <Button variant="secondary" size="sm" onClick={onNavigateHome}>
                View on map
              </Button>
            </div>
          )}

          {actionError && (
            <div className="form-error-banner" role="alert">
              {actionError}
            </div>
          )}

          {loadError ? (
            <div className="surface-card">
              <ErrorState
                title="Could not load moderation queue"
                message={loadError}
                onRetry={() => loadPortalData(adminKey)}
              />
            </div>
          ) : (
            <section className="admin-split">
              <div className="surface-card admin-queue-card">
                <div className="admin-queue-controls">
                  <div
                    className="admin-tablist scroll-pane"
                    role="tablist"
                    aria-label="Filter reports by review status"
                  >
                    {STATUS_TABS.map((tab, idx) => (
                      <button
                        key={tab.id}
                        ref={(el) => {
                          tabRefs.current[tab.id] = el;
                        }}
                        id={`tab-${tab.id}`}
                        type="button"
                        role="tab"
                        className="admin-tab"
                        aria-selected={activeStatusTab === tab.id}
                        tabIndex={activeStatusTab === tab.id ? 0 : -1}
                        onClick={() => selectTab(tab.id)}
                        onKeyDown={(e) => handleTabKeyDown(e, idx)}
                      >
                        {tab.label} ({statusCounts[tab.id] ?? 0})
                      </button>
                    ))}
                  </div>

                  <div className="admin-filter-row">
                    <div className="input-shell input-shell-grow">
                      <Search size={14} className="input-icon" aria-hidden="true" />
                      <input
                        type="search"
                        aria-label="Search reports"
                        placeholder="Search description or report ID..."
                        value={searchQuery}
                        onChange={(e) => setSearchQuery(e.target.value)}
                      />
                    </div>
                    <select
                      aria-label="Filter by category"
                      className="form-select form-select-compact"
                      value={categoryFilter}
                      onChange={(e) => setCategoryFilter(e.target.value)}
                    >
                      <option value="all">All categories</option>
                      {CATEGORY_OPTIONS.map((opt) => (
                        <option key={opt.value} value={opt.value}>
                          {opt.label}
                        </option>
                      ))}
                    </select>
                    <Button
                      variant="secondary"
                      size="icon"
                      aria-label="Refresh reports"
                      onClick={() => loadPortalData(adminKey)}
                      disabled={loading}
                    >
                      <RefreshCw size={15} className={loading ? "spin" : ""} />
                    </Button>
                  </div>
                </div>

                <div
                  role="tabpanel"
                  aria-labelledby={`tab-${activeStatusTab}`}
                  className="admin-queue-list scroll-pane"
                >
                  {loading && reports.length === 0 ? (
                    <LoadingState label="Loading moderation queue..." />
                  ) : filteredReports.length === 0 ? (
                    <EmptyState
                      title="No reports in this view"
                      description="Try switching status tabs or clearing your search filter."
                    />
                  ) : (
                    filteredReports.map((rep) => {
                      const isSelected = rep.report_id === selectedReportId;
                      const busy = busyId === rep.report_id;
                      const clf = rep.classification;
                      const hasAiSuggestion = clf && clf.suggested_category;
                      const confPct =
                        typeof clf?.confidence === "number" && Number.isFinite(clf.confidence)
                          ? Math.round(clf.confidence * 100)
                          : null;

                      return (
                        <article
                          key={rep.report_id}
                          className={`admin-report-row ${isSelected ? "selected" : ""}`}
                          onClick={() => setSelectedReportId(rep.report_id)}
                        >
                          <div className="admin-row-head">
                            <div className="admin-row-badges">
                              <strong>{rep.category_label || rep.category}</strong>
                              <span className={`status-pill ${rep.review_status}`}>
                                {rep.review_status}
                              </span>
                              {rep.possible_duplicate_of && (
                                <span className="status-pill duplicate">
                                  Possible duplicate of {rep.possible_duplicate_of}
                                </span>
                              )}
                            </div>
                            <span className="hint">{formatTime(rep.incident_time || rep.submission_timestamp)}</span>
                          </div>

                          <p className="admin-row-desc">{rep.description}</p>

                          <div className="admin-reporter-row">
                            <UserCheck size={13} aria-hidden="true" />
                            {rep.reporter ? (
                              <span>
                                <strong>Reported by:</strong>{" "}
                                {rep.reporter.name || "Name unavailable"}
                                {rep.reporter.email ? ` · ${rep.reporter.email}` : ""}
                                {rep.reporter.user_id && (
                                  <span className="report-card-id"> ({rep.reporter.user_id})</span>
                                )}
                              </span>
                            ) : (
                              <span className="hint">Legacy / seed report (no account recorded)</span>
                            )}
                          </div>

                          {hasAiSuggestion && (
                            <div className="admin-ai-box">
                              <Sparkles size={14} aria-hidden="true" />
                              <div>
                                <strong>AI suggestion</strong> (not final decision):{" "}
                                {CATEGORY_LABEL_MAP[clf.suggested_category] || clf.suggested_category}
                                {confPct !== null ? ` · ${confPct}% confidence` : ""}
                                {clf.needs_review ? " · flagged for human review" : ""}
                                {clf.explanation && <div className="hint">{clf.explanation}</div>}
                                <div className="hint">A human moderator makes the final decision.</div>
                              </div>
                            </div>
                          )}

                          {isSelected && rep.image_url && (
                            <EvidencePhoto url={rep.image_url} adminKey={adminKey} />
                          )}

                          <div className="admin-row-foot">
                            <span className="hint">
                              {rep.report_id} · Severity {rep.severity}/5 ·{" "}
                              {Number(rep.latitude).toFixed(4)}, {Number(rep.longitude).toFixed(4)}
                            </span>

                            {rep.review_status !== "verified" && (
                              <div className="review-fields" onClick={(e) => e.stopPropagation()}>
                                <label className="inline-field">
                                  <span>Category</span>
                                  <select
                                    className="form-select form-select-compact"
                                    value={corrections[rep.report_id]?.category ?? rep.category}
                                    onChange={(e) => changeField(rep.report_id, "category", e.target.value)}
                                  >
                                    {CATEGORY_OPTIONS.map((c) => (
                                      <option key={c.value} value={c.value}>
                                        {c.label}
                                      </option>
                                    ))}
                                  </select>
                                </label>
                                <label className="inline-field">
                                  <span>Severity</span>
                                  <select
                                    className="form-select form-select-compact"
                                    value={corrections[rep.report_id]?.severity ?? rep.severity}
                                    onChange={(e) => changeField(rep.report_id, "severity", Number(e.target.value))}
                                  >
                                    {[1, 2, 3, 4, 5].map((n) => (
                                      <option key={n} value={n}>
                                        {n}
                                      </option>
                                    ))}
                                  </select>
                                </label>
                              </div>
                            )}

                            <div className="mod-item-actions" onClick={(e) => e.stopPropagation()}>
                              {rep.review_status !== "verified" && (
                                <Button
                                  variant="primary"
                                  size="sm"
                                  disabled={busy}
                                  onClick={() => requestReviewAction(rep, "verified")}
                                >
                                  <Check size={14} aria-hidden="true" />
                                  Verify
                                </Button>
                              )}
                              {rep.review_status !== "duplicate" && (
                                <Button
                                  variant="secondary"
                                  size="sm"
                                  disabled={busy}
                                  onClick={() => requestReviewAction(rep, "duplicate")}
                                >
                                  <Copy size={13} aria-hidden="true" />
                                  Duplicate
                                </Button>
                              )}
                              {rep.review_status !== "rejected" && (
                                <Button
                                  variant="danger"
                                  size="sm"
                                  disabled={busy}
                                  onClick={() => requestReviewAction(rep, "rejected")}
                                >
                                  <XCircle size={13} aria-hidden="true" />
                                  Dismiss
                                </Button>
                              )}
                              {rep.review_status !== "pending" && (
                                <Button
                                  variant="ghost"
                                  size="sm"
                                  disabled={busy}
                                  onClick={() => requestReviewAction(rep, "pending")}
                                >
                                  <RotateCcw size={13} aria-hidden="true" />
                                  Re-open
                                </Button>
                              )}
                            </div>
                          </div>
                        </article>
                      );
                    })
                  )}
                </div>
              </div>

              <div className="admin-side-col">
                <div className="surface-card admin-map-card">
                  <AdminMapPreview
                    reports={filteredReports}
                    selectedReportId={selectedReportId}
                    onSelectReport={setSelectedReportId}
                    theme={theme}
                  />
                </div>

                <div className="surface-card admin-activity-card">
                  <h2 className="section-title-xs">Recent moderation activity (this session)</h2>
                  {sessionActivity.length === 0 ? (
                    <p className="hint" style={{ margin: 0 }}>
                      Actions you take during this session will appear here.
                    </p>
                  ) : (
                    <ul className="activity-list">
                      {sessionActivity.map((item) => (
                        <li key={item.id} className="activity-item">
                          <span className={`status-pill ${item.status}`}>{item.status}</span>
                          <span className="activity-summary">{item.summary}</span>
                          <span className="hint">{formatRelativeAge(item.at)}</span>
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              </div>
            </section>
          )}
        </div>
      )}

      <ConfirmDialog
        isOpen={Boolean(pendingConfirm)}
        title={pendingConfirm?.title || "Confirm action"}
        description={pendingConfirm?.description || ""}
        confirmLabel={pendingConfirm?.confirmLabel || "Confirm"}
        variant="danger"
        busy={Boolean(busyId)}
        onCancel={() => setPendingConfirm(null)}
        onConfirm={() => {
          if (pendingConfirm) {
            executeReviewAction(pendingConfirm.reportId, pendingConfirm.status);
          }
        }}
      />
    </div>
  );
}

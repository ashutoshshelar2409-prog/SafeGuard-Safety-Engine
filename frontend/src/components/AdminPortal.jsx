import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import logo from "../assets/logo.png";
import L from "leaflet";
import {
  ArrowLeft,
  Check,
  Copy,
  KeyRound,
  Lock,
  LogOut,
  Moon,
  RefreshCw,
  RotateCcw,
  Search,
  ShieldCheck,
  Sun,
  XCircle,
} from "lucide-react";
import {
  checkAdminAccess,
  fetchModeratorReports,
  fetchReportSummary,
  resolveApiUrl,
  reviewReport,
} from "../api";

const STATUS_TABS = [
  { id: "pending", label: "Pending" },
  { id: "verified", label: "Verified" },
  { id: "duplicate", label: "Duplicate" },
  { id: "rejected", label: "Dismissed" },
  { id: "all", label: "All" },
];

import { STREET_TILES, popup } from "../mapPresentation";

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
        if (!/^\/api\/uploads\/rep_[a-zA-Z0-9]+\.(jpg|png|webp)$/.test(url)) throw new Error();
        const response = await fetch(resolveApiUrl(url), {
          headers: { "X-Admin-Key": adminKey }, cache: "no-store",
          redirect: "error", signal: controller.signal,
        });
        if (!response.ok) throw new Error();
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
    return () => { controller.abort(); if (objectUrl) URL.revokeObjectURL(objectUrl); };
  }, [url, adminKey]);
  if (error) return <p role="status">Evidence photo unavailable.</p>;
  return photo ? <img src={photo} alt="Evidence attached to this report" style={{ maxWidth: "100%", maxHeight: 240 }} /> : null;
}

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

function AdminMapPreview({ reports, selectedReportId, onSelectReport, theme }) {
  const containerRef = useRef(null);
  const mapRef = useRef(null);
  const tileRef = useRef(null);
  const layerRef = useRef(null);
  const onSelectRef = useRef(onSelectReport);

  useEffect(() => {
    onSelectRef.current = onSelectReport;
  }, [onSelectReport]);

  useEffect(() => {
    if (!containerRef.current || mapRef.current) return;
    const map = L.map(containerRef.current, {
      center: [12.974, 77.597],
      zoom: 13,
      zoomControl: false,
    });
    L.control.zoom({ position: "bottomright" }).addTo(map);
    const tiles = L.tileLayer(STREET_TILES, {
      attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
      maxZoom: 19,
    }).addTo(map);
    const layer = L.layerGroup().addTo(map);
    mapRef.current = map;
    tileRef.current = tiles;
    layerRef.current = layer;

    return () => {
      map.remove();
      mapRef.current = null;
    };
  }, []);

  useEffect(() => {
    if (tileRef.current) {
      tileRef.current.setUrl(STREET_TILES);
    }
  }, [theme]);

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
        pending: "#f7c266",
        verified: "#5de0b3",
        rejected: "#8f9bb8",
        duplicate: "#ff8b7b",
      };
      const fillColor = colorMap[rep.review_status] || "#f7c266";

      const marker = L.circleMarker(ll, {
        radius: isSelected ? 10 : 6,
        color: isSelected ? "#ffffff" : "#0b1020",
        weight: isSelected ? 2.5 : 1.5,
        fillColor,
        fillOpacity: isSelected ? 1 : 0.85,
      })
        .bindPopup(
          popup(rep.category_label || rep.category, rep.description)
        )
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
      className="admin-map-canvas" data-map-theme={theme}
      aria-label="Submitted report locations map"
    />
  );
}

export default function AdminPortal({
  theme,
  onToggleTheme,
  onNavigateHome,
  onVerificationEvent,
}) {
  const [adminKey, setAdminKey] = useState(
    () => sessionStorage.getItem("safeguard_admin_key") || ""
  );
  const [keyInput, setKeyInput] = useState("");
  const [authorized, setAuthorized] = useState(null); // null | true | false
  const [authError, setAuthError] = useState("");
  const [devModeOpen, setDevModeOpen] = useState(false);

  const [reports, setReports] = useState([]);
  const [duplicateClusters, setDuplicateClusters] = useState([]);
  const [summary, setSummary] = useState(null);
  const [loading, setLoading] = useState(false);
  const [busyId, setBusyId] = useState(null);
  const [actionError, setActionError] = useState("");
  const [lastEvent, setLastEvent] = useState(null);

  const [activeStatusTab, setActiveStatusTab] = useState("pending");
  const [categoryFilter, setCategoryFilter] = useState("all");
  const [searchQuery, setSearchQuery] = useState("");
  const [selectedReportId, setSelectedReportId] = useState(null);

  const tabRefs = useRef({});

  const loadPortalData = useCallback(async (key) => {
    setLoading(true);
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
      setActionError(err.message || "Could not load community reports.");
    } finally {
      setLoading(false);
    }
  }, []);

  // Verify stored key or dev bypass on mount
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
    setAuthError("");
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
        err.message || "Invalid admin key. Please check SAFEGUARD_ADMIN_KEY."
      );
    }
  };

  const handleLock = () => {
    sessionStorage.removeItem("safeguard_admin_key");
    setAdminKey("");
    setAuthorized(false);
    setLastEvent(null);
  };

  const [corrections, setCorrections] = useState({});
  const changeField = (id, field, value) => setCorrections(old => ({ ...old, [id]: { ...old[id], [field]: value } }));

  const handleReviewAction = async (reportId, status) => {
    setActionError("");
    setBusyId(reportId);
    try {
      const res = await reviewReport({ reportId, status, adminKey, ...(status === "verified" ? corrections[reportId] : {}) });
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
    }
  };

  const statusCounts = useMemo(() => {
    const counts = { pending: 0, verified: 0, duplicate: 0, rejected: 0, all: reports.length };
    reports.forEach((r) => {
      if (r.review_status in counts) {
        counts[r.review_status] += 1;
      }
    });
    return counts;
  }, [reports]);

  const filteredReports = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return reports.filter((rep) => {
      if (activeStatusTab !== "all" && rep.review_status !== activeStatusTab) {
        return false;
      }
      if (categoryFilter !== "all" && rep.category !== categoryFilter) {
        return false;
      }
      if (q) {
        const hay = `${rep.description} ${rep.category_label || ""} ${rep.report_id}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }, [reports, activeStatusTab, categoryFilter, searchQuery]);

  const selectTab = (tabId) => {
    setActiveStatusTab(tabId);
    const el = tabRefs.current[tabId];
    if (el?.scrollIntoView) {
      el.scrollIntoView({ block: "nearest", inline: "nearest" });
    }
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
    <div className="admin-shell">
      <header className="top-bar admin-header">
        <div className="brand">
          <div className="brand-mark" aria-hidden="true">
            <img src={logo} alt="Safora logo" style={{ width: 24, height: 24, objectFit: "contain" }} />
          </div>
          <div>
            <div className="brand-title">SafeGuard · Moderator Portal</div>
            <div className="brand-sub">Verify street reports · Reporter identities remain private</div>
          </div>
        </div>

        <div className="top-actions">
          {devModeOpen && authorized && (
            <span className="meta-chip" style={{ color: "var(--amber)" }}>
              Local dev bypass active
            </span>
          )}
          <button
            type="button"
            className="pill-btn"
            onClick={onNavigateHome}
          >
            <ArrowLeft size={14} aria-hidden="true" />
            Back to Walk Map
          </button>
          {authorized && !devModeOpen && (
            <button type="button" className="pill-btn" onClick={handleLock}>
              <LogOut size={14} aria-hidden="true" />
              Lock
            </button>
          )}
          <button
            type="button"
            className="icon-btn"
            aria-label={theme === "dark" ? "Switch to daylight theme" : "Switch to twilight theme"}
            onClick={onToggleTheme}
          >
            {theme === "dark" ? <Sun size={16} /> : <Moon size={16} />}
          </button>
        </div>
      </header>

      {authorized === null ? (
        <main className="admin-gate-wrap">
          <div className="glass-card admin-gate-card">
            <p className="dialog-sub">Checking moderator access...</p>
          </div>
        </main>
      ) : authorized === false ? (
        <main className="admin-gate-wrap">
          <form className="glass-card admin-gate-card" onSubmit={handleUnlock}>
            <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
              <div className="brand-mark" aria-hidden="true">
                <Lock size={18} />
              </div>
              <div>
                <h1 style={{ margin: 0, fontSize: "1.1rem" }}>Moderator Access</h1>
                <p className="dialog-sub">Enter your campus moderator key to review reports.</p>
              </div>
            </div>

            <div className="field">
              <label htmlFor="portal-admin-key">Admin Key</label>
              <span id="portal-key-hint" className="hint">
                Validated against SAFEGUARD_ADMIN_KEY (never stored after closing this tab)
              </span>
              <input
                id="portal-admin-key"
                type="password"
                required
                autoFocus
                aria-describedby="portal-key-hint"
                placeholder="Enter X-Admin-Key"
                value={keyInput}
                onChange={(e) => setKeyInput(e.target.value)}
              />
            </div>

            {authError && (
              <div role="alert" style={{ color: "var(--coral)", fontSize: "0.82rem", fontWeight: 600 }}>
                {authError}
              </div>
            )}

            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
              <button type="button" className="pill-btn" onClick={onNavigateHome}>
                Back to map
              </button>
              <button type="submit" className="pill-btn primary">
                <KeyRound size={14} aria-hidden="true" />
                Unlock Portal
              </button>
            </div>
          </form>
        </main>
      ) : (
        <main className="admin-workspace">
          {/* Summary Strip */}
          {duplicateClusters.length > 0 && (
            <div
              className="glass-card"
              role="alert"
              style={{
                padding: "10px 14px",
                marginBottom: 12,
                borderLeft: "4px solid var(--amber)",
                fontSize: "0.84rem",
              }}
            >
              <strong style={{ color: "var(--amber)" }}>
                {duplicateClusters.length} duplicate cluster{duplicateClusters.length > 1 ? "s" : ""} detected
              </strong>{" "}
              —{" "}
              {duplicateClusters
                .map((c) => `${c.count} nearby "${c.category_label}" reports (${c.report_ids.join(", ")})`)
                .join(" · ")}
            </div>
          )}
          <section className="admin-stats-grid" aria-label="Report summary statistics">
            <div className="glass-card stat-tile">
              <span className="stat-label">Needs Review</span>
              <strong className="stat-value" style={{ color: "var(--amber)" }}>
                {summary?.status_breakdown?.pending ?? statusCounts.pending}
              </strong>
            </div>
            <div className="glass-card stat-tile">
              <span className="stat-label">Verified Active</span>
              <strong className="stat-value" style={{ color: "var(--mint)" }}>
                {summary?.verification_summary?.verified_count ?? statusCounts.verified}
              </strong>
            </div>
            <div className="glass-card stat-tile">
              <span className="stat-label">Duplicates / Dismissed</span>
              <strong className="stat-value">
                {(summary?.verification_summary?.duplicate_count ?? statusCounts.duplicate) +
                  (summary?.verification_summary?.rejected_count ?? statusCounts.rejected)}
              </strong>
            </div>
            <div className="glass-card stat-tile">
              <span className="stat-label">Past 24 Hours</span>
              <strong className="stat-value">
                {summary?.time_window_breakdown?.past_24_hours ?? 0}
              </strong>
            </div>
          </section>

          {lastEvent && (
            <div className="verified-banner" role="status">
              <div>
                <div className="verified-banner-text">{lastEvent.summary}</div>
                <div className="verified-banner-sub">
                  Route cards refreshed automatically · Reporter identity hidden
                </div>
              </div>
              <button type="button" className="pill-btn" onClick={onNavigateHome}>
                View on Walk Map
              </button>
            </div>
          )}

          {actionError && (
            <div role="alert" className="glass-card" style={{ padding: 12, color: "var(--coral)", fontSize: "0.84rem" }}>
              {actionError}
            </div>
          )}

          {/* Split Queue + Map */}
          <section className="admin-split">
            <div className="glass-card admin-queue-card">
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
                  <div className="place-input-wrap" style={{ flex: 1, padding: "6px 10px" }}>
                    <Search size={14} style={{ color: "var(--muted)" }} aria-hidden="true" />
                    <input
                      type="search"
                      aria-label="Search reports"
                      placeholder="Filter by note or report ID..."
                      value={searchQuery}
                      onChange={(e) => setSearchQuery(e.target.value)}
                    />
                  </div>
                  <select
                    aria-label="Filter by category"
                    className="admin-select"
                    value={categoryFilter}
                    onChange={(e) => setCategoryFilter(e.target.value)}
                  >
                    <option value="all">All categories</option>
                    <option value="poor_lighting">Poor lighting</option>
                    <option value="road_hazard">Road hazard</option>
                    <option value="harassment">Harassment</option>
                    <option value="suspicious_activity">Suspicious activity</option>
                    <option value="infrastructure_problem">Infrastructure</option>
                    <option value="other">Other</option>
                  </select>
                  <button
                    type="button"
                    className="icon-btn"
                    aria-label="Refresh reports"
                    onClick={() => loadPortalData(adminKey)}
                  >
                    <RefreshCw size={15} className={loading ? "spin" : ""} />
                  </button>
                </div>
              </div>

              <div
                role="tabpanel"
                aria-labelledby={`tab-${activeStatusTab}`}
                className="admin-queue-list scroll-pane"
              >
                {filteredReports.length === 0 ? (
                  <div className="hint" style={{ padding: 16, textAlign: "center" }}>
                    No reports in this view.
                  </div>
                ) : (
                  filteredReports.map((rep) => {
                    const isSelected = rep.report_id === selectedReportId;
                    const busy = busyId === rep.report_id;
                    return (
                      <article
                        key={rep.report_id}
                        className={`admin-report-row ${isSelected ? "selected" : ""}`}
                        onClick={() => setSelectedReportId(rep.report_id)}
                      >
                        <div className="admin-row-head">
                          <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
                            <strong>{rep.category_label || rep.category}</strong>
                            <span className={`status-pill ${rep.review_status}`}>
                              {rep.review_status}
                            </span>
                            {rep.classification?.needs_review && (
                              <span className="meta-chip">AI needs review</span>
                            )}
                            {rep.possible_duplicate_of && (
                              <span className="meta-chip" style={{ color: "var(--coral)" }}>
                                Possible duplicate of {rep.possible_duplicate_of}
                              </span>
                            )}
                          </div>
                          <span className="hint">{formatTime(rep.incident_time || rep.submission_timestamp)}</span>
                        </div>

                        <p style={{ margin: "6px 0", fontSize: "0.87rem", lineHeight: 1.4 }}>
                          {rep.description}
                        </p>

                        {isSelected && rep.image_url && <EvidencePhoto url={rep.image_url} adminKey={adminKey} />}
                        <div className="admin-row-foot">
                          <span className="hint">
                            {rep.report_id} · Severity {rep.severity}/5
                          </span>

                          {rep.review_status !== "verified" && <div className="review-fields">
                            <label>Category <select value={corrections[rep.report_id]?.category ?? rep.category}
                              onChange={e => changeField(rep.report_id, "category", e.target.value)}>
                              {["poor_lighting", "road_hazard", "harassment", "suspicious_activity", "infrastructure_problem", "other"].map(c =>
                                <option key={c} value={c}>{c.replaceAll("_", " ")}</option>)}
                            </select></label>
                            <label>Severity <select value={corrections[rep.report_id]?.severity ?? rep.severity}
                              onChange={e => changeField(rep.report_id, "severity", Number(e.target.value))}>
                              {[1,2,3,4,5].map(n => <option key={n}>{n}</option>)}
                            </select></label>
                          </div>}
                          <div className="mod-item-actions" onClick={(e) => e.stopPropagation()}>
                            {rep.review_status !== "verified" && (
                              <button
                                type="button"
                                className="pill-btn primary"
                                disabled={busy}
                                onClick={() => handleReviewAction(rep.report_id, "verified")}
                              >
                                <Check size={14} aria-hidden="true" />
                                Verify
                              </button>
                            )}
                            {rep.review_status !== "duplicate" && (
                              <button
                                type="button"
                                className="pill-btn"
                                disabled={busy}
                                onClick={() => handleReviewAction(rep.report_id, "duplicate")}
                              >
                                <Copy size={13} aria-hidden="true" />
                                Duplicate
                              </button>
                            )}
                            {rep.review_status !== "rejected" && (
                              <button
                                type="button"
                                className="pill-btn"
                                disabled={busy}
                                onClick={() => handleReviewAction(rep.report_id, "rejected")}
                              >
                                <XCircle size={13} aria-hidden="true" />
                                Dismiss
                              </button>
                            )}
                            {rep.review_status !== "pending" && (
                              <button
                                type="button"
                                className="pill-btn"
                                disabled={busy}
                                onClick={() => handleReviewAction(rep.report_id, "pending")}
                              >
                                <RotateCcw size={13} aria-hidden="true" />
                                Re-open
                              </button>
                            )}
                          </div>
                        </div>
                      </article>
                    );
                  })
                )}
              </div>
            </div>

            <div className="glass-card admin-map-card">
              <AdminMapPreview
                reports={filteredReports}
                selectedReportId={selectedReportId}
                onSelectReport={setSelectedReportId}
                theme={theme}
              />
            </div>
          </section>
        </main>
      )}
    </div>
  );
}

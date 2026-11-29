import React, { useCallback, useEffect, useRef, useState } from "react";
import {
  Moon,
  Sun,
  Shield,
  Plus,
  Navigation,
  MapPin,
  Search,
  X,
} from "lucide-react";
import {
  calculateRoutes,
  compareExactRoutes,
  fetchPresets,
  fetchReports,
  searchPlaces,
} from "./api";
import { submitReport } from "./api";
import RouteMap from "./components/RouteMap";
import RouteCard from "./components/RouteCard";
import ReportModal from "./components/ReportModal";
import AdminPortal from "./components/AdminPortal";

function PlaceAutocomplete({
  label,
  icon,
  value,
  onSelectPlace,
  onEdit,
}) {
  const [text, setText] = useState(value?.name || "");
  const [suggestions, setSuggestions] = useState([]);
  const [open, setOpen] = useState(false);
  const timerRef = useRef(null);
  const wrapRef = useRef(null);

  useEffect(() => {
    if (value) setText(value.name);
  }, [value]);

  useEffect(() => {
    const handleOutside = (e) => {
      if (wrapRef.current && !wrapRef.current.contains(e.target)) {
        setOpen(false);
      }
    };
    document.addEventListener("pointerdown", handleOutside);
    return () => document.removeEventListener("pointerdown", handleOutside);
  }, []);

  const loadSuggestions = async (q) => {
    try {
      const data = await searchPlaces(q);
      setSuggestions(data.places || []);
    } catch {
      setSuggestions([]);
    }
  };

  const handleChange = (e) => {
    const next = e.target.value;
    setText(next);
    onEdit();
    setSuggestions([]);
    setOpen(true);
    clearTimeout(timerRef.current);
    timerRef.current = setTimeout(() => loadSuggestions(next), 180);
  };

  const handleFocus = () => {
    setOpen(true);
    loadSuggestions(text);
  };

  return (
    <div className="place-field" ref={wrapRef}>
      <div className="place-input-wrap">
        {icon}
        <input
          type="text"
          aria-label={label}
          placeholder={label}
          value={text}
          onFocus={handleFocus}
          onChange={handleChange}
        />
      </div>

      {open && suggestions.length > 0 && (
        <div className="place-suggestions scroll-pane" role="listbox" aria-label={`${label} suggestions`}>
          {suggestions.map((place) => (
            <button
              key={place.id}
              type="button"
              role="option"
              className="suggestion-item"
              onClick={() => {
                setText(place.name);
                setOpen(false);
                onSelectPlace(place);
              }}
            >
              <span className="suggestion-name">{place.name}</span>
              <span className="suggestion-sub">
                {[place.area, place.subtitle].filter(Boolean).join(" · ")}
              </span>
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

export default function App() {
  const [pathname, setPathname] = useState(() => window.location.pathname || "/");
  const [theme, setTheme] = useState("dark");
  const [presets, setPresets] = useState([]);
  const [activePresetId, setActivePresetId] = useState(null);

  const [origin, setOrigin] = useState(null);
  const [destination, setDestination] = useState(null);

  const [rankingMode, setRankingMode] = useState("safest"); // 'safest' | 'fastest'
  const [nightMode, setNightMode] = useState(true);

  const [routes, setRoutes] = useState([]);
  const [selectedRouteId, setSelectedRouteId] = useState(null);
  const [loadingRoutes, setLoadingRoutes] = useState(false);
  const [routeError, setRouteError] = useState("");

  const [reports, setReports] = useState([]);
  const [reportModalOpen, setReportModalOpen] = useState(false);

  const [pickLocationMode, setPickLocationMode] = useState(false);
  const [pickedLocation, setPickedLocation] = useState(null);

  const [verificationBanner, setVerificationBanner] = useState(null);
  const [highlightedRouteIds, setHighlightedRouteIds] = useState([]);
  const [toast, setToast] = useState("");

  const isAdminRoute = pathname === "/admin" || pathname.startsWith("/admin/");

  // Keep client-side route synced with browser Back/Forward
  useEffect(() => {
    const onPopState = () => setPathname(window.location.pathname || "/");
    window.addEventListener("popstate", onPopState);
    return () => window.removeEventListener("popstate", onPopState);
  }, []);

  // Sync theme attribute on <html>
  useEffect(() => {
    document.documentElement.setAttribute("data-theme", theme);
  }, [theme]);

  const showToast = useCallback((msg) => {
    setToast(msg);
    setTimeout(() => {
      setToast((curr) => (curr === msg ? "" : curr));
    }, 3600);
  }, []);

  const refreshReports = useCallback(async () => {
    try {
      const data = await fetchReports("all");
      setReports(data.reports || []);
    } catch {
      // Non-fatal on initial boot
    }
  }, []);

  const routeRequestId = useRef(0);
  const runRouteSearch = useCallback(
    async ({
      orig,
      dest,
      pref = rankingMode,
      night = nightMode,
      exactRoutes = null,
    }) => {
      if (!orig || !dest) return null;
      const id = ++routeRequestId.current;
      setRoutes([]);
      setLoadingRoutes(true);
      setRouteError("");
      try {
        const data = exactRoutes
          ? await compareExactRoutes({
              routes: exactRoutes,
              preferredRanking: pref,
              nightMode: night,
            })
          : await calculateRoutes({
              origin: orig,
              destination: dest,
              preferredRanking: pref,
              nightMode: night,
            });
        if (routeRequestId.current !== id) return null;
        const nextRoutes = data.routes || [];
        setRoutes(nextRoutes);
        if (nextRoutes.length > 0) {
          setSelectedRouteId((prev) =>
            nextRoutes.some((r) => r.route_id === prev)
              ? prev
              : nextRoutes[0].route_id
          );
        }
        return nextRoutes;
      } catch (err) {
        if (routeRequestId.current === id) setRouteError("Walking directions unavailable. Use Check Paths to retry.");
        return null;
      } finally {
        if (routeRequestId.current === id) setLoadingRoutes(false);
      }
    },
    [rankingMode, nightMode]
  );

  // Initial boot: load presets & reports, then evaluate first night walk
  useEffect(() => {
    let mounted = true;
    (async () => {
      await refreshReports();
      try {
        const presetData = await fetchPresets();
        const list = presetData.presets || [];
        if (!mounted || list.length === 0) return;
        setPresets(list);
        const first = list[0];
        setActivePresetId(first.id);
        setOrigin(first.origin);
        setDestination(first.destination);
        await runRouteSearch({
          orig: first.origin,
          dest: first.destination,
          pref: "safest",
          night: true,
        });
      } catch {
        // If presets unavailable, fallback to default Bengaluru origin/destination
        const defOrigin = { name: "University Campus Gate", latitude: 12.97, longitude: 77.59 };
        const defDest = { name: "Market Street Metro", latitude: 12.978, longitude: 77.601 };
        setOrigin(defOrigin);
        setDestination(defDest);
      }
    })();
    return () => {
      mounted = false;
    };
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const handleSelectPreset = (preset) => {
    setActivePresetId(preset.id);
    setOrigin(preset.origin);
    setDestination(preset.destination);
    setVerificationBanner(null);
    setHighlightedRouteIds([]);
    runRouteSearch({
      orig: preset.origin,
      dest: preset.destination,
    });
  };

  function invalidatePlace(setPlace) {
    ++routeRequestId.current;
    setPlace(null);
    setActivePresetId(null);
    setRoutes([]);
    setRouteError("");
    setLoadingRoutes(false);
  }

  const handleOriginSelect = (place) => {
    setActivePresetId(null);
    setOrigin(place);
    if (destination) {
      runRouteSearch({ orig: place, dest: destination });
    }
  };

  const handleDestinationSelect = (place) => {
    setActivePresetId(null);
    setDestination(place);
    if (origin) {
      runRouteSearch({ orig: origin, dest: place });
    }
  };

  const handleRankingToggle = (mode) => {
    setRankingMode(mode);
    if (origin && destination) {
      runRouteSearch({
        orig: origin,
        dest: destination,
        pref: mode,
        night: nightMode,
      });
    }
  };

  const handleNightToggle = () => {
    const next = !nightMode;
    setNightMode(next);
    if (origin && destination) {
      runRouteSearch({
        orig: origin,
        dest: destination,
        pref: rankingMode,
        night: next,
      });
    }
  };

  const handleShareWalk = async (route) => {
    const obs = route.street_observation || {};
    const label = obs.label || route.route_id;
    const walkTime = obs.duration_text;
    const condition = obs.observation || "Route checked on SafeGuard";
    const fromName = origin?.name || "Start";
    const toName = destination?.name || "Destination";
    const message = `Walking ${label} (${walkTime}) from ${fromName} to ${toName} — ${condition}.`;

    if (navigator.share) {
      try {
        await navigator.share({ title: "My SafeGuard Walk", text: message });
        return;
      } catch {
        // Fall through to clipboard copy
      }
    }
    try {
      await navigator.clipboard.writeText(message);
      showToast("Walk summary copied — paste to share with family or friends.");
    } catch {
      showToast(message);
    }
  };

  const handleRequestMapPick = ({ pickFromMap, useCoords }) => {
    if (useCoords) {
      setPickedLocation(useCoords);
      showToast("Current spot pinned.");
      return;
    }
    if (pickFromMap) {
      setReportModalOpen(false);
      setPickLocationMode(true);
    }
  };

  const handleMapPick = (coords) => {
    setPickedLocation(coords);
    setPickLocationMode(false);
    setReportModalOpen(true);
  };

  const handleSubmitReport = async (payload) => {
    await submitReport(payload);
    await refreshReports();
    showToast("Thank you — your observation was submitted for moderator review.");
  };

  const pendingVerificationRef = useRef(null);

  const navigateTo = useCallback(
    async (targetPath) => {
      if (window.location.pathname !== targetPath) {
        window.history.pushState({}, "", targetPath);
      }
      setPathname(targetPath);

      // When returning from /admin after verifying/updating a report, refresh routes
      // and highlight affected route cards with the plain-English change notice.
      if (targetPath === "/") {
        await refreshReports();
        let pendingEvent = pendingVerificationRef.current;
        if (!pendingEvent) {
          try {
            const raw = sessionStorage.getItem("safeguard_last_verification_event");
            if (raw) pendingEvent = JSON.parse(raw);
          } catch {
            pendingEvent = null;
          }
        }
        if (pendingEvent) {
          pendingVerificationRef.current = null;
          sessionStorage.removeItem("safeguard_last_verification_event");

          const prevRoutesSnapshot = [...routes];
          const exactCurrent = prevRoutesSnapshot.map((r) => ({
            route_id: r.route_id,
            distance_km: r.distance_km,
            duration_minutes: r.duration_minutes,
            coordinates: r.coordinates,
          }));
          const refreshed =
            origin && destination
              ? await runRouteSearch({
                  orig: origin,
                  dest: destination,
                  pref: rankingMode,
                  night: nightMode,
                  exactRoutes: exactCurrent.length > 0 ? exactCurrent : null,
                })
              : null;

          if (refreshed && prevRoutesSnapshot.length > 0) {
            const changedIds = refreshed
              .filter((nextR) => {
                const oldR = prevRoutesSnapshot.find((o) => o.route_id === nextR.route_id);
                if (!oldR) return true;
                return (
                  oldR.safety_score !== nextR.safety_score ||
                  oldR.street_observation?.observation !== nextR.street_observation?.observation
                );
              })
              .map((r) => r.route_id);
            setHighlightedRouteIds(changedIds);
          }

          if (pendingEvent.summary) {
            setVerificationBanner({
              summary: pendingEvent.summary,
              isNewlyVerified: Boolean(pendingEvent.is_newly_verified),
            });
          }
        }
      }
    },
    [refreshReports, routes, origin, destination, rankingMode, nightMode, runRouteSearch]
  );

  if (isAdminRoute) {
    return (
      <AdminPortal
        theme={theme}
        onToggleTheme={() => setTheme((t) => (t === "dark" ? "light" : "dark"))}
        onNavigateHome={() => navigateTo("/")}
        onVerificationEvent={(evt) => {
          pendingVerificationRef.current = evt;
        }}
      />
    );
  }

  return (
    <div className="app-shell">
      <RouteMap
        routes={routes}
        selectedRouteId={selectedRouteId}
        onSelectRoute={setSelectedRouteId}
        reports={reports}
        origin={origin}
        destination={destination}
        theme={theme}
        pickLocationMode={pickLocationMode}
        pickedLocation={pickedLocation}
        onPickLocation={handleMapPick}
      />

      {/* Compact Top Bar */}
      <header className="top-bar">
        <div className="brand">
          <div className="brand-mark" aria-hidden="true">
            <Shield size={18} />
          </div>
          <div>
            <div className="brand-title">SafeGuard</div>
            <div className="brand-sub">Night Walk Companion</div>
          </div>
        </div>

        <div className="top-actions">
          <button
            type="button"
            className={`pill-btn ${nightMode ? "active" : ""}`}
            onClick={handleNightToggle}
            title="Prioritize street lighting and nearby help centers"
          >
            <Moon size={14} aria-hidden="true" />
            {nightMode ? "Night Priority On" : "Day Weights"}
          </button>

          <button
            type="button"
            className="pill-btn primary"
            onClick={() => {
              if (!pickedLocation && origin) {
                setPickedLocation({
                  latitude: origin.latitude,
                  longitude: origin.longitude,
                });
              }
              setReportModalOpen(true);
            }}
          >
            <Plus size={15} aria-hidden="true" />
            Report Spot
          </button>

          <button
            type="button"
            className="icon-btn"
            aria-label={theme === "dark" ? "Switch to daylight map" : "Switch to twilight map"}
            onClick={() => setTheme((t) => (t === "dark" ? "light" : "dark"))}
          >
            {theme === "dark" ? <Sun size={16} /> : <Moon size={16} />}
          </button>
        </div>
      </header>

      {/* Pick-on-map helper banner */}
      {pickLocationMode && (
        <div
          className="toast-bar"
          style={{ top: 82, bottom: "auto", right: 16, display: "flex", alignItems: "center", gap: 10 }}
        >
          <MapPin size={16} style={{ color: "var(--coral)" }} />
          <span>Tap anywhere on the map to pin the spot</span>
          <button
            type="button"
            className="icon-btn"
            style={{ width: 28, height: 28 }}
            aria-label="Cancel map pick"
            onClick={() => {
              setPickLocationMode(false);
              setReportModalOpen(true);
            }}
          >
            <X size={14} />
          </button>
        </div>
      )}

      {/* Left / Bottom Floating Route Companion */}
      <main className="companion-panel">
        <section className="glass-card planner-card" aria-label="Plan your night walk">
          <div className="place-inputs">
            <PlaceAutocomplete
              label="Where are you starting?"
              icon={<Navigation size={15} style={{ color: "var(--mint)", flexShrink: 0 }} aria-hidden="true" />}
              value={origin}
              onEdit={() => invalidatePlace(setOrigin)}
              onSelectPlace={handleOriginSelect}
            />
            <PlaceAutocomplete
              label="Where are you heading?"
              icon={<Search size={15} style={{ color: "var(--amber)", flexShrink: 0 }} aria-hidden="true" />}
              value={destination}
              onEdit={() => invalidatePlace(setDestination)}
              onSelectPlace={handleDestinationSelect}
            />
          </div>

          {presets.length > 0 && (
            <div className="preset-row scroll-pane" aria-label="Quick campus and transit walks">
              {presets.map((p) => (
                <button
                  key={p.id}
                  type="button"
                  className={`preset-chip ${activePresetId === p.id ? "active" : ""}`}
                  onClick={() => handleSelectPreset(p)}
                >
                  {p.title}
                </button>
              ))}
            </div>
          )}

          <div className="planner-controls">
            <div className="segmented" role="group" aria-label="Route preference">
              <button
                type="button"
                className={rankingMode === "safest" ? "active" : ""}
                onClick={() => handleRankingToggle("safest")}
              >
                Safer for Night
              </button>
              <button
                type="button"
                className={rankingMode === "fastest" ? "active" : ""}
                onClick={() => handleRankingToggle("fastest")}
              >
                Fastest
              </button>
            </div>

            <button
              type="button"
              className="pill-btn"
              disabled={!origin || !destination || loadingRoutes}
              onClick={() =>
                runRouteSearch({
                  orig: origin,
                  dest: destination,
                })
              }
            >
              {loadingRoutes ? "Checking..." : "Check Paths"}
            </button>
          </div>
        </section>

        {/* Trade-Off Route Cards */}
        <section className="results-list scroll-pane" aria-label="Route choices">
          {verificationBanner && (
            <div className="verified-banner" role="status">
              <div>
                <div className="verified-banner-text">{verificationBanner.summary}</div>
                <div className="verified-banner-sub">
                  Route cards updated · Reporter identity kept private
                </div>
              </div>
              <button
                type="button"
                className="icon-btn"
                style={{ width: 28, height: 28, flexShrink: 0 }}
                aria-label="Dismiss update notice"
                onClick={() => {
                  setVerificationBanner(null);
                  setHighlightedRouteIds([]);
                }}
              >
                <X size={14} />
              </button>
            </div>
          )}

          {routeError && (
            <div className="glass-card" style={{ padding: 14, color: "var(--coral)", fontSize: "0.85rem" }}>
              {routeError}
            </div>
          )}

          {routes.map((route) => (
            <RouteCard
              key={route.route_id}
              route={route}
              alternatives={routes}
              isSelected={route.route_id === selectedRouteId}
              isHighlighted={highlightedRouteIds.includes(route.route_id)}
              onSelect={setSelectedRouteId}
              onShare={handleShareWalk}
            />
          ))}

          {routes.length > 0 && (
            <div className="privacy-note">
              Walking directions by FOSSGIS / OSRM · Verified walker checks ·{" "}
              <a
                href="/admin"
                className="footer-mod-link"
                onClick={(e) => {
                  e.preventDefault();
                  navigateTo("/admin");
                }}
              >
                Moderator Portal
              </a>
            </div>
          )}
        </section>
      </main>

      <ReportModal
        isOpen={reportModalOpen}
        onClose={() => setReportModalOpen(false)}
        pickedLocation={pickedLocation}
        onRequestMapPick={handleRequestMapPick}
        onSubmit={handleSubmitReport}
      />

      {toast && (
        <div className="toast-bar" role="status" aria-live="polite">
          {toast}
        </div>
      )}
    </div>
  );
}

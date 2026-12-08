import React, { useCallback, useEffect, useRef, useState } from "react";
import {
  ArrowUpDown,
  Bookmark,
  Crosshair,
  History,
  Layers,
  MapPin,
  Menu,
  Moon,
  Navigation,
  Plus,
  Search,
  Shield,
  Sun,
  Trophy,
  X,
} from "lucide-react";
import {
  calculateRoutes,
  compareExactRoutes,
  fetchMyRewards,
  fetchPresets,
  fetchReports,
  getEventsUrl,
  searchPlaces,
  submitReport,
  syncUser,
} from "./api";
import logo from "./assets/logo.png";
import AdminPortal from "./components/AdminPortal";
import AuthButton from "./components/AuthButton";
import Leaderboard from "./components/Leaderboard";
import ReportModal from "./components/ReportModal";
import RewardsBar from "./components/RewardsBar";
import RouteCard from "./components/RouteCard";
import RouteMap from "./components/RouteMap";

// ── Place autocomplete ────────────────────────────────────────────────────────
const placeCache = new Map();

function PlaceAutocomplete({
  label,
  icon,
  value,
  onSelectPlace,
  onEdit,
  liveGps,
  allowUseMyLocation = false,
}) {
  const [text, setText] = useState(value?.name || "");
  const [suggestions, setSuggestions] = useState([]);
  const [open, setOpen] = useState(false);
  const timerRef = useRef(null);
  const wrapRef = useRef(null);

  useEffect(() => {
    if (value?.name) setText(value.name);
  }, [value]);

  useEffect(() => {
    const handleOutside = (e) => {
      if (wrapRef.current && !wrapRef.current.contains(e.target)) setOpen(false);
    };
    document.addEventListener("pointerdown", handleOutside);
    return () => document.removeEventListener("pointerdown", handleOutside);
  }, []);

  const [searchStatus, setSearchStatus] = useState("");
  const searchId = useRef(0);
  const loadSuggestions = async (q, remote = false) => {
    const id = ++searchId.current;
    setSearchStatus("Searching Bengaluru…");
    const key = (q || "").trim().toLowerCase();
    if (!remote && placeCache.has(key)) { setSuggestions(placeCache.get(key)); setSearchStatus(""); return; }
    try {
      const data = await searchPlaces(q, remote);
      if (id !== searchId.current) return;
      const places = data.places || [];
      if (placeCache.size > 100) placeCache.clear();
      if (!remote && places.length) placeCache.set(key, places);
      setSearchStatus(places.length ? "" : "No Bengaluru matches. Check the spelling or choose another local landmark.");
      setSuggestions(places);
    } catch (error) { if (id === searchId.current) { if (!remote) setSuggestions([]); setSearchStatus(error.message); } }
  };

  const handleChange = (e) => {
    const next = e.target.value;
    ++searchId.current;
    setSuggestions([]);
    setSearchStatus("Searching Bengaluru…");
    setText(next);
    if (onEdit) onEdit();
    setOpen(true);
    clearTimeout(timerRef.current);
    timerRef.current = setTimeout(() => loadSuggestions(next), 140);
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
          onFocus={() => { setOpen(true); loadSuggestions(text); }}
          onChange={handleChange}
        />
        {text && (
          <button
            type="button"
            className="input-clear-btn"
            aria-label={`Clear ${label}`}
            onClick={() => { setText(""); if (onEdit) onEdit(); setOpen(true); loadSuggestions(""); }}
          >
            <X size={13} />
          </button>
        )}
      </div>

      {open && (
        <div className="place-suggestions scroll-pane" role="listbox" aria-label={`${label} suggestions`}>
          {searchStatus && <div role="status" className="suggestion-item">{searchStatus}</div>}
          {text.trim() && <button type="button" className="suggestion-item" onClick={() => { clearTimeout(timerRef.current); loadSuggestions(text, true); }}>Search Bengaluru on OpenStreetMap</button>}
          {allowUseMyLocation && liveGps && (
            <button
              type="button"
              role="option"
              className="suggestion-item gps-option"
              onClick={() => {
                const gpsPlace = { id: "live_gps", name: "Your location", area: "Live GPS", latitude: liveGps.latitude, longitude: liveGps.longitude, isLiveGps: true };
                setText("Your location");
                setOpen(false);
                onSelectPlace(gpsPlace);
              }}
            >
              <span className="suggestion-name" style={{ display: "flex", alignItems: "center", gap: 6, color: "var(--gblue)" }}>
                <Crosshair size={14} /> Your location (GPS)
              </span>
              <span className="suggestion-sub">{liveGps.latitude.toFixed(4)}, {liveGps.longitude.toFixed(4)}</span>
            </button>
          )}
          {suggestions.map((place) => (
            <button
              key={place.id}
              type="button"
              role="option"
              className="suggestion-item"
              onClick={() => { setText(place.name); setOpen(false); onSelectPlace(place); }}
            >
              <span className="suggestion-name">{place.name}</span>
              <span className="suggestion-sub">{[place.area, place.subtitle, place.latitude.toFixed(4) + ", " + place.longitude.toFixed(4)].filter(Boolean).join(" · ")}</span>
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

// ── Main App ──────────────────────────────────────────────────────────────────
export default function App({ clerkEnabled = false }) {
  const [pathname, setPathname] = useState(() => window.location.pathname || "/");
  const [theme, setTheme] = useState("light");
  const [presets, setPresets] = useState([]);
  const [activePresetId, setActivePresetId] = useState(null);

  const [liveGps, setLiveGps] = useState(null);
  const [origin, setOrigin] = useState(null);
  const [destination, setDestination] = useState(null);
  const userEditedOriginRef = useRef(false);

  const [directionsOpen, setDirectionsOpen] = useState(
    () => new URLSearchParams(window.location.search).get("directions") === "1"
  );
  const [railPanel, setRailPanel] = useState(null); // null | 'saved' | 'recents' | 'leaderboard'
  const [recentRoutes, setRecentRoutes] = useState(() => {
    try { return JSON.parse(localStorage.getItem("safeguard_recent_routes") || "[]"); }
    catch { return []; }
  });

  const [rankingMode, setRankingMode] = useState("safest");
  const [nightMode, setNightMode] = useState(true);

  const [routes, setRoutes] = useState([]);
  const [routeConfidence, setRouteConfidence] = useState(null);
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

  // ── Clerk / rewards state ──────────────────────────────────────────────────
  const [clerkUser, setClerkUser] = useState(null);
  const [userStats, setUserStats] = useState(null);
  const [leaderboardOpen, setLeaderboardOpen] = useState(false);

  // Listen to Clerk's global user object
  useEffect(() => {
    if (!clerkEnabled) return;
    let interval;
    const check = () => {
      const c = window.Clerk;
      if (c) {
        setClerkUser(c.user || null);
        clearInterval(interval);
        // Also set up listener for sign-in/out
        c.addListener?.((resources) => {
          setClerkUser(resources.user || null);
        });
      }
    };
    interval = setInterval(check, 300);
    check();
    return () => clearInterval(interval);
  }, [clerkEnabled]);

  // Sync user to backend + fetch rewards when Clerk user changes
  useEffect(() => {
    if (!clerkEnabled || !clerkUser) { setUserStats(null); return; }
    const uid = clerkUser.id;
    // Sync profile
    syncUser({
      clerkUserId: uid,
      displayName: clerkUser.fullName || clerkUser.username || "SafeGuard User",
      email: clerkUser.primaryEmailAddress?.emailAddress || "",
      avatarUrl: clerkUser.imageUrl || "",
    }).catch(() => {});
    // Fetch rewards
    fetchMyRewards(uid)
      .then((data) => setUserStats(data || null))
      .catch(() => setUserStats(null));
  }, [clerkEnabled, clerkUser]);

  const isAdminRoute = pathname === "/admin" || pathname.startsWith("/admin/");

  useEffect(() => {
    const onPopState = () => setPathname(window.location.pathname || "/");
    window.addEventListener("popstate", onPopState);
    return () => window.removeEventListener("popstate", onPopState);
  }, []);

  useEffect(() => { document.documentElement.setAttribute("data-theme", theme); }, [theme]);

  const showToast = useCallback((msg) => {
    setToast(msg);
    setTimeout(() => setToast((curr) => (curr === msg ? "" : curr)), 3600);
  }, []);

  const refreshReports = useCallback(async () => {
    try {
      const data = await fetchReports("all");
      const list = data.reports || [];
      setReports(list);
      return list;
    } catch { return []; }
  }, []);

  const recordRecentRoute = useCallback((orig, dest) => {
    if (!orig || !dest) return;
    setRecentRoutes((prev) => {
      const origName = orig.name || "Origin";
      const destName = dest.name || "Destination";
      const entry = { id: `${origName}-${destName}`, origin: { ...orig, name: origName }, destination: { ...dest, name: destName }, ts: Date.now() };
      const filtered = prev.filter((item) => item.id !== entry.id);
      const next = [entry, ...filtered].slice(0, 6);
      try { localStorage.setItem("safeguard_recent_routes", JSON.stringify(next)); } catch {}
      return next;
    });
  }, []);

  const routeRequestId = useRef(0);
  const runRouteSearch = useCallback(
    async ({ orig, dest, pref = rankingMode, night = nightMode, exactRoutes = null }) => {
      if (!orig || !dest) return null;
      const oLat = Number(orig.latitude), oLon = Number(orig.longitude);
      const dLat = Number(dest.latitude), dLon = Number(dest.longitude);
      if (!Number.isFinite(oLat) || !Number.isFinite(oLon) || !Number.isFinite(dLat) || !Number.isFinite(dLon)) return null;

      const id = ++routeRequestId.current;
      setLoadingRoutes(true);
      setRoutes([]);
      setRouteError("");
      try {
        const data = exactRoutes
          ? await compareExactRoutes({ routes: exactRoutes, preferredRanking: pref, nightMode: night })
          : await calculateRoutes({ origin: orig, destination: dest, preferredRanking: pref, nightMode: night });
        if (routeRequestId.current !== id) return null;
        const nextRoutes = data.routes || [];
        setRouteConfidence(data.confidence || null);
        if (!exactRoutes) {
          recordRecentRoute(orig, dest);
        }
        setRoutes(nextRoutes);
        if (nextRoutes.length > 0) setSelectedRouteId((p) => nextRoutes.some((r) => r.route_id === p) ? p : nextRoutes[0].route_id);
        return nextRoutes;
      } catch (error) {
        if (routeRequestId.current === id) {
          setRoutes([]);
          setRouteError(error.message === "Failed to fetch" ? "Cannot reach walking directions. Check your connection and retry." : error.message);
        }
        return null;
      } finally {
        if (routeRequestId.current === id) setLoadingRoutes(false);
      }
    },
    [rankingMode, nightMode, recordRecentRoute]
  );

  // Fast parallel boot
  useEffect(() => {
    let mounted = true;
    (async () => {
      const [, presetRes] = await Promise.all([refreshReports(), fetchPresets().catch(() => ({ presets: [] }))]);
      if (!mounted) return;
      const list = presetRes.presets || [];
      setPresets(list);
      if (list.length > 0) {
        const first = list[0];
        if (!userEditedOriginRef.current) setOrigin((curr) => curr || first.origin);
        setDestination((curr) => curr || first.destination);
      }
    })();
    return () => { mounted = false; };
  }, [refreshReports]);

  // Real-time Server-Sent Events subscription for live safety updates
  const activeRouteDepsRef = useRef({ origin: null, destination: null, rankingMode: "safest", nightMode: true, runRouteSearch: null });
  activeRouteDepsRef.current = { origin, destination, rankingMode, nightMode, runRouteSearch };

  useEffect(() => {
    if (typeof EventSource === "undefined" || isAdminRoute) return undefined;
    const es = new EventSource(getEventsUrl());

    const handleLiveUpdate = (e) => {
      let payload = {};
      try { payload = JSON.parse(e.data || "{}"); } catch {}
      refreshReports();
      if (payload.summary) {
        setVerificationBanner({
          summary: payload.summary,
          isNewlyVerified: Boolean(payload.is_newly_verified ?? true),
        });
      }
      const { origin: o, destination: d, rankingMode: pref, nightMode: night, runRouteSearch: search } = activeRouteDepsRef.current;
      if (o && d && search) {
        search({ orig: o, dest: d, pref, night });
      }
    };

    es.addEventListener("report_verified", handleLiveUpdate);
    es.addEventListener("dataset_updated", handleLiveUpdate);
    return () => {
      es.removeEventListener("report_verified", handleLiveUpdate);
      es.removeEventListener("dataset_updated", handleLiveUpdate);
      es.close();
    };
  }, [isAdminRoute, refreshReports]);

  const handleLocationDetected = useCallback((coords) => {
    setLiveGps(coords);
    if (!userEditedOriginRef.current) {
      setOrigin({ id: "live_gps", name: "Your location", area: "Live GPS", latitude: coords.latitude, longitude: coords.longitude, isLiveGps: true });
    }
  }, []);

  const handleRecenterOrigin = useCallback((coords) => {
    const gpsOrigin = { id: "live_gps", name: "Your location", area: "Live GPS", latitude: coords.latitude, longitude: coords.longitude, isLiveGps: true };
    setLiveGps(coords);
    if (directionsOpen && destination) {
      userEditedOriginRef.current = false;
      setOrigin(gpsOrigin);
      runRouteSearch({ orig: gpsOrigin, dest: destination });
    }
  }, [directionsOpen, destination, runRouteSearch]);

  const handleSelectPreset = (preset) => {
    userEditedOriginRef.current = true;
    setActivePresetId(preset.id);
    setOrigin(preset.origin);
    setDestination(preset.destination);
    setDirectionsOpen(true);
    setRailPanel(null);
    setVerificationBanner(null);
    setHighlightedRouteIds([]);
    runRouteSearch({ orig: preset.origin, dest: preset.destination });
  };

  function invalidatePlace(setPlace, isOrigin = false) {
    ++routeRequestId.current;
    if (isOrigin) userEditedOriginRef.current = true;
    setPlace(null);
    setActivePresetId(null);
    setRoutes([]);
    setRouteError("");
    setLoadingRoutes(false);
  }

  const handleOriginSelect = (place) => {
    userEditedOriginRef.current = !place.isLiveGps;
    setActivePresetId(null);
    setOrigin(place);
    if (destination) runRouteSearch({ orig: place, dest: destination });
  };

  const handleDestinationSelect = (place) => {
    setActivePresetId(null);
    setDestination(place);
    setDirectionsOpen(true);
    const activeOrig = origin || (liveGps ? { id: "live_gps", name: "Your location", latitude: liveGps.latitude, longitude: liveGps.longitude, isLiveGps: true } : null);
    if (activeOrig) {
      if (!origin) setOrigin(activeOrig);
      runRouteSearch({ orig: activeOrig, dest: place });
    }
  };

  const handleSwapEndpoints = () => {
    if (!origin && !destination) return;
    userEditedOriginRef.current = true;
    const prevOrig = origin, prevDest = destination;
    setOrigin(prevDest);
    setDestination(prevOrig);
    if (prevOrig && prevDest) runRouteSearch({ orig: prevDest, dest: prevOrig });
  };

  const handleRankingToggle = (mode) => {
    setRankingMode(mode);
    if (origin && destination) runRouteSearch({ orig: origin, dest: destination, pref: mode, night: nightMode });
  };

  const handleNightToggle = () => {
    const next = !nightMode;
    setNightMode(next);
    if (origin && destination) runRouteSearch({ orig: origin, dest: destination, pref: rankingMode, night: next });
  };

  const handleShareWalk = async (route) => {
    const obs = route.street_observation || {};
    const label = obs.label || route.route_id;
    const message = `Walking ${label} (${obs.duration_text}) from ${origin?.name || "Start"} to ${destination?.name || "Destination"} — ${obs.observation || "Route checked on SafeGuard"}.`;
    if (navigator.share) {
      try { await navigator.share({ title: "My SafeGuard Walk", text: message }); return; } catch {}
    }
    try { await navigator.clipboard.writeText(message); showToast("Walk summary copied — paste to share."); }
    catch { showToast(message); }
  };

  const handleRequestMapPick = ({ pickFromMap, useCoords }) => {
    if (useCoords) { setPickedLocation(useCoords); showToast("Current spot pinned."); return; }
    if (pickFromMap) { setReportModalOpen(false); setPickLocationMode(true); }
  };

  const handleMapPick = (coords) => {
    setPickedLocation(coords);
    setPickLocationMode(false);
    setReportModalOpen(true);
  };

  const handleSubmitReport = async (payload) => {
    await submitReport(payload);
    await refreshReports();
    // Refresh rewards after submission
    if (clerkUser?.id) {
      fetchMyRewards(clerkUser.id).then(setUserStats).catch(() => {});
    }
    const pts = 10 + (payload.image_data ? 15 : 0);
    showToast(`Thank you! Your report was submitted. ${clerkUser ? `🎯 +${pts} pts earned!` : "It will be reviewed by a moderator."}`);
  };

  const pendingVerificationRef = useRef(null);

  const navigateTo = useCallback(async (targetPath) => {
    if (window.location.pathname !== targetPath) window.history.pushState({}, "", targetPath);
    setPathname(targetPath);
    if (targetPath === "/") {
      await refreshReports();
      let pendingEvent = pendingVerificationRef.current;
      if (!pendingEvent) {
        try { const raw = sessionStorage.getItem("safeguard_last_verification_event"); if (raw) pendingEvent = JSON.parse(raw); } catch {}
      }
      if (pendingEvent) {
        pendingVerificationRef.current = null;
        sessionStorage.removeItem("safeguard_last_verification_event");
        const prevRoutesSnapshot = [...routes];
        const exactCurrent = prevRoutesSnapshot.map((r) => ({ route_id: r.route_id, distance_km: r.distance_km, duration_minutes: r.duration_minutes, coordinates: r.coordinates }));
        const refreshed = origin && destination
          ? await runRouteSearch({ orig: origin, dest: destination, pref: rankingMode, night: nightMode, exactRoutes: exactCurrent.length > 0 ? exactCurrent : null })
          : null;
        if (refreshed && prevRoutesSnapshot.length > 0) {
          const changedIds = refreshed
            .filter((nextR) => { const oldR = prevRoutesSnapshot.find((o) => o.route_id === nextR.route_id); return !oldR || oldR.safety_score !== nextR.safety_score || oldR.street_observation?.observation !== nextR.street_observation?.observation; })
            .map((r) => r.route_id);
          setHighlightedRouteIds(changedIds);
        }
        if (pendingEvent.summary) setVerificationBanner({ summary: pendingEvent.summary, isNewlyVerified: Boolean(pendingEvent.is_newly_verified) });
      }
    }
  }, [refreshReports, routes, origin, destination, rankingMode, nightMode, runRouteSearch]);

  if (isAdminRoute) {
    return (
      <AdminPortal
        theme={theme}
        onToggleTheme={() => setTheme((t) => (t === "dark" ? "light" : "dark"))}
        onNavigateHome={() => navigateTo("/")}
        onVerificationEvent={(evt) => { pendingVerificationRef.current = evt; }}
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
        onLocationDetected={handleLocationDetected}
        onRecenterOrigin={handleRecenterOrigin}
      />

      {/* ── Left Navigation Rail ── */}
      <aside className="gmaps-rail" aria-label="Primary navigation">
        <button
          type="button"
          className="rail-btn"
          title={directionsOpen ? "Collapse directions" : "Open directions"}
          aria-label={directionsOpen ? "Collapse directions" : "Open directions"}
          onClick={() => setDirectionsOpen((v) => !v)}
        >
          <Menu size={20} />
        </button>

        <div className="rail-logo" title="Safora · SafeGuard">
          <img src={logo} alt="Safora" />
        </div>

        <button
          type="button"
          className={`rail-item ${railPanel === "saved" ? "active" : ""}`}
          onClick={() => setRailPanel((p) => (p === "saved" ? null : "saved"))}
        >
          <Bookmark size={18} />
          <span>Saved</span>
        </button>

        <button
          type="button"
          className={`rail-item ${railPanel === "recents" ? "active" : ""}`}
          onClick={() => setRailPanel((p) => (p === "recents" ? null : "recents"))}
        >
          <History size={18} />
          <span>Recents</span>
        </button>

        <button
          type="button"
          className="rail-item"
          onClick={() => {
            if (!pickedLocation && (liveGps || origin)) {
              const src = liveGps || origin;
              setPickedLocation({ latitude: src.latitude, longitude: src.longitude });
            }
            setReportModalOpen(true);
          }}
        >
          <Plus size={18} />
          <span>Report</span>
        </button>

        {/* Leaderboard rail button */}
        <button
          type="button"
          className={`rail-item ${leaderboardOpen ? "active" : ""}`}
          onClick={() => setLeaderboardOpen(true)}
          title="Leaderboard & Rewards"
        >
          <Trophy size={18} />
          <span>Rewards</span>
        </button>

        <div className="rail-spacer" />

        <button
          type="button"
          className="rail-item"
          onClick={() => navigateTo("/admin")}
          title="Open Moderator Portal"
        >
          <Shield size={18} />
          <span>Admin</span>
        </button>
      </aside>

      {/* ── Top-Right Floating Controls ── */}
      <div className="gmaps-top-actions">
        <button
          type="button"
          className={`pill-btn ${nightMode ? "active" : ""}`}
          onClick={handleNightToggle}
          title="Prioritize street lighting and nearby help centers"
        >
          <Moon size={14} aria-hidden="true" />
          {nightMode ? "Night Priority" : "Day Weights"}
        </button>

        <button
          type="button"
          className="pill-btn primary"
          onClick={() => {
            if (!pickedLocation && (liveGps || origin)) {
              const src = liveGps || origin;
              setPickedLocation({ latitude: src.latitude, longitude: src.longitude });
            }
            setReportModalOpen(true);
          }}
        >
          <Plus size={15} aria-hidden="true" />
          Report Spot
        </button>

        {/* Auth button (Clerk or leaderboard trophy) */}
        <AuthButton
          clerkEnabled={clerkEnabled}
          userStats={userStats}
          onShowLeaderboard={() => setLeaderboardOpen(true)}
        />
      </div>

      {/* Pick-on-map helper banner */}
      {pickLocationMode && (
        <div className="toast-bar" style={{ top: 72, bottom: "auto", right: 16, display: "flex", alignItems: "center", gap: 10 }}>
          <MapPin size={16} style={{ color: "var(--coral)" }} />
          <span>Tap anywhere on the map to pin the spot</span>
          <button
            type="button"
            className="icon-btn"
            style={{ width: 28, height: 28 }}
            aria-label="Cancel map pick"
            onClick={() => { setPickLocationMode(false); setReportModalOpen(true); }}
          >
            <X size={14} />
          </button>
        </div>
      )}

      {/* ── Companion Panel (top-left search + directions) ── */}
      <main className="companion-panel">
        {!directionsOpen ? (
          <div className="gmaps-search-pill">
            <div className="gmaps-search-input-wrap">
              <PlaceAutocomplete
                label="Search Safora Maps"
                icon={<Search size={17} style={{ color: "var(--muted)", flexShrink: 0 }} aria-hidden="true" />}
                value={destination}
                onEdit={() => invalidatePlace(setDestination)}
                onSelectPlace={handleDestinationSelect}
              />
            </div>
            <button
              type="button"
              className="gmaps-directions-btn"
              title="Directions"
              aria-label="Open directions from your location"
              onClick={() => setDirectionsOpen(true)}
            >
              <Navigation size={16} />
            </button>
          </div>
        ) : (
          <section className="glass-card planner-card" aria-label="Directions and safety routing">
            <div className="directions-header">
              <div className="directions-title">
                <Navigation size={15} style={{ color: "var(--gblue)" }} />
                <span>Walking Directions</span>
                {liveGps && (
                  <span className="gps-badge">
                    <span className="gps-dot-inline" /> GPS active
                  </span>
                )}
              </div>
              <button
                type="button"
                className="icon-btn"
                style={{ width: 30, height: 30 }}
                aria-label="Close directions panel"
                onClick={() => setDirectionsOpen(false)}
              >
                <X size={15} />
              </button>
            </div>

            <div className="directions-inputs-row">
              <div className="place-inputs" style={{ flex: 1 }}>
                <PlaceAutocomplete
                  label={liveGps ? "Your location" : "Choose starting point..."}
                  icon={<Crosshair size={15} style={{ color: "var(--gblue)", flexShrink: 0 }} aria-hidden="true" />}
                  value={origin}
                  liveGps={liveGps}
                  allowUseMyLocation
                  onEdit={() => invalidatePlace(setOrigin, true)}
                  onSelectPlace={handleOriginSelect}
                />
                <PlaceAutocomplete
                  label="Choose destination..."
                  icon={<MapPin size={15} style={{ color: "var(--coral)", flexShrink: 0 }} aria-hidden="true" />}
                  value={destination}
                  onEdit={() => invalidatePlace(setDestination)}
                  onSelectPlace={handleDestinationSelect}
                />
              </div>
              <button
                type="button"
                className="swap-btn"
                title="Swap starting point and destination"
                aria-label="Swap starting point and destination"
                onClick={handleSwapEndpoints}
              >
                <ArrowUpDown size={15} />
              </button>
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
                <button type="button" className={rankingMode === "safest" ? "active" : ""} onClick={() => handleRankingToggle("safest")}>
                  Safer for Night
                </button>
                <button type="button" className={rankingMode === "fastest" ? "active" : ""} onClick={() => handleRankingToggle("fastest")}>
                  Fastest
                </button>
              </div>
              <button
                type="button"
                className="pill-btn primary"
                disabled={!origin || !destination || loadingRoutes}
                onClick={() => runRouteSearch({ orig: origin, dest: destination })}
              >
                {loadingRoutes ? "Routing..." : "Go"}
              </button>
            </div>

            {/* Rewards bar in directions panel when signed in */}
            {userStats && (
              <RewardsBar stats={userStats} onOpenLeaderboard={() => setLeaderboardOpen(true)} />
            )}
          </section>
        )}

        {/* Saved presets flyout */}
        {railPanel === "saved" && presets.length > 0 && (
          <section className="glass-card rail-flyout" aria-label="Saved safe walks">
            <div className="rail-flyout-head">
              <strong>Saved Safe Walks</strong>
              <button type="button" className="input-clear-btn" onClick={() => setRailPanel(null)}><X size={14} /></button>
            </div>
            {presets.map((p) => (
              <button key={p.id} type="button" className="suggestion-item" onClick={() => handleSelectPreset(p)}>
                <span className="suggestion-name">{p.title}</span>
                <span className="suggestion-sub">{p.city} · {p.subtitle}</span>
              </button>
            ))}
          </section>
        )}

        {/* Recents flyout */}
        {railPanel === "recents" && (
          <section className="glass-card rail-flyout" aria-label="Recent directions">
            <div className="rail-flyout-head">
              <strong>Recent Routes</strong>
              <button type="button" className="input-clear-btn" onClick={() => setRailPanel(null)}><X size={14} /></button>
            </div>
            {recentRoutes.length === 0 ? (
              <p className="suggestion-sub" style={{ margin: "6px 4px" }}>No recent searches yet. Pick a destination to start.</p>
            ) : (
              recentRoutes.map((item) => (
                <button
                  key={item.id}
                  type="button"
                  className="suggestion-item"
                  onClick={() => {
                    userEditedOriginRef.current = !item.origin.isLiveGps;
                    setOrigin(item.origin);
                    setDestination(item.destination);
                    setDirectionsOpen(true);
                    setRailPanel(null);
                    runRouteSearch({ orig: item.origin, dest: item.destination });
                  }}
                >
                  <span className="suggestion-name">{item.origin.name} → {item.destination.name}</span>
                </button>
              ))
            )}
          </section>
        )}

        {/* Route cards */}
        {(routes.length > 0 || routeError || verificationBanner) && (
          <section className="results-list scroll-pane" aria-label="Route choices">
            {verificationBanner && (
              <div className="verified-banner" role="status">
                <div>
                  <div className="verified-banner-text">{verificationBanner.summary}</div>
                  <div className="verified-banner-sub">Route cards updated · Reporter identity kept private</div>
                </div>
                <button
                  type="button"
                  className="icon-btn"
                  style={{ width: 28, height: 28, flexShrink: 0 }}
                  aria-label="Dismiss update notice"
                  onClick={() => { setVerificationBanner(null); setHighlightedRouteIds([]); }}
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
                confidence={routeConfidence}
                onSelect={setSelectedRouteId}
                onShare={handleShareWalk}
              />
            ))}

            {routes.length > 0 && (
              <div className="privacy-note">
                Walking directions by OSRM · Verified community checks ·{" "}
                <a href="/admin" className="footer-mod-link" onClick={(e) => { e.preventDefault(); navigateTo("/admin"); }}>
                  Moderator Portal
                </a>
              </div>
            )}
          </section>
        )}
      </main>

      {/* Bottom-Left Layers Card */}
      <button
        type="button"
        className={`gmaps-layers-card ${theme === "dark" ? "night" : "day"}`}
        onClick={() => setTheme((t) => (t === "dark" ? "light" : "dark"))}
        aria-label={theme === "dark" ? "Switch to daylight map" : "Switch to twilight night map"}
        title="Switch map layer (Daylight / Twilight)"
      >
        <div className="layers-preview" aria-hidden="true">
          {theme === "dark" ? <Sun size={18} /> : <Moon size={18} />}
        </div>
        <span className="layers-label">
          <Layers size={12} aria-hidden="true" />
          {theme === "dark" ? "Daylight" : "Night Map"}
        </span>
      </button>

      {/* Report modal */}
      <ReportModal
        isOpen={reportModalOpen}
        onClose={() => setReportModalOpen(false)}
        pickedLocation={pickedLocation}
        onRequestMapPick={handleRequestMapPick}
        onSubmit={handleSubmitReport}
        clerkUser={clerkUser}
      />

      {/* Leaderboard modal */}
      <Leaderboard
        isOpen={leaderboardOpen}
        onClose={() => setLeaderboardOpen(false)}
        clerkUserId={clerkUser?.id || null}
        clerkEnabled={clerkEnabled}
      />

      {/* Toast */}
      {toast && (
        <div className="toast-bar" role="status" aria-live="polite">
          {toast}
        </div>
      )}
    </div>
  );
}

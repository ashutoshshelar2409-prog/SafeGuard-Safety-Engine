import React, { Suspense, lazy, useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  ArrowRight,
  ArrowUpDown,
  Building2,
  Compass,
  Crosshair,
  Flag,
  Footprints,
  Hospital,
  Lightbulb,
  MapPin,
  MessageSquareWarning,
  Moon,
  RefreshCw,
  Search,
  ShieldAlert,
  SlidersHorizontal,
  X,
} from "lucide-react";
import {
  calculateRoutes,
  compareExactRoutes,
  fetchPresets,
  fetchPublicSummary,
  fetchReports,
  getEventsUrl,
  searchPlaces,
  submitReport,
  voteOnReport,
  warmBackend,
} from "./api";
import ActiveJourney from "./components/ActiveJourney";
import AppFooter from "./components/AppFooter";
import AppHeader from "./components/AppHeader";
import { CityCrimeContextCard, CrimeStatsExplorer } from "./components/CrimeStatsPanel";
import JourneyModal from "./components/JourneyModal";
import ReportCard from "./components/ReportCard";
import ReportModal from "./components/ReportModal";
import RouteCard from "./components/RouteCard";
import RouteMap from "./components/RouteMap";
import TrustedContactView from "./components/TrustedContactView";
import {
  clearJourneySession,
  createJourney,
  loadJourneySession,
  saveJourneySession,
} from "./services/journeyApi";
import {
  Button,
  EmptyState,
  ErrorState,
  LoadingState,
} from "./components/ui/Primitives";

const AdminPortal = lazy(() => import("./components/AdminPortal"));

// ── Accessible Place Autocomplete ─────────────────────────────────────────────
const placeCache = new Map();

function PlaceAutocomplete({
  id,
  label,
  placeholder,
  icon,
  value,
  onSelectPlace,
  onEdit,
  liveGps,
  allowUseMyLocation = false,
}) {
  const [text, setText] = useState(value?.name || "");
  const [suggestions, setSuggestions] = useState([]);
  const [loading, setLoading] = useState(false);
  const [open, setOpen] = useState(false);
  const timerRef = useRef(null);
  const abortRef = useRef(null);
  const wrapRef = useRef(null);

  useEffect(() => {
    setText(value?.name || "");
  }, [value]);

  useEffect(() => {
    const handleOutside = (e) => {
      if (wrapRef.current && !wrapRef.current.contains(e.target)) setOpen(false);
    };
    document.addEventListener("pointerdown", handleOutside);
    return () => {
      document.removeEventListener("pointerdown", handleOutside);
      clearTimeout(timerRef.current);
      abortRef.current?.abort();
    };
  }, []);

  const loadSuggestions = async (q) => {
    const key = (q || "").trim().toLowerCase();
    abortRef.current?.abort();
    if (placeCache.has(key)) {
      setSuggestions(placeCache.get(key));
      setLoading(false);
      return;
    }
    const controller = new AbortController();
    abortRef.current = controller;
    setLoading(true);
    try {
      const data = await searchPlaces(q, { signal: controller.signal });
      if (controller.signal.aborted) return;
      const places = data.places || [];
      if (placeCache.size > 120) placeCache.clear();
      placeCache.set(key, places);
      setSuggestions(places);
    } catch (err) {
      if (err?.name !== "AbortError") setSuggestions([]);
    } finally {
      if (!controller.signal.aborted) setLoading(false);
    }
  };

  const handleChange = (e) => {
    const next = e.target.value;
    setText(next);
    if (onEdit) onEdit();
    setOpen(true);
    clearTimeout(timerRef.current);
    timerRef.current = setTimeout(() => loadSuggestions(next), 100);
  };

  return (
    <div className="place-field" ref={wrapRef}>
      <label htmlFor={id} className="field-label">
        {label}
      </label>
      <div className="input-shell">
        <span className="input-icon" aria-hidden="true">
          {icon}
        </span>
        <input
          id={id}
          type="text"
          autoComplete="off"
          placeholder={placeholder}
          value={text}
          onFocus={() => {
            warmBackend();
            setOpen(true);
            loadSuggestions(text);
          }}
          onChange={handleChange}
        />
        {loading && <span className="inline-spinner" aria-label="Searching locations" />}
        {text && (
          <button
            type="button"
            className="input-clear-btn"
            aria-label={`Clear ${label}`}
            onClick={() => {
              setText("");
              if (onEdit) onEdit();
              setOpen(true);
              loadSuggestions("");
            }}
          >
            <X size={14} />
          </button>
        )}
      </div>

      {open && (suggestions.length > 0 || (allowUseMyLocation && liveGps)) && (
        <div className="place-suggestions scroll-pane" role="listbox" aria-label={`${label} suggestions`}>
          {allowUseMyLocation && liveGps && (
            <button
              type="button"
              role="option"
              className="suggestion-item gps-option"
              onClick={() => {
                const gpsPlace = {
                  id: "live_gps",
                  name: "Your location",
                  area: "Live GPS",
                  latitude: liveGps.latitude,
                  longitude: liveGps.longitude,
                  isLiveGps: true,
                };
                setText("Your location");
                setOpen(false);
                onSelectPlace(gpsPlace);
              }}
            >
              <span className="suggestion-name suggestion-gps">
                <Crosshair size={14} aria-hidden="true" /> Your current location (GPS)
              </span>
              <span className="suggestion-sub">
                {liveGps.latitude.toFixed(4)}, {liveGps.longitude.toFixed(4)}
              </span>
            </button>
          )}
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

const isCurrentlyNight = () => {
  const hour = new Date().getHours();
  return hour >= 18 || hour < 6;
};

const approxDistanceKm = (a, b) => {
  if (!a || !b) return Infinity;
  const lat1 = Number(a.latitude);
  const lon1 = Number(a.longitude);
  const lat2 = Number(b.latitude);
  const lon2 = Number(b.longitude);
  if (![lat1, lon1, lat2, lon2].every(Number.isFinite)) return Infinity;
  const rad = Math.PI / 180;
  const dLat = (lat2 - lat1) * rad;
  const dLon = (lon2 - lon1) * rad;
  const h =
    Math.sin(dLat / 2) ** 2 +
    Math.cos(lat1 * rad) * Math.cos(lat2 * rad) * Math.sin(dLon / 2) ** 2;
  return 6371 * 2 * Math.atan2(Math.sqrt(h), Math.sqrt(Math.max(0, 1 - h)));
};

const MAX_AUTO_DEST_KM = 25;

const SAFETY_FACTORS = [
  {
    icon: Lightbulb,
    title: "Street lighting",
    desc: "Evaluates OpenStreetMap lighting coverage and light density per 100 m, adjusted for verified darkness reports.",
  },
  {
    icon: ShieldAlert,
    title: "Historical crime data",
    desc: "Normalizes available historical counts per kilometre to avoid penalizing longer walks unfairly.",
  },
  {
    icon: Hospital,
    title: "Emergency access",
    desc: "Considers distance to the nearest mapped police station and hospital along each candidate route.",
  },
  {
    icon: Footprints,
    title: "Road & walkway quality",
    desc: "Reviews road condition and pedestrian infrastructure availability along ~300 m route stretches.",
  },
  {
    icon: MessageSquareWarning,
    title: "Verified community reports",
    desc: "Includes human-verified local reports with 15-day recency decay and walker resolution votes.",
  },
];

const REPORT_CATEGORY_FILTERS = [
  { value: "all", label: "All categories" },
  { value: "poor_lighting", label: "Poor lighting" },
  { value: "road_hazard", label: "Road hazard" },
  { value: "harassment", label: "Harassment" },
  { value: "suspicious_activity", label: "Suspicious activity" },
  { value: "infrastructure_problem", label: "Infrastructure" },
  { value: "other", label: "Other" },
];

const DEFAULT_AUTH = {
  isLoaded: true,
  isSignedIn: false,
  userId: null,
  displayName: "",
  email: "",
  getToken: async () => null,
  openSignIn: null,
};

export default function App({ clerkEnabled = false, auth = DEFAULT_AUTH }) {
  const [pathname, setPathname] = useState(() => window.location.pathname || "/");
  const initialNight = isCurrentlyNight();
  const savedTheme = (() => {
    try {
      const s = localStorage.getItem("safeguard_theme");
      return s === "light" || s === "dark" ? s : null;
    } catch {
      return null;
    }
  })();

  // Default to calm warm-neutral light mode per design direction unless user saved dark
  const [theme, setTheme] = useState(savedTheme || "light");
  const userOverrodeNightRef = useRef(false);
  const userOverrodeThemeRef = useRef(Boolean(savedTheme));

  const handleToggleTheme = useCallback(() => {
    userOverrodeThemeRef.current = true;
    setTheme((prev) => {
      const next = prev === "dark" ? "light" : "dark";
      try {
        localStorage.setItem("safeguard_theme", next);
      } catch {}
      return next;
    });
  }, []);

  const [presets, setPresets] = useState([]);
  const [activePresetId, setActivePresetId] = useState(null);
  const [liveGps, setLiveGps] = useState(null);
  const [origin, setOrigin] = useState(null);
  const [destination, setDestination] = useState(null);
  const userEditedOriginRef = useRef(false);
  const autoFilledDestRef = useRef(false);
  const liveGpsRef = useRef(null);

  const [recentRoutes, setRecentRoutes] = useState(() => {
    try {
      return JSON.parse(localStorage.getItem("safeguard_recent_routes") || "[]");
    } catch {
      return [];
    }
  });

  const [rankingMode, setRankingMode] = useState("safest");
  const [nightMode, setNightMode] = useState(() => initialNight);
  const [weightsOpen, setWeightsOpen] = useState(false);
  const [customWeights, setCustomWeights] = useState(null);
  const [weightDraft, setWeightDraft] = useState(() =>
    initialNight
      ? { lighting: 35, crime: 20, emergency_access: 20, infrastructure: 10, community: 15 }
      : { lighting: 25, crime: 25, emergency_access: 15, infrastructure: 15, community: 20 }
  );

  const [routes, setRoutes] = useState([]);
  const [routeConfidence, setRouteConfidence] = useState(null);
  const [cityCrimeContext, setCityCrimeContext] = useState(null);
  const [selectedRouteId, setSelectedRouteId] = useState(null);
  const [loadingRoutes, setLoadingRoutes] = useState(false);
  const [routeError, setRouteError] = useState("");
  const [hasSearched, setHasSearched] = useState(false);

  const [reports, setReports] = useState([]);
  const [publicSummary, setPublicSummary] = useState(null);
  const [reportsLoading, setReportsLoading] = useState(true);
  const [reportsError, setReportsError] = useState("");
  const [reportCategoryFilter, setReportCategoryFilter] = useState("all");
  const [reportSearch, setReportSearch] = useState("");

  const [reportModalOpen, setReportModalOpen] = useState(false);
  const [pickLocationMode, setPickLocationMode] = useState(false);
  const [pickedLocation, setPickedLocation] = useState(null);

  const [journeySession, setJourneySession] = useState(() => loadJourneySession());
  const [journeyModalRoute, setJourneyModalRoute] = useState(null);

  const [verificationBanner, setVerificationBanner] = useState(null);
  const [highlightedRouteIds, setHighlightedRouteIds] = useState([]);
  const [toast, setToast] = useState("");

  const routeCacheRef = useRef(new Map());
  const plannerSectionRef = useRef(null);
  const howItWorksRef = useRef(null);
  const pendingVerificationRef = useRef(null);
  const routeRequestId = useRef(0);
  const routeAbortRef = useRef(null);

  const isAdminRoute = pathname === "/admin" || pathname.startsWith("/admin/");
  const isRoutesRoute = pathname === "/routes" || pathname.startsWith("/routes/");
  const isReportsRoute = pathname === "/community" || pathname.startsWith("/community/");
  const isJourneyRoute = pathname === "/journey" || pathname.startsWith("/journey/");
  const sharedMatch = pathname.match(/^\/shared\/journey\/([^/]+)/);
  const sharedToken = sharedMatch ? decodeURIComponent(sharedMatch[1]) : null;

  useEffect(() => {
    const onPopState = () => setPathname(window.location.pathname || "/");
    window.addEventListener("popstate", onPopState);
    return () => window.removeEventListener("popstate", onPopState);
  }, []);

  useEffect(() => {
    document.documentElement.setAttribute("data-theme", theme);
  }, [theme]);

  // Auto-detect day/night weighting every 5 minutes unless manually toggled
  useEffect(() => {
    const syncDayNight = () => {
      if (!userOverrodeNightRef.current) {
        setNightMode(isCurrentlyNight());
      }
    };
    const timer = setInterval(syncDayNight, 5 * 60 * 1000);
    return () => clearInterval(timer);
  }, []);

  const showToast = useCallback((msg) => {
    setToast(msg);
    setTimeout(() => setToast((curr) => (curr === msg ? "" : curr)), 3800);
  }, []);

  const refreshReports = useCallback(async () => {
    setReportsLoading(true);
    setReportsError("");
    try {
      const authToken = auth.isSignedIn ? await auth.getToken().catch(() => null) : null;
      const [repData, sumData] = await Promise.all([
        fetchReports("all", { authToken }),
        fetchPublicSummary().catch(() => null),
      ]);
      const list = repData.reports || [];
      setReports(list);
      if (sumData?.summary) setPublicSummary(sumData.summary);
      return list;
    } catch (err) {
      setReportsError(err?.message || "Could not load verified community reports.");
      return [];
    } finally {
      setReportsLoading(false);
    }
  }, [auth.isSignedIn, auth.getToken]);

  const recordRecentRoute = useCallback((orig, dest) => {
    if (!orig || !dest) return;
    setRecentRoutes((prev) => {
      const origName = orig.name || "Origin";
      const destName = dest.name || "Destination";
      const entry = {
        id: `${origName}-${destName}`,
        origin: { ...orig, name: origName },
        destination: { ...dest, name: destName },
        ts: Date.now(),
      };
      const filtered = prev.filter((item) => item.id !== entry.id);
      const next = [entry, ...filtered].slice(0, 5);
      try {
        localStorage.setItem("safeguard_recent_routes", JSON.stringify(next));
      } catch {}
      return next;
    });
  }, []);

  const normalizeWeightDraft = (draft) => {
    const total = Object.values(draft).reduce((acc, v) => acc + Number(v || 0), 0);
    if (total <= 0) return null;
    const out = {};
    const keys = Object.keys(draft);
    let running = 0;
    keys.forEach((k, idx) => {
      if (idx === keys.length - 1) {
        out[k] = Number((1 - running).toFixed(4));
      } else {
        const val = Number((Number(draft[k]) / total).toFixed(4));
        out[k] = val;
        running += val;
      }
    });
    return out;
  };

  const runRouteSearch = useCallback(
    async ({
      orig,
      dest,
      pref = rankingMode,
      night = nightMode,
      weights = customWeights,
      exactRoutes = null,
      bypassCache = false,
    }) => {
      if (!orig || !dest) return null;
      const oLat = Number(orig.latitude);
      const oLon = Number(orig.longitude);
      const dLat = Number(dest.latitude);
      const dLon = Number(dest.longitude);
      if (![oLat, oLon, dLat, dLon].every(Number.isFinite)) return null;

      const wKey = weights ? JSON.stringify(weights) : "default";
      const cacheKey = `${oLat.toFixed(4)},${oLon.toFixed(4)}->${dLat.toFixed(4)},${dLon.toFixed(4)}|${pref}|${night}|${wKey}|${reports.length}`;
      if (!exactRoutes && !bypassCache && routeCacheRef.current.has(cacheKey)) {
        routeAbortRef.current?.abort();
        const cached = routeCacheRef.current.get(cacheKey);
        setRoutes(cached);
        setRouteError("");
        setHasSearched(true);
        if (cached.length > 0) {
          setSelectedRouteId((p) => (cached.some((r) => r.route_id === p) ? p : cached[0].route_id));
        }
        return cached;
      }

      routeAbortRef.current?.abort();
      const controller = new AbortController();
      routeAbortRef.current = controller;

      const id = ++routeRequestId.current;
      setLoadingRoutes(true);
      setRouteError("");
      setHasSearched(true);
      try {
        const data = exactRoutes
          ? await compareExactRoutes({
              routes: exactRoutes,
              preferredRanking: pref,
              nightMode: night,
              weights,
              signal: controller.signal,
            })
          : await calculateRoutes({
              origin: orig,
              destination: dest,
              preferredRanking: pref,
              nightMode: night,
              weights,
              signal: controller.signal,
            });
        if (controller.signal.aborted || routeRequestId.current !== id) return null;
        const nextRoutes = data.routes || [];
        setRouteConfidence(data.confidence || null);
        setCityCrimeContext(data.city_crime_context || null);
        if (!exactRoutes) {
          if (routeCacheRef.current.size > 40) routeCacheRef.current.clear();
          routeCacheRef.current.set(cacheKey, nextRoutes);
          recordRecentRoute(orig, dest);
        }
        setRoutes(nextRoutes);
        if (nextRoutes.length > 0) {
          setSelectedRouteId((p) => (nextRoutes.some((r) => r.route_id === p) ? p : nextRoutes[0].route_id));
        }
        return nextRoutes;
      } catch (err) {
        if (err?.name === "AbortError") return null;
        if (routeRequestId.current === id) {
          setRoutes([]);
          setRouteError(err?.message || "Walking directions are unavailable right now. Please try again.");
        }
        return null;
      } finally {
        if (routeRequestId.current === id) setLoadingRoutes(false);
      }
    },
    [rankingMode, nightMode, customWeights, reports.length, recordRecentRoute]
  );

  // Load initial verified reports and presets in parallel
  useEffect(() => {
    let mounted = true;
    (async () => {
      const [, presetRes] = await Promise.all([
        refreshReports(),
        fetchPresets().catch(() => ({ presets: [] })),
      ]);
      if (!mounted) return;
      const list = presetRes.presets || [];
      setPresets(list);
      if (list.length > 0) {
        const gps = liveGpsRef.current;
        const nearbyPreset = gps
          ? list.find((p) => approxDistanceKm(gps, p.destination) <= MAX_AUTO_DEST_KM)
          : list[0];
        if (nearbyPreset) {
          if (!userEditedOriginRef.current && !gps) {
            setOrigin((curr) => curr || nearbyPreset.origin);
          }
          setDestination((curr) => {
            if (curr) return curr;
            autoFilledDestRef.current = true;
            return nearbyPreset.destination;
          });
        }
      }
    })();
    return () => {
      mounted = false;
    };
  }, [refreshReports]);

  // Live SSE updates for verified community reports & Overpass refreshes
  const activeRouteDepsRef = useRef({
    origin: null,
    destination: null,
    rankingMode: "safest",
    nightMode: true,
    runRouteSearch: null,
  });
  activeRouteDepsRef.current = { origin, destination, rankingMode, nightMode, runRouteSearch };

  useEffect(() => {
    if (typeof EventSource === "undefined" || isAdminRoute) return undefined;
    const es = new EventSource(getEventsUrl());

    const handleLiveUpdate = (e) => {
      let payload = {};
      try {
        payload = JSON.parse(e.data || "{}");
      } catch {}
      routeCacheRef.current.clear();
      refreshReports();
      if (payload.summary) {
        setVerificationBanner({
          summary: payload.summary,
          isNewlyVerified: Boolean(payload.is_newly_verified ?? true),
        });
      }
      const { origin: o, destination: d, rankingMode: pref, nightMode: night, runRouteSearch: search } =
        activeRouteDepsRef.current;
      if (o && d && search) {
        search({ orig: o, dest: d, pref, night, bypassCache: true });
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
    liveGpsRef.current = coords;
    setLiveGps(coords);
    if (!userEditedOriginRef.current) {
      setOrigin({
        id: "live_gps",
        name: "Your location",
        area: "Live GPS",
        latitude: coords.latitude,
        longitude: coords.longitude,
        isLiveGps: true,
      });
      setDestination((curr) => {
        if (curr && autoFilledDestRef.current && approxDistanceKm(coords, curr) > MAX_AUTO_DEST_KM) {
          autoFilledDestRef.current = false;
          return null;
        }
        return curr;
      });
    }
  }, []);

  const handleRecenterOrigin = useCallback(
    (coords) => {
      const gpsOrigin = {
        id: "live_gps",
        name: "Your location",
        area: "Live GPS",
        latitude: coords.latitude,
        longitude: coords.longitude,
        isLiveGps: true,
      };
      setLiveGps(coords);
      if (destination) {
        userEditedOriginRef.current = false;
        setOrigin(gpsOrigin);
        runRouteSearch({ orig: gpsOrigin, dest: destination });
      }
    },
    [destination, runRouteSearch]
  );

  const invalidatePlace = (setPlace, isOrigin = false) => {
    routeAbortRef.current?.abort();
    ++routeRequestId.current;
    if (isOrigin) {
      userEditedOriginRef.current = true;
    } else {
      autoFilledDestRef.current = false;
    }
    setPlace(null);
    setActivePresetId(null);
    setRoutes([]);
    setRouteError("");
    setLoadingRoutes(false);
    setHasSearched(false);
  };

  const handleSelectPreset = (preset) => {
    userEditedOriginRef.current = true;
    autoFilledDestRef.current = false;
    setActivePresetId(preset.id);
    setOrigin(preset.origin);
    setDestination(preset.destination);
    setVerificationBanner(null);
    setHighlightedRouteIds([]);
    runRouteSearch({ orig: preset.origin, dest: preset.destination });
  };

  const handleOriginSelect = (place) => {
    userEditedOriginRef.current = !place.isLiveGps;
    setActivePresetId(null);
    setOrigin(place);
  };

  const handleDestinationSelect = (place) => {
    autoFilledDestRef.current = false;
    setActivePresetId(null);
    setDestination(place);
  };

  const handleSwapEndpoints = () => {
    if (!origin && !destination) return;
    userEditedOriginRef.current = true;
    autoFilledDestRef.current = false;
    const prevOrig = origin;
    const prevDest = destination;
    setOrigin(prevDest);
    setDestination(prevOrig);
    if (prevOrig && prevDest && hasSearched) {
      runRouteSearch({ orig: prevDest, dest: prevOrig });
    }
  };

  const handleRankingToggle = (mode) => {
    setRankingMode(mode);
    if (origin && destination && hasSearched) {
      runRouteSearch({ orig: origin, dest: destination, pref: mode, night: nightMode });
    }
  };

  const handleNightToggle = () => {
    userOverrodeNightRef.current = true;
    const next = !nightMode;
    setNightMode(next);
    if (origin && destination && hasSearched) {
      runRouteSearch({ orig: origin, dest: destination, pref: rankingMode, night: next });
    }
  };

  const handleShareWalk = async (route) => {
    const obs = route.street_observation || {};
    const label = obs.label || route.route_id;
    const message = `Walking ${label} (${Math.round(route.duration_minutes || 0)} min) from ${origin?.name || "Start"} to ${destination?.name || "Destination"} — ${obs.observation || "Checked on Safora"}.`;
    if (navigator.share) {
      try {
        await navigator.share({ title: "My Safora Walk", text: message });
        return;
      } catch {}
    }
    try {
      await navigator.clipboard.writeText(message);
      showToast("Walk summary copied to clipboard.");
    } catch {
      showToast("Could not copy automatically. Please share the route manually.");
    }
  };

  const openReportModal = () => {
    if (!pickedLocation && (liveGps || origin)) {
      const src = liveGps || origin;
      setPickedLocation({ latitude: src.latitude, longitude: src.longitude });
    }
    setReportModalOpen(true);
  };

  const handleRequestMapPick = ({ pickFromMap, useCoords }) => {
    if (useCoords) {
      setPickedLocation(useCoords);
      showToast("Current spot pinned.");
      return;
    }
    if (pickFromMap) {
      setReportModalOpen(false);
      if (isReportsRoute) navigateTo("/routes");
      setPickLocationMode(true);
    }
  };

  const handleMapPick = (coords) => {
    setPickedLocation(coords);
    setPickLocationMode(false);
    setReportModalOpen(true);
  };

  const handleRequireSignIn = useCallback(() => {
    if (clerkEnabled && auth.openSignIn) {
      auth.openSignIn();
    } else {
      showToast("Sign-in is not configured in this environment.");
    }
  }, [clerkEnabled, auth.openSignIn, showToast]);

  const handleSubmitReport = async (payload) => {
    if (!auth.isSignedIn) {
      handleRequireSignIn();
      throw new Error("Please sign in to submit a report.");
    }
    const authToken = await auth.getToken();
    const res = await submitReport(payload, { authToken });
    routeCacheRef.current.clear();
    await refreshReports();
    return res;
  };

  const handleVoteReport = useCallback(
    async (reportId, voteType) => {
      if (!auth.isSignedIn) {
        handleRequireSignIn();
        return null;
      }
      const authToken = await auth.getToken();
      const res = await voteOnReport(reportId, voteType, { authToken });
      routeCacheRef.current.clear();
      await refreshReports();
      return res.report;
    },
    [auth.isSignedIn, auth.getToken, handleRequireSignIn, refreshReports]
  );

  const navigateTo = useCallback(
    async (targetPath) => {
      if (window.location.pathname !== targetPath) {
        window.history.pushState({}, "", targetPath);
      }
      setPathname(targetPath);
      window.scrollTo({ top: 0, behavior: "smooth" });

      if (targetPath === "/" || targetPath === "/routes") {
        routeCacheRef.current.clear();
        await refreshReports();
        let pendingEvent = pendingVerificationRef.current;
        if (!pendingEvent) {
          try {
            const raw = sessionStorage.getItem("safeguard_last_verification_event");
            if (raw) pendingEvent = JSON.parse(raw);
          } catch {}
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
            origin && destination && hasSearched
              ? await runRouteSearch({
                  orig: origin,
                  dest: destination,
                  pref: rankingMode,
                  night: nightMode,
                  exactRoutes: exactCurrent.length > 0 ? exactCurrent : null,
                  bypassCache: true,
                })
              : null;
          if (refreshed && prevRoutesSnapshot.length > 0) {
            const changedIds = refreshed
              .filter((nextR) => {
                const oldR = prevRoutesSnapshot.find((o) => o.route_id === nextR.route_id);
                return (
                  !oldR ||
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
    [refreshReports, routes, origin, destination, hasSearched, rankingMode, nightMode, runRouteSearch]
  );

  const scrollToHowItWorks = () => {
    if (pathname !== "/") {
      navigateTo("/");
      setTimeout(() => {
        howItWorksRef.current?.scrollIntoView({ behavior: "smooth" });
      }, 120);
      return;
    }
    howItWorksRef.current?.scrollIntoView({ behavior: "smooth" });
  };

  const scrollToPlanner = () => {
    plannerSectionRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
    setTimeout(() => document.getElementById("route-dest-input")?.focus(), 250);
  };

  const filteredPublicReports = useMemo(() => {
    const q = reportSearch.trim().toLowerCase();
    return reports.filter((r) => {
      if (reportCategoryFilter !== "all" && r.category !== reportCategoryFilter) return false;
      if (q) {
        const hay = `${r.description} ${r.category_label || ""} ${r.report_id}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }, [reports, reportCategoryFilter, reportSearch]);

  const handleStartJourney = async (payload) => {
    const res = await createJourney(payload);
    const session = {
      journeyId: res.journey.id,
      ownerToken: res.owner_token,
      sharePath: res.share_path || null,
    };
    saveJourneySession(session);
    setJourneySession(session);
    showToast("Safe Journey Guardian started.");
    navigateTo("/journey");
  };

  const handleJourneyEnded = () => {
    clearJourneySession();
    setJourneySession(null);
    navigateTo("/");
  };

  const handleSearchSubmit = (e) => {
    e.preventDefault();
    if (!origin || !destination) {
      setRouteError("Please select both a starting location and a destination.");
      return;
    }
    runRouteSearch({ orig: origin, dest: destination });
  };

  // Shared Search + Map + Route Results Workspace
  const renderPlannerWorkspace = (compactMode = false) => (
    <section
      ref={plannerSectionRef}
      className={`planner-workspace ${compactMode ? "planner-workspace-full" : ""}`}
      aria-label="Route search and interactive safety map"
    >
      <div className="planner-sidebar">
        <form className="surface-card planner-card" onSubmit={handleSearchSubmit}>
          <div className="planner-card-head">
            <h2 className="section-title-sm">Compare walking routes</h2>
            <button
              type="button"
              className={`mode-chip ${nightMode ? "active" : ""}`}
              onClick={handleNightToggle}
              title="Adjust weights toward street lighting and emergency access"
            >
              <Moon size={13} aria-hidden="true" />
              <span>{nightMode ? "Night weights" : "Day weights"}</span>
            </button>
          </div>

          <div className="route-inputs-grid">
            <div className="route-inputs-col">
              <PlaceAutocomplete
                id="route-origin-input"
                label="Starting location"
                placeholder={liveGps ? "Your location" : "Search starting point..."}
                icon={<Crosshair size={15} />}
                value={origin}
                liveGps={liveGps}
                allowUseMyLocation
                onEdit={() => invalidatePlace(setOrigin, true)}
                onSelectPlace={handleOriginSelect}
              />
              <PlaceAutocomplete
                id="route-dest-input"
                label="Destination"
                placeholder="Where are you heading?"
                icon={<MapPin size={15} />}
                value={destination}
                onEdit={() => invalidatePlace(setDestination)}
                onSelectPlace={handleDestinationSelect}
              />
            </div>
            <Button
              variant="secondary"
              size="icon"
              className="swap-endpoints-btn"
              title="Swap starting location and destination"
              aria-label="Swap starting location and destination"
              onClick={handleSwapEndpoints}
            >
              <ArrowUpDown size={15} />
            </Button>
          </div>

          <div className="planner-controls-row">
            <div className="segmented" role="group" aria-label="Route ranking priority">
              <button
                type="button"
                className={rankingMode === "safest" ? "active" : ""}
                aria-pressed={rankingMode === "safest"}
                onClick={() => handleRankingToggle("safest")}
              >
                Safer first
              </button>
              <button
                type="button"
                className={rankingMode === "fastest" ? "active" : ""}
                aria-pressed={rankingMode === "fastest"}
                onClick={() => handleRankingToggle("fastest")}
              >
                Fastest first
              </button>
            </div>

            <Button
              variant={weightsOpen || customWeights ? "secondary" : "ghost"}
              size="sm"
              onClick={() => setWeightsOpen((v) => !v)}
              aria-expanded={weightsOpen}
            >
              <SlidersHorizontal size={13} aria-hidden="true" />
              Weights
            </Button>
          </div>

          {weightsOpen && (
            <div className="weights-panel">
              <div className="weights-head">
                <strong>Customize factor weights</strong>
                <div className="weights-actions">
                  <Button
                    variant="ghost"
                    size="sm"
                    onClick={() => {
                      setCustomWeights(null);
                      setWeightDraft(
                        nightMode
                          ? { lighting: 35, crime: 20, emergency_access: 20, infrastructure: 10, community: 15 }
                          : { lighting: 25, crime: 25, emergency_access: 15, infrastructure: 15, community: 20 }
                      );
                      if (origin && destination && hasSearched) {
                        runRouteSearch({ orig: origin, dest: destination, weights: null });
                      }
                    }}
                  >
                    Reset
                  </Button>
                  <Button
                    variant="secondary"
                    size="sm"
                    onClick={() => {
                      const normalized = normalizeWeightDraft(weightDraft);
                      setCustomWeights(normalized);
                      if (origin && destination) {
                        runRouteSearch({ orig: origin, dest: destination, weights: normalized });
                      }
                    }}
                  >
                    Apply
                  </Button>
                </div>
              </div>
              {[
                ["lighting", "Street lighting"],
                ["crime", "Historical crime"],
                ["emergency_access", "Emergency access"],
                ["infrastructure", "Walkway quality"],
                ["community", "Verified reports"],
              ].map(([key, label]) => {
                const total = Object.values(weightDraft).reduce((a, b) => a + Number(b || 0), 0) || 1;
                const pct = Math.round((Number(weightDraft[key]) / total) * 100);
                return (
                  <label key={key} className="weight-row">
                    <span>{label}</span>
                    <input
                      type="range"
                      min={0}
                      max={100}
                      value={weightDraft[key]}
                      onChange={(e) =>
                        setWeightDraft((prev) => ({ ...prev, [key]: Number(e.target.value) }))
                      }
                    />
                    <span className="tabular weight-pct">{pct}%</span>
                  </label>
                );
              })}
            </div>
          )}

          <Button
            type="submit"
            variant="primary"
            className="full-width"
            disabled={!origin || !destination || loadingRoutes}
          >
            {loadingRoutes ? "Comparing routes..." : "Compare routes"}
            {!loadingRoutes && <ArrowRight size={15} aria-hidden="true" />}
          </Button>

          {presets.length > 0 && (
            <div className="preset-block">
              <span className="preset-label">Example walks</span>
              <div className="preset-row scroll-pane">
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
            </div>
          )}

          {recentRoutes.length > 0 && (
            <div className="preset-block">
              <span className="preset-label">Recent searches</span>
              <div className="preset-row scroll-pane">
                {recentRoutes.map((item) => (
                  <button
                    key={item.id}
                    type="button"
                    className="preset-chip"
                    onClick={() => {
                      userEditedOriginRef.current = !item.origin.isLiveGps;
                      setOrigin(item.origin);
                      setDestination(item.destination);
                      runRouteSearch({ orig: item.origin, dest: item.destination });
                    }}
                  >
                    {item.origin.name} → {item.destination.name}
                  </button>
                ))}
              </div>
            </div>
          )}
        </form>

        {/* Results Stack */}
        <div className="results-stack">
          {verificationBanner && (
            <div className="alert-banner success" role="status">
              <div className="alert-banner-grow">
                <strong>{verificationBanner.summary}</strong>
                <div className="hint">Route scores updated automatically. Reporter identity stays private.</div>
              </div>
              <Button
                variant="ghost"
                size="icon"
                aria-label="Dismiss update notice"
                onClick={() => {
                  setVerificationBanner(null);
                  setHighlightedRouteIds([]);
                }}
              >
                <X size={15} />
              </Button>
            </div>
          )}

          {loadingRoutes && (
            <div className="skeleton-stack" aria-label="Calculating walking routes">
              {[0, 1, 2].map((i) => (
                <div key={i} className="route-skeleton-card">
                  <div className="skeleton-line short" />
                  <div className="skeleton-line full" />
                  <div className="skeleton-line med" />
                </div>
              ))}
            </div>
          )}

          {!loadingRoutes && routeError && (
            <div className="surface-card">
              <ErrorState
                title="Could not compare routes"
                message={routeError}
                onRetry={
                  origin && destination ? () => runRouteSearch({ orig: origin, dest: destination }) : undefined
                }
              />
            </div>
          )}

          {!loadingRoutes && !routeError && routes.length === 0 && (
            <div className="surface-card">
              <EmptyState
                icon={Compass}
                title={hasSearched ? "No routes returned" : "Ready when you are"}
                description={
                  hasSearched
                    ? "Try selecting a different starting point or destination."
                    : "Choose a starting location and destination, or tap an example walk above to compare walking options with contextual safety estimates."
                }
              />
            </div>
          )}

          {!loadingRoutes && routes.length > 0 && (
            <>
              <div className="results-header">
                <h3 className="results-count">
                  {routes.length} route option{routes.length > 1 ? "s" : ""} found
                </h3>
                {routeConfidence?.label && (
                  <span className="hint">{routeConfidence.label}</span>
                )}
              </div>

              {routes.map((route) => (
                <RouteCard
                  key={route.route_id}
                  route={route}
                  alternatives={routes}
                  isSelected={route.route_id === selectedRouteId}
                  isHighlighted={highlightedRouteIds.includes(route.route_id)}
                  confidence={routeConfidence}
                  theme={theme}
                  onSelect={setSelectedRouteId}
                  onShare={handleShareWalk}
                  onStartJourney={(r) => setJourneyModalRoute(r)}
                />
              ))}

              {cityCrimeContext && <CityCrimeContextCard context={cityCrimeContext} />}
            </>
          )}
        </div>
      </div>

      <div className="planner-map-col">
        {pickLocationMode && (
          <div className="alert-banner warning map-pick-banner" role="status">
            <MapPin size={16} aria-hidden="true" />
            <span className="alert-banner-grow">Tap anywhere on the map to pin the issue location.</span>
            <Button
              variant="secondary"
              size="sm"
              onClick={() => {
                setPickLocationMode(false);
                setReportModalOpen(true);
              }}
            >
              Cancel
            </Button>
          </div>
        )}
        <div className="surface-card map-card-shell">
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
            isSignedIn={Boolean(auth.isSignedIn)}
            onVoteReport={handleVoteReport}
            onRequireSignIn={handleRequireSignIn}
          />
        </div>
      </div>
    </section>
  );

  return (
    <div className="site-shell">
      <a href="#main-content" className="skip-link">
        Skip to main content
      </a>

      <AppHeader
        pathname={pathname}
        onNavigate={navigateTo}
        onScrollToHowItWorks={scrollToHowItWorks}
        onOpenReport={openReportModal}
        theme={theme}
        onToggleTheme={handleToggleTheme}
        clerkEnabled={clerkEnabled}
        hasActiveJourney={Boolean(journeySession)}
      />

      <main id="main-content" className="site-main">
        {sharedToken ? (
          <TrustedContactView
            token={sharedToken}
            theme={theme}
            onNavigateHome={() => navigateTo("/")}
          />
        ) : isJourneyRoute && journeySession ? (
          <ActiveJourney
            session={journeySession}
            theme={theme}
            onSessionEnded={handleJourneyEnded}
            onRecalculateRoute={() => navigateTo("/routes")}
            onToast={showToast}
          />
        ) : isJourneyRoute ? (
          <div className="page-container">
            <div className="surface-card">
              <EmptyState
                icon={Compass}
                title="No active journey"
                description="Choose a route on Safe Routes and click Start Safe Journey to begin monitoring."
                action={
                  <Button variant="primary" size="sm" onClick={() => navigateTo("/routes")}>
                    Go to Safe Routes
                  </Button>
                }
              />
            </div>
          </div>
        ) : isAdminRoute ? (
          <Suspense
            fallback={
              <div className="page-container">
                <LoadingState label="Loading Admin Portal..." />
              </div>
            }
          >
            <AdminPortal
              theme={theme}
              onNavigateHome={() => navigateTo("/")}
              onVerificationEvent={(evt) => {
                pendingVerificationRef.current = evt;
              }}
            />
          </Suspense>
        ) : isRoutesRoute ? (
          <div className="page-container routes-page">
            <div className="page-head-inline">
              <div>
                <h1 className="page-title">Safe Routes</h1>
                <p className="page-subtitle">
                  Compare walking alternatives scored with available lighting, crime, emergency, infrastructure, and report data.
                </p>
              </div>
              <Button variant="secondary" size="sm" onClick={openReportModal}>
                <Flag size={14} aria-hidden="true" />
                Report an Issue
              </Button>
            </div>
            {renderPlannerWorkspace(true)}
          </div>
        ) : isReportsRoute ? (
          <div className="page-container reports-page">
            <div className="page-head-inline">
              <div>
                <span className="eyebrow">Public Safety Feed</span>
                <h1 className="page-title">Community Reports</h1>
                <p className="page-subtitle">
                  Verified street observations shared by walkers. Confirm whether issues are still active or resolved.
                </p>
              </div>
              <Button variant="primary" size="sm" onClick={openReportModal}>
                <Flag size={14} aria-hidden="true" />
                Report an Issue
              </Button>
            </div>

            {publicSummary && (
              <div className="reports-summary-row">
                <div className="surface-card stat-tile">
                  <span className="stat-label">Verified public reports</span>
                  <strong className="stat-value">{publicSummary.total_reports ?? reports.length}</strong>
                </div>
                <div className="surface-card stat-tile">
                  <span className="stat-label">Past 24 hours</span>
                  <strong className="stat-value">
                    {publicSummary.time_window_breakdown?.past_24_hours ?? 0}
                  </strong>
                </div>
                <div className="surface-card stat-tile">
                  <span className="stat-label">Decay window</span>
                  <strong className="stat-value">15 days</strong>
                  <span className="stat-sub">Reports fade automatically</span>
                </div>
              </div>
            )}

            <div className="surface-card reports-filter-bar">
              <div className="input-shell input-shell-grow">
                <Search size={15} className="input-icon" aria-hidden="true" />
                <input
                  type="search"
                  aria-label="Search verified reports"
                  placeholder="Search verified reports..."
                  value={reportSearch}
                  onChange={(e) => setReportSearch(e.target.value)}
                />
              </div>
              <select
                aria-label="Filter reports by category"
                className="form-select form-select-compact"
                value={reportCategoryFilter}
                onChange={(e) => setReportCategoryFilter(e.target.value)}
              >
                {REPORT_CATEGORY_FILTERS.map((c) => (
                  <option key={c.value} value={c.value}>
                    {c.label}
                  </option>
                ))}
              </select>
              <Button variant="secondary" size="sm" onClick={refreshReports} disabled={reportsLoading}>
                <RefreshCw size={14} className={reportsLoading ? "spin" : ""} aria-hidden="true" />
                Refresh
              </Button>
            </div>

            {reportsLoading && reports.length === 0 ? (
              <LoadingState label="Loading verified community reports..." />
            ) : reportsError ? (
              <div className="surface-card">
                <ErrorState
                  title="Could not load community reports"
                  message={reportsError}
                  onRetry={refreshReports}
                />
              </div>
            ) : filteredPublicReports.length === 0 ? (
              <div className="surface-card">
                <EmptyState
                  icon={MessageSquareWarning}
                  title="No verified reports match"
                  description="Only moderator-verified reports appear publicly. Submit a report if you spot a lighting or walkway concern."
                  action={
                    <Button variant="primary" size="sm" onClick={openReportModal}>
                      <Flag size={14} aria-hidden="true" />
                      Report an Issue
                    </Button>
                  }
                />
              </div>
            ) : (
              <div className="reports-grid">
                {filteredPublicReports.map((rep) => (
                  <ReportCard
                    key={rep.report_id}
                    report={rep}
                    onVote={handleVoteReport}
                    isSignedIn={Boolean(auth.isSignedIn)}
                    onRequireSignIn={handleRequireSignIn}
                  />
                ))}
              </div>
            )}
          </div>
        ) : (
          /* ── Home / Explore View ── */
          <div className="page-container home-page">
            {/* Compact Hero so search & map sit near the top of the viewport */}
            <section className="hero-section">
              <div className="hero-copy">
                <h1 className="hero-title">Move through your city with more confidence.</h1>
                <p className="hero-subtitle">
                  Compare walking routes using contextual safety signals—lighting, historical crime,
                  emergency access, walkway quality, and verified community reports.
                </p>
              </div>
              <div className="hero-actions">
                <Button variant="primary" size="lg" onClick={scrollToPlanner}>
                  Find a Safer Route
                  <ArrowRight size={16} aria-hidden="true" />
                </Button>
                <Button variant="secondary" size="lg" onClick={openReportModal}>
                  <Flag size={15} aria-hidden="true" />
                  Report an Issue
                </Button>
              </div>
            </section>

            {/* Primary Interactive Route Search + Map Workspace */}
            {renderPlannerWorkspace(false)}

            {/* How Safora Helps */}
            <section ref={howItWorksRef} id="how-it-works" className="info-section">
              <div className="section-head">
                <span className="eyebrow">How Safora Helps</span>
                <h2 className="section-title">Five transparent signals behind every score</h2>
                <p className="section-sub">
                  Safety scores are contextual 0–100 estimates to support your judgment. Missing data is scored
                  neutrally rather than treated as safe, and scores never guarantee personal safety.
                </p>
              </div>
              <div className="factors-grid">
                {SAFETY_FACTORS.map((factor) => {
                  const Icon = factor.icon;
                  return (
                    <article key={factor.title} className="surface-card factor-info-card">
                      <div className="factor-info-icon" aria-hidden="true">
                        <Icon size={18} />
                      </div>
                      <h3>{factor.title}</h3>
                      <p>{factor.desc}</p>
                    </article>
                  );
                })}
              </div>
            </section>

            {/* Community Contribution Section (100% real API data) */}
            <CrimeStatsExplorer />

            <section className="info-section">
              <div className="section-head-split">
                <div>
                  <span className="eyebrow">Community Contribution</span>
                  <h2 className="section-title">Verified reports keep local awareness current</h2>
                  <p className="section-sub">
                    Every report is reviewed by a human moderator before affecting route scores.
                    {publicSummary ? ` ${publicSummary.total_reports ?? reports.length} verified reports are currently active.` : ""}
                  </p>
                </div>
                <div className="section-head-actions">
                  <Button variant="secondary" size="sm" onClick={() => navigateTo("/community")}>
                    <Building2 size={14} aria-hidden="true" />
                    Browse reports
                  </Button>
                  <Button variant="primary" size="sm" onClick={openReportModal}>
                    <Flag size={14} aria-hidden="true" />
                    Report an Issue
                  </Button>
                </div>
              </div>

              {reportsLoading && reports.length === 0 ? (
                <LoadingState label="Checking recent verified reports..." />
              ) : reports.length === 0 ? (
                <div className="surface-card">
                  <EmptyState
                    icon={MessageSquareWarning}
                    title="No active verified reports yet"
                    description="Spotted a broken streetlight or walkway hazard? Share a factual report so moderators can verify it for fellow walkers."
                  />
                </div>
              ) : (
                <div className="reports-grid reports-grid-3">
                  {reports.slice(0, 3).map((rep) => (
                    <ReportCard
                      key={rep.report_id}
                      report={rep}
                      onVote={handleVoteReport}
                      isSignedIn={Boolean(auth.isSignedIn)}
                      onRequireSignIn={handleRequireSignIn}
                    />
                  ))}
                </div>
              )}
            </section>
          </div>
        )}
      </main>

      {!isAdminRoute && !isJourneyRoute && !sharedToken && (
        <AppFooter onNavigate={navigateTo} onOpenReport={openReportModal} />
      )}

      <JourneyModal
        isOpen={Boolean(journeyModalRoute)}
        onClose={() => setJourneyModalRoute(null)}
        origin={origin}
        destination={destination}
        route={journeyModalRoute}
        nightMode={nightMode}
        onStartJourney={handleStartJourney}
      />

      <ReportModal
        isOpen={reportModalOpen}
        onClose={() => setReportModalOpen(false)}
        pickedLocation={pickedLocation}
        onRequestMapPick={handleRequestMapPick}
        onSubmit={handleSubmitReport}
        clerkEnabled={clerkEnabled}
        auth={auth}
      />

      {toast && (
        <div className="toast-bar" role="status" aria-live="polite">
          {toast}
        </div>
      )}
    </div>
  );
}

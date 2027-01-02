import React, { useCallback, useEffect, useRef, useState } from "react";
import L from "leaflet";
import {
  AlertTriangle,
  CheckCircle2,
  Copy,
  Link2Off,
  Mail,
  MapPin,
  MessageSquare,
  Pause,
  Phone,
  Play,
  RefreshCw,
  Share2,
  ShieldCheck,
  WifiOff,
  XCircle,
} from "lucide-react";
import { STREET_TILES, popup } from "../mapPresentation";
import { formatRelativeAge } from "../safetyColors";
import {
  cancelJourney,
  completeJourney,
  fetchJourneyState,
  postJourneyLocation,
  revokeJourneyContact,
  submitJourneyCheckIn,
  triggerJourneySOS,
} from "../services/journeyApi";
import {
  buildJourneyMessage,
  buildMailtoHref,
  buildSmsHref,
  parseContactAction,
} from "../utils/contactLinks";
import JourneyCheckIn from "./JourneyCheckIn";
import JourneyRiskCard from "./JourneyRiskCard";
import JourneySOS from "./JourneySOS";
import { Button, ConfirmDialog, ErrorState, LoadingState } from "./ui/Primitives";

function JourneyMap({ routeCoords = [], pathPoints = [], latestLocation = null, destination = null, theme = "light" }) {
  const containerRef = useRef(null);
  const mapRef = useRef(null);
  const layerRef = useRef(null);

  useEffect(() => {
    if (!containerRef.current || mapRef.current) return undefined;
    const map = L.map(containerRef.current, { center: [12.974, 77.597], zoom: 14, zoomControl: false });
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

    if (routeCoords.length >= 2) {
      const planned = routeCoords.map((p) => [p.latitude, p.longitude]);
      planned.forEach((ll) => bounds.push(ll));
      L.polyline(planned, {
        color: "#0d7377",
        weight: 5,
        opacity: 0.72,
        dashArray: "8 6",
        lineCap: "round",
      }).addTo(layer);
    }

    if (pathPoints.length >= 2) {
      const actual = pathPoints.map((p) => [p.latitude, p.longitude]);
      actual.forEach((ll) => bounds.push(ll));
      L.polyline(actual, {
        color: "#157347",
        weight: 5,
        opacity: 0.95,
        lineCap: "round",
      }).addTo(layer);
    }

    if (destination?.latitude != null && destination?.longitude != null) {
      const ll = [destination.latitude, destination.longitude];
      bounds.push(ll);
      L.circleMarker(ll, {
        radius: 8,
        color: "#ffffff",
        weight: 2.5,
        fillColor: "#a34d00",
        fillOpacity: 1,
      })
        .bindPopup(popup("Destination", destination.name || "Destination"))
        .addTo(layer);
    }

    if (latestLocation?.latitude != null && latestLocation?.longitude != null) {
      const ll = [latestLocation.latitude, latestLocation.longitude];
      bounds.push(ll);
      L.circleMarker(ll, {
        radius: 9,
        color: "#ffffff",
        weight: 3,
        fillColor: "#1a73e8",
        fillOpacity: 1,
      })
        .bindPopup(
          popup(
            "Current location",
            `Updated ${formatRelativeAge(latestLocation.recorded_at)}`
          )
        )
        .addTo(layer);
    }

    if (bounds.length >= 1) {
      map.fitBounds(bounds, { padding: [36, 36], maxZoom: 16 });
    }
  }, [routeCoords, pathPoints, latestLocation, destination]);

  return (
    <div
      ref={containerRef}
      className="map-canvas"
      data-map-theme={theme}
      aria-label="Live journey route map"
    />
  );
}

export default function ActiveJourney({
  session,
  theme = "light",
  onSessionEnded,
  onRecalculateRoute,
  onToast,
}) {
  const [state, setState] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [trackingPaused, setTrackingPaused] = useState(false);
  const [gpsStatus, setGpsStatus] = useState("waiting"); // waiting | active | denied | unavailable
  const [isOffline, setIsOffline] = useState(() => !navigator.onLine);
  const [busyAction, setBusyAction] = useState("");
  const [lastSosResult, setLastSosResult] = useState(null);
  const [confirmEnd, setConfirmEnd] = useState(null); // "complete" | "cancel" | null

  const lastSentRef = useRef(0);

  const loadState = useCallback(async () => {
    if (!session?.journeyId || !session?.ownerToken) return;
    setError("");
    try {
      const res = await fetchJourneyState(session.journeyId, session.ownerToken);
      setState(res);
    } catch (err) {
      setError(err?.message || "Could not load active journey.");
    } finally {
      setLoading(false);
    }
  }, [session?.journeyId, session?.ownerToken]);

  useEffect(() => {
    loadState();
    const id = setInterval(loadState, 15000);
    return () => clearInterval(id);
  }, [loadState]);

  useEffect(() => {
    const onOnline = () => setIsOffline(false);
    const onOffline = () => setIsOffline(true);
    window.addEventListener("online", onOnline);
    window.addEventListener("offline", onOffline);
    return () => {
      window.removeEventListener("online", onOnline);
      window.removeEventListener("offline", onOffline);
    };
  }, []);

  // Periodic foreground browser GPS tracking (honestly stops when paused/ended/tab closed)
  const journeyStatus = state?.journey?.status;
  useEffect(() => {
    if (!session?.journeyId || !session?.ownerToken || trackingPaused || journeyStatus !== "active") {
      return undefined;
    }
    if (!navigator.geolocation) {
      setGpsStatus("unavailable");
      return undefined;
    }

    const watchId = navigator.geolocation.watchPosition(
      async ({ coords }) => {
        setGpsStatus("active");
        const now = Date.now();
        if (now - lastSentRef.current < 8000) return;
        lastSentRef.current = now;
        try {
          await postJourneyLocation(session.journeyId, session.ownerToken, {
            latitude: Number(coords.latitude.toFixed(6)),
            longitude: Number(coords.longitude.toFixed(6)),
            accuracy: coords.accuracy,
            is_simulated: false,
          });
          await loadState();
        } catch {
          // Handled via network/offline banner
        }
      },
      (err) => {
        setGpsStatus(err.code === 1 ? "denied" : "unavailable");
      },
      { enableHighAccuracy: true, timeout: 10000, maximumAge: 10000 }
    );

    return () => navigator.geolocation.clearWatch(watchId);
  }, [session?.journeyId, session?.ownerToken, trackingPaused, journeyStatus, loadState]);

  const handleCheckIn = async (response) => {
    setBusyAction("checkin");
    try {
      const res = await submitJourneyCheckIn(session.journeyId, session.ownerToken, response);
      if (response === "sos" && res.alert) {
        setLastSosResult({ delivery_status: res.alert.delivery_status });
      }
      onToast?.(
        response === "safe"
          ? "Check-in recorded. Next reminder scheduled."
          : response === "sos"
            ? "SOS alert recorded."
            : "Assistance request recorded."
      );
      await loadState();
    } catch (err) {
      onToast?.(err?.message || "Could not record check-in.");
    } finally {
      setBusyAction("");
    }
  };

  const handleSOS = async () => {
    setBusyAction("sos");
    try {
      const loc = state?.latest_location;
      const res = await triggerJourneySOS(session.journeyId, session.ownerToken, {
        confirmed: true,
        latitude: loc?.latitude,
        longitude: loc?.longitude,
        accuracy: loc?.accuracy,
        is_simulated: false,
      });
      setLastSosResult(res);
      await loadState();
    } catch (err) {
      onToast?.(err?.message || "Could not trigger SOS alert.");
    } finally {
      setBusyAction("");
    }
  };

  const handleEndJourney = async (type) => {
    setBusyAction(type);
    try {
      if (type === "complete") {
        await completeJourney(session.journeyId, session.ownerToken, "arrived");
        onToast?.("Journey completed and sharing link revoked.");
      } else {
        await cancelJourney(session.journeyId, session.ownerToken);
        onToast?.("Journey cancelled and location tracking stopped.");
      }
      setConfirmEnd(null);
      onSessionEnded?.();
    } catch (err) {
      onToast?.(err?.message || "Could not end journey.");
    } finally {
      setBusyAction("");
    }
  };

  const handleRevokeContact = async (contactId) => {
    setBusyAction("revoke");
    try {
      await revokeJourneyContact(session.journeyId, session.ownerToken, contactId);
      onToast?.("Trusted-contact sharing link revoked immediately.");
      await loadState();
    } catch (err) {
      onToast?.(err?.message || "Could not revoke sharing link.");
    } finally {
      setBusyAction("");
    }
  };

  const shareUrl = session?.sharePath ? `${window.location.origin}${session.sharePath}` : "";

  const copyShareLink = async () => {
    if (!shareUrl) return;
    try {
      await navigator.clipboard.writeText(shareUrl);
      onToast?.("Trusted-contact share link copied.");
    } catch {
      onToast?.(shareUrl);
    }
  };

  const shareJourneyLink = async (journey, latestLoc) => {
    if (!navigator.share) return;
    const text = buildJourneyMessage({
      originName: journey.origin?.name || "Start",
      destinationName: journey.destination?.name || "Destination",
      shareUrl,
      latestLocation: latestLoc,
      urgent: false,
    });
    try {
      await navigator.share({ title: "Track my walk on Safora", text, url: shareUrl || undefined });
    } catch {
      // Dismissed
    }
  };

  if (loading && !state) {
    return (
      <div className="page-container">
        <LoadingState label="Loading Safe Journey Guardian..." />
      </div>
    );
  }

  if (error && !state) {
    return (
      <div className="page-container">
        <div className="surface-card">
          <ErrorState title="Could not open journey" message={error} onRetry={loadState} />
        </div>
      </div>
    );
  }

  if (!state?.journey) return null;

  const {
    journey,
    contacts = [],
    locations = [],
    latest_location: latestLoc,
    deviation,
    latest_checkin: checkin,
    latest_risk: risk,
    alerts = [],
  } = state;
  const isActive = journey.status === "active";
  const etaText = new Date(journey.expected_arrival_at).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });

  return (
    <div className="page-container jrn-page">
      <div className="page-head-inline">
        <div>
          <span className="eyebrow">Safe Journey Guardian</span>
          <h1 className="page-title">
            {journey.origin?.name || "Start"} → {journey.destination?.name || "Destination"}
          </h1>
          <p className="page-subtitle">
            Status: <strong style={{ textTransform: "capitalize" }}>{journey.status}</strong> · Estimated arrival {etaText} ·
            Base SafeGuard score {journey.base_safety_score != null ? `${Math.round(journey.base_safety_score)}/100` : "limited data"}
          </p>
        </div>

        <div className="admin-top-actions">
          <Button
            variant="secondary"
            size="sm"
            disabled={!isActive}
            onClick={() => setTrackingPaused((p) => !p)}
          >
            {trackingPaused ? <Play size={14} aria-hidden="true" /> : <Pause size={14} aria-hidden="true" />}
            {trackingPaused ? "Resume GPS" : "Pause GPS"}
          </Button>
          <Button variant="secondary" size="sm" onClick={() => setConfirmEnd("cancel")} disabled={!isActive}>
            <XCircle size={14} aria-hidden="true" />
            Stop &amp; Cancel
          </Button>
          <Button variant="primary" size="sm" onClick={() => setConfirmEnd("complete")} disabled={!isActive}>
            <CheckCircle2 size={14} aria-hidden="true" />
            Complete Journey
          </Button>
        </div>
      </div>

      {isOffline && (
        <div className="alert-banner warning" role="alert">
          <WifiOff size={17} aria-hidden="true" />
          <div>You appear offline. GPS updates will resume once connectivity returns.</div>
        </div>
      )}

      {(gpsStatus === "denied" || gpsStatus === "unavailable") && !trackingPaused && (
        <div className="alert-banner warning" role="status">
          <MapPin size={17} aria-hidden="true" />
          <div>
            <strong>Location Unavailable:</strong>{" "}
            {gpsStatus === "denied"
              ? "Browser GPS permission was denied. Enable location access in your browser settings to share live coordinates."
              : "Live GPS is unavailable on this device. Foreground tracking requires an open browser tab with location access."}
          </div>
        </div>
      )}

      {deviation?.prompt_message && isActive && (
        <div className="alert-banner warning" role="alert">
          <AlertTriangle size={17} aria-hidden="true" />
          <div className="alert-banner-grow">
            <strong>{deviation.arrived_destination ? "Arrival check" : "Journey check"}:</strong> {deviation.prompt_message}
            <div className="jrn-checkin-actions" style={{ marginTop: 8 }}>
              {deviation.arrived_destination ? (
                <Button variant="primary" size="sm" onClick={() => setConfirmEnd("complete")}>
                  Complete Journey
                </Button>
              ) : (
                <>
                  <Button variant="primary" size="sm" onClick={() => handleCheckIn("safe")}>
                    I&apos;m safe
                  </Button>
                  <Button variant="secondary" size="sm" onClick={onRecalculateRoute}>
                    <RefreshCw size={13} aria-hidden="true" />
                    Recalculate route
                  </Button>
                  <Button variant="secondary" size="sm" onClick={() => handleCheckIn("need_assistance")}>
                    Request assistance
                  </Button>
                </>
              )}
            </div>
          </div>
        </div>
      )}

      <div className="jrn-grid">
        <div className="jrn-main-col">
          <div className="surface-card jrn-map-shell">
            <JourneyMap
              routeCoords={journey.selected_route?.coordinates || []}
              pathPoints={locations}
              latestLocation={latestLoc}
              destination={journey.destination}
              theme={theme}
            />
          </div>

          <div className="jrn-status-strip">
            <span className="meta-chip">
              Last GPS update: {latestLoc ? formatRelativeAge(latestLoc.recorded_at) : "Waiting for first fix"}
            </span>
            <span className="meta-chip">
              GPS tracking: {trackingPaused ? "Paused" : gpsStatus === "active" ? "Active (tab open)" : gpsStatus}
            </span>
            {deviation?.distance_from_route_m != null && (
              <span className="meta-chip">
                Distance from route: {Math.round(deviation.distance_from_route_m)} m
              </span>
            )}
          </div>

          <JourneyRiskCard risk={risk} />
        </div>

        <div className="jrn-side-col">
          <JourneySOS
            emergencyNumber={state.emergency_number || "112"}
            contacts={contacts}
            shareUrl={shareUrl}
            latestLocation={latestLoc}
            originName={journey.origin?.name || "Start"}
            destinationName={journey.destination?.name || "Destination"}
            lastSosResult={lastSosResult}
            disabled={!isActive}
            busy={busyAction === "sos"}
            onTriggerSOS={handleSOS}
          />

          <JourneyCheckIn
            checkin={checkin}
            busy={busyAction === "checkin"}
            onCheckIn={handleCheckIn}
          />

          {/* Trusted Contact & Sharing */}
          <section className="surface-card jrn-card" aria-label="Trusted contact sharing">
            <div className="jrn-card-head">
              <div className="jrn-risk-title">
                <ShieldCheck size={16} aria-hidden="true" />
                <h3>Trusted contact sharing</h3>
              </div>
            </div>
            {contacts.length === 0 ? (
              <p className="hint" style={{ margin: 0 }}>No trusted contact configured for this journey.</p>
            ) : (
              <div className="jrn-contacts-list">
                {contacts.map((c) => {
                  const action = parseContactAction(c.contact_details);
                  const msg = buildJourneyMessage({
                    originName: journey.origin?.name || "Start",
                    destinationName: journey.destination?.name || "Destination",
                    shareUrl,
                    latestLocation: latestLoc,
                    urgent: false,
                  });
                  return (
                    <div key={c.id} className="jrn-contact-row">
                      <div>
                        <strong>{c.contact_name}</strong>
                        <div className="hint">{c.contact_details}</div>
                      </div>
                      <div className="jrn-checkin-actions">
                        <span className={`status-pill ${c.is_active ? "verified" : "rejected"}`}>
                          {c.is_active ? "Active link" : "Revoked"}
                        </span>
                        {c.is_active && action.type === "phone" && (
                          <>
                            <a href={action.telHref} className="btn btn-secondary btn-sm">
                              <Phone size={13} aria-hidden="true" />
                              Call
                            </a>
                            <a href={buildSmsHref(action.phone, msg)} className="btn btn-secondary btn-sm">
                              <MessageSquare size={13} aria-hidden="true" />
                              SMS
                            </a>
                          </>
                        )}
                        {c.is_active && action.type === "email" && (
                          <a
                            href={buildMailtoHref(action.email, "Track my walk on Safora", msg)}
                            className="btn btn-secondary btn-sm"
                          >
                            <Mail size={13} aria-hidden="true" />
                            Email
                          </a>
                        )}
                        {c.is_active && shareUrl && typeof navigator.share === "function" && (
                          <Button variant="secondary" size="sm" onClick={() => shareJourneyLink(journey, latestLoc)}>
                            <Share2 size={13} aria-hidden="true" />
                            Share
                          </Button>
                        )}
                        {c.is_active && shareUrl && (
                          <Button variant="secondary" size="sm" onClick={copyShareLink}>
                            <Copy size={13} aria-hidden="true" />
                            Copy link
                          </Button>
                        )}
                        {c.is_active && (
                          <Button
                            variant="ghost"
                            size="sm"
                            disabled={busyAction === "revoke"}
                            onClick={() => handleRevokeContact(c.id)}
                          >
                            <Link2Off size={13} aria-hidden="true" />
                            Revoke
                          </Button>
                        )}
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </section>

          {/* Recent Alerts */}
          <section className="surface-card jrn-card" aria-label="Journey alerts log">
            <h3 className="section-title-xs">Journey events &amp; alerts</h3>
            {alerts.length === 0 ? (
              <p className="hint" style={{ margin: 0 }}>No alerts triggered during this journey.</p>
            ) : (
              <ul className="activity-list">
                {alerts.map((a) => (
                  <li key={a.id} className="activity-item">
                    <span className={`status-pill ${a.severity === "critical" ? "duplicate" : a.severity === "info" ? "verified" : "pending"}`}>
                      {a.alert_type}
                    </span>
                    <span className="activity-summary">{a.message}</span>
                    <span className="hint">Delivery: {a.delivery_status} · {formatRelativeAge(a.created_at)}</span>
                  </li>
                ))}
              </ul>
            )}
          </section>
        </div>
      </div>

      <ConfirmDialog
        isOpen={Boolean(confirmEnd)}
        title={confirmEnd === "complete" ? "Complete this journey?" : "Cancel and stop tracking?"}
        description={
          confirmEnd === "complete"
            ? "Location tracking will stop and your trusted-contact sharing link will be revoked immediately."
            : "Location tracking will stop right away and your sharing link will be revoked."
        }
        confirmLabel={confirmEnd === "complete" ? "Complete journey" : "Cancel journey"}
        variant={confirmEnd === "complete" ? "primary" : "danger"}
        busy={Boolean(busyAction)}
        onCancel={() => setConfirmEnd(null)}
        onConfirm={() => handleEndJourney(confirmEnd)}
      />
    </div>
  );
}

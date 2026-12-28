import React, { useCallback, useEffect, useRef, useState } from "react";
import L from "leaflet";
import { ArrowLeft, FlaskConical, RefreshCw, ShieldCheck } from "lucide-react";
import { STREET_TILES, popup } from "../mapPresentation";
import { formatRelativeAge } from "../safetyColors";
import { fetchSharedJourney } from "../services/journeyApi";
import JourneyRiskCard from "./JourneyRiskCard";
import { Button, ErrorState, LoadingState } from "./ui/Primitives";

function SharedMap({ routeCoords = [], latestLocation = null, destination = null, theme = "light" }) {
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
      const pts = routeCoords.map((p) => [p.latitude, p.longitude]);
      pts.forEach((ll) => bounds.push(ll));
      L.polyline(pts, { color: "#0d7377", weight: 5, opacity: 0.8, dashArray: "8 6" }).addTo(layer);
    }
    if (destination?.latitude != null) {
      const ll = [destination.latitude, destination.longitude];
      bounds.push(ll);
      L.circleMarker(ll, { radius: 8, color: "#fff", weight: 2, fillColor: "#a34d00", fillOpacity: 1 })
        .bindPopup(popup("Destination", destination.name || "Destination"))
        .addTo(layer);
    }
    if (latestLocation?.latitude != null) {
      const ll = [latestLocation.latitude, latestLocation.longitude];
      bounds.push(ll);
      L.circleMarker(ll, { radius: 9, color: "#fff", weight: 3, fillColor: "#1a73e8", fillOpacity: 1 })
        .bindPopup(
          popup(
            latestLocation.is_simulated ? "Simulated location" : "Last known location",
            `Updated ${formatRelativeAge(latestLocation.recorded_at)}`
          )
        )
        .addTo(layer);
    }
    if (bounds.length >= 1) {
      map.fitBounds(bounds, { padding: [36, 36], maxZoom: 16 });
    }
  }, [routeCoords, latestLocation, destination]);

  return <div ref={containerRef} className="map-canvas" data-map-theme={theme} aria-label="Shared journey map" />;
}

export default function TrustedContactView({ token, theme = "light", onNavigateHome }) {
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    try {
      const res = await fetchSharedJourney(token);
      setData(res.shared_journey);
      setError("");
    } catch (err) {
      setError(err?.message || "This sharing link is invalid, expired, or has been revoked.");
      setData(null);
    } finally {
      setLoading(false);
    }
  }, [token]);

  useEffect(() => {
    load();
    const id = setInterval(load, 10000);
    return () => clearInterval(id);
  }, [load]);

  if (loading) {
    return (
      <div className="page-container">
        <LoadingState label="Opening shared journey view..." />
      </div>
    );
  }

  if (error || !data) {
    return (
      <div className="page-container">
        <div className="surface-card">
          <ErrorState
            title="Shared journey unavailable"
            message={error || "This sharing link is no longer active."}
          />
          <div style={{ display: "flex", justifyContent: "center", paddingBottom: 24 }}>
            <Button variant="secondary" onClick={onNavigateHome}>
              <ArrowLeft size={14} aria-hidden="true" />
              Return to Safora
            </Button>
          </div>
        </div>
      </div>
    );
  }

  const etaText = new Date(data.expected_arrival_at).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });

  return (
    <div className="page-container jrn-page">
      <div className="page-head-inline">
        <div>
          <span className="eyebrow">Trusted Contact View · Read-Only</span>
          <h1 className="page-title">
            {data.origin?.name || "Start"} → {data.destination?.name || "Destination"}
          </h1>
          <p className="page-subtitle">
            Shared with <strong>{data.contact_name}</strong> · Status:{" "}
            <strong style={{ textTransform: "capitalize" }}>{data.status}</strong> · Estimated arrival {etaText}
          </p>
        </div>
        <div className="admin-top-actions">
          <Button variant="secondary" size="sm" onClick={load}>
            <RefreshCw size={14} aria-hidden="true" />
            Refresh
          </Button>
          <Button variant="ghost" size="sm" onClick={onNavigateHome}>
            <ArrowLeft size={14} aria-hidden="true" />
            Safora Home
          </Button>
        </div>
      </div>

      {data.is_simulated && (
        <div className="alert-banner warning" role="status">
          <FlaskConical size={17} aria-hidden="true" />
          <div>
            <strong>SIMULATED / DEMO JOURNEY:</strong> Coordinates and alerts shown here are synthetic demonstration data.
          </div>
        </div>
      )}

      <div className="jrn-grid">
        <div className="jrn-main-col">
          <div className="surface-card jrn-map-shell">
            <SharedMap
              routeCoords={data.planned_route?.coordinates || []}
              latestLocation={data.latest_location}
              destination={data.destination}
              theme={theme}
            />
          </div>
          <div className="jrn-status-strip">
            <span className="meta-chip">
              <ShieldCheck size={13} aria-hidden="true" />
              Last update: {data.latest_location ? formatRelativeAge(data.latest_location.recorded_at) : "No GPS fix yet"}
            </span>
            <span className="meta-chip">
              Check-in: {data.checkin_status?.status || "pending"}
            </span>
          </div>
          <JourneyRiskCard risk={data.latest_risk} />
        </div>

        <div className="jrn-side-col">
          <section className="surface-card jrn-card">
            <h2 className="section-title-xs">Safety alerts</h2>
            {(data.alerts || []).length === 0 ? (
              <p className="hint" style={{ margin: 0 }}>No safety alerts have been recorded.</p>
            ) : (
              <ul className="activity-list">
                {data.alerts.map((a) => (
                  <li key={a.id} className="activity-item">
                    <span className={`status-pill ${a.severity === "critical" ? "duplicate" : a.severity === "info" ? "verified" : "pending"}`}>
                      {a.is_simulated ? `SIM · ${a.alert_type}` : a.alert_type}
                    </span>
                    <span className="activity-summary">{a.message}</span>
                    <span className="hint">{formatRelativeAge(a.created_at)}</span>
                  </li>
                ))}
              </ul>
            )}
          </section>
          <p className="hint">
            This read-only link automatically expires after the journey ends. A missed check-in is not proof of an emergency.
          </p>
        </div>
      </div>
    </div>
  );
}

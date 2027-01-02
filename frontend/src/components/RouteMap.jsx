import React, { useEffect, useRef, useState } from "react";
import L from "leaflet";
import UserLocation from "./UserLocation";

import { STREET_TILES, popup } from "../mapPresentation";
import { getSafetyColorMeta } from "../safetyColors";

export default function RouteMap({
  routes = [],
  selectedRouteId = null,
  onSelectRoute,
  reports = [],
  origin = null,
  destination = null,
  theme = "light",
  pickLocationMode = false,
  pickedLocation = null,
  onPickLocation,
  onLocationDetected,
  onRecenterOrigin,
  isSignedIn = false,
  onVoteReport,
  onRequireSignIn,
  className = "",
}) {
  const containerRef = useRef(null);
  const mapRef = useRef(null);
  const [mapReady, setMapReady] = useState(false);
  const tileLayerRef = useRef(null);
  const [tilesUnavailable, setTilesUnavailable] = useState(false);
  const routeLayerRef = useRef(null);
  const markerLayerRef = useRef(null);
  const onPickRef = useRef(onPickLocation);
  const pickModeRef = useRef(pickLocationMode);

  useEffect(() => {
    onPickRef.current = onPickLocation;
    pickModeRef.current = pickLocationMode;
  }, [onPickLocation, pickLocationMode]);

  // Initialize Leaflet map once and keep container size synced
  useEffect(() => {
    if (!containerRef.current || mapRef.current) return undefined;

    const map = L.map(containerRef.current, {
      center: [12.974, 77.597],
      zoom: 14,
      zoomControl: false,
      preferCanvas: true,
    });

    L.control.zoom({ position: "bottomright" }).addTo(map);

    const tiles = L.tileLayer(STREET_TILES, {
      attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
      referrerPolicy: "strict-origin-when-cross-origin",
      maxZoom: 19,
    });
    const failedTiles = new Set();
    tiles.on("tileerror", ({ tile }) => {
      failedTiles.add(tile);
      setTilesUnavailable(true);
    });
    tiles.on("tileunload", ({ tile }) => {
      if (failedTiles.delete(tile)) setTilesUnavailable(failedTiles.size > 0);
    });
    tiles.addTo(map);

    const routeLayer = L.layerGroup().addTo(map);
    const markerLayer = L.layerGroup().addTo(map);

    map.on("click", (e) => {
      if (pickModeRef.current && onPickRef.current) {
        onPickRef.current({
          latitude: Number(e.latlng.lat.toFixed(6)),
          longitude: Number(e.latlng.lng.toFixed(6)),
        });
      }
    });

    mapRef.current = map;
    setMapReady(true);
    tileLayerRef.current = tiles;
    routeLayerRef.current = routeLayer;
    markerLayerRef.current = markerLayer;

    let observer;
    if (typeof ResizeObserver !== "undefined") {
      observer = new ResizeObserver(() => {
        map.invalidateSize({ animate: false });
      });
      observer.observe(containerRef.current);
    }

    return () => {
      observer?.disconnect();
      map.remove();
      mapRef.current = null;
    };
  }, []);

  // Cursor hint when picking a report spot on the map
  useEffect(() => {
    if (!containerRef.current) return;
    containerRef.current.style.cursor = pickLocationMode ? "crosshair" : "";
  }, [pickLocationMode]);

  // Draw route polylines & markers
  useEffect(() => {
    const map = mapRef.current;
    const routeLayer = routeLayerRef.current;
    const markerLayer = markerLayerRef.current;
    if (!map || !routeLayer || !markerLayer) return;

    routeLayer.clearLayers();
    markerLayer.clearLayers();

    const bounds = [];

    // Draw unselected routes underneath selected route
    const orderedForDraw = [...routes].sort((a, b) =>
      a.route_id === selectedRouteId ? 1 : b.route_id === selectedRouteId ? -1 : 0
    );

    orderedForDraw.forEach((route) => {
      const latlngs = (route.coordinates || []).map((pt) => [pt.latitude, pt.longitude]);
      if (latlngs.length === 0) return;
      latlngs.forEach((ll) => bounds.push(ll));

      const isSelected = route.route_id === selectedRouteId;
      const safetyMeta = getSafetyColorMeta(route.safety_score, route.data_coverage, theme);
      const strokeColor = safetyMeta.color;

      if (isSelected) {
        L.polyline(latlngs, {
          color: strokeColor,
          weight: 12,
          opacity: 0.2,
          lineCap: "round",
        }).addTo(routeLayer);
      }

      const line = L.polyline(latlngs, {
        color: strokeColor,
        weight: isSelected ? 6 : 4,
        opacity: isSelected ? 0.96 : 0.55,
        dashArray: isSelected ? undefined : "6 8",
        lineCap: "round",
      }).addTo(routeLayer);

      // Render colour-coded ~300 m segments over the selected route when available
      if (isSelected && Array.isArray(route.segments) && route.segments.length > 1) {
        route.segments.forEach((seg) => {
          const segPts = (seg.coordinates || []).map((pt) => [pt.latitude, pt.longitude]);
          if (segPts.length < 2) return;
          const segMeta = getSafetyColorMeta(seg.safety_score, route.data_coverage, theme);
          L.polyline(segPts, {
            color: segMeta.color,
            weight: 6,
            opacity: 0.96,
            lineCap: "round",
          })
            .bindTooltip(`Segment ${seg.segment_index}: ${Math.round(seg.safety_score)}/100 (${segMeta.label})`)
            .addTo(routeLayer);
        });
      }

      line.on("click", () => {
        if (onSelectRoute) onSelectRoute(route.route_id);
      });

      const help = route.street_observation?.nearest_help_spot;
      if (isSelected && help && help.latitude && help.longitude) {
        L.circleMarker([help.latitude, help.longitude], {
          radius: 7,
          color: "#ffffff",
          weight: 2,
          fillColor: "#0d7377",
          fillOpacity: 0.95,
        })
          .bindPopup(popup(help.name, help.label))
          .addTo(markerLayer);
      }
    });

    if (origin?.latitude != null && origin?.longitude != null) {
      const ll = [origin.latitude, origin.longitude];
      bounds.push(ll);
      L.circleMarker(ll, {
        radius: 8,
        color: "#ffffff",
        weight: 2.5,
        fillColor: "#0d7377",
        fillOpacity: 1,
      })
        .bindPopup(popup("Start", origin.name || "Origin"))
        .addTo(markerLayer);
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
        .addTo(markerLayer);
    }

    // Verified community report markers (DOM-safe popup() + live voting)
    reports.forEach((rep) => {
      if (rep.review_status !== "verified") return;
      const isResolved = Boolean(rep.is_resolved);
      const isLighting = rep.category === "poor_lighting" || rep.category === "streetlight_failure";
      const fillColor = isResolved ? "#157347" : isLighting ? "#a34d00" : "#b42318";

      const node = popup(
        `${rep.category_label || "Verified report"}${isResolved ? " (Resolved)" : ""}`,
        rep.description
      );
      const actions = document.createElement("div");
      actions.style.cssText = "display:flex;gap:6px;margin-top:8px;flex-wrap:wrap;";

      const stillBtn = document.createElement("button");
      stillBtn.type = "button";
      stillBtn.className = `btn btn-secondary btn-sm${rep.user_vote === "still_issue" ? " vote-btn-active" : ""}`;
      stillBtn.setAttribute("aria-pressed", rep.user_vote === "still_issue" ? "true" : "false");
      stillBtn.style.cssText = "padding:4px 8px;font-size:11px;min-height:28px;";
      stillBtn.textContent = `Still an issue (${rep.still_issue_votes || 0})`;

      const fixedBtn = document.createElement("button");
      fixedBtn.type = "button";
      fixedBtn.className = `btn btn-ghost btn-sm${rep.user_vote === "fixed" ? " vote-btn-active" : ""}`;
      fixedBtn.setAttribute("aria-pressed", rep.user_vote === "fixed" ? "true" : "false");
      fixedBtn.style.cssText = "padding:4px 8px;font-size:11px;min-height:28px;";
      fixedBtn.textContent = `Fixed (${rep.fixed_votes || 0})`;

      let activeVote = rep.user_vote || null;
      const statusNote = document.createElement("div");
      statusNote.style.cssText = "font-size:11px;margin-top:4px;opacity:0.8;";
      if (!isSignedIn) {
        statusNote.textContent = "Sign in required to vote (1 vote per account).";
      }

      const handleVote = async (voteType) => {
        if (!isSignedIn) {
          if (onRequireSignIn) onRequireSignIn();
          statusNote.textContent = "Please sign in first to vote.";
          return;
        }
        if (activeVote === voteType) {
          statusNote.textContent = "Vote recorded. Choose the other option to switch.";
          return;
        }
        if (!onVoteReport) return;
        stillBtn.disabled = true;
        fixedBtn.disabled = true;
        statusNote.textContent = "Saving vote...";
        try {
          const updated = await onVoteReport(rep.report_id, voteType);
          if (updated) {
            activeVote = updated.user_vote || voteType;
            stillBtn.textContent = `Still an issue (${updated.still_issue_votes ?? 0})`;
            fixedBtn.textContent = `Fixed (${updated.fixed_votes ?? 0})`;
            stillBtn.classList.toggle("vote-btn-active", activeVote === "still_issue");
            fixedBtn.classList.toggle("vote-btn-active", activeVote === "fixed");
            stillBtn.setAttribute("aria-pressed", activeVote === "still_issue" ? "true" : "false");
            fixedBtn.setAttribute("aria-pressed", activeVote === "fixed" ? "true" : "false");
            statusNote.textContent = "Vote saved.";
          }
        } catch (err) {
          statusNote.textContent = err?.message || "Could not save vote.";
        } finally {
          stillBtn.disabled = false;
          fixedBtn.disabled = false;
        }
      };

      stillBtn.addEventListener("click", () => handleVote("still_issue"));
      fixedBtn.addEventListener("click", () => handleVote("fixed"));
      actions.append(stillBtn, fixedBtn);
      node.appendChild(actions);
      node.appendChild(statusNote);

      L.circleMarker([rep.latitude, rep.longitude], {
        radius: 6,
        color: "#ffffff",
        weight: 1.5,
        fillColor,
        fillOpacity: isResolved ? 0.7 : 0.92,
      })
        .bindPopup(node)
        .addTo(markerLayer);
    });

    if (pickedLocation?.latitude && pickedLocation?.longitude) {
      L.circleMarker([pickedLocation.latitude, pickedLocation.longitude], {
        radius: 9,
        color: "#ffffff",
        weight: 2.5,
        fillColor: "#b42318",
        fillOpacity: 0.95,
      }).addTo(markerLayer);
    }

    if (bounds.length >= 2 && !pickLocationMode) {
      map.fitBounds(bounds, { padding: [36, 36], maxZoom: 15 });
    }
  }, [routes, selectedRouteId, reports, origin, destination, pickedLocation, pickLocationMode, onSelectRoute, theme, isSignedIn, onVoteReport, onRequireSignIn]);

  const legendItems = [
    { label: "Lower concern", color: getSafetyColorMeta(85, "supported", theme).color },
    { label: "Use caution", color: getSafetyColorMeta(60, "supported", theme).color },
    { label: "Elevated concern", color: getSafetyColorMeta(30, "supported", theme).color },
    { label: "Limited data", color: getSafetyColorMeta(null, "sparse", theme).color },
  ];

  return (
    <div className={`map-frame ${className}`}>
      {mapReady && (
        <UserLocation
          mapRef={mapRef}
          onLocationDetected={onLocationDetected}
          onRecenterOrigin={onRecenterOrigin}
        />
      )}
      <div
        ref={containerRef}
        className="map-canvas"
        data-map-theme={theme}
        aria-label="Interactive safety route map"
      />
      <div className="map-legend" aria-label="Route safety color legend">
        {legendItems.map((item) => (
          <span key={item.label} className="map-legend-item">
            <span className="map-legend-dot" style={{ backgroundColor: item.color }} aria-hidden="true" />
            <span>{item.label}</span>
          </span>
        ))}
      </div>
      {tilesUnavailable && (
        <div className="map-tile-notice" role="status">
          <span>Street map tiles unavailable.</span>
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            onClick={() => tileLayerRef.current?.redraw()}
          >
            Retry
          </button>
        </div>
      )}
    </div>
  );
}

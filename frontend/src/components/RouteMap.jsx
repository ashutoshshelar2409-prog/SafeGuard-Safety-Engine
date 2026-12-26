import React, { useEffect, useRef, useState } from "react";
import L from "leaflet";
import UserLocation from "./UserLocation";

import { STREET_TILES, popup } from "../mapPresentation";
import { getSafetyColorMeta } from "../safetyColors";
import { voteOnReport } from "../api";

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

  // Initialize Leaflet map once
  useEffect(() => {
    if (!containerRef.current || mapRef.current) return;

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

    return () => {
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

      // Soft outer glow for the selected path
      if (isSelected) {
        L.polyline(latlngs, {
          color: strokeColor,
          weight: 12,
          opacity: 0.22,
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

      // Render colour-coded 300m segments over the selected route when available
      if (isSelected && Array.isArray(route.segments) && route.segments.length > 1) {
        route.segments.forEach((seg) => {
          const segPts = (seg.coordinates || []).map((pt) => [pt.latitude, pt.longitude]);
          if (segPts.length < 2) return;
          const segColor = getSafetyColorMeta(seg.safety_score, route.data_coverage, theme).color;
          L.polyline(segPts, {
            color: segColor,
            weight: 6,
            opacity: 0.95,
            lineCap: "round",
          })
            .bindTooltip(`Segment ${seg.segment_index}: ${Math.round(seg.safety_score)}/100`)
            .addTo(routeLayer);
        });
      }

      line.on("click", () => {
        if (onSelectRoute) onSelectRoute(route.route_id);
      });

      // Nearest help spot pin for the active route
      const help = route.street_observation?.nearest_help_spot;
      if (isSelected && help && help.latitude && help.longitude) {
        L.circleMarker([help.latitude, help.longitude], {
          radius: 7,
          color: "#ffffff",
          weight: 2,
          fillColor: "#5de0b3",
          fillOpacity: 0.95,
        })
          .bindPopup(popup(help.name, help.label))
          .addTo(markerLayer);
      }
    });

    // Origin & Destination pins
    if (origin?.latitude != null && origin?.longitude != null) {
      const ll = [origin.latitude, origin.longitude];
      bounds.push(ll);
      L.circleMarker(ll, {
        radius: 8,
        color: "#0b1020",
        weight: 2,
        fillColor: "#5de0b3",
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
        color: "#0b1020",
        weight: 2,
        fillColor: "#f7c266",
        fillOpacity: 1,
      })
        .bindPopup(popup("Destination", destination.name || "Destination"))
        .addTo(markerLayer);
    }

    // Verified community report markers (privacy-safe + Still an issue / Fixed votes)
    reports.forEach((rep) => {
      if (rep.review_status !== "verified") return;
      const isResolved = Boolean(rep.is_resolved);
      const isLighting = rep.category === "poor_lighting" || rep.category === "streetlight_failure";
      const fillColor = isResolved ? "#188038" : isLighting ? "#f7c266" : "#ff8b7b";

      const node = popup(
        `${rep.category_label || "Verified check"}${isResolved ? " (Fixed)" : ""}`,
        rep.description
      );
      const actions = document.createElement("div");
      actions.style.cssText = "display:flex;gap:6px;margin-top:8px;flex-wrap:wrap;";

      const stillBtn = document.createElement("button");
      stillBtn.type = "button";
      stillBtn.className = "pill-btn";
      stillBtn.style.cssText = "padding:3px 8px;font-size:11px;min-height:26px;";
      stillBtn.textContent = `Still an issue (${rep.still_issue_votes || 0})`;

      const fixedBtn = document.createElement("button");
      fixedBtn.type = "button";
      fixedBtn.className = "pill-btn";
      fixedBtn.style.cssText = "padding:3px 8px;font-size:11px;min-height:26px;";
      fixedBtn.textContent = `Fixed (${rep.fixed_votes || 0})`;

      const handleVote = async (voteType, btn) => {
        stillBtn.disabled = true;
        fixedBtn.disabled = true;
        try {
          const res = await voteOnReport(rep.report_id, voteType);
          const updated = res.report || {};
          stillBtn.textContent = `Still an issue (${updated.still_issue_votes ?? 0})`;
          fixedBtn.textContent = `Fixed (${updated.fixed_votes ?? 0})`;
        } catch {
          btn.textContent = "Retry vote";
          stillBtn.disabled = false;
          fixedBtn.disabled = false;
        }
      };

      stillBtn.addEventListener("click", () => handleVote("still_issue", stillBtn));
      fixedBtn.addEventListener("click", () => handleVote("fixed", fixedBtn));
      actions.append(stillBtn, fixedBtn);
      node.appendChild(actions);

      L.circleMarker([rep.latitude, rep.longitude], {
        radius: 6,
        color: "#0b1020",
        weight: 1.5,
        fillColor,
        fillOpacity: isResolved ? 0.65 : 0.9,
      })
        .bindPopup(node)
        .addTo(markerLayer);
    });

    // Picked spot marker for new report
    if (pickedLocation?.latitude && pickedLocation?.longitude) {
      L.circleMarker([pickedLocation.latitude, pickedLocation.longitude], {
        radius: 9,
        color: "#ffffff",
        weight: 2,
        fillColor: "#ff8b7b",
        fillOpacity: 0.95,
      }).addTo(markerLayer);
    }

    if (bounds.length >= 2 && !pickLocationMode) {
      map.fitBounds(bounds, {
        paddingTopLeft: [window.innerWidth > 760 ? 480 : 16, window.innerWidth > 760 ? 80 : 16],
        paddingBottomRight: [40, window.innerWidth > 760 ? 40 : 16],
        maxZoom: 15,
      });
    }
  }, [routes, selectedRouteId, reports, origin, destination, pickedLocation, pickLocationMode, onSelectRoute, theme]);

  return (
    <>
      {mapReady && (
        <UserLocation
          mapRef={mapRef}
          onLocationDetected={onLocationDetected}
          onRecenterOrigin={onRecenterOrigin}
        />
      )}
      <div ref={containerRef} className="map-canvas" data-map-theme={theme} aria-label="Interactive safety route map" />
      {tilesUnavailable && (
        <div className="map-tile-notice" role="status">
          Street map tiles unavailable.
          <button type="button" className="pill-btn" onClick={() => tileLayerRef.current?.redraw()}>Retry</button>
        </div>
      )}
    </>
  );
}

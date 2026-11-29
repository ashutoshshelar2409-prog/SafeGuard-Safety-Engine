import { useEffect, useRef } from "react";
import L from "leaflet";

export default function UserLocation({ mapRef, onLocationDetected, onRecenterOrigin }) {
  const onDetectedRef = useRef(onLocationDetected);
  const onRecenterRef = useRef(onRecenterOrigin);

  useEffect(() => {
    onDetectedRef.current = onLocationDetected;
    onRecenterRef.current = onRecenterOrigin;
  }, [onLocationDetected, onRecenterOrigin]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;

    let watchId = null;
    let dotMarker = null;
    let accuracyCircle = null;
    let hasCenteredOnce = false;
    let centerNextFix = false;

    const control = L.control({ position: "bottomright" });
    const box = document.createElement("div");
    box.className = "gmaps-locate-wrap";

    const button = document.createElement("button");
    button.className = "gmaps-locate-btn";
    button.type = "button";
    button.title = "Show your location";
    button.setAttribute("aria-label", "Center map on your current GPS location");
    button.innerHTML =
      '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="3"/><path d="M12 2v3"/><path d="M12 19v3"/><path d="M2 12h3"/><path d="M19 12h3"/><circle cx="12" cy="12" r="7"/></svg>';

    const status = document.createElement("span");
    status.className = "gmaps-locate-status";
    status.setAttribute("role", "status");

    box.append(status, button);
    L.DomEvent.disableClickPropagation(box);
    control.onAdd = () => box;
    control.addTo(map);

    const updateMarker = (coords, shouldCenter) => {
      const point = [coords.latitude, coords.longitude];
      const acc = Math.min(Math.max(coords.accuracy || 25, 10), 250);

      if (accuracyCircle) {
        accuracyCircle.setLatLng(point).setRadius(acc);
      } else {
        accuracyCircle = L.circle(point, {
          radius: acc,
          color: "#1a73e8",
          weight: 1,
          opacity: 0.35,
          fillColor: "#1a73e8",
          fillOpacity: 0.14,
          interactive: false,
        }).addTo(map);
      }

      if (dotMarker) {
        dotMarker.setLatLng(point);
      } else {
        dotMarker = L.circleMarker(point, {
          radius: 8,
          color: "#ffffff",
          weight: 3,
          fillColor: "#1a73e8",
          fillOpacity: 1,
        })
          .bindTooltip("Your location")
          .addTo(map);
      }

      if (shouldCenter) {
        map.flyTo(point, Math.max(map.getZoom(), 15), { duration: 0.55 });
      }
    };

    const startWatching = (autoCenter) => {
      if (!navigator.geolocation) {
        status.textContent = "";
        return;
      }
      if (autoCenter) centerNextFix = true;

      if (watchId !== null) {
        if (dotMarker) {
          map.flyTo(dotMarker.getLatLng(), Math.max(map.getZoom(), 15), { duration: 0.55 });
          centerNextFix = false;
        }
        return;
      }

      watchId = navigator.geolocation.watchPosition(
        ({ coords }) => {
          const shouldCenter = centerNextFix || !hasCenteredOnce;
          hasCenteredOnce = true;
          centerNextFix = false;
          status.textContent = "";
          button.classList.add("active");
          updateMarker(coords, shouldCenter);
          if (onDetectedRef.current) {
            onDetectedRef.current({
              latitude: coords.latitude,
              longitude: coords.longitude,
              accuracy: coords.accuracy,
            });
          }
        },
        (error) => {
          if (watchId !== null) {
            navigator.geolocation.clearWatch(watchId);
            watchId = null;
          }
          button.classList.remove("active");
          if (centerNextFix) {
            status.textContent =
              error.code === 1 ? "Location permission denied" : "Location unavailable";
            setTimeout(() => {
              status.textContent = "";
            }, 3000);
          }
          centerNextFix = false;
        },
        { enableHighAccuracy: true, timeout: 8000, maximumAge: 15000 }
      );
    };

    // Auto-detect where the user is standing on mount
    startWatching(false);

    button.onclick = () => {
      centerNextFix = true;
      if (dotMarker) {
        const ll = dotMarker.getLatLng();
        map.flyTo(ll, Math.max(map.getZoom(), 15), { duration: 0.55 });
        centerNextFix = false;
        if (onRecenterRef.current) {
          onRecenterRef.current({ latitude: ll.lat, longitude: ll.lng });
        }
      } else {
        status.textContent = "Locating...";
        startWatching(true);
      }
    };

    return () => {
      if (watchId !== null) navigator.geolocation.clearWatch(watchId);
      dotMarker?.remove();
      accuracyCircle?.remove();
      control.remove();
    };
  }, [mapRef]);

  return null;
}

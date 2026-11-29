import { useEffect } from "react";
import L from "leaflet";

export default function UserLocation({ mapRef }) {
  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;
    let watch = null;
    let marker;
    let centerNext = false;
    const control = L.control({ position: "bottomleft" });
    const box = document.createElement("div");
    const button = document.createElement("button");
    const status = document.createElement("span");
    status.setAttribute("role", "status");
    button.className = "pill-btn";
    button.type = "button";
    button.textContent = "Locate me";
    box.className = "location-control";
    box.append(button, status);
    L.DomEvent.disableClickPropagation(box);
    control.onAdd = () => box;
    control.addTo(map);
    button.onclick = () => {
      if (!navigator.geolocation) {
        status.textContent = "Location unavailable.";
        return;
      }
      centerNext = true;
      if (marker) {
        map.setView(marker.getLatLng(), Math.max(map.getZoom(), 15));
        centerNext = false;
      }
      if (watch !== null) return;
      status.textContent = "Locating?";
      watch = navigator.geolocation.watchPosition(({ coords }) => {
        const point = [coords.latitude, coords.longitude];
        if (marker) marker.setLatLng(point);
        else marker = L.circleMarker(point, { radius: 8, color: "white", fillColor: "#246cd9", fillOpacity: 1 })
          .bindTooltip("Your location").addTo(map);
        if (centerNext) map.setView(point, Math.max(map.getZoom(), 15));
        centerNext = false;
        status.textContent = "";
      }, error => {
        navigator.geolocation.clearWatch(watch);
        watch = null;
        if (marker) { marker.remove(); marker = null; }
        status.textContent = error.code === 1 ? "Location permission denied." : "Location unavailable. Try again.";
      }, { enableHighAccuracy: true, timeout: 10000, maximumAge: 30000 });
    };
    return () => {
      if (watch !== null) navigator.geolocation.clearWatch(watch);
      marker?.remove();
      control.remove();
    };
  }, [mapRef]);
  return null;
}

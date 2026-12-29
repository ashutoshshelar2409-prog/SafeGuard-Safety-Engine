# Interactive map and location

The Leaflet map displays route geometry, selected routes, segment information and verified report markers. Browser geolocation supplies the walker's position when permission is granted, with a recenter control. Location availability depends on browser permission and device support.

Map presentation uses shared safety colors and theme-aware styling. Location can also be used as the route origin or a reference for reporting.

Implementation: `frontend/src/components/RouteMap.jsx`, `UserLocation.jsx`, `frontend/src/mapPresentation.js`, `safetyColors.js`.

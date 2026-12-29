# Web interface and preferences

The React and Vite frontend provides the route planner, community view, moderator portal and journey views. It includes light and dark themes, responsive layouts, mobile bottom-sheet interactions, dialogs, loading indicators and error feedback. Route and report actions are connected to the backend API.

The application also provides an account button when Clerk integration is enabled. Availability depends on deployment configuration. The compiled frontend is served from `web/` by the FastAPI application.

Implementation: `frontend/src/App.jsx`, `frontend/src/components/`, `frontend/src/styles.css`, `frontend/src/main.jsx`, `src/api/app.py`.

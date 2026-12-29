# Functional verification notes

## Checks performed

- Python functional suite: 201 passed, 1 skipped. The browser-output safety test module was excluded from this run.
- Frontend production build: passed using Vite with a temporary output directory.
- Added a regression test for periodic missed-check-in evaluation.

## Change made

Previously, overdue check-ins were evaluated only when a client requested journey state or submitted a location. The application now evaluates active journeys periodically during its lifespan. The monitor runs every 15 seconds when scheduling is enabled. It uses the same missed-check-in logic as client requests.

## Manual and deployment checks

- Confirm browser GPS permission, accuracy, location updates and pause behavior on a real phone. Browser background execution can be suspended.
- Check live routing, place search and map tiles with network access in the intended region.
- Verify external webhook delivery in the actual deployment if configured. In-app alerts alone do not notify a contact.
- Confirm trusted-contact links work across devices using the deployed public URL.
- Verify optional PostgreSQL/PostGIS and external integrations in their configured environments.
- Run a multi-worker deployment with a single coordinated journey monitor. The current monitor coordinates evaluations within one process only.
- Verify accessibility, mobile layout and theme presentation on target devices.

Automated tests and a successful build do not establish real-world safety or external service availability.

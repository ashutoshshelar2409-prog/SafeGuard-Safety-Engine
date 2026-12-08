"""Opt-in live smoke test. Build web first, then python -m tests.browser_bengaluru."""
from unittest.mock import patch
import argparse
import threading
from src.providers.routing_provider import NoRouteFoundError
from playwright.sync_api import sync_playwright
from src.api.server import create_server, SafeGuardRequestHandler


def exercise(failures_only):
    with create_server(port=0) as server, sync_playwright() as playwright:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{server.server_port}"
        browser = playwright.chromium.launch(channel="chrome", headless=True)
        page = browser.new_page()
        page.set_default_timeout(20000)
        def trip(start, end):
            page.goto(base, wait_until="domcontentloaded")
            page.get_by_label("Open directions from your location").click()
            page.get_by_placeholder("Choose starting point...").fill(start)
            page.get_by_role("option").filter(has_text=start).first.click()
            page.get_by_placeholder("Choose destination...").fill(end)
            with page.expect_response(lambda res: res.url.endswith("/routes/calculate")) as call:
                page.get_by_role("option").filter(has_text=end).first.click()
            return call.value
        try:
            if not failures_only:
                for start, end in [("Majestic", "Cubbon Park"), ("Indiranagar Metro Station", "Domlur")]:
                    response = trip(start, end)
                    assert response.ok, response.text()
                    routes = response.json()["routes"]
                    card = page.locator(".route-card").first
                    card.get_by_text("Why this path?").click()
                    card.get_by_text("Safety score unavailable", exact=False).wait_for()
                    assert page.locator(".leaflet-overlay-pane canvas, .leaflet-overlay-pane path").count()
                    assert page.locator(".route-card").count() == len(routes)
                    assert all(r["safety_score"] is None and len(r["coordinates"]) > 2 for r in routes)
                    page.locator("img.leaflet-tile-loaded").first.wait_for()
                    tiles = page.locator("img.leaflet-tile-loaded").count()
                    print(start, end, [(r["distance_km"], round(r["duration_minutes"], 1), r["evidence"]["supported_percent"]) for r in routes], "tiles", tiles)
            else:
                page.goto(base, wait_until="domcontentloaded")
                page.get_by_label("Open directions from your location").click()
            field = page.get_by_placeholder("Choose destination...")
            field.fill("Mumbai")
            page.get_by_text("No Bengaluru matches", exact=False).wait_for()
            assert page.locator(".route-card").count() == 0
            outside = page.request.post(base + "/api/routes/calculate", data={
                "profile": "walking", "origin": {"latitude": 19.07, "longitude": 72.87},
                "destination": {"latitude": 12.98, "longitude": 77.59}})
            assert outside.status == 400 and "Bengaluru" in outside.text()
            service = SafeGuardRequestHandler.routing_service
            service.walking_provider.base_url = "http://127.0.0.1:1"
            failure = trip("Majestic", "Cubbon Park")
            assert failure.status == 503, failure.text()
            page.get_by_text("Routing provider is temporarily unavailable.").wait_for()
            assert page.locator(".route-card").count() == 0
            with patch.object(service.walking_provider, "get_routes", side_effect=NoRouteFoundError()):
                missing = trip("Indiranagar Metro Station", "Domlur")
                assert missing.status == 404
                page.get_by_text("No route was found between the selected locations.").wait_for()
            print("Out-of-area, disconnected-provider and no-route checks passed.")
        finally:
            browser.close()
            server.shutdown()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--failures-only", action="store_true")
    exercise(parser.parse_args().failures_only)

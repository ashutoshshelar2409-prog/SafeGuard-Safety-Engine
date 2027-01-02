import React from "react";
import { Shield } from "lucide-react";

export default function AppFooter({ onNavigate, onOpenReport }) {
  const go = (e, path) => {
    e.preventDefault();
    onNavigate(path);
  };

  return (
    <footer className="site-footer">
      <div className="site-footer-inner">
        <div className="footer-brand-col">
          <div className="footer-brand-name">Safora</div>
          <p className="footer-copy">
            Contextual safety estimates compiled from lighting, historical crime, emergency access,
            infrastructure, and verified community reports. Scores never guarantee personal safety.
          </p>
        </div>

        <nav className="footer-links-col" aria-label="Footer navigation">
          <h3 className="footer-heading">Explore</h3>
          <a href="/" onClick={(e) => go(e, "/")}>Home &amp; Route Search</a>
          <a href="/routes" onClick={(e) => go(e, "/routes")}>Safe Routes Map</a>
          <a href="/community" onClick={(e) => go(e, "/community")}>Community Reports</a>
          <button type="button" className="footer-link-btn" onClick={onOpenReport}>
            Report an Issue
          </button>
        </nav>

        <div className="footer-links-col">
          <h3 className="footer-heading">Trust &amp; Moderation</h3>
          <p className="footer-note">
            Sign-in is required to submit reports or vote. Public reports never expose reporter names,
            emails, or account IDs; reporter details and evidence photos are restricted to authorized moderators.
          </p>
          <a href="/admin" className="footer-admin-link" onClick={(e) => go(e, "/admin")}>
            <Shield size={13} aria-hidden="true" />
            Admin Portal
          </a>
        </div>
      </div>

      <div className="site-footer-bottom">
        <span>Routing powered by OSRM &amp; OpenStreetMap contributors.</span>
        <span>In immediate danger, contact local emergency services directly.</span>
      </div>
    </footer>
  );
}

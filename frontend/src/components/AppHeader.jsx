import React, { useEffect, useState } from "react";
import {
  Compass,
  Flag,
  Info,
  Menu,
  MessageSquareWarning,
  Moon,
  Route as RouteIcon,
  Shield,
  Sun,
  X,
} from "lucide-react";
import logo from "../assets/logo.png";
import AuthButton from "./AuthButton";
import { Button } from "./ui/Primitives";

const NAV_ITEMS = [
  { id: "explore", label: "Explore", path: "/", icon: Compass },
  { id: "routes", label: "Safe Routes", path: "/routes", icon: RouteIcon },
  { id: "reports", label: "Community Reports", path: "/community", icon: MessageSquareWarning },
];

export default function AppHeader({
  pathname,
  onNavigate,
  onScrollToHowItWorks,
  onOpenReport,
  theme,
  onToggleTheme,
  clerkEnabled = false,
  hasActiveJourney = false,
}) {
  const [menuOpen, setMenuOpen] = useState(false);

  const isAdmin = pathname === "/admin" || pathname.startsWith("/admin/");
  const activeNav = isAdmin
    ? "admin"
    : pathname.startsWith("/routes")
      ? "routes"
      : pathname.startsWith("/community")
        ? "reports"
        : "explore";

  useEffect(() => {
    setMenuOpen(false);
  }, [pathname]);

  useEffect(() => {
    if (!menuOpen) return undefined;
    const onKeyDown = (e) => {
      if (e.key === "Escape") setMenuOpen(false);
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [menuOpen]);

  const handleNavClick = (e, path) => {
    e.preventDefault();
    setMenuOpen(false);
    onNavigate(path);
  };

  const handleHowItWorks = () => {
    setMenuOpen(false);
    if (onScrollToHowItWorks) {
      onScrollToHowItWorks();
    }
  };

  return (
    <header className="site-header">
      <div className="site-header-inner">
        <a
          href="/"
          className="brand-link"
          onClick={(e) => handleNavClick(e, "/")}
          aria-label="Safora home"
        >
          <span className="brand-logo-wrap" aria-hidden="true">
            <img src={logo} alt="" />
          </span>
          <span className="brand-wordmark">Safora</span>
        </a>

        {/* Desktop navigation */}
        <nav className="desktop-nav" aria-label="Primary navigation">
          {NAV_ITEMS.map((item) => (
            <a
              key={item.id}
              href={item.path}
              className={`nav-link ${activeNav === item.id ? "active" : ""}`}
              aria-current={activeNav === item.id ? "page" : undefined}
              onClick={(e) => handleNavClick(e, item.path)}
            >
              {item.label}
            </a>
          ))}
          <button type="button" className="nav-link nav-link-btn" onClick={handleHowItWorks}>
            How it works
          </button>
          {hasActiveJourney && (
            <a
              href="/journey"
              className={`nav-link nav-journey-active ${pathname.startsWith("/journey") ? "active" : ""}`}
              onClick={(e) => handleNavClick(e, "/journey")}
            >
              Active Journey
            </a>
          )}
        </nav>

        {/* Desktop actions */}
        <div className="header-actions">
          <a
            href="/admin"
            className={`btn btn-secondary btn-sm admin-nav-btn ${isAdmin ? "active" : ""}`}
            aria-current={isAdmin ? "page" : undefined}
            onClick={(e) => handleNavClick(e, "/admin")}
          >
            <Shield size={14} aria-hidden="true" />
            <span>Admin Portal</span>
          </a>

          {!isAdmin && (
            <Button
              variant="primary"
              size="sm"
              className="header-report-btn"
              onClick={onOpenReport}
            >
              <Flag size={14} aria-hidden="true" />
              <span>Report an Issue</span>
            </Button>
          )}

          <div className="header-auth-desktop">
            <AuthButton clerkEnabled={clerkEnabled} />
          </div>

          <Button
            variant="ghost"
            size="icon"
            onClick={onToggleTheme}
            aria-label={theme === "dark" ? "Switch to light mode" : "Switch to dark mode"}
            title={theme === "dark" ? "Switch to light mode" : "Switch to dark mode"}
          >
            {theme === "dark" ? <Sun size={17} aria-hidden="true" /> : <Moon size={17} aria-hidden="true" />}
          </Button>

          <Button
            variant="ghost"
            size="icon"
            className="mobile-menu-trigger"
            aria-label={menuOpen ? "Close navigation menu" : "Open navigation menu"}
            aria-expanded={menuOpen}
            aria-controls="mobile-nav-drawer"
            onClick={() => setMenuOpen((prev) => !prev)}
          >
            {menuOpen ? <X size={19} aria-hidden="true" /> : <Menu size={19} aria-hidden="true" />}
          </Button>
        </div>
      </div>

      {/* Mobile collapsible navigation menu */}
      {menuOpen && (
        <div id="mobile-nav-drawer" className="mobile-nav-drawer" role="dialog" aria-label="Navigation menu">
          <nav className="mobile-nav-list" aria-label="Mobile navigation">
            {NAV_ITEMS.map((item) => {
              const Icon = item.icon;
              return (
                <a
                  key={item.id}
                  href={item.path}
                  className={`mobile-nav-link ${activeNav === item.id ? "active" : ""}`}
                  aria-current={activeNav === item.id ? "page" : undefined}
                  onClick={(e) => handleNavClick(e, item.path)}
                >
                  <Icon size={17} aria-hidden="true" />
                  <span>{item.label}</span>
                </a>
              );
            })}
            <button type="button" className="mobile-nav-link" onClick={handleHowItWorks}>
              <Info size={17} aria-hidden="true" />
              <span>How it works</span>
            </button>
            {hasActiveJourney && (
              <a
                href="/journey"
                className={`mobile-nav-link ${pathname.startsWith("/journey") ? "active" : ""}`}
                onClick={(e) => handleNavClick(e, "/journey")}
              >
                <Shield size={17} aria-hidden="true" />
                <span>Active Journey</span>
              </a>
            )}

            <div className="mobile-nav-divider" />

            <a
              href="/admin"
              className={`mobile-nav-link mobile-admin-link ${isAdmin ? "active" : ""}`}
              aria-current={isAdmin ? "page" : undefined}
              onClick={(e) => handleNavClick(e, "/admin")}
            >
              <Shield size={17} aria-hidden="true" />
              <span>Admin Portal</span>
            </a>

            <div className="mobile-nav-footer">
              {!isAdmin && (
                <Button
                  variant="primary"
                  className="full-width"
                  onClick={() => {
                    setMenuOpen(false);
                    onOpenReport();
                  }}
                >
                  <Flag size={15} aria-hidden="true" />
                  <span>Report an Issue</span>
                </Button>
              )}
              {clerkEnabled && (
                <div className="mobile-auth-wrap">
                  <AuthButton clerkEnabled={clerkEnabled} />
                </div>
              )}
            </div>
          </nav>
        </div>
      )}
    </header>
  );
}

import React from "react";
import {
  Clock,
  AlertTriangle,
  Sparkles,
  HelpCircle,
  ShieldCheck,
  Share2,
} from "lucide-react";

function formatVerifiedTime(isoString) {
  if (!isoString) return null;
  const date = new Date(isoString);
  if (Number.isNaN(date.getTime())) return null;
  return date.toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    hour: "numeric",
    minute: "2-digit",
  });
}

function getObservationTone(text) {
  const lower = (text || "").toLowerCase();
  if (lower.includes("unknown")) return "unknown";
  if (
    lower.includes("broken") ||
    lower.includes("hazard") ||
    lower.includes("concern") ||
    lower.includes("suspicious")
  ) {
    return "warn";
  }
  return "good";
}

function friendlyFactorName(key) {
  const map = {
    lighting: "Mapped lighting",
    crime: "Reported incidents",
    emergency_access: "Help nearby",
    infrastructure: "Mapped road or footway",
    community: "Verified checks",
  };
  return map[key] || key;
}

export default function RouteCard({
  route,
  alternatives,
  isSelected,
  isHighlighted,
  confidence,
  onSelect,
  onShare,
}) {
  const obs = route.street_observation || {};
  const label = obs.label || route.route_id;
  const walkText = obs.duration_text;
  const observationText = obs.observation || "Lighting unknown.";
  const tone = getObservationTone(observationText);
  const verifiedAt = formatVerifiedTime(obs.observation_verified_at);
  const helpSpot = obs.nearest_help_spot;

  const isSafest = (route.tags || []).includes("safest");
  const isFastest = (route.tags || []).includes("fastest");

  const peers = alternatives.filter(r => r !== route && r.data_coverage === "supported");
  const runnerUp = peers.sort((a, b) => b.safety_score - a.safety_score)[0];
  const gap = runnerUp ? route.safety_score - runnerUp.safety_score : 0;
  let explanation = "";
  if (route.data_coverage === "sparse") explanation = route.message;
  else if (!runnerUp && alternatives.length > 1) explanation = "Too little evidence on the other walks to compare safety.";
  else if (isSafest && !runnerUp) explanation = "Only walking route with sufficient local data.";
  else if (isSafest && gap < 1) explanation = "Similar safety scores across the top two routes.";
  else if (isSafest) explanation = `Safety score ${route.safety_score}/100 versus ${runnerUp.safety_score}/100 for the next route.`;

  const cardClass = [
    "route-card",
    isSelected ? "selected" : "",
    isHighlighted ? "updated-flash" : "",
  ]
    .filter(Boolean)
    .join(" ");

  return (
    <article
      className={cardClass}
      onClick={() => onSelect(route.route_id)}
      aria-selected={isSelected}
    >
      <div className="route-card-header">
        <div className="route-headline">
          <span>{label}</span>
          <span style={{ color: "var(--muted)", fontWeight: 500 }}>·</span>
          <span style={{ display: "inline-flex", alignItems: "center", gap: 4 }}>
            <Clock size={15} aria-hidden="true" />
            {walkText} walk
          </span>
        </div>

        {isSafest ? (
          <span className="route-badge safest">{!runnerUp ? "Walking route" : gap < 1 ? "Similar scores" : "Highest safety score"}</span>
        ) : isFastest ? (
          <span className="route-badge fastest">Fastest</span>
        ) : null}
      </div>

      {route.evidence?.factors && <p>{route.evidence.supported_percent}% of this walk has two mapped indicators within {route.evidence.radius_m} m.</p>}
      {route.data_coverage === "supported" && <p>Indicator score {route.safety_score}/100</p>}
      {explanation && <p>{explanation}</p>}
      <p className={`route-observation ${tone}`}>
        {tone === "warn" ? (
          <AlertTriangle size={16} style={{ flexShrink: 0, marginTop: 2 }} aria-hidden="true" />
        ) : tone === "good" ? (
          <Sparkles size={16} style={{ flexShrink: 0, marginTop: 2 }} aria-hidden="true" />
        ) : (
          <HelpCircle size={16} style={{ flexShrink: 0, marginTop: 2 }} aria-hidden="true" />
        )}
        <span>{observationText}</span>
      </p>

      <div className="route-meta-row">
        {verifiedAt && (
          <span className="meta-chip">
            <ShieldCheck size={13} aria-hidden="true" />
            Verified {verifiedAt}
          </span>
        )}
        {helpSpot?.label && (
          <span className="meta-chip">{helpSpot.label}</span>
        )}
        <span className="meta-chip">{route.distance_km.toFixed(1)} km</span>
        {confidence?.label && route.data_coverage === "supported" && (
          <span
            className="meta-chip"
            title={`Dataset status: ${confidence.freshness_status || "unknown"}`}
            style={{
              color:
                confidence.level === "high"
                  ? "var(--mint)"
                  : confidence.level === "low"
                    ? "var(--amber)"
                    : "var(--muted)",
            }}
          >
            {confidence.label}
          </span>
        )}
      </div>

      <div className="route-card-actions" onClick={(e) => e.stopPropagation()}>
        <details className="why-details">
          <summary>Why this path?</summary>
          <p>Coverage estimates proximity to mapped locations. Lighting operation, pavement condition and facility hours are unknown.</p>
          <div className="factor-bars">
            {Object.entries(route.evidence?.factors || {}).map(([key, factor]) => (
              <div className="factor-row" key={key}>
                <strong>{friendlyFactorName(key)}</strong>
                <span> · {factor.sites} mapped locations · {factor.percent}% of walk</span>
                {route.data_coverage === "supported" && factor.sites > 0 &&
                  <span> · {Math.round(route.weights[key] * 100)}% weight · {Math.round(route.breakdown[key])}/100</span>}
              </div>
            ))}
          </div>
        </details>

        <button
          type="button"
          className="pill-btn"
          onClick={() => onShare(route)}
          title="Share a plain-text walk summary"
        >
          <Share2 size={14} aria-hidden="true" />
          Share walk
        </button>
      </div>
    </article>
  );
}

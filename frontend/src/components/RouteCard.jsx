import React from "react";
import {
  AlertTriangle,
  Check,
  Clock,
  HelpCircle,
  Hospital,
  MapPin,
  Share2,
  Shield,
  ShieldCheck,
  Sparkles,
} from "lucide-react";
import { formatReadableDuration, getSafetyColorMeta } from "../safetyColors";
import SegmentBar from "./SegmentBar";
import { Button, RiskBadge, SafetyScore } from "./ui/Primitives";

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
    lower.includes("suspicious") ||
    lower.includes("issue")
  ) {
    return "warn";
  }
  return "good";
}

function friendlyFactorName(key) {
  const map = {
    lighting: "Street lighting",
    crime: "Historical crime data",
    emergency_access: "Emergency access",
    infrastructure: "Road & walkway quality",
    community: "Verified community reports",
  };
  return map[key] || key;
}

export default function RouteCard({
  route,
  alternatives = [],
  isSelected = false,
  isHighlighted = false,
  confidence = null,
  theme = "light",
  onSelect,
  onShare,
  onStartJourney,
}) {
  const obs = route.street_observation || {};
  const label = obs.label || route.route_id;
  const walkText = formatReadableDuration(route.duration_minutes, obs.duration_text);
  const observationText = obs.observation || "Lighting unknown.";
  const tone = getObservationTone(observationText);
  const verifiedAt = formatVerifiedTime(obs.observation_verified_at);
  const helpSpot = obs.nearest_help_spot;

  const tags = route.tags || [];
  const isSafest = tags.includes("safest");
  const isFastest = tags.includes("fastest");
  const isBalanced = tags.includes("balanced");
  const safetyMeta = getSafetyColorMeta(route.safety_score, route.data_coverage, theme);

  const peers = alternatives.filter((r) => r !== route && r.data_coverage === "supported");
  const runnerUp = [...peers].sort((a, b) => b.safety_score - a.safety_score)[0];
  const gap = runnerUp ? route.safety_score - runnerUp.safety_score : 0;

  let comparisonNote = "";
  if (route.data_coverage === "sparse") {
    comparisonNote = route.message || "Limited local dataset coverage along this route.";
  } else if (isSafest && !runnerUp) {
    comparisonNote = "Only candidate route with sufficient local safety data.";
  } else if (isSafest && gap < 1) {
    comparisonNote = "Top two routes have very similar contextual safety scores.";
  } else if (isSafest) {
    comparisonNote = `Scores ${Math.round(gap)} pts higher than the next alternative (${Math.round(runnerUp.safety_score)}/100).`;
  }

  const routeTypeLabel = isSafest
    ? !runnerUp
      ? "Walking route"
      : gap < 1
        ? "Similar scores"
        : "Safest"
    : isFastest
      ? "Fastest"
      : isBalanced
        ? "Balanced"
        : "Alternative";

  const weakest = route.weakest_segment;
  const weakestMeta = weakest
    ? getSafetyColorMeta(weakest.safety_score, route.data_coverage, theme)
    : null;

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
      style={{ borderLeftColor: safetyMeta.color }}
      onClick={() => onSelect && onSelect(route.route_id)}
      aria-label={`${label}, ${routeTypeLabel}, ${walkText} walk`}
    >
      <div className="route-card-top">
        <div className="route-card-identity">
          <div className="route-card-title-row">
            <h3 className="route-card-name">{label}</h3>
            <span className={`route-type-tag ${isSafest ? "safest" : isFastest ? "fastest" : "neutral"}`}>
              {routeTypeLabel}
            </span>
          </div>

          <div className="route-stats-line">
            <span className="route-stat">
              <Clock size={14} aria-hidden="true" />
              <strong>{walkText}</strong> walk
            </span>
            <span className="route-stat-sep" aria-hidden="true">·</span>
            <span className="route-stat">
              <MapPin size={14} aria-hidden="true" />
              {Number(route.distance_km || 0).toFixed(1)} km
            </span>
          </div>
        </div>

        <SafetyScore
          score={route.safety_score}
          dataCoverage={route.data_coverage}
          theme={theme}
        />
      </div>

      <div className="route-risk-row">
        <RiskBadge
          score={route.safety_score}
          dataCoverage={route.data_coverage}
          theme={theme}
        />
        {comparisonNote && <span className="route-comparison-note">{comparisonNote}</span>}
      </div>

      <SegmentBar segments={route.segments} dataCoverage={route.data_coverage} theme={theme} />

      <p className={`route-observation ${tone}`}>
        {tone === "warn" ? (
          <AlertTriangle size={15} className="obs-icon" aria-hidden="true" />
        ) : tone === "good" ? (
          <Sparkles size={15} className="obs-icon" aria-hidden="true" />
        ) : (
          <HelpCircle size={15} className="obs-icon" aria-hidden="true" />
        )}
        <span>{observationText}</span>
      </p>

      <div className="route-meta-row">
        {weakest && weakestMeta && Array.isArray(route.segments) && route.segments.length > 0 && (
          <span className="meta-chip" title="Lowest-scoring ~300 m stretch on this route">
            Weakest stretch: Seg {weakest.segment_index} ({Math.round(weakest.safety_score)}/100 · {weakestMeta.shortLabel})
          </span>
        )}
        {helpSpot?.label && (
          <span className="meta-chip">
            <Hospital size={12} aria-hidden="true" />
            {helpSpot.label}
          </span>
        )}
        {verifiedAt && (
          <span className="meta-chip">
            <ShieldCheck size={12} aria-hidden="true" />
            Verified {verifiedAt}
          </span>
        )}
      </div>

      <details className="why-details" onClick={(e) => e.stopPropagation()}>
        <summary>Why this score?</summary>
        <div className="why-body">
          <p className="why-context">
            Based on available lighting, historical crime, emergency access, infrastructure, and verified community reports.
            {confidence?.label ? ` Data status: ${confidence.label}.` : ""}
          </p>
          <div className="factor-bars">
            {Object.entries(route.breakdown || {}).map(([key, score]) => {
              const clamped = Math.max(0, Math.min(100, Number(score || 0)));
              const fMeta = getSafetyColorMeta(clamped, "supported", theme);
              return (
                <div className="factor-row" key={key}>
                  <div className="factor-row-head">
                    <span>{friendlyFactorName(key)}</span>
                    <span className="tabular">{Math.round(clamped)}/100</span>
                  </div>
                  <div className="factor-track">
                    <div
                      className="factor-fill"
                      style={{ width: `${Math.max(4, clamped)}%`, backgroundColor: fMeta.color }}
                    />
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      </details>

      <div className="route-card-actions" onClick={(e) => e.stopPropagation()}>
        <div className="route-card-actions-left">
          <Button
            variant={isSelected ? "secondary" : "primary"}
            size="sm"
            onClick={() => onSelect && onSelect(route.route_id)}
            aria-pressed={isSelected}
          >
            {isSelected && <Check size={14} aria-hidden="true" />}
            <span>{isSelected ? "Selected route" : "Choose this route"}</span>
          </Button>

          {onStartJourney && (
            <Button
              variant="secondary"
              size="sm"
              onClick={() => onStartJourney(route)}
            >
              <Shield size={14} aria-hidden="true" />
              <span>Start Safe Journey</span>
            </Button>
          )}
        </div>

        <Button
          variant="ghost"
          size="sm"
          onClick={() => onShare && onShare(route)}
          title="Share a plain-text walk summary"
        >
          <Share2 size={14} aria-hidden="true" />
          <span>Share walk</span>
        </Button>
      </div>
    </article>
  );
}

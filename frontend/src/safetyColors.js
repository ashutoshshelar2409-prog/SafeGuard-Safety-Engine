/**
 * Shared 0-100 contextual safety score mapping for RouteMap, RouteCard,
 * SegmentBar, and RiskBadge. Always pairs color with text label + tier icon
 * so status is never communicated by color alone.
 */
export function getSafetyColorMeta(score, dataCoverage = "supported", theme = "light") {
  const num = Number(score);
  const isDark = theme === "dark";

  if (dataCoverage === "sparse" || !Number.isFinite(num)) {
    return {
      tier: "sparse",
      label: "Limited data",
      shortLabel: "Limited data",
      color: isDark ? "#9db0bc" : "#4f626e",
      bg: isDark ? "rgba(157, 176, 188, 0.14)" : "#eef2f4",
      border: isDark ? "rgba(157, 176, 188, 0.30)" : "#ced8de",
    };
  }

  if (num >= 75) {
    return {
      tier: "high",
      label: "Lower concern",
      shortLabel: "Lower concern",
      color: isDark ? "#47c98f" : "#157347",
      bg: isDark ? "rgba(71, 201, 143, 0.14)" : "#e8f5ee",
      border: isDark ? "rgba(71, 201, 143, 0.32)" : "#b8e0cb",
    };
  }

  if (num >= 50) {
    return {
      tier: "moderate",
      label: "Use caution",
      shortLabel: "Use caution",
      color: isDark ? "#f5b851" : "#a34d00",
      bg: isDark ? "rgba(245, 184, 81, 0.14)" : "#fdf3e3",
      border: isDark ? "rgba(245, 184, 81, 0.32)" : "#f0cf99",
    };
  }

  return {
    tier: "caution",
    label: "Elevated concern",
    shortLabel: "Elevated concern",
    color: isDark ? "#f27c72" : "#b42318",
    bg: isDark ? "rgba(242, 124, 114, 0.14)" : "#fceceb",
    border: isDark ? "rgba(242, 124, 114, 0.32)" : "#f0b9b5",
  };
}

/**
 * Format duration minutes into plain readable text (e.g. "14 min" or "1 hr 12 min").
 * Preserves honesty when duration is missing or zero.
 */
export function formatReadableDuration(durationMinutes, fallbackText = "") {
  const num = Number(durationMinutes);
  if (!Number.isFinite(num) || num <= 0) {
    return fallbackText || "Time unavailable";
  }
  const rounded = Math.max(1, Math.round(num));
  if (rounded < 60) {
    return `${rounded} min`;
  }
  const hrs = Math.floor(rounded / 60);
  const mins = rounded % 60;
  return mins > 0 ? `${hrs} hr ${mins} min` : `${hrs} hr`;
}

/**
 * Format ISO timestamp into calm relative age (e.g. "3 hours ago", "2 days ago").
 */
export function formatRelativeAge(isoString) {
  if (!isoString) return "Time unknown";
  const dt = new Date(isoString);
  if (Number.isNaN(dt.getTime())) return "Time unknown";
  const diffSec = Math.floor((Date.now() - dt.getTime()) / 1000);
  if (diffSec < 60) return "Just now";
  const diffMin = Math.floor(diffSec / 60);
  if (diffMin < 60) return `${diffMin}m ago`;
  const diffHr = Math.floor(diffMin / 60);
  if (diffHr < 24) return `${diffHr}h ago`;
  const diffDays = Math.floor(diffHr / 24);
  if (diffDays < 30) return `${diffDays}d ago`;
  return dt.toLocaleDateString(undefined, { month: "short", day: "numeric" });
}

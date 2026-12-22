/**
 * Shared 0-100 safety score colour mapping for RouteMap polylines and RouteCard badges.
 */
export function getSafetyColorMeta(score, dataCoverage = "supported", theme = "light") {
  const num = Number(score);
  if (dataCoverage === "sparse" || !Number.isFinite(num)) {
    return {
      tier: "sparse",
      label: "Limited data",
      color: theme === "light" ? "#70757a" : "#7c8bb2",
      bg: theme === "light" ? "rgba(112, 117, 122, 0.12)" : "rgba(124, 139, 178, 0.16)",
    };
  }
  if (num >= 75) {
    return {
      tier: "high",
      label: "High safety",
      color: theme === "light" ? "#188038" : "#34d399",
      bg: theme === "light" ? "rgba(24, 128, 56, 0.12)" : "rgba(52, 211, 153, 0.16)",
    };
  }
  if (num >= 50) {
    return {
      tier: "moderate",
      label: "Moderate",
      color: theme === "light" ? "#e37400" : "#f7c266",
      bg: theme === "light" ? "rgba(227, 116, 0, 0.12)" : "rgba(247, 194, 102, 0.16)",
    };
  }
  return {
    tier: "caution",
    label: "Caution",
    color: theme === "light" ? "#d93025" : "#ff8b7b",
    bg: theme === "light" ? "rgba(217, 48, 37, 0.12)" : "rgba(255, 139, 123, 0.16)",
  };
}

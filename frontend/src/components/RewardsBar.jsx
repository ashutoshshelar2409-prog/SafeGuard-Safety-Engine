import React from "react";
import { Star } from "lucide-react";

const TIER_NEXT = {
  Scout: { name: "Pathfinder", threshold: 50 },
  Pathfinder: { name: "Guardian", threshold: 150 },
  Guardian: { name: "Night Sentinel", threshold: 300 },
  "Night Sentinel": { name: "City Protector", threshold: 600 },
  "City Protector": { name: null, threshold: null },
};

const TIER_COLORS = {
  "City Protector": "#f7c266",
  "Night Sentinel": "#a78bfa",
  "Guardian": "#34d399",
  "Pathfinder": "#60a5fa",
  "Scout": "#94a3b8",
};

const TIER_EMOJI = {
  "City Protector": "🛡️",
  "Night Sentinel": "🌙",
  "Guardian": "🔰",
  "Pathfinder": "🧭",
  "Scout": "🔍",
};

export default function RewardsBar({ stats, onOpenLeaderboard }) {
  if (!stats) return null;

  const { points = 0, tier = "Scout", rank = null, verified_count = 0, report_count = 0 } = stats;
  const next = TIER_NEXT[tier] || {};
  const pct = next.threshold ? Math.min(100, Math.round((points / next.threshold) * 100)) : 100;
  const tierColor = TIER_COLORS[tier] || "#94a3b8";

  return (
    <div
      style={{
        margin: "8px 0 0",
        padding: "10px 14px",
        borderRadius: 12,
        background: "var(--surface)",
        border: "1px solid var(--border)",
        cursor: "pointer",
      }}
      onClick={onOpenLeaderboard}
      role="button"
      tabIndex={0}
      onKeyDown={(e) => e.key === "Enter" && onOpenLeaderboard()}
      title="Open leaderboard"
    >
      <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 6 }}>
        <span style={{ fontSize: 18 }}>{TIER_EMOJI[tier] || "🔍"}</span>
        <div style={{ flex: 1 }}>
          <div style={{ display: "flex", alignItems: "baseline", gap: 6 }}>
            <span style={{ fontWeight: 700, fontSize: "0.85rem", color: tierColor }}>{tier}</span>
            {rank && <span style={{ fontSize: "0.72rem", color: "var(--muted)" }}>#{rank}</span>}
          </div>
          <div style={{ fontSize: "0.72rem", color: "var(--muted)" }}>
            {report_count} reports · {verified_count} verified
          </div>
        </div>
        <div style={{ textAlign: "right" }}>
          <div style={{ fontWeight: 700, fontSize: "0.95rem", color: tierColor }}>{points}</div>
          <div style={{ fontSize: "0.68rem", color: "var(--muted)" }}>pts</div>
        </div>
      </div>

      {/* Progress bar */}
      {next.name && (
        <>
          <div style={{
            height: 4,
            borderRadius: 4,
            background: "var(--border)",
            overflow: "hidden",
          }}>
            <div style={{
              height: "100%",
              width: `${pct}%`,
              borderRadius: 4,
              background: `linear-gradient(90deg, ${tierColor}, ${tierColor}99)`,
              transition: "width 0.6s ease",
            }} />
          </div>
          <div style={{ fontSize: "0.68rem", color: "var(--muted)", marginTop: 3 }}>
            {next.threshold - points} pts to {next.name}
          </div>
        </>
      )}

      {!next.name && (
        <div style={{ fontSize: "0.72rem", color: tierColor, fontWeight: 600 }}>
          🏆 Maximum rank achieved!
        </div>
      )}
    </div>
  );
}

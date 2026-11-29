import React, { useEffect, useState } from "react";
import { Trophy, Medal, Star, X, Gift, Loader } from "lucide-react";
import { claimCoupon, fetchLeaderboard } from "../api";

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

function RankIcon({ rank }) {
  if (rank === 1) return <span style={{ fontSize: 20 }}>🥇</span>;
  if (rank === 2) return <span style={{ fontSize: 20 }}>🥈</span>;
  if (rank === 3) return <span style={{ fontSize: 20 }}>🥉</span>;
  return <span style={{ fontSize: 14, fontWeight: 700, color: "var(--muted)", minWidth: 24, textAlign: "center" }}>#{rank}</span>;
}

export default function Leaderboard({ isOpen, onClose, clerkUserId, clerkEnabled }) {
  const [data, setData] = useState([]);
  const [loading, setLoading] = useState(false);
  const [claiming, setClaiming] = useState(false);
  const [couponMsg, setCouponMsg] = useState("");

  useEffect(() => {
    if (!isOpen) return;
    setLoading(true);
    fetchLeaderboard(20)
      .then((res) => setData(res.leaderboard || []))
      .catch(() => setData([]))
      .finally(() => setLoading(false));
  }, [isOpen]);

  const myEntry = clerkUserId ? data.find((u) => u.clerk_user_id === clerkUserId) : null;
  const myRank = myEntry ? data.indexOf(myEntry) + 1 : null;
  const eligible = myRank !== null && myRank <= 10 && myEntry && !myEntry.coupon_code;

  const handleClaim = async () => {
    if (!clerkUserId) return;
    setClaiming(true);
    setCouponMsg("");
    try {
      const res = await claimCoupon(clerkUserId);
      setCouponMsg(`🎉 Your coupon: ${res.coupon_code} (${res.discount_percent}% off)`);
    } catch (err) {
      setCouponMsg(err.message || "Could not claim coupon.");
    } finally {
      setClaiming(false);
    }
  };

  if (!isOpen) return null;

  return (
    <div
      style={{
        position: "fixed",
        inset: 0,
        zIndex: 9000,
        display: "flex",
        alignItems: "center",
        justifyContent: "center",
        background: "rgba(0,0,0,0.55)",
        backdropFilter: "blur(4px)",
        padding: "16px",
      }}
      onClick={(e) => e.target === e.currentTarget && onClose()}
    >
      <div
        style={{
          background: "var(--surface-elevated)",
          border: "1px solid var(--border)",
          borderRadius: 20,
          width: "min(480px, 100%)",
          maxHeight: "85dvh",
          display: "flex",
          flexDirection: "column",
          overflow: "hidden",
          boxShadow: "0 24px 64px rgba(0,0,0,0.4)",
        }}
      >
        {/* Header */}
        <div style={{ display: "flex", alignItems: "center", gap: 10, padding: "18px 20px 12px", borderBottom: "1px solid var(--border)" }}>
          <Trophy size={22} style={{ color: "#f7c266" }} />
          <div style={{ flex: 1 }}>
            <h2 style={{ margin: 0, fontSize: "1rem", fontWeight: 700 }}>Safety Leaderboard</h2>
            <p style={{ margin: 0, fontSize: "0.75rem", color: "var(--muted)" }}>Top reporters earn discount coupons</p>
          </div>
          <button type="button" className="icon-btn" aria-label="Close leaderboard" onClick={onClose}>
            <X size={16} />
          </button>
        </div>

        {/* My rank banner */}
        {myEntry && myRank && (
          <div style={{
            margin: "12px 16px 0",
            padding: "10px 14px",
            borderRadius: 12,
            background: "linear-gradient(135deg, rgba(26,115,232,0.15), rgba(26,115,232,0.05))",
            border: "1px solid rgba(26,115,232,0.3)",
            display: "flex",
            alignItems: "center",
            gap: 10,
          }}>
            <span style={{ fontSize: 24 }}>{TIER_EMOJI[myEntry.tier] || "🔍"}</span>
            <div style={{ flex: 1 }}>
              <div style={{ fontWeight: 700, fontSize: "0.88rem" }}>You are #{myRank}</div>
              <div style={{ fontSize: "0.75rem", color: "var(--muted)" }}>{myEntry.tier} · {myEntry.points} pts · {myEntry.verified_count} verified</div>
            </div>
            {eligible && (
              <button
                type="button"
                className="pill-btn primary"
                style={{ fontSize: "0.75rem", padding: "5px 12px" }}
                onClick={handleClaim}
                disabled={claiming}
              >
                <Gift size={13} />
                {claiming ? "Claiming..." : "Claim Coupon"}
              </button>
            )}
          </div>
        )}

        {couponMsg && (
          <div style={{ margin: "8px 16px 0", padding: "8px 12px", borderRadius: 10, background: "rgba(93,224,179,0.1)", border: "1px solid rgba(93,224,179,0.3)", fontSize: "0.82rem", fontWeight: 600, color: "var(--mint)" }}>
            {couponMsg}
          </div>
        )}

        {/* Top-10 coupon info */}
        <div style={{ margin: "10px 16px 4px", padding: "8px 12px", borderRadius: 10, background: "rgba(247,194,102,0.08)", border: "1px solid rgba(247,194,102,0.2)", fontSize: "0.75rem", color: "var(--amber)", display: "flex", alignItems: "center", gap: 6 }}>
          <Gift size={13} />
          <span>Top 10 reporters earn discount coupons (Rank 1: 25% · 2–3: 20% · 4–10: 15%)</span>
        </div>

        {/* List */}
        <div style={{ overflowY: "auto", flex: 1, padding: "8px 0 16px" }}>
          {loading ? (
            <div style={{ display: "flex", justifyContent: "center", padding: 40 }}>
              <Loader size={24} style={{ animation: "spin 1s linear infinite", color: "var(--muted)" }} />
            </div>
          ) : data.length === 0 ? (
            <div style={{ textAlign: "center", padding: 40, color: "var(--muted)", fontSize: "0.88rem" }}>
              No reports yet. Be the first to contribute!
            </div>
          ) : (
            data.map((user, idx) => {
              const rank = idx + 1;
              const isTop10 = rank <= 10;
              const tierColor = TIER_COLORS[user.tier] || "#94a3b8";
              return (
                <div
                  key={user.clerk_user_id || idx}
                  style={{
                    display: "flex",
                    alignItems: "center",
                    gap: 12,
                    padding: "10px 20px",
                    borderBottom: "1px solid var(--border)",
                    background: user.clerk_user_id === clerkUserId
                      ? "rgba(26,115,232,0.08)"
                      : "transparent",
                    transition: "background 0.15s",
                  }}
                >
                  <RankIcon rank={rank} />
                  <div
                    style={{
                      width: 36,
                      height: 36,
                      borderRadius: "50%",
                      background: `linear-gradient(135deg, ${tierColor}44, ${tierColor}22)`,
                      border: `2px solid ${tierColor}66`,
                      display: "flex",
                      alignItems: "center",
                      justifyContent: "center",
                      fontSize: 16,
                      flexShrink: 0,
                    }}
                  >
                    {user.avatar_url
                      ? <img src={user.avatar_url} alt="" style={{ width: "100%", height: "100%", borderRadius: "50%", objectFit: "cover" }} />
                      : (TIER_EMOJI[user.tier] || "👤")}
                  </div>
                  <div style={{ flex: 1, minWidth: 0 }}>
                    <div style={{ fontWeight: 600, fontSize: "0.88rem", whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }}>
                      {user.display_name || "Anonymous"}
                      {user.clerk_user_id === clerkUserId && <span style={{ color: "var(--gblue)", marginLeft: 4, fontSize: "0.75rem" }}>(you)</span>}
                    </div>
                    <div style={{ display: "flex", alignItems: "center", gap: 6, marginTop: 2 }}>
                      <span style={{
                        fontSize: "0.68rem",
                        fontWeight: 700,
                        padding: "2px 7px",
                        borderRadius: 20,
                        background: `${tierColor}22`,
                        color: tierColor,
                        border: `1px solid ${tierColor}44`,
                      }}>
                        {user.tier || "Scout"}
                      </span>
                      <span style={{ fontSize: "0.72rem", color: "var(--muted)" }}>
                        ✓ {user.verified_count} verified
                      </span>
                    </div>
                  </div>
                  <div style={{ textAlign: "right", flexShrink: 0 }}>
                    <div style={{ fontWeight: 700, fontSize: "0.95rem", color: isTop10 ? "#f7c266" : "var(--text)" }}>
                      {user.points}
                    </div>
                    <div style={{ fontSize: "0.68rem", color: "var(--muted)" }}>pts</div>
                  </div>
                  {isTop10 && (
                    <span title="Top 10 – coupon eligible" style={{ fontSize: 16 }}>
                      {user.coupon_code ? "🎫" : "🏆"}
                    </span>
                  )}
                </div>
              );
            })
          )}
        </div>
      </div>
    </div>
  );
}

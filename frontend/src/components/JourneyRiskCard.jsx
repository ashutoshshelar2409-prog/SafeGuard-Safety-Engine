import React from "react";
import { AlertTriangle, CheckCircle2, ShieldAlert, Sparkles } from "lucide-react";
import { formatRelativeAge } from "../safetyColors";

function riskMeta(level) {
  switch (level) {
    case "Critical":
      return { cls: "critical", label: "Critical Risk", Icon: ShieldAlert };
    case "High":
      return { cls: "high", label: "High Risk", Icon: ShieldAlert };
    case "Moderate":
      return { cls: "moderate", label: "Moderate Risk", Icon: AlertTriangle };
    default:
      return { cls: "low", label: "Low Risk", Icon: CheckCircle2 };
  }
}

export default function JourneyRiskCard({ risk }) {
  if (!risk) return null;

  const { cls, label, Icon } = riskMeta(risk.risk_level);
  const factors = risk.contributing_factors || {};
  const hist = factors.historical_indicators || {};
  const rt = factors.realtime_observations || {};

  return (
    <section className="surface-card jrn-card" aria-label="AI contextual journey risk assessment">
      <div className="jrn-card-head">
        <div className="jrn-risk-title">
          <Sparkles size={16} aria-hidden="true" />
          <h3>AI Contextual Risk Assessment</h3>
        </div>
        <span className={`jrn-risk-pill ${cls}`}>
          <Icon size={13} aria-hidden="true" />
          <span>{label} · {Math.round(Number(risk.risk_score || 0))}/100</span>
        </span>
      </div>

      <p className="jrn-explanation">{risk.explanation}</p>
      <p className="jrn-recommendation">
        <strong>Suggested action:</strong> {risk.recommendation}
      </p>

      <div className="jrn-factor-grid">
        <div className="jrn-factor-box">
          <span className="jrn-factor-heading">Historical route baseline</span>
          <span className="jrn-factor-val">
            {hist.base_route_safety_score != null ? `${Math.round(hist.base_route_safety_score)}/100 SafeGuard score` : "Limited data"}
          </span>
          <span className="hint">Freshness: {risk.data_freshness || hist.data_freshness || "unknown"}</span>
        </div>

        <div className="jrn-factor-box">
          <span className="jrn-factor-heading">Real-time journey context</span>
          <span className="jrn-factor-val">
            {rt.night_conditions ? "Night weighting active" : "Day weighting active"}
            {rt.distance_from_route_m != null ? ` · ${Math.round(rt.distance_from_route_m)} m from path` : ""}
          </span>
          <span className="hint">
            New verified reports nearby: {rt.new_verified_reports_nearby ?? 0}
          </span>
        </div>
      </div>

      <div className="jrn-card-meta">
        <span>
          Explainer: {risk.provider === "gemini_validated" ? "Gemini (validated JSON)" : "Deterministic fallback"}
        </span>
        <span>Assessed {formatRelativeAge(risk.assessed_at)}</span>
        <span>Contextual estimate only — never guarantees safety.</span>
      </div>
    </section>
  );
}

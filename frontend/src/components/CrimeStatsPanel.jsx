import React, { useEffect, useMemo, useState } from "react";
import { BarChart3, Info, TrendingDown, TrendingUp } from "lucide-react";
import { fetchCityCrimeStats, fetchStateCrimeStats } from "../api";
import { ErrorState, LoadingState } from "./ui/Primitives";

function formatPct(val) {
  if (val == null || !Number.isFinite(Number(val))) return "—";
  const num = Number(val);
  return `${num > 0 ? "+" : ""}${num.toFixed(1)}%`;
}

function ratioLabel(ratio, scopeLabel) {
  if (ratio == null || !Number.isFinite(Number(ratio))) return "—";
  return `${Number(ratio).toFixed(2)}× ${scopeLabel}`;
}

function ratioTone(ratio) {
  const n = Number(ratio);
  if (!Number.isFinite(n)) return "neutral";
  if (n >= 1.25) return "high";
  if (n >= 0.85) return "moderate";
  return "low";
}

/**
 * Compact city-level NCRB 2022–2024 crime ratio card shown beside route results.
 */
export function CityCrimeContextCard({ context }) {
  if (!context) return null;
  const trend = context.trends_2022_to_2024_pct?.total_crime;
  const ratio = context.total_crime_ratio_vs_metro_avg;
  const tone = ratioTone(ratio);
  const stateComp = context.state_comparison;

  return (
    <section className="surface-card crime-context-card" aria-label={`City crime ratio context for ${context.city}`}>
      <div className="crime-context-head">
        <div>
          <span className="eyebrow">Historical City Context · NCRB 2022–2024</span>
          <h3 className="crime-context-title">{context.city} crime ratio</h3>
        </div>
        <span className={`crime-ratio-pill ${tone}`}>
          {ratioLabel(ratio, "metro avg")}
        </span>
      </div>

      <div className="crime-mini-grid">
        <div className="crime-mini-tile">
          <span className="crime-mini-label">Total rate (2024)</span>
          <strong className="crime-mini-val tabular">
            {context.total_crime_rate_2024 ?? "—"} <small>/ lakh</small>
          </strong>
        </div>
        <div className="crime-mini-tile">
          <span className="crime-mini-label">IPC + BNS rate</span>
          <strong className="crime-mini-val tabular">
            {context.ipc_bns_rate_2024 ?? "—"} <small>/ lakh</small>
          </strong>
        </div>
        <div className="crime-mini-tile">
          <span className="crime-mini-label">Violent rate</span>
          <strong className="crime-mini-val tabular">
            {context.violent_rate_2024 ?? "—"} <small>/ lakh</small>
          </strong>
        </div>
        <div className="crime-mini-tile">
          <span className="crime-mini-label">Crime vs women</span>
          <strong className="crime-mini-val tabular">
            {context.crime_women_rate_2024 ?? "—"} <small>/ lakh women</small>
          </strong>
        </div>
      </div>

      <div className="crime-meta-line">
        <span className="crime-trend">
          {trend != null && trend >= 0 ? (
            <TrendingUp size={13} aria-hidden="true" />
          ) : (
            <TrendingDown size={13} aria-hidden="true" />
          )}
          2022→2024 total cases: <strong>{formatPct(trend)}</strong>
        </span>
        <span>Chargesheet rate: <strong>{context.total_crime_chargesheet_rate_2024 ?? "—"}%</strong></span>
        {stateComp && (
          <span>
            {stateComp.state_ut} avg: <strong>{stateComp.total_crime_rate_2024} / lakh</strong>
          </span>
        )}
      </div>

      <p className="crime-caveat">
        <Info size={13} aria-hidden="true" />
        <span>
          City-level aggregate per 1 lakh population (not street-level incident spots). Rates reflect reported cases.
        </span>
      </p>
    </section>
  );
}

const SORT_OPTIONS = [
  { key: "total_crime_rate_2024", label: "Total crime rate", unit: "per 1 lakh pop" },
  { key: "ipc_bns_rate_2024", label: "IPC + BNS rate", unit: "per 1 lakh pop" },
  { key: "violent_rate_2024", label: "Violent crime rate", unit: "per 1 lakh pop" },
  { key: "crime_women_rate_2024", label: "Crime vs women rate", unit: "per 1 lakh women" },
];

const RATIO_FIELD = {
  total_crime_rate_2024: { city: "total_crime_ratio_vs_metro_avg", state: "total_crime_ratio_vs_national_avg" },
  ipc_bns_rate_2024: { city: "ipc_bns_ratio_vs_metro_avg", state: "ipc_bns_ratio_vs_national_avg" },
  violent_rate_2024: { city: "violent_ratio_vs_metro_avg", state: "violent_ratio_vs_national_avg" },
  crime_women_rate_2024: { city: "crime_women_ratio_vs_metro_avg", state: "crime_women_ratio_vs_national_avg" },
};

/**
 * Interactive comparative explorer for the 19 NCRB metro cities and 36 States/UTs.
 */
export function CrimeStatsExplorer() {
  const [scope, setScope] = useState("cities"); // "cities" | "states"
  const [sortBy, setSortBy] = useState("total_crime_rate_2024");
  const [rows, setRows] = useState([]);
  const [averages, setAverages] = useState({});
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    let active = true;
    setLoading(true);
    setError("");
    const loader =
      scope === "cities"
        ? fetchCityCrimeStats({ sortBy, order: "desc" })
        : fetchStateCrimeStats({ sortBy, order: "desc" });

    loader
      .then((res) => {
        if (!active) return;
        setRows(scope === "cities" ? res.cities || [] : res.states || []);
        setAverages(scope === "cities" ? res.metro_averages || {} : res.national_averages || {});
      })
      .catch((err) => {
        if (!active) return;
        setError(err?.message || "Could not load NCRB crime ratio data.");
      })
      .finally(() => {
        if (active) setLoading(false);
      });

    return () => {
      active = false;
    };
  }, [scope, sortBy]);

  const maxRate = useMemo(() => {
    return Math.max(1, ...rows.map((r) => Number(r[sortBy] || 0)));
  }, [rows, sortBy]);

  const activeMetric = SORT_OPTIONS.find((o) => o.key === sortBy) || SORT_OPTIONS[0];
  const avgValue = averages[sortBy];
  const ratioFieldKey = RATIO_FIELD[sortBy][scope === "cities" ? "city" : "state"];
  const avgLabel = scope === "cities" ? "19-metro avg" : "36-state/UT avg";

  return (
    <section className="info-section" id="crime-ratios" aria-label="Historical crime ratio comparison">
      <div className="section-head-split">
        <div>
          <span className="eyebrow">NCRB Crime in India · 2022–2024</span>
          <h2 className="section-title">Historical Crime Ratios Across India</h2>
          <p className="section-sub">
            Compare official reported rates ({activeMetric.unit}) relative to the {avgLabel}
            {avgValue != null ? ` (${avgValue})` : ""}. Higher reported rates can also reflect stronger reporting compliance.
          </p>
        </div>

        <div className="crime-controls">
          <div className="segmented" role="group" aria-label="Dataset scope">
            <button
              type="button"
              className={scope === "cities" ? "active" : ""}
              aria-pressed={scope === "cities"}
              onClick={() => setScope("cities")}
            >
              19 Metro Cities
            </button>
            <button
              type="button"
              className={scope === "states" ? "active" : ""}
              aria-pressed={scope === "states"}
              onClick={() => setScope("states")}
            >
              36 States &amp; UTs
            </button>
          </div>

          <select
            aria-label="Sort crime metric"
            className="form-select form-select-compact"
            value={sortBy}
            onChange={(e) => setSortBy(e.target.value)}
          >
            {SORT_OPTIONS.map((opt) => (
              <option key={opt.key} value={opt.key}>
                {opt.label}
              </option>
            ))}
          </select>
        </div>
      </div>

      <div className="surface-card crime-table-wrap">
        {loading ? (
          <LoadingState label="Loading NCRB 2022–2024 crime ratios..." />
        ) : error ? (
          <ErrorState title="Could not load crime statistics" message={error} />
        ) : (
          <div className="crime-table-scroll scroll-pane">
            <table className="crime-table">
              <thead>
                <tr>
                  <th>{scope === "cities" ? "City" : "State / UT"}</th>
                  <th className="num">Rate ({activeMetric.unit})</th>
                  <th>Ratio vs {avgLabel}</th>
                  <th className="num">2024 Cases</th>
                  <th className="num">Chargesheet</th>
                  <th className="num">2022→2024</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((r) => {
                  const name = scope === "cities" ? r.city : r.state_ut;
                  const val = Number(r[sortBy] || 0);
                  const pctWidth = Math.max(2, Math.min(100, (val / maxRate) * 100));
                  const ratio = r[ratioFieldKey];
                  const tone = ratioTone(ratio);
                  const caseField =
                    sortBy === "ipc_bns_rate_2024"
                      ? "ipc_bns_2024"
                      : sortBy === "violent_rate_2024"
                        ? "violent_2024"
                        : sortBy === "crime_women_rate_2024"
                          ? "crime_women_2024"
                          : "total_crime_2024";
                  const trendField =
                    sortBy === "ipc_bns_rate_2024"
                      ? "ipc_bns"
                      : sortBy === "violent_rate_2024"
                        ? "violent"
                        : sortBy === "crime_women_rate_2024"
                          ? "crime_women"
                          : "total_crime";
                  const trendVal = r.trends_2022_to_2024_pct?.[trendField];
                  return (
                    <tr key={name}>
                      <td>
                        <strong>{name}</strong>
                        {scope === "cities" && r.state_ut && <span className="crime-sub-state"> · {r.state_ut}</span>}
                        {scope === "states" && r.is_union_territory && <span className="crime-sub-state"> · UT</span>}
                      </td>
                      <td className="num tabular">{r[sortBy] != null ? r[sortBy] : "—"}</td>
                      <td className="crime-bar-cell">
                        <div className="crime-bar-track">
                          <div className={`crime-bar-fill ${tone}`} style={{ width: `${pctWidth}%` }} />
                        </div>
                        <span className="crime-bar-ratio tabular">{ratio != null ? `${Number(ratio).toFixed(2)}×` : "—"}</span>
                      </td>
                      <td className="num tabular">{r[caseField] != null ? Number(r[caseField]).toLocaleString() : "—"}</td>
                      <td className="num tabular">
                        {r.total_crime_chargesheet_rate_2024 != null ? `${r.total_crime_chargesheet_rate_2024}%` : "—"}
                      </td>
                      <td className="num tabular">{formatPct(trendVal)}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>

      <p className="crime-caveat" style={{ margin: 0 }}>
        <BarChart3 size={13} aria-hidden="true" />
        <span>
          Source: NCRB <em>Crime in India</em> 2022–2024 reference tables stored locally in{" "}
          <code>data/reference/ncrb_cities_detailed_2022_2024.csv</code> and{" "}
          <code>data/reference/ncrb_states_ut_crime_2022_2024.csv</code>. City/state aggregates are shown separately from street-level route scoring.
        </span>
      </p>
    </section>
  );
}

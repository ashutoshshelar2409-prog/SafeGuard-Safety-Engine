import React from "react";
import { getSafetyColorMeta } from "../safetyColors";

/**
 * Compact proportional timeline bar showing each ~300 m route segment
 * colour-coded by its 0–100 contextual safety score.
 */
export default function SegmentBar({ segments = [], dataCoverage = "supported", theme = "light" }) {
  if (!Array.isArray(segments) || segments.length === 0) return null;

  return (
    <div className="segment-timeline-wrap">
      <div
        className="segment-timeline"
        role="img"
        aria-label={`Route safety profile across ${segments.length} segments`}
      >
        {segments.map((seg) => {
          const meta = getSafetyColorMeta(seg.safety_score, dataCoverage, theme);
          const flexGrow = Math.max(0.1, Number(seg.length_km || 0.3));
          return (
            <span
              key={seg.segment_index}
              className="segment-timeline-cell"
              style={{ flexGrow, backgroundColor: meta.color }}
              title={`Segment ${seg.segment_index}: ${Math.round(seg.safety_score)}/100 (${meta.label})`}
            />
          );
        })}
      </div>
      <div className="segment-caption">
        <span>Start</span>
        <span>{segments.length} segments (~300 m each)</span>
        <span>End</span>
      </div>
    </div>
  );
}

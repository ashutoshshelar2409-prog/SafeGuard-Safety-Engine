import React, { useEffect, useState } from "react";
import { AlertTriangle, CheckCircle2, Clock, ShieldAlert } from "lucide-react";
import { Button } from "./ui/Primitives";

function formatCountdown(targetIso, nowMs) {
  if (!targetIso) return "—";
  const diffSec = Math.round((new Date(targetIso).getTime() - nowMs) / 1000);
  if (diffSec <= 0) return "Due now";
  const mins = Math.floor(diffSec / 60);
  const secs = diffSec % 60;
  return `${mins}m ${String(secs).padStart(2, "0")}s`;
}

export default function JourneyCheckIn({ checkin, onCheckIn, busy = false }) {
  const [nowMs, setNowMs] = useState(() => Date.now());

  useEffect(() => {
    const id = setInterval(() => setNowMs(Date.now()), 1000);
    return () => clearInterval(id);
  }, []);

  if (!checkin) return null;

  const dueMs = checkin.due_at ? new Date(checkin.due_at).getTime() : Infinity;
  const isMissed = checkin.status === "missed";
  const isDue = checkin.status === "pending" && nowMs >= dueMs;
  const needsPrompt = isDue || isMissed;

  return (
    <section
      className={`surface-card jrn-card ${needsPrompt ? "jrn-checkin-alert" : ""}`}
      aria-label="Safety check-in"
    >
      <div className="jrn-card-head">
        <div className="jrn-risk-title">
          {needsPrompt ? (
            <AlertTriangle size={16} aria-hidden="true" />
          ) : (
            <Clock size={16} aria-hidden="true" />
          )}
          <h3>{needsPrompt ? "Check-in required — Are you safe?" : "Scheduled safety check-in"}</h3>
        </div>
        <span className={`status-pill ${isMissed ? "duplicate" : isDue ? "pending" : "verified"}`}>
          {isMissed
            ? "Unanswered"
            : isDue
              ? `Grace: ${formatCountdown(checkin.grace_until, nowMs)}`
              : `Next in ${formatCountdown(checkin.due_at, nowMs)}`}
        </span>
      </div>

      {needsPrompt ? (
        <p className="hint" style={{ margin: 0 }}>
          {isMissed
            ? "Your previous check-in passed the grace period and a notice was recorded. A missed check-in is not proof of an emergency."
            : "Please confirm you are okay. If unanswered past the grace period, your trusted contact will receive a calm notice."}
        </p>
      ) : (
        <p className="hint" style={{ margin: 0 }}>
          You can check in early at any time during your walk.
        </p>
      )}

      <div className="jrn-checkin-actions">
        <Button variant="primary" size="sm" disabled={busy} onClick={() => onCheckIn("safe")}>
          <CheckCircle2 size={14} aria-hidden="true" />
          Yes, I&apos;m safe
        </Button>
        <Button variant="secondary" size="sm" disabled={busy} onClick={() => onCheckIn("need_assistance")}>
          <AlertTriangle size={14} aria-hidden="true" />
          Need assistance
        </Button>
        <Button variant="danger" size="sm" disabled={busy} onClick={() => onCheckIn("sos")}>
          <ShieldAlert size={14} aria-hidden="true" />
          Trigger SOS
        </Button>
      </div>
    </section>
  );
}

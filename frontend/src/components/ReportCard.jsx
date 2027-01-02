import React, { useEffect, useState } from "react";
import {
  AlertOctagon,
  CheckCircle2,
  Eye,
  Lightbulb,
  Lock,
  MapPin,
  MessageSquare,
  ShieldAlert,
  ThumbsDown,
  ThumbsUp,
  Wrench,
} from "lucide-react";
import { formatRelativeAge } from "../safetyColors";
import { Button } from "./ui/Primitives";

const CATEGORY_ICON = {
  poor_lighting: Lightbulb,
  streetlight_failure: Lightbulb,
  road_hazard: AlertOctagon,
  unsafe_road: AlertOctagon,
  harassment: ShieldAlert,
  suspicious_activity: Eye,
  infrastructure_problem: Wrench,
  other: MessageSquare,
};

export default function ReportCard({
  report,
  onVote,
  isSignedIn = false,
  onRequireSignIn,
}) {
  const [busyVote, setBusyVote] = useState(null);
  const [voteError, setVoteError] = useState("");
  const [voteNote, setVoteNote] = useState("");
  const [localVotes, setLocalVotes] = useState({
    still: Number(report.still_issue_votes || 0),
    fixed: Number(report.fixed_votes || 0),
    resolved: Boolean(report.is_resolved),
    userVote: report.user_vote || null,
  });

  useEffect(() => {
    setLocalVotes({
      still: Number(report.still_issue_votes || 0),
      fixed: Number(report.fixed_votes || 0),
      resolved: Boolean(report.is_resolved),
      userVote: report.user_vote || null,
    });
  }, [report.still_issue_votes, report.fixed_votes, report.is_resolved, report.user_vote]);

  const Icon = CATEGORY_ICON[report.category] || MessageSquare;
  const ageText = formatRelativeAge(report.verified_at || report.incident_time || report.submission_timestamp);
  const hasCoords = Number.isFinite(Number(report.latitude)) && Number.isFinite(Number(report.longitude));

  const handleVote = async (voteType) => {
    if (!onVote || busyVote) return;
    setVoteError("");
    setVoteNote("");

    if (!isSignedIn) {
      if (onRequireSignIn) {
        onRequireSignIn();
      } else {
        setVoteError("Please sign in to vote on reports.");
      }
      return;
    }

    if (localVotes.userVote === voteType) {
      setVoteNote("Your vote is already recorded. Select the other option to switch.");
      return;
    }

    setBusyVote(voteType);
    try {
      const updated = await onVote(report.report_id, voteType);
      if (updated) {
        setLocalVotes({
          still: Number(updated.still_issue_votes ?? localVotes.still),
          fixed: Number(updated.fixed_votes ?? localVotes.fixed),
          resolved: Boolean(updated.is_resolved),
          userVote: updated.user_vote || voteType,
        });
      }
    } catch (err) {
      setVoteError(err?.message || "Could not record vote. Please try again.");
    } finally {
      setBusyVote(null);
    }
  };

  return (
    <article className="report-card">
      <div className="report-card-head">
        <div className="report-card-category">
          <span className="report-cat-icon" aria-hidden="true">
            <Icon size={16} />
          </span>
          <div>
            <h3 className="report-card-title">{report.category_label || report.category}</h3>
            <span className="report-card-meta">
              {ageText} · Severity {report.severity ?? "—"}/5
            </span>
          </div>
        </div>

        <span className={`status-pill ${localVotes.resolved ? "resolved" : "verified"}`}>
          <CheckCircle2 size={12} aria-hidden="true" />
          {localVotes.resolved ? "Resolved by walkers" : "Verified"}
        </span>
      </div>

      <p className="report-card-desc">{report.description}</p>

      <div className="report-card-foot">
        <div className="report-card-loc">
          {hasCoords && (
            <span className="meta-chip">
              <MapPin size={12} aria-hidden="true" />
              {Number(report.latitude).toFixed(4)}, {Number(report.longitude).toFixed(4)}
            </span>
          )}
          <span className="report-card-id">{report.report_id}</span>
        </div>

        {onVote && (
          <>
            <div className="report-card-votes" role="group" aria-label="Confirm whether this issue is still present">
              <Button
                variant="secondary"
                size="sm"
                className={localVotes.userVote === "still_issue" ? "vote-btn-active" : ""}
                aria-pressed={localVotes.userVote === "still_issue"}
                disabled={Boolean(busyVote)}
                title={isSignedIn ? "1 vote per account (click Fixed to switch)" : "Sign in required to vote"}
                onClick={() => handleVote("still_issue")}
              >
                <ThumbsDown size={13} aria-hidden="true" />
                <span>
                  {busyVote === "still_issue" ? "Saving..." : `Still an issue (${localVotes.still})`}
                </span>
              </Button>
              <Button
                variant="ghost"
                size="sm"
                className={localVotes.userVote === "fixed" ? "vote-btn-active" : ""}
                aria-pressed={localVotes.userVote === "fixed"}
                disabled={Boolean(busyVote)}
                title={isSignedIn ? "1 vote per account (click Still an issue to switch)" : "Sign in required to vote"}
                onClick={() => handleVote("fixed")}
              >
                <ThumbsUp size={13} aria-hidden="true" />
                <span>{busyVote === "fixed" ? "Saving..." : `Fixed (${localVotes.fixed})`}</span>
              </Button>
            </div>
            {!isSignedIn && (
              <span className="report-vote-hint">
                <Lock size={11} aria-hidden="true" /> Sign in required to vote (1 vote per account)
              </span>
            )}
          </>
        )}
      </div>

      {voteNote && (
        <p className="hint" style={{ margin: 0 }} role="status">
          {voteNote}
        </p>
      )}
      {voteError && (
        <p className="inline-error" role="alert">
          {voteError}
        </p>
      )}
    </article>
  );
}

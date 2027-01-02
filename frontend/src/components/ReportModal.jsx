import React, { useEffect, useRef, useState } from "react";
import {
  AlertOctagon,
  Camera,
  CheckCircle2,
  Eye,
  Lightbulb,
  Lock,
  MapPin,
  MessageSquarePlus,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  Trash2,
  UserCheck,
  Wrench,
  X,
} from "lucide-react";
import { classifyReportText } from "../api";
import { useDialogModal } from "../useDialogLightDismiss";
import { Button } from "./ui/Primitives";

const CATEGORIES = [
  { id: "poor_lighting", label: "Dark / Broken Light", icon: Lightbulb },
  { id: "road_hazard", label: "Broken Path / Pothole", icon: AlertOctagon },
  { id: "harassment", label: "Harassment", icon: ShieldAlert },
  { id: "suspicious_activity", label: "Suspicious Activity", icon: Eye },
  { id: "infrastructure_problem", label: "Infrastructure", icon: Wrench },
  { id: "other", label: "General concern", icon: MessageSquarePlus },
];

const CATEGORY_LABELS = Object.fromEntries(CATEGORIES.map((c) => [c.id, c.label]));
const MAX_IMAGE_BYTES = 1.5 * 1024 * 1024; // 1.5 MB

function readFileAsDataURL(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = (e) => resolve(e.target.result);
    reader.onerror = reject;
    reader.readAsDataURL(file);
  });
}

function formatFileSize(bytes) {
  if (!bytes) return "";
  if (bytes < 1024 * 1024) return `${Math.max(1, Math.round(bytes / 1024))} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

export default function ReportModal({
  isOpen,
  onClose,
  pickedLocation,
  onRequestMapPick,
  onSubmit,
  clerkEnabled = false,
  auth = null,
}) {
  const isSignedIn = Boolean(auth?.isSignedIn);
  const reporterLabel = auth?.displayName || auth?.email || "Signed-in account";
  const dialogRef = useRef(null);
  const fileInputRef = useRef(null);

  const [category, setCategory] = useState("poor_lighting");
  const [severity, setSeverity] = useState(2);
  const [description, setDescription] = useState("");
  const [noteInvalid, setNoteInvalid] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [serverError, setServerError] = useState("");
  const [imageDataUrl, setImageDataUrl] = useState(null);
  const [imageMeta, setImageMeta] = useState(null);
  const [imageError, setImageError] = useState("");
  const [aiSuggestion, setAiSuggestion] = useState(null);
  const [submittedResult, setSubmittedResult] = useState(null);

  useDialogModal(dialogRef, isOpen, () => {
    setSubmittedResult(null);
    setServerError("");
    onClose();
  });

  // Debounced live AI triage suggestion via hybrid lexical + TF-IDF/LogReg endpoint
  useEffect(() => {
    const trimmed = description.trim();
    if (!isOpen || submittedResult || trimmed.length < 10) {
      setAiSuggestion(null);
      return undefined;
    }
    const controller = new AbortController();
    const timer = setTimeout(async () => {
      try {
        const res = await classifyReportText(trimmed, { signal: controller.signal });
        const clf = res.classification;
        if (
          !controller.signal.aborted &&
          clf &&
          clf.suggested_category &&
          clf.suggested_category !== "other" &&
          Number(clf.confidence || 0) >= 0.45
        ) {
          setAiSuggestion({
            category: clf.suggested_category,
            confidence: Number(clf.confidence),
            needsReview: Boolean(clf.needs_review),
          });
        } else if (!controller.signal.aborted) {
          setAiSuggestion(null);
        }
      } catch {
        if (!controller.signal.aborted) setAiSuggestion(null);
      }
    }, 350);
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [description, isOpen, submittedResult]);

  const handleImageSelect = async (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setImageError("");

    if (!["image/jpeg", "image/png", "image/webp"].includes(file.type)) {
      setImageError("Only JPEG, PNG, or WebP images are accepted.");
      e.target.value = "";
      return;
    }
    if (file.size > MAX_IMAGE_BYTES) {
      setImageError("Image must be smaller than 1.5 MB. Please resize and try again.");
      e.target.value = "";
      return;
    }
    try {
      const dataUrl = await readFileAsDataURL(file);
      setImageDataUrl(dataUrl);
      setImageMeta({ name: file.name, size: file.size });
    } catch {
      setImageError("Could not read the image file.");
    }
    e.target.value = "";
  };

  const handleUseMySpot = () => {
    if (!navigator.geolocation) {
      setServerError("Location is not available on this device. Choose Pick spot on map instead.");
      return;
    }
    navigator.geolocation.getCurrentPosition(
      (pos) => {
        setServerError("");
        onRequestMapPick({
          useCoords: {
            latitude: Number(pos.coords.latitude.toFixed(6)),
            longitude: Number(pos.coords.longitude.toFixed(6)),
          },
        });
      },
      () => {
        setServerError("Could not read GPS. Choose Pick spot on map to pin the location.");
      },
      { timeout: 6000 }
    );
  };

  const resetForm = () => {
    setDescription("");
    setNoteInvalid(false);
    setImageDataUrl(null);
    setImageMeta(null);
    setImageError("");
    setAiSuggestion(null);
    setServerError("");
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (submitting) return;
    setServerError("");

    if (!isSignedIn) {
      setServerError("Please sign in before submitting a report.");
      return;
    }

    if (!Number.isFinite(pickedLocation?.latitude) || !Number.isFinite(pickedLocation?.longitude)) {
      setServerError("Please pin a location on the map or use your current spot first.");
      return;
    }

    if (description.trim().length < 8) {
      setNoteInvalid(true);
      return;
    }

    setSubmitting(true);
    try {
      const payload = {
        category,
        description: description.trim(),
        latitude: pickedLocation.latitude,
        longitude: pickedLocation.longitude,
        severity,
      };
      if (imageDataUrl) {
        payload.image_data = imageDataUrl;
      }

      const response = await onSubmit(payload);
      resetForm();
      setSubmittedResult({
        reportId: response?.report?.report_id || null,
        status: response?.report?.review_status || "pending",
        duplicateDetected: Boolean(response?.metadata?.duplicate_detected),
      });
    } catch (err) {
      setServerError(err.message || "Could not submit report. Please try again.");
    } finally {
      setSubmitting(false);
    }
  };

  const handleDone = () => {
    setSubmittedResult(null);
    onClose();
  };

  return (
    <dialog
      ref={dialogRef}
      closedby="any"
      className="safora-dialog"
      aria-labelledby="report-dialog-title"
    >
      <div className="dialog-inner">
        <div className="dialog-header">
          <div>
            <h2 id="report-dialog-title">
              {submittedResult ? "Report submitted for review" : "Report an issue"}
            </h2>
            {!submittedResult && (
              <p className="dialog-sub">
                Share a street hazard or lighting concern so moderators can verify it for nearby walkers.
              </p>
            )}
          </div>
          <Button
            variant="ghost"
            size="icon"
            aria-label="Close report dialog"
            onClick={handleDone}
          >
            <X size={17} />
          </Button>
        </div>

        {submittedResult ? (
          <div className="report-success-box" role="status">
            <div className="report-success-icon" aria-hidden="true">
              <CheckCircle2 size={28} />
            </div>
            <p className="report-success-copy">
              The server received your report{submittedResult.reportId ? ` (${submittedResult.reportId})` : ""}.
              A human moderator will review it before it appears publicly on routes and maps.
            </p>
            <div className="report-success-meta">
              <span className={`status-pill ${submittedResult.status}`}>
                Status: {submittedResult.status}
              </span>
              {submittedResult.duplicateDetected && (
                <span className="status-pill pending">
                  Flagged as possible duplicate for moderator check
                </span>
              )}
            </div>
            <div className="dialog-footer">
              <Button variant="secondary" onClick={() => setSubmittedResult(null)}>
                Submit another
              </Button>
              <Button variant="primary" onClick={handleDone}>
                Done
              </Button>
            </div>
          </div>
        ) : !isSignedIn ? (
          <div className="report-signin-gate" role="region" aria-label="Sign in required to report">
            <div className="admin-lock-badge" aria-hidden="true">
              <Lock size={20} />
            </div>
            <h3 className="section-title-sm" style={{ margin: 0 }}>Sign in to submit a report</h3>
            <p className="report-success-copy">
              To prevent spam and keep community reports accountable, you need to sign in before submitting
              an issue. Your name and email are visible <strong>only to authorized moderators</strong> and are
              never shown publicly.
            </p>
            {clerkEnabled && auth?.openSignIn ? (
              <div className="dialog-footer" style={{ width: "100%", justifyContent: "center" }}>
                <Button variant="secondary" onClick={handleDone}>
                  Cancel
                </Button>
                <Button
                  variant="primary"
                  onClick={() => {
                    onClose();
                    auth.openSignIn();
                  }}
                >
                  Sign in to report
                </Button>
              </div>
            ) : (
              <p className="inline-error" style={{ margin: 0 }}>
                Sign-in is not configured in this environment yet. Reporting is disabled until authentication is enabled.
              </p>
            )}
          </div>
        ) : (
          <form onSubmit={handleSubmit} className="report-form">
            <div className="report-signed-in-chip">
              <UserCheck size={14} aria-hidden="true" />
              <span>Reporting as <strong>{reporterLabel}</strong> (visible to moderators only)</span>
            </div>

            <div className="privacy-banner">
              <ShieldCheck size={16} aria-hidden="true" />
              <div>
                <strong>Public vs. private:</strong> Category, description, and pinned location become public
                only after moderator verification. Your signed-in account name and email, along with any evidence
                photo, are stored strictly for authorized moderators and are never shown publicly.
              </div>
            </div>

            <fieldset className="form-fieldset">
              <legend className="field-label">1. Category</legend>
              <div className="category-grid">
                {CATEGORIES.map((cat) => {
                  const Icon = cat.icon;
                  const active = category === cat.id;
                  return (
                    <button
                      key={cat.id}
                      type="button"
                      className={`category-tile ${active ? "active" : ""}`}
                      aria-pressed={active}
                      onClick={() => setCategory(cat.id)}
                    >
                      <Icon size={16} aria-hidden="true" />
                      <span>{cat.label}</span>
                    </button>
                  );
                })}
              </div>
            </fieldset>

            <div className="field">
              <span className="field-label">2. Location</span>
              <div className="location-picker-row">
                <Button
                  variant="secondary"
                  size="sm"
                  onClick={() => onRequestMapPick({ pickFromMap: true })}
                >
                  <MapPin size={14} aria-hidden="true" />
                  Pick spot on map
                </Button>
                <Button variant="secondary" size="sm" onClick={handleUseMySpot}>
                  Use my current spot
                </Button>
              </div>
              {pickedLocation ? (
                <span className="hint location-confirmed">
                  Spot pinned at {pickedLocation.latitude.toFixed(4)}, {pickedLocation.longitude.toFixed(4)}
                </span>
              ) : (
                <span className="hint">Required: pick a spot on the map or use GPS.</span>
              )}
            </div>

            <div className="field">
              <label htmlFor="report-severity" className="field-label">
                3. Severity
              </label>
              <select
                id="report-severity"
                className="form-select"
                value={severity}
                onChange={(e) => setSeverity(Number(e.target.value))}
              >
                <option value={1}>1 — Minor concern</option>
                <option value={2}>2 — Low</option>
                <option value={3}>3 — Moderate</option>
                <option value={4}>4 — Significant</option>
                <option value={5}>5 — High urgency</option>
              </select>
            </div>

            <div className="field">
              <label htmlFor="report-note" className="field-label">
                4. What did you notice?
              </label>
              <span id="report-note-hint" className="hint">
                Short, factual note (at least 8 characters). Example: Broken streetlight near the hostel gate.
              </span>
              <textarea
                id="report-note"
                rows={3}
                required
                minLength={8}
                maxLength={400}
                aria-invalid={noteInvalid ? "true" : "false"}
                aria-describedby={noteInvalid ? "report-note-hint report-note-error" : "report-note-hint"}
                placeholder="Describe what future walkers should know..."
                value={description}
                onBlur={(e) => setNoteInvalid(!e.target.validity.valid)}
                onInvalid={() => setNoteInvalid(true)}
                onChange={(e) => {
                  setDescription(e.target.value);
                  if (noteInvalid && e.target.validity.valid) setNoteInvalid(false);
                }}
              />
              <div id="report-note-error" className="error-msg">
                Please enter at least 8 characters describing the issue.
              </div>

              {aiSuggestion && aiSuggestion.category !== category && (
                <div className="ai-suggestion-box" role="status">
                  <div className="ai-suggestion-copy">
                    <Sparkles size={14} aria-hidden="true" />
                    <span>
                      <strong>AI suggestion:</strong> {CATEGORY_LABELS[aiSuggestion.category] || aiSuggestion.category}{" "}
                      ({Math.round(aiSuggestion.confidence * 100)}% model confidence). You choose the final category.
                    </span>
                  </div>
                  <Button
                    variant="secondary"
                    size="sm"
                    onClick={() => setCategory(aiSuggestion.category)}
                  >
                    Apply
                  </Button>
                </div>
              )}
            </div>

            <div className="field">
              <span className="field-label">5. Optional photo (moderator-only)</span>
              <span className="hint">JPEG, PNG, or WebP up to 1.5 MB. Content signature is validated server-side.</span>

              {imageDataUrl ? (
                <div className="upload-preview-card">
                  <img src={imageDataUrl} alt="Selected report evidence preview" className="upload-thumb" />
                  <div className="upload-meta">
                    <span className="upload-name">{imageMeta?.name || "Attached photo"}</span>
                    <span className="hint">{formatFileSize(imageMeta?.size)}</span>
                  </div>
                  <Button
                    variant="ghost"
                    size="icon"
                    aria-label="Remove attached photo"
                    onClick={() => {
                      setImageDataUrl(null);
                      setImageMeta(null);
                      setImageError("");
                    }}
                  >
                    <Trash2 size={15} />
                  </Button>
                </div>
              ) : (
                <div>
                  <Button
                    variant="secondary"
                    size="sm"
                    onClick={() => fileInputRef.current?.click()}
                  >
                    <Camera size={14} aria-hidden="true" />
                    Choose photo
                  </Button>
                </div>
              )}

              <input
                ref={fileInputRef}
                type="file"
                accept="image/jpeg,image/png,image/webp"
                className="visually-hidden"
                onChange={handleImageSelect}
                aria-label="Upload optional evidence photo"
              />
              {imageError && <div className="inline-error" role="alert">{imageError}</div>}
            </div>

            {serverError && (
              <div className="form-error-banner" role="alert">
                {serverError}
              </div>
            )}

            <div className="dialog-footer">
              <Button variant="secondary" onClick={handleDone} disabled={submitting}>
                Cancel
              </Button>
              <Button type="submit" variant="primary" disabled={submitting}>
                {submitting ? "Submitting..." : "Submit report"}
              </Button>
            </div>
          </form>
        )}
      </div>
    </dialog>
  );
}

import React, { useEffect, useRef, useState } from "react";
import {
  Lightbulb,
  AlertOctagon,
  ShieldAlert,
  Eye,
  Wrench,
  MessageSquarePlus,
  MapPin,
  Sparkles,
  X,
  Camera,
  Trash2,
} from "lucide-react";
import { classifyReportText } from "../api";
import { useDialogModal } from "../useDialogLightDismiss";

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

export default function ReportModal({
  isOpen,
  onClose,
  pickedLocation,
  onRequestMapPick,
  onSubmit,
}) {
  const dialogRef = useRef(null);
  const fileInputRef = useRef(null);

  const [category, setCategory] = useState("poor_lighting");
  const [severity, setSeverity] = useState(2);
  const [description, setDescription] = useState("");
  const [noteInvalid, setNoteInvalid] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [serverError, setServerError] = useState("");
  const [imageDataUrl, setImageDataUrl] = useState(null);
  const [imageError, setImageError] = useState("");
  const [aiSuggestion, setAiSuggestion] = useState(null);

  useDialogModal(dialogRef, isOpen, onClose);

  // Debounced live AI triage suggestion via hybrid lexical + TF-IDF/LogReg endpoint
  useEffect(() => {
    const trimmed = description.trim();
    if (!isOpen || trimmed.length < 10) {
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
            method: clf.method,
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
  }, [description, isOpen]);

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
    } catch {
      setImageError("Could not read the image file.");
    }
    e.target.value = "";
  };

  const handleUseMySpot = () => {
    if (!navigator.geolocation) {
      setServerError("Location is not available on this device — tap Pick on Map instead.");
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
        setServerError("Could not read GPS — tap Pick on Map to choose the spot.");
      },
      { timeout: 6000 }
    );
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    setServerError("");

    if (!Number.isFinite(pickedLocation?.latitude) || !Number.isFinite(pickedLocation?.longitude)) {
      setServerError("Please pick a spot on the map first.");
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

      await onSubmit(payload);

      setDescription("");
      setNoteInvalid(false);
      setImageDataUrl(null);
      setImageError("");
      setAiSuggestion(null);
      onClose();
    } catch (err) {
      setServerError(err.message || "Could not submit report.");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <dialog
      ref={dialogRef}
      closedby="any"
      aria-labelledby="report-dialog-title"
    >
      <div className="dialog-inner" style={{ maxHeight: "90dvh", overflowY: "auto" }}>
        <div className="dialog-header">
          <h1 id="report-dialog-title">Spot something on your walk?</h1>
          <button
            type="button"
            className="icon-btn"
            aria-label="Close report dialog"
            onClick={onClose}
          >
            <X size={16} />
          </button>
        </div>

        <p className="dialog-sub">
          Your name, phone, and device are never stored. Reports help other walkers once verified by a moderator.
        </p>

        <div className="category-grid" role="group" aria-label="Issue type">
          {CATEGORIES.map((cat) => {
            const Icon = cat.icon;
            return (
              <button
                key={cat.id}
                type="button"
                className={`category-tile ${category === cat.id ? "active" : ""}`}
                onClick={() => setCategory(cat.id)}
              >
                <Icon size={18} style={{ color: "var(--amber)", flexShrink: 0 }} aria-hidden="true" />
                <span>{cat.label}</span>
              </button>
            );
          })}
        </div>

        <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
          <button
            type="button"
            className="pill-btn"
            onClick={() => onRequestMapPick({ pickFromMap: true })}
          >
            <MapPin size={14} aria-hidden="true" />
            Pick spot on map
          </button>
          <button type="button" className="pill-btn" onClick={handleUseMySpot}>
            Use my spot
          </button>
          {pickedLocation && (
            <span className="hint">
              Spot pinned ({pickedLocation.latitude.toFixed(4)}, {pickedLocation.longitude.toFixed(4)})
            </span>
          )}
        </div>

        <form onSubmit={handleSubmit} style={{ display: "flex", flexDirection: "column", gap: 12 }}>
          <div className="field">
            <label>
              Severity{" "}
              <select value={severity} onChange={(e) => setSeverity(Number(e.target.value))}>
                {[1, 2, 3, 4, 5].map((n) => (
                  <option key={n} value={n}>
                    {n}{n === 1 ? " (low)" : n === 5 ? " (high)" : ""}
                  </option>
                ))}
              </select>
            </label>
            <label htmlFor="report-note">What did you notice?</label>
            <span id="report-note-hint" className="hint">
              Example: Broken streetlight near the hostel gate (at least 8 characters)
            </span>
            <textarea
              id="report-note"
              rows={3}
              required
              minLength={8}
              maxLength={400}
              autoFocus
              aria-invalid={noteInvalid ? "true" : "false"}
              aria-describedby={noteInvalid ? "report-note-hint report-note-error" : "report-note-hint"}
              placeholder="Write one short line to help the next walker..."
              value={description}
              onBlur={(e) => setNoteInvalid(!e.target.validity.valid)}
              onInvalid={() => setNoteInvalid(true)}
              onChange={(e) => {
                setDescription(e.target.value);
                if (noteInvalid && e.target.validity.valid) setNoteInvalid(false);
              }}
            />
            <div id="report-note-error" className="error-msg">
              <span role="img" aria-label="Error">!</span> Please enter at least 8 characters describing the spot.
            </div>
            {aiSuggestion && aiSuggestion.category !== category && (
              <div
                role="status"
                style={{
                  marginTop: 6,
                  padding: "6px 10px",
                  borderRadius: 10,
                  border: "1px solid var(--border)",
                  background: "var(--surface)",
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "space-between",
                  gap: 8,
                  fontSize: "0.78rem",
                }}
              >
                <span style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
                  <Sparkles size={13} aria-hidden="true" />
                  <span>
                    AI suggests <strong>{CATEGORY_LABELS[aiSuggestion.category] || aiSuggestion.category}</strong>{" "}
                    ({Math.round(aiSuggestion.confidence * 100)}%)
                    {aiSuggestion.needsReview ? " · review needed" : ""}
                  </span>
                </span>
                <button
                  type="button"
                  className="pill-btn"
                  style={{ padding: "3px 10px", fontSize: "0.74rem", minHeight: 26 }}
                  onClick={() => setCategory(aiSuggestion.category)}
                >
                  Apply
                </button>
              </div>
            )}
          </div>

          <div>
            <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 6 }}>
              <span style={{ fontSize: "0.82rem", fontWeight: 600 }}>Add a photo (optional)</span>
              <span style={{ fontSize: "0.68rem", color: "var(--muted)" }}>(JPEG/PNG/WebP ≤ 1.5 MB)</span>
            </div>

            {imageDataUrl ? (
              <div style={{ position: "relative", display: "inline-block" }}>
                <img
                  src={imageDataUrl}
                  alt="Preview"
                  style={{
                    width: "100%",
                    maxHeight: 180,
                    objectFit: "cover",
                    borderRadius: 10,
                    border: "1px solid var(--border)",
                  }}
                />
                <button
                  type="button"
                  onClick={() => { setImageDataUrl(null); setImageError(""); }}
                  style={{
                    position: "absolute",
                    top: 6,
                    right: 6,
                    background: "rgba(0,0,0,0.6)",
                    border: "none",
                    borderRadius: "50%",
                    width: 28,
                    height: 28,
                    display: "flex",
                    alignItems: "center",
                    justifyContent: "center",
                    cursor: "pointer",
                    color: "#fff",
                  }}
                  aria-label="Remove photo"
                >
                  <Trash2 size={13} />
                </button>
              </div>
            ) : (
              <button
                type="button"
                className="pill-btn"
                style={{ gap: 6 }}
                onClick={() => fileInputRef.current?.click()}
              >
                <Camera size={14} />
                Choose photo
              </button>
            )}

            <input
              ref={fileInputRef}
              type="file"
              accept="image/jpeg,image/png,image/webp"
              style={{ display: "none" }}
              onChange={handleImageSelect}
              aria-label="Upload photo"
            />

            {imageError && (
              <div style={{ color: "var(--coral)", fontSize: "0.78rem", marginTop: 4 }}>
                {imageError}
              </div>
            )}
          </div>

          {serverError && (
            <div role="alert" style={{ color: "var(--coral)", fontSize: "0.82rem", fontWeight: 600 }}>
              {serverError}
            </div>
          )}

          <div style={{ display: "flex", justifyContent: "flex-end", gap: 8, paddingTop: 4 }}>
            <button type="button" className="pill-btn" onClick={onClose}>
              Cancel
            </button>
            <button type="submit" className="pill-btn primary" disabled={submitting}>
              {submitting ? "Sending..." : "Send report"}
            </button>
          </div>
        </form>
      </div>
    </dialog>
  );
}

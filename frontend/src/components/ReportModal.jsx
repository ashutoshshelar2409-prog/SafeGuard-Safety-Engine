import React, { useRef, useState } from "react";
import { Lightbulb, AlertOctagon, ShieldAlert, MessageSquarePlus, MapPin, X } from "lucide-react";
import { useDialogModal } from "../useDialogLightDismiss";

const CATEGORIES = [
  { id: "poor_lighting", label: "Dark / Broken Light", icon: Lightbulb },
  { id: "road_hazard", label: "Broken Path / Pothole", icon: AlertOctagon },
  { id: "harassment", label: "Harassment", icon: ShieldAlert },
  { id: "other", label: "General concern", icon: MessageSquarePlus },
];

export default function ReportModal({
  isOpen,
  onClose,
  pickedLocation,
  onRequestMapPick,
  onSubmit,
}) {
  const dialogRef = useRef(null);
  const [category, setCategory] = useState("poor_lighting");
  const [severity, setSeverity] = useState(2);
  const [description, setDescription] = useState("");
  const [noteInvalid, setNoteInvalid] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [serverError, setServerError] = useState("");

  useDialogModal(dialogRef, isOpen, onClose);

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
      await onSubmit({
        category,
        description: description.trim(),
        latitude: pickedLocation.latitude,
        longitude: pickedLocation.longitude,
        severity,
      });
      setDescription("");
      setNoteInvalid(false);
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
      <div className="dialog-inner">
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
          Your name, phone, and device are never stored. Reports help other walkers once verified.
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
            <label>Severity <select value={severity} onChange={e => setSeverity(Number(e.target.value))}>
              {[1,2,3,4,5].map(n => <option key={n} value={n}>{n}{n === 1 ? " (low)" : n === 5 ? " (high)" : ""}</option>)}
            </select></label>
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
          </div>

          {serverError && (
            <div role="alert" style={{ color: "var(--coral)", fontSize: "0.82rem", fontWeight: 600 }}>
              {serverError}
            </div>
          )}

          <div style={{ display: "flex", justifyContent: "flex-end", gap: 8 }}>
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

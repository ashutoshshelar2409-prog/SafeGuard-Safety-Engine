import React, { useRef, useState } from "react";
import { ShieldCheck, X } from "lucide-react";
import { formatReadableDuration } from "../safetyColors";
import { useDialogModal } from "../useDialogLightDismiss";
import { Button } from "./ui/Primitives";

export default function JourneyModal({
  isOpen,
  onClose,
  origin,
  destination,
  route,
  nightMode = false,
  onStartJourney,
}) {
  const dialogRef = useRef(null);
  const [contactName, setContactName] = useState("");
  const [contactDetails, setContactDetails] = useState("");
  const [intervalChoice, setIntervalChoice] = useState("10");
  const [customInterval, setCustomInterval] = useState("7");
  const [deviationThreshold, setDeviationThreshold] = useState(80);
  const [consentGiven, setConsentGiven] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");

  useDialogModal(dialogRef, isOpen, onClose);

  const effectiveInterval =
    intervalChoice === "custom" ? Math.max(1, Math.min(120, Number(customInterval) || 10)) : Number(intervalChoice);

  const routeDurationMin = Number(route?.duration_minutes || 0);
  const routeDistanceKm = Number(route?.distance_km || 0);
  const exceedsDurationLimit = routeDurationMin > 1440;
  const exceedsDistanceLimit = routeDistanceKm > 500;
  const routeTooLong = exceedsDurationLimit || exceedsDistanceLimit;
  const routeLimitMessage = exceedsDurationLimit
    ? `This route takes ${formatReadableDuration(routeDurationMin)}, which exceeds Safe Journey Guardian's 24-hour (1,440 min) monitoring limit. Please choose a shorter local route.`
    : exceedsDistanceLimit
      ? `This route is ${routeDistanceKm.toFixed(1)} km, which exceeds Safe Journey Guardian's 500 km monitoring limit. Please choose a shorter local route.`
      : "";

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (submitting || !route) return;
    setError("");

    if (routeTooLong) {
      setError(routeLimitMessage);
      return;
    }

    if (!consentGiven) {
      setError("Please confirm location-tracking consent before starting.");
      return;
    }

    const hasContact = contactName.trim() || contactDetails.trim();
    if (hasContact && (!contactName.trim() || contactDetails.trim().length < 3)) {
      setError("Please enter both a trusted contact name and email/phone, or leave both blank.");
      return;
    }

    setSubmitting(true);
    try {
      const payload = {
        origin: {
          latitude: Number(origin?.latitude ?? route.coordinates?.[0]?.latitude),
          longitude: Number(origin?.longitude ?? route.coordinates?.[0]?.longitude),
          name: origin?.name || "Starting location",
        },
        destination: {
          latitude: Number(destination?.latitude ?? route.coordinates?.[route.coordinates.length - 1]?.latitude),
          longitude: Number(destination?.longitude ?? route.coordinates?.[route.coordinates.length - 1]?.longitude),
          name: destination?.name || "Destination",
        },
        selected_route: {
          route_id: route.route_id,
          label: route.street_observation?.label || route.route_id,
          distance_km: Number(route.distance_km || 0),
          duration_minutes: Math.max(1, Number(route.duration_minutes || 10)),
          safety_score: route.safety_score != null ? Number(route.safety_score) : null,
          data_coverage: route.data_coverage === "sparse" ? "sparse" : "supported",
          breakdown: route.breakdown || {},
          segments: (route.segments || []).slice(0, 40),
          coordinates: (route.coordinates || []).slice(0, 600).map((c) => ({
            latitude: Number(c.latitude),
            longitude: Number(c.longitude),
          })),
        },
        trusted_contact: hasContact
          ? { contact_name: contactName.trim(), contact_details: contactDetails.trim() }
          : null,
        checkin_interval_minutes: effectiveInterval,
        grace_period_seconds: 120,
        deviation_threshold_m: Number(deviationThreshold),
        night_mode: Boolean(nightMode),
        consent_given: true,
        is_simulated: false,
      };
      await onStartJourney(payload);
      onClose();
    } catch (err) {
      setError(err?.message || "Could not start Safe Journey Guardian.");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <dialog
      ref={dialogRef}
      closedby="any"
      className="safora-dialog"
      aria-labelledby="journey-modal-title"
    >
      <div className="dialog-inner">
        <div className="dialog-header">
          <div>
            <h2 id="journey-modal-title">Start Safe Journey Guardian</h2>
            <p className="dialog-sub">
              Monitor your selected route with live GPS checks, contextual risk updates, check-ins, and SOS.
            </p>
          </div>
          <Button variant="ghost" size="icon" aria-label="Close journey setup" onClick={onClose}>
            <X size={17} />
          </Button>
        </div>

        {route && (
          <div className="jrn-summary-strip">
            <div>
              <strong>{route.street_observation?.label || route.route_id}</strong> ·{" "}
              {formatReadableDuration(route.duration_minutes)} · {Number(route.distance_km || 0).toFixed(1)} km
            </div>
            <div className="hint">
              {origin?.name || "Start"} → {destination?.name || "Destination"} · Score{" "}
              {route.safety_score != null ? `${Math.round(route.safety_score)}/100` : "limited data"}
            </div>
          </div>
        )}

        <form onSubmit={handleSubmit} className="report-form">
          <div className="jrn-two-col">
            <div className="field">
              <label htmlFor="jrn-contact-name" className="field-label">
                Trusted contact name (optional)
              </label>
              <input
                id="jrn-contact-name"
                type="text"
                maxLength={100}
                placeholder="e.g. Priya"
                value={contactName}
                onChange={(e) => setContactName(e.target.value)}
              />
            </div>

            <div className="field">
              <label htmlFor="jrn-contact-details" className="field-label">
                Contact email or phone (optional)
              </label>
              <input
                id="jrn-contact-details"
                type="text"
                maxLength={160}
                placeholder="+91 98765 43210 or name@example.com"
                value={contactDetails}
                onChange={(e) => setContactDetails(e.target.value)}
              />
              <span className="hint">
                Phone enables one-tap call &amp; SMS; email enables direct mail and server alerts when SMTP is set.
              </span>
            </div>
          </div>

          <div className="jrn-two-col">
            <div className="field">
              <label htmlFor="jrn-interval" className="field-label">
                Check-in interval
              </label>
              <select
                id="jrn-interval"
                className="form-select"
                value={intervalChoice}
                onChange={(e) => setIntervalChoice(e.target.value)}
              >
                <option value="5">Every 5 minutes</option>
                <option value="10">Every 10 minutes</option>
                <option value="15">Every 15 minutes</option>
                <option value="custom">Custom interval</option>
              </select>
            </div>

            {intervalChoice === "custom" ? (
              <div className="field">
                <label htmlFor="jrn-custom-interval" className="field-label">
                  Custom minutes (1–120)
                </label>
                <input
                  id="jrn-custom-interval"
                  type="number"
                  min={1}
                  max={120}
                  className="form-select"
                  value={customInterval}
                  onChange={(e) => setCustomInterval(e.target.value)}
                />
              </div>
            ) : (
              <div className="field">
                <label htmlFor="jrn-deviation" className="field-label">
                  Route deviation threshold ({deviationThreshold} m)
                </label>
                <input
                  id="jrn-deviation"
                  type="range"
                  min={30}
                  max={250}
                  step={10}
                  value={deviationThreshold}
                  onChange={(e) => setDeviationThreshold(Number(e.target.value))}
                />
              </div>
            )}
          </div>

          <div className="privacy-banner">
            <ShieldCheck size={16} aria-hidden="true" />
            <div>
              Browser GPS tracking only runs while this tab remains open and cannot guarantee background tracking
              when suspended or closed. Sharing links use unguessable, expiring, revocable tokens and expire automatically
              when your journey ends.
            </div>
          </div>

          <label className="consent-check">
            <input
              type="checkbox"
              checked={consentGiven}
              onChange={(e) => setConsentGiven(e.target.checked)}
              required
            />
            <span>
              I consent to sharing my active journey location with my configured trusted contact (if provided) and
              storing bounded location updates for this session.
            </span>
          </label>

          {routeTooLong && (
            <div className="form-error-banner" role="alert">
              {routeLimitMessage}
            </div>
          )}

          {error && !routeTooLong && <div className="form-error-banner" role="alert">{error}</div>}

          <div className="dialog-footer">
            <Button variant="secondary" onClick={onClose} disabled={submitting}>
              Cancel
            </Button>
            <Button type="submit" variant="primary" disabled={submitting || routeTooLong}>
              {submitting ? "Starting..." : "Start Safe Journey"}
            </Button>
          </div>
        </form>
      </div>
    </dialog>
  );
}

import React, { useState } from "react";
import { Phone, ShieldAlert } from "lucide-react";
import { Button, ConfirmDialog } from "./ui/Primitives";

const DELIVERY_LABELS = {
  webhook_delivered: "Alert webhook confirmed delivery to the configured endpoint.",
  in_app_only: "Alert recorded on the shared link. No external SMS/push provider is configured.",
  delivery_failed: "External alert delivery failed. Please call your contact or emergency services directly.",
  no_contacts_configured: "Alert recorded locally. No trusted contact was configured for this journey.",
  simulated_not_sent: "SIMULATED demo alert recorded. No real contact or service was notified.",
};

export default function JourneySOS({
  emergencyNumber = "112",
  lastSosResult = null,
  disabled = false,
  busy = false,
  onTriggerSOS,
}) {
  const [confirmOpen, setConfirmOpen] = useState(false);

  const handleConfirm = async () => {
    setConfirmOpen(false);
    await onTriggerSOS();
  };

  return (
    <section className="surface-card jrn-sos-card" aria-label="Emergency SOS controls">
      <div className="jrn-sos-copy">
        <h3 className="section-title-sm">Emergency SOS</h3>
        <p className="hint" style={{ margin: 0 }}>
          Requires confirmation before sending. Safora does not automatically contact police or emergency services.
        </p>
      </div>

      <div className="jrn-sos-actions">
        <Button
          variant="danger"
          size="lg"
          disabled={disabled || busy}
          onClick={() => setConfirmOpen(true)}
        >
          <ShieldAlert size={17} aria-hidden="true" />
          {busy ? "Sending SOS..." : "SOS Alert"}
        </Button>

        <a
          href={`tel:${emergencyNumber}`}
          className="btn btn-secondary btn-md"
        >
          <Phone size={15} aria-hidden="true" />
          Call {emergencyNumber}
        </a>
      </div>

      {lastSosResult && (
        <div
          className={`alert-banner ${lastSosResult.delivery_status === "delivery_failed" ? "warning" : "success"}`}
          role="alert"
        >
          <div>
            <strong>SOS recorded</strong> — {DELIVERY_LABELS[lastSosResult.delivery_status] || lastSosResult.delivery_status}
          </div>
        </div>
      )}

      <ConfirmDialog
        isOpen={confirmOpen}
        title="Trigger Emergency SOS?"
        description="This will record an SOS alert with your latest known location and timestamp, and attempt to notify your trusted contact if configured. It will NOT call police automatically."
        confirmLabel="Confirm SOS"
        cancelLabel="Cancel"
        variant="danger"
        busy={busy}
        onCancel={() => setConfirmOpen(false)}
        onConfirm={handleConfirm}
      />
    </section>
  );
}

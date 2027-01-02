import React, { useState } from "react";
import { Mail, MessageSquare, Phone, Share2, ShieldAlert } from "lucide-react";
import {
  buildJourneyMessage,
  buildMailtoHref,
  buildSmsHref,
  parseContactAction,
} from "../utils/contactLinks";
import { Button, ConfirmDialog } from "./ui/Primitives";

const DELIVERY_LABELS = {
  email_and_webhook_delivered: "Email and webhook alert delivery confirmed.",
  email_delivered: "Alert email sent to your trusted contact.",
  webhook_delivered: "Alert webhook confirmed delivery to the configured endpoint.",
  in_app_only: "Alert recorded on the shared link. No server email/webhook provider is set—use Call, SMS, or Email below to notify immediately.",
  delivery_failed: "Automatic alert delivery failed. Please call or message your contact or emergency services directly below.",
  no_contacts_configured: "Alert recorded locally. No trusted contact was configured for this journey.",
};

export default function JourneySOS({
  emergencyNumber = "112",
  contacts = [],
  shareUrl = "",
  latestLocation = null,
  originName = "Start",
  destinationName = "Destination",
  lastSosResult = null,
  disabled = false,
  busy = false,
  onTriggerSOS,
}) {
  const [confirmOpen, setConfirmOpen] = useState(false);

  const activeContact = contacts.find((c) => c.is_active) || null;
  const action = activeContact ? parseContactAction(activeContact.contact_details) : null;
  const urgentMsg = buildJourneyMessage({
    originName,
    destinationName,
    shareUrl,
    latestLocation,
    urgent: true,
  });

  const handleConfirm = async () => {
    setConfirmOpen(false);
    await onTriggerSOS();
  };

  const handleNativeShare = async () => {
    if (!navigator.share) return;
    try {
      await navigator.share({
        title: "Safora Emergency SOS",
        text: urgentMsg,
        url: shareUrl || undefined,
      });
    } catch {
      // User dismissed share sheet
    }
  };

  return (
    <section className="surface-card jrn-sos-card" aria-label="Emergency SOS controls">
      <div className="jrn-sos-copy">
        <h3 className="section-title-sm">Emergency SOS</h3>
        <p className="hint" style={{ margin: 0 }}>
          Requires confirmation before sending. Safora never auto-dials police or emergency services—use the call buttons below to dial directly.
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

        <a href={`tel:${emergencyNumber}`} className="btn btn-secondary btn-md">
          <Phone size={15} aria-hidden="true" />
          Call {emergencyNumber}
        </a>
      </div>

      {(activeContact || typeof navigator.share === "function") && (
        <div className="jrn-checkin-actions">
          {action?.type === "phone" && (
            <>
              <a href={action.telHref} className="btn btn-secondary btn-sm">
                <Phone size={13} aria-hidden="true" />
                Call {activeContact.contact_name}
              </a>
              <a href={buildSmsHref(action.phone, urgentMsg)} className="btn btn-secondary btn-sm">
                <MessageSquare size={13} aria-hidden="true" />
                SMS {activeContact.contact_name}
              </a>
            </>
          )}
          {action?.type === "email" && (
            <a
              href={buildMailtoHref(action.email, "Safora Emergency SOS", urgentMsg)}
              className="btn btn-secondary btn-sm"
            >
              <Mail size={13} aria-hidden="true" />
              Email {activeContact.contact_name}
            </a>
          )}
          {typeof navigator.share === "function" && (
            <Button variant="ghost" size="sm" onClick={handleNativeShare}>
              <Share2 size={13} aria-hidden="true" />
              Share alert
            </Button>
          )}
        </div>
      )}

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
        description="This will record an SOS alert with your latest known location and timestamp, and notify your trusted contact via any configured server channel. It will NOT auto-dial police—use Call 112 or Call Contact directly if you need immediate help."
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

const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

/**
 * Safely classify a trusted contact's details into a dialable phone number
 * or an email address so we only emit valid `tel:`, `sms:`, or `mailto:` links.
 */
export function parseContactAction(rawDetails) {
  const value = String(rawDetails || "").trim();
  if (!value) return { type: "unknown", value: "", telHref: null };
  if (EMAIL_RE.test(value)) {
    return { type: "email", value, email: value, telHref: null };
  }
  const hasPlus = value.startsWith("+");
  const digits = value.replace(/\D/g, "");
  if (digits.length >= 7 && digits.length <= 15) {
    const normalized = `${hasPlus ? "+" : ""}${digits}`;
    return {
      type: "phone",
      value,
      phone: normalized,
      telHref: `tel:${normalized}`,
    };
  }
  return { type: "unknown", value, telHref: null };
}

export function buildMapsLink(location) {
  if (!location || location.latitude == null || location.longitude == null) return "";
  return `https://maps.google.com/?q=${location.latitude},${location.longitude}`;
}

export function buildJourneyMessage({
  originName = "Start",
  destinationName = "Destination",
  shareUrl = "",
  latestLocation = null,
  urgent = false,
}) {
  const lines = [
    urgent
      ? `SOS: I may need help on my walk from ${originName} to ${destinationName}.`
      : `I'm walking from ${originName} to ${destinationName} using Safora Safe Journey Guardian.`,
  ];
  const mapUrl = buildMapsLink(latestLocation);
  if (mapUrl) {
    lines.push(`Current/last known location: ${mapUrl}`);
  }
  if (shareUrl) {
    lines.push(`Live tracking link: ${shareUrl}`);
  }
  return lines.join("\n");
}

export function buildSmsHref(phone, message) {
  return `sms:${encodeURIComponent(phone)}?body=${encodeURIComponent(message)}`;
}

export function buildMailtoHref(email, subject, body) {
  return `mailto:${encodeURIComponent(email)}?subject=${encodeURIComponent(subject)}&body=${encodeURIComponent(body)}`;
}

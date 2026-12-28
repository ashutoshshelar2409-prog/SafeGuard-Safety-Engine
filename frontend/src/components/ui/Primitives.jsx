import React, { useRef } from "react";
import {
  AlertCircle,
  AlertTriangle,
  CheckCircle2,
  HelpCircle,
  Loader2,
  RefreshCw,
  ShieldAlert,
  X,
} from "lucide-react";
import { getSafetyColorMeta } from "../../safetyColors";
import { useDialogModal } from "../../useDialogLightDismiss";

/**
 * Standardized button hierarchy: primary, secondary, ghost, danger.
 */
export function Button({
  variant = "secondary",
  size = "md",
  className = "",
  type = "button",
  children,
  ...props
}) {
  const classes = ["btn", `btn-${variant}`, `btn-${size}`, className].filter(Boolean).join(" ");
  return (
    <button type={type} className={classes} {...props}>
      {children}
    </button>
  );
}

/**
 * Accessible status badge that always pairs color with an icon and calm label.
 */
export function RiskBadge({ score, dataCoverage = "supported", theme = "light", showScore = false }) {
  const meta = getSafetyColorMeta(score, dataCoverage, theme);
  const Icon =
    meta.tier === "high"
      ? CheckCircle2
      : meta.tier === "moderate"
        ? AlertTriangle
        : meta.tier === "caution"
          ? ShieldAlert
          : HelpCircle;

  return (
    <span
      className={`risk-badge risk-${meta.tier}`}
      style={{
        color: meta.color,
        backgroundColor: meta.bg,
        borderColor: meta.border,
      }}
    >
      <Icon size={13} strokeWidth={2.2} aria-hidden="true" />
      <span>
        {showScore && dataCoverage !== "sparse" && Number.isFinite(Number(score))
          ? `${Math.round(Number(score))}/100 · ${meta.label}`
          : meta.label}
      </span>
    </span>
  );
}

/**
 * Scannable numeric score readout paired with its semantic label.
 */
export function SafetyScore({ score, dataCoverage = "supported", theme = "light" }) {
  const meta = getSafetyColorMeta(score, dataCoverage, theme);
  const isSparse = dataCoverage === "sparse" || !Number.isFinite(Number(score));
  const rounded = isSparse ? "—" : Math.round(Number(score));

  return (
    <div
      className="safety-score-box"
      style={{
        borderColor: meta.border,
        backgroundColor: meta.bg,
      }}
      aria-label={isSparse ? "Limited safety data" : `Contextual safety score ${rounded} out of 100, ${meta.label}`}
    >
      <span className="safety-score-num" style={{ color: meta.color }}>
        {rounded}
      </span>
      <span className="safety-score-denom">{isSparse ? "no est." : "/ 100"}</span>
    </div>
  );
}

export function EmptyState({ icon: Icon = HelpCircle, title, description, action }) {
  return (
    <div className="state-box" role="status">
      <div className="state-icon" aria-hidden="true">
        <Icon size={22} />
      </div>
      <h3 className="state-title">{title}</h3>
      {description && <p className="state-desc">{description}</p>}
      {action && <div className="state-action">{action}</div>}
    </div>
  );
}

export function LoadingState({ label = "Loading..." }) {
  return (
    <div className="state-box" role="status" aria-live="polite">
      <Loader2 size={22} className="spin" style={{ color: "var(--brand)" }} aria-hidden="true" />
      <p className="state-desc">{label}</p>
    </div>
  );
}

export function ErrorState({ title = "Something went wrong", message, onRetry }) {
  return (
    <div className="state-box state-error" role="alert">
      <div className="state-icon error" aria-hidden="true">
        <AlertCircle size={22} />
      </div>
      <h3 className="state-title">{title}</h3>
      {message && <p className="state-desc">{message}</p>}
      {onRetry && (
        <div className="state-action">
          <Button variant="secondary" size="sm" onClick={onRetry}>
            <RefreshCw size={14} aria-hidden="true" />
            Try again
          </Button>
        </div>
      )}
    </div>
  );
}

/**
 * Accessible native <dialog> confirmation prompt for destructive/irreversible actions.
 */
export function ConfirmDialog({
  isOpen,
  title,
  description,
  confirmLabel = "Confirm",
  cancelLabel = "Cancel",
  variant = "danger",
  busy = false,
  onConfirm,
  onCancel,
}) {
  const dialogRef = useRef(null);
  useDialogModal(dialogRef, isOpen, onCancel);

  return (
    <dialog
      ref={dialogRef}
      closedby="any"
      className="safora-dialog safora-dialog-sm"
      aria-labelledby="confirm-dialog-title"
    >
      <div className="dialog-inner">
        <div className="dialog-header">
          <h2 id="confirm-dialog-title">{title}</h2>
          <Button variant="ghost" size="icon" aria-label="Close confirmation" onClick={onCancel} disabled={busy}>
            <X size={16} />
          </Button>
        </div>
        <p className="dialog-sub">{description}</p>
        <div className="dialog-footer">
          <Button variant="secondary" onClick={onCancel} disabled={busy}>
            {cancelLabel}
          </Button>
          <Button variant={variant} onClick={onConfirm} disabled={busy}>
            {busy ? "Working..." : confirmLabel}
          </Button>
        </div>
      </div>
    </dialog>
  );
}

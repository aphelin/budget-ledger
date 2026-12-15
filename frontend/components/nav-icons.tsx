import type { ReactElement } from "react";

export type NavIconProps = {
  size?: number;
  className?: string;
};

/**
 * Architectural asymmetric bento grid — tall hero tile + two stacked tiles.
 */
export function OverviewNavIcon({ size = 19, className }: NavIconProps): ReactElement {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 20 20"
      fill="none"
      className={className}
      aria-hidden="true"
    >
      <rect
        x="2.75"
        y="2.75"
        width="6.5"
        height="14.5"
        rx="2"
        fill="currentColor"
        fillOpacity="0.18"
        stroke="currentColor"
        strokeWidth="1.6"
        strokeLinejoin="round"
      />
      <rect
        x="11.25"
        y="2.75"
        width="6"
        height="6.25"
        rx="1.85"
        stroke="currentColor"
        strokeWidth="1.6"
        strokeLinejoin="round"
      />
      <rect
        x="11.25"
        y="11"
        width="6"
        height="6.25"
        rx="1.85"
        fill="currentColor"
        fillOpacity="0.14"
        stroke="currentColor"
        strokeWidth="1.6"
        strokeLinejoin="round"
      />
    </svg>
  );
}

/**
 * Precision sculpted radial ring gauge with active arc and duotone wedge.
 */
export function BudgetsNavIcon({ size = 19, className }: NavIconProps): ReactElement {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 20 20"
      fill="none"
      className={className}
      aria-hidden="true"
    >
      <circle
        cx="10"
        cy="10"
        r="6.75"
        stroke="currentColor"
        strokeOpacity="0.3"
        strokeWidth="1.6"
      />
      <path
        d="M10 10V3.25A6.75 6.75 0 0 1 16.52 8.24L10 10Z"
        fill="currentColor"
        fillOpacity="0.18"
      />
      <path
        d="M10 3.25A6.75 6.75 0 1 1 3.76 12.6"
        stroke="currentColor"
        strokeWidth="1.6"
        strokeLinecap="round"
      />
      <path
        d="M10 3.25V10L15.6 8.5"
        stroke="currentColor"
        strokeWidth="1.6"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
      <circle cx="10" cy="10" r="1.35" fill="currentColor" />
    </svg>
  );
}

/**
 * Architectural aligned bidirectional cash-flow ledger bars with duotone track accent.
 */
export function TransactionsNavIcon({ size = 19, className }: NavIconProps): ReactElement {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 20 20"
      fill="none"
      className={className}
      aria-hidden="true"
    >
      <rect
        x="2.75"
        y="4.25"
        width="10.5"
        height="4"
        rx="2"
        fill="currentColor"
        fillOpacity="0.16"
      />
      <path
        d="M3.25 6.25H16.25"
        stroke="currentColor"
        strokeWidth="1.6"
        strokeLinecap="round"
      />
      <path
        d="M13.5 3.6L16.4 6.25L13.5 8.9"
        stroke="currentColor"
        strokeWidth="1.6"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
      <rect
        x="6.75"
        y="11.75"
        width="10.5"
        height="4"
        rx="2"
        fill="currentColor"
        fillOpacity="0.14"
      />
      <path
        d="M16.75 13.75H3.75"
        stroke="currentColor"
        strokeWidth="1.6"
        strokeLinecap="round"
      />
      <path
        d="M6.5 11.1L3.6 13.75L6.5 16.4"
        stroke="currentColor"
        strokeWidth="1.6"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}

/**
 * Folded archival receipt/vault folio with creased corner, ledger rules, and duotone body tint.
 */
export function DocumentsNavIcon({ size = 19, className }: NavIconProps): ReactElement {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 20 20"
      fill="none"
      className={className}
      aria-hidden="true"
    >
      <path
        d="M5.5 2.75H11.6L15.75 6.9V15.75A1.5 1.5 0 0 1 14.25 17.25H5.5A1.5 1.5 0 0 1 4 15.75V4.25A1.5 1.5 0 0 1 5.5 2.75Z"
        fill="currentColor"
        fillOpacity="0.14"
        stroke="currentColor"
        strokeWidth="1.6"
        strokeLinejoin="round"
      />
      <path
        d="M11.5 2.75V6.1A1 1 0 0 0 12.5 7.1H15.75"
        stroke="currentColor"
        strokeWidth="1.6"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
      <path
        d="M7 10.6H12.75M7 13.6H10.5"
        stroke="currentColor"
        strokeWidth="1.6"
        strokeLinecap="round"
      />
    </svg>
  );
}

/**
 * Clean dual-track architectural fader sliders with duotone control knobs.
 */
export function SettingsNavIcon({ size = 19, className }: NavIconProps): ReactElement {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 20 20"
      fill="none"
      className={className}
      aria-hidden="true"
    >
      <path
        d="M3.5 6.5H5.7M10.3 6.5H16.5"
        stroke="currentColor"
        strokeWidth="1.6"
        strokeLinecap="round"
      />
      <circle
        cx="8"
        cy="6.5"
        r="2.3"
        fill="currentColor"
        fillOpacity="0.18"
        stroke="currentColor"
        strokeWidth="1.6"
      />
      <path
        d="M3.5 13.5H9.7M14.3 13.5H16.5"
        stroke="currentColor"
        strokeWidth="1.6"
        strokeLinecap="round"
      />
      <circle
        cx="12"
        cy="13.5"
        r="2.3"
        fill="currentColor"
        fillOpacity="0.18"
        stroke="currentColor"
        strokeWidth="1.6"
      />
    </svg>
  );
}

/**
 * Sculpted 4-point botanical star prism with delicate inner diamond duotone facet.
 */
export function CopilotNavIcon({ size = 19, className }: NavIconProps): ReactElement {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 20 20"
      fill="none"
      className={className}
      aria-hidden="true"
    >
      <path
        d="M10 2.4C10.85 6.35 13.65 9.15 17.6 10C13.65 10.85 10.85 13.65 10 17.6C9.15 13.65 6.35 10.85 2.4 10C6.35 9.15 9.15 6.35 10 2.4Z"
        fill="currentColor"
        fillOpacity="0.15"
        stroke="currentColor"
        strokeWidth="1.6"
        strokeLinejoin="round"
      />
      <path
        d="M10 6.75L13.25 10L10 13.25L6.75 10L10 6.75Z"
        fill="currentColor"
        fillOpacity="0.22"
      />
      <circle cx="15.75" cy="4.25" r="1.05" fill="currentColor" />
    </svg>
  );
}

/**
 * Clean bidirectional horizontal FX swap arrows.
 */
export function CurrencyFxIcon({ size = 18, className }: NavIconProps): ReactElement {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 20 20"
      fill="none"
      className={className}
      aria-hidden="true"
    >
      <path
        d="M4 6.5H16M13 3.75L16 6.5L13 9.25"
        stroke="currentColor"
        strokeWidth="1.65"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
      <path
        d="M16 13.5H4M7 10.75L4 13.5L7 16.25"
        stroke="currentColor"
        strokeWidth="1.65"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}

/**
 * Architectural calendar trigger icon with duotone header bar and precision date dots.
 */
export function CalendarTriggerIcon({ size = 15, className }: NavIconProps): ReactElement {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 20 20"
      fill="none"
      className={className}
      aria-hidden="true"
    >
      <path
        d="M3 6.5A2.25 2.25 0 0 1 5.25 4.25H14.75A2.25 2.25 0 0 1 17 6.5V8.25H3V6.5Z"
        fill="currentColor"
        fillOpacity="0.18"
      />
      <rect
        x="3"
        y="4.25"
        width="14"
        height="13"
        rx="2.25"
        stroke="currentColor"
        strokeWidth="1.6"
        strokeLinejoin="round"
      />
      <path
        d="M3 8.25H17M6.75 2.5V5M13.25 2.5V5"
        stroke="currentColor"
        strokeWidth="1.6"
        strokeLinecap="round"
      />
      <circle cx="6.75" cy="11.5" r="1.05" fill="currentColor" />
      <circle cx="10" cy="11.5" r="1.05" fill="currentColor" fillOpacity="0.65" />
      <circle cx="13.25" cy="11.5" r="1.05" fill="currentColor" fillOpacity="0.65" />
      <circle cx="6.75" cy="14.5" r="1.05" fill="currentColor" fillOpacity="0.65" />
      <circle cx="10" cy="14.5" r="1.05" fill="currentColor" />
    </svg>
  );
}

/**
 * Clean geometric checkmark-in-circle SVG.
 */
export function CheckCircleIcon({ size = 16, className }: NavIconProps): ReactElement {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 20 20"
      fill="none"
      className={className}
      aria-hidden="true"
    >
      <circle
        cx="10"
        cy="10"
        r="7.25"
        fill="currentColor"
        fillOpacity="0.16"
        stroke="currentColor"
        strokeWidth="1.6"
      />
      <path
        d="M6.85 10.2L9.05 12.4L13.45 7.75"
        stroke="currentColor"
        strokeWidth="1.6"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}

/**
 * Sculpted circular dual-arc recurring cycle emblem with directional arrows and subtle duotone core.
 */
export function SubscriptionNavIcon({ size = 19, className }: NavIconProps): ReactElement {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 20 20"
      fill="none"
      className={className}
      aria-hidden="true"
    >
      <circle
        cx="10"
        cy="10"
        r="3.2"
        fill="currentColor"
        fillOpacity="0.18"
      />
      <path
        d="M15.4 7.6A6.2 6.2 0 0 0 4.65 7.45"
        stroke="currentColor"
        strokeWidth="1.6"
        strokeLinecap="round"
      />
      <path
        d="M13.25 7.75H15.85V5.15"
        stroke="currentColor"
        strokeWidth="1.6"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
      <path
        d="M4.6 12.4A6.2 6.2 0 0 0 15.35 12.55"
        stroke="currentColor"
        strokeWidth="1.6"
        strokeLinecap="round"
      />
      <path
        d="M6.75 12.25H4.15V14.85"
        stroke="currentColor"
        strokeWidth="1.6"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
      <circle cx="10" cy="10" r="1.25" fill="currentColor" />
    </svg>
  );
}

/**
 * Crisp architectural stylus/edit icon.
 */
export function EditPencilIcon({ size = 16, className }: NavIconProps): ReactElement {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 20 20"
      fill="none"
      className={className}
      aria-hidden="true"
    >
      <path
        d="M13.15 3.65a1.85 1.85 0 0 1 2.62 2.62L7.7 14.35L4 15.35L5 11.65L13.15 3.65Z"
        fill="currentColor"
        fillOpacity="0.16"
        stroke="currentColor"
        strokeWidth="1.6"
        strokeLinejoin="round"
      />
      <path
        d="M11.35 5.45L13.95 8.05M11.4 16.5H16.5"
        stroke="currentColor"
        strokeWidth="1.6"
        strokeLinecap="round"
      />
    </svg>
  );
}

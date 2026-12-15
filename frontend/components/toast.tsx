"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type CSSProperties,
  type ReactNode,
} from "react";

export type ToastTone = "success" | "danger" | "warning" | "info";

export type ToastAction = {
  label: string;
  onClick: () => void;
};

export type ToastOptions = {
  title: string;
  description?: string;
  tone?: ToastTone;
  durationMs?: number;
  action?: ToastAction;
};

type ToastItem = {
  id: string;
  title: string;
  description?: string;
  tone: ToastTone;
  durationMs: number;
  action?: ToastAction;
  closing: boolean;
};

type ToastContextValue = {
  toast: (options: ToastOptions) => string;
  dismiss: (id: string) => void;
  clearAll: () => void;
};

const MAX_TOASTS = 3;
const EXIT_MS = 180;

const DEFAULT_DURATION: Record<ToastTone, number> = {
  success: 3400,
  info: 3400,
  warning: 4600,
  danger: 4200,
};

const NOOP_CONTEXT: ToastContextValue = {
  toast: () => "",
  dismiss: () => {},
  clearAll: () => {},
};

const ToastContext = createContext<ToastContextValue>(NOOP_CONTEXT);

export function useToast(): ToastContextValue {
  return useContext(ToastContext);
}

function ToastToneIcon({ tone }: { tone: ToastTone }) {
  if (tone === "success") {
    return (
      <svg width="16" height="16" viewBox="0 0 20 20" fill="none" aria-hidden="true">
        <circle
          cx="10"
          cy="10"
          r="7.25"
          fill="currentColor"
          fillOpacity="0.18"
          stroke="currentColor"
          strokeWidth="1.6"
        />
        <path
          d="M6.9 10.2L9.05 12.35L13.35 7.85"
          stroke="currentColor"
          strokeWidth="1.75"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
      </svg>
    );
  }

  if (tone === "danger") {
    return (
      <svg width="16" height="16" viewBox="0 0 20 20" fill="none" aria-hidden="true">
        <path
          d="M4.5 6.2H15.5M8 6.2V4.7A1.2 1.2 0 0 1 9.2 3.5h1.6A1.2 1.2 0 0 1 12 4.7v1.5M6.1 6.2l.65 9.1a1.5 1.5 0 0 0 1.5 1.4h3.5a1.5 1.5 0 0 0 1.5-1.4l.65-9.1"
          fill="currentColor"
          fillOpacity="0.16"
          stroke="currentColor"
          strokeWidth="1.55"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
      </svg>
    );
  }

  if (tone === "warning") {
    return (
      <svg width="16" height="16" viewBox="0 0 20 20" fill="none" aria-hidden="true">
        <path
          d="M9.12 3.85a1 1 0 0 1 1.76 0l6.2 11.4A1 1 0 0 1 16.2 16.7H3.8a1 1 0 0 1-.88-1.45l6.2-11.4Z"
          fill="currentColor"
          fillOpacity="0.16"
          stroke="currentColor"
          strokeWidth="1.55"
          strokeLinejoin="round"
        />
        <path
          d="M10 8v3.4"
          stroke="currentColor"
          strokeWidth="1.65"
          strokeLinecap="round"
        />
        <circle cx="10" cy="13.85" r="0.9" fill="currentColor" />
      </svg>
    );
  }

  return (
    <svg width="16" height="16" viewBox="0 0 20 20" fill="none" aria-hidden="true">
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
        d="M10 9.4V13.6"
        stroke="currentColor"
        strokeWidth="1.65"
        strokeLinecap="round"
      />
      <circle cx="10" cy="6.65" r="0.95" fill="currentColor" />
    </svg>
  );
}

function ToastCard({
  item,
  onDismiss,
}: {
  item: ToastItem;
  onDismiss: (id: string) => void;
}) {
  const [paused, setPaused] = useState(false);
  const remainingRef = useRef(item.durationMs);
  const startedAtRef = useRef<number | null>(null);

  useEffect(() => {
    if (item.closing || paused) return;

    startedAtRef.current = Date.now();
    const timer = window.setTimeout(() => {
      onDismiss(item.id);
    }, Math.max(120, remainingRef.current));

    return () => {
      window.clearTimeout(timer);
      if (startedAtRef.current !== null) {
        remainingRef.current = Math.max(
          0,
          remainingRef.current - (Date.now() - startedAtRef.current),
        );
        startedAtRef.current = null;
      }
    };
  }, [item.id, item.closing, paused, onDismiss]);

  return (
    <div
      className={
        "bl-toast is-" +
        item.tone +
        (item.closing ? " is-closing" : "") +
        (paused ? " is-paused" : "")
      }
      role={item.tone === "warning" || item.tone === "danger" ? "alert" : "status"}
      onMouseEnter={() => setPaused(true)}
      onMouseLeave={() => setPaused(false)}
      onFocus={() => setPaused(true)}
      onBlur={() => setPaused(false)}
      style={{ "--toast-duration": `${item.durationMs}ms` } as CSSProperties}
    >
      <span className={"bl-toast-icon is-" + item.tone} aria-hidden="true">
        <ToastToneIcon tone={item.tone} />
      </span>

      <div className="bl-toast-copy">
        <span className="bl-toast-title">{item.title}</span>
        {item.description && (
          <span className="bl-toast-desc">{item.description}</span>
        )}
      </div>

      {item.action && (
        <button
          type="button"
          className="bl-toast-action"
          onClick={() => {
            item.action?.onClick();
            onDismiss(item.id);
          }}
        >
          {item.action.label}
        </button>
      )}

      <button
        type="button"
        className="bl-toast-close"
        aria-label="Dismiss notification"
        onClick={() => onDismiss(item.id)}
      >
        <svg width="13" height="13" viewBox="0 0 16 16" fill="none" aria-hidden="true">
          <path
            d="M4.25 4.25L11.75 11.75M11.75 4.25L4.25 11.75"
            stroke="currentColor"
            strokeWidth="1.7"
            strokeLinecap="round"
          />
        </svg>
      </button>

      <span className="bl-toast-progress" aria-hidden="true" />
    </div>
  );
}

export function ToastProvider({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<ToastItem[]>([]);
  const exitTimersRef = useRef<Map<string, number>>(new Map());

  const removeNow = useCallback((id: string) => {
    const existing = exitTimersRef.current.get(id);
    if (existing !== undefined) {
      window.clearTimeout(existing);
      exitTimersRef.current.delete(id);
    }
    setToasts((prev) => prev.filter((t) => t.id !== id));
  }, []);

  const dismiss = useCallback(
    (id: string) => {
      setToasts((prev) => {
        const target = prev.find((t) => t.id === id);
        if (!target || target.closing) return prev;
        return prev.map((t) => (t.id === id ? { ...t, closing: true } : t));
      });
      if (!exitTimersRef.current.has(id)) {
        const timer = window.setTimeout(() => removeNow(id), EXIT_MS);
        exitTimersRef.current.set(id, timer);
      }
    },
    [removeNow],
  );

  const clearAll = useCallback(() => {
    for (const timer of exitTimersRef.current.values()) {
      window.clearTimeout(timer);
    }
    exitTimersRef.current.clear();
    setToasts([]);
  }, []);

  const toast = useCallback(
    (options: ToastOptions): string => {
      const tone: ToastTone = options.tone ?? "success";
      const durationMs = options.durationMs ?? DEFAULT_DURATION[tone];
      const id =
        "t-" + Date.now().toString(36) + "-" + Math.random().toString(36).slice(2, 6);

      const next: ToastItem = {
        id,
        title: options.title,
        description: options.description,
        tone,
        durationMs,
        action: options.action,
        closing: false,
      };

      setToasts((prev) => {
        const active = prev.filter((item) => !item.closing);
        if (active.length >= MAX_TOASTS) {
          const overflow = active.slice(0, active.length - MAX_TOASTS + 1);
          for (const drop of overflow) {
            const existing = exitTimersRef.current.get(drop.id);
            if (existing !== undefined) {
              window.clearTimeout(existing);
              exitTimersRef.current.delete(drop.id);
            }
          }
          const dropIds = new Set(overflow.map((o) => o.id));
          return [...prev.filter((item) => !dropIds.has(item.id)), next];
        }
        return [...prev, next];
      });

      return id;
    },
    [],
  );

  useEffect(() => {
    const timers = exitTimersRef.current;
    return () => {
      for (const timer of timers.values()) {
        window.clearTimeout(timer);
      }
      timers.clear();
    };
  }, []);

  const value = useMemo<ToastContextValue>(
    () => ({ toast, dismiss, clearAll }),
    [toast, dismiss, clearAll],
  );

  return (
    <ToastContext.Provider value={value}>
      {children}
      {toasts.length > 0 && (
        <div
          className="bl-toast-viewport"
          aria-live="polite"
          aria-relevant="additions text"
          aria-label="Notifications"
        >
          {toasts.map((item) => (
            <ToastCard key={item.id} item={item} onDismiss={dismiss} />
          ))}
        </div>
      )}
    </ToastContext.Provider>
  );
}

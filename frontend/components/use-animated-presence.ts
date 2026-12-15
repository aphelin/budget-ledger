"use client";

import { useEffect, useRef, useState } from "react";

export type PresenceState = "entering" | "open" | "closing";

function prefersReducedMotion(): boolean {
  if (typeof window === "undefined" || typeof window.matchMedia !== "function") {
    return false;
  }
  return window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

export function useAnimatedPresence(
  open: boolean,
  exitMs = 170,
): { mounted: boolean; state: PresenceState } {
  const [mounted, setMounted] = useState<boolean>(open);
  const [state, setState] = useState<PresenceState>(open ? "open" : "entering");

  const mountedRef = useRef<boolean>(open);
  const stateRef = useRef<PresenceState>(open ? "open" : "entering");

  useEffect(() => {
    let raf1 = 0;
    let raf2 = 0;
    let timer: ReturnType<typeof setTimeout> | null = null;

    const reduced = prefersReducedMotion();

    if (open) {
      if (reduced) {
        mountedRef.current = true;
        stateRef.current = "open";
        setMounted(true);
        setState("open");
        return;
      }

      if (!mountedRef.current) {
        mountedRef.current = true;
        stateRef.current = "entering";
        setMounted(true);
        setState("entering");

        raf1 = window.requestAnimationFrame(() => {
          raf2 = window.requestAnimationFrame(() => {
            stateRef.current = "open";
            setState("open");
          });
        });
      } else if (stateRef.current !== "open") {
        raf1 = window.requestAnimationFrame(() => {
          stateRef.current = "open";
          setState("open");
        });
      }
    } else if (mountedRef.current) {
      if (reduced || exitMs <= 0) {
        mountedRef.current = false;
        stateRef.current = "entering";
        setMounted(false);
        setState("entering");
        return;
      }

      stateRef.current = "closing";
      setState("closing");
      timer = setTimeout(() => {
        mountedRef.current = false;
        stateRef.current = "entering";
        setMounted(false);
      }, exitMs);
    }

    return () => {
      if (raf1) window.cancelAnimationFrame(raf1);
      if (raf2) window.cancelAnimationFrame(raf2);
      if (timer !== null) clearTimeout(timer);
    };
  }, [open, exitMs]);

  return { mounted, state };
}

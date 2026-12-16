"use client";

import { useEffect, useMemo, useRef } from "react";

export type SessionGuard = {
  /** Changes when the workspace unmounts; compare it after an await. */
  generation: () => number;
  /** An AbortController that abortAll() and unmounting abort. */
  track: () => AbortController;
  release: (controller: AbortController) => void;
  abortAll: () => void;
};

/**
 * Dashboard remounts the workspace for each account, so a request still in flight for the
 * previous account must neither land nor keep its controls busy.
 */
export function useSessionGuard(): SessionGuard {
  const generationRef = useRef(0);
  const controllersRef = useRef(new Set<AbortController>());

  const guard = useMemo<SessionGuard>(
    () => ({
      generation: () => generationRef.current,
      track: () => {
        const controller = new AbortController();
        controllersRef.current.add(controller);
        return controller;
      },
      release: (controller) => {
        controllersRef.current.delete(controller);
      },
      abortAll: () => {
        for (const controller of controllersRef.current) controller.abort();
        controllersRef.current.clear();
      },
    }),
    [],
  );

  useEffect(
    () => () => {
      generationRef.current += 1;
      guard.abortAll();
    },
    [guard],
  );
  return guard;
}

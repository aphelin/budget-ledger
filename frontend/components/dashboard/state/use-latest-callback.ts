"use client";

import { useCallback, useLayoutEffect, useRef } from "react";

/**
 * A handler with a stable identity that always runs the latest render's code, so context values
 * that hold handlers only change when the state they expose changes.
 */
export function useLatestCallback<Args extends unknown[], Result>(
  handler: (...args: Args) => Result,
): (...args: Args) => Result {
  const latest = useRef(handler);
  useLayoutEffect(() => {
    latest.current = handler;
  });
  return useCallback((...args: Args) => latest.current(...args), []);
}

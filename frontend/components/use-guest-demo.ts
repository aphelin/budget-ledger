"use client";

import { useRef, useState } from "react";

import { authApi, errorMessage, getErrorStatus, type AuthStatus } from "@/lib/ledger";
import { useToast, type ToastOptions } from "./toast";

export function guestDemoFailureToast(error: unknown, title: string): ToastOptions {
  return {
    tone: "warning",
    title: getErrorStatus(error) === 429 ? "Rate limit reached" : title,
    description: errorMessage(error),
  };
}

export function useGuestDemo(
  onReady: (status: AuthStatus) => void,
  failureTitle = "Guest Demo unavailable",
) {
  const { toast } = useToast();
  const [busy, setBusy] = useState(false);
  const busyRef = useRef(false);

  async function start() {
    if (busyRef.current) return;
    busyRef.current = true;
    setBusy(true);
    try {
      onReady(await authApi.guest());
    } catch (error) {
      toast(guestDemoFailureToast(error, failureTitle));
    } finally {
      busyRef.current = false;
      setBusy(false);
    }
  }

  return { busy, start };
}

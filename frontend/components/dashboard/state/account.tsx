"use client";

import { useMemo, useState, type ReactNode } from "react";

import { authApi, errorMessage, type AuthStatus, type AuthUser } from "@/lib/ledger";
import { useToast } from "../../toast";
import { useGuestDemo } from "../../use-guest-demo";
import { createWorkspaceContext } from "./context";
import { useWorkspaceSync } from "./sync";
import { useLatestCallback } from "./use-latest-callback";

export type AccountState = {
  authUser: AuthUser | null;
  authBusy: boolean;
  onOpenAuth?: (mode: "login" | "signup") => void;
  switchToDemo: () => void;
  logout: () => void;
};

const [AccountContext, useAccount] = createWorkspaceContext<AccountState>("Account");
export { useAccount };

export type AccountProviderProps = {
  authUser: AuthUser | null;
  onAuthChange?: (status: AuthStatus) => void;
  onOpenAuth?: (mode: "login" | "signup") => void;
  onOpenLanding?: () => void;
  children: ReactNode;
};

export function AccountProvider({
  authUser,
  onAuthChange,
  onOpenAuth,
  onOpenLanding,
  children,
}: AccountProviderProps) {
  const { toast } = useToast();
  const { refreshAll } = useWorkspaceSync();
  const [logoutBusy, setLogoutBusy] = useState(false);

  const guestDemo = useGuestDemo((nextStatus) => {
    const sameUser = (nextStatus.user?.id ?? null) === (authUser?.id ?? null);
    onAuthChange?.(nextStatus);
    if (sameUser || !onAuthChange) refreshAll();
    toast({
      tone: "info",
      title: "Guest Demo ready",
      description: "Switched to the 2026 sample workspace.",
    });
  }, "Could not switch workspace");
  const authBusy = logoutBusy || guestDemo.busy;

  const logout = useLatestCallback(async () => {
    if (authBusy) return;
    setLogoutBusy(true);
    try {
      await authApi.logout();
      toast({ tone: "info", title: "Signed out", description: "Returned to the welcome screen." });
      onAuthChange?.({ authenticated: false, auto_demo: false, user: null });
      onOpenLanding?.();
    } catch (error) {
      toast({ tone: "warning", title: "Sign out failed", description: errorMessage(error) });
    } finally {
      setLogoutBusy(false);
    }
  });

  const switchToDemo = useLatestCallback(() => {
    if (!authBusy) void guestDemo.start();
  });

  const value = useMemo<AccountState>(
    () => ({ authUser, authBusy, onOpenAuth, switchToDemo, logout: () => void logout() }),
    [authUser, authBusy, onOpenAuth, switchToDemo, logout],
  );
  return <AccountContext value={value}>{children}</AccountContext>;
}

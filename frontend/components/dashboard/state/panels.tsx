"use client";

import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type Dispatch,
  type ReactNode,
  type RefObject,
  type SetStateAction,
} from "react";

import { documentFileInfo } from "@/lib/ledger";
import { useAnimatedPresence, type PresenceState } from "../../use-animated-presence";
import { inspectorTarget } from "../inspector-target";
import type { InspectorOpenOptions, InspectorTarget, WorkspaceLayout } from "../types";
import { createWorkspaceContext } from "./context";
import { useDocuments } from "./documents";
import { useLatestCallback } from "./use-latest-callback";
import { useWorkspaceRoute } from "./route";

type Presence = { mounted: boolean; state: PresenceState };
type Toggle = Dispatch<SetStateAction<boolean>>;

export type PanelsState = {
  sidebarCollapsed: boolean;
  setSidebarCollapsed: Toggle;
  copilotMinimized: boolean;
  setCopilotMinimized: Toggle;
  analyticsCollapsed: boolean;
  setAnalyticsCollapsed: Toggle;
  uploadCollapsed: boolean;
  setUploadCollapsed: Toggle;
  entrySort: WorkspaceLayout["entrySort"];
  setEntrySort: (next: WorkspaceLayout["entrySort"]) => void;
  isCompactViewport: boolean;
  fxPopoverOpen: boolean;
  setFxPopoverOpen: Toggle;
  fxPopoverAlign: "left" | "right";
  fxPopoverPresence: Presence;
  fxPopoverRef: RefObject<HTMLDivElement | null>;
  fxTriggerBtnRef: RefObject<HTMLButtonElement | null>;
  mobileAccountOpen: boolean;
  setMobileAccountOpen: Toggle;
  mobileAccountPresence: Presence;
  mobileAccountRef: RefObject<HTMLDivElement | null>;
  manualDrawerOpen: boolean;
  setManualDrawerOpen: Toggle;
  inspectorTarget: InspectorTarget | null;
  setInspectorTarget: Dispatch<SetStateAction<InspectorTarget | null>>;
  openInspector: (documentId: string, opts?: InspectorOpenOptions) => void;
  /** Closes every drawer and popover and opens the Settings view. */
  openSettings: () => void;
};

const [PanelsContext, usePanels] = createWorkspaceContext<PanelsState>("Panels");
export { usePanels };

type LayoutKey = "sidebarCollapsed" | "copilotMinimized" | "analyticsCollapsed" | "uploadCollapsed";

export type PanelsProviderProps = {
  layout: WorkspaceLayout;
  onLayoutChange: Dispatch<SetStateAction<WorkspaceLayout>>;
  children: ReactNode;
};

export function PanelsProvider({ layout, onLayoutChange, children }: PanelsProviderProps) {
  const { navigate } = useWorkspaceRoute();
  const { documents } = useDocuments();

  // The layout lives above the per-account remount, so switching account keeps it.
  const layoutToggles = useMemo(() => {
    const toggle =
      (key: LayoutKey): Toggle =>
      (next) =>
        onLayoutChange((prev) => ({
          ...prev,
          [key]: typeof next === "function" ? next(prev[key]) : next,
        }));
    return {
      setSidebarCollapsed: toggle("sidebarCollapsed"),
      setCopilotMinimized: toggle("copilotMinimized"),
      setAnalyticsCollapsed: toggle("analyticsCollapsed"),
      setUploadCollapsed: toggle("uploadCollapsed"),
      setEntrySort: (entrySort: WorkspaceLayout["entrySort"]) =>
        onLayoutChange((prev) => ({ ...prev, entrySort })),
    };
  }, [onLayoutChange]);

  const [isCompactViewport, setIsCompactViewport] = useState(false);
  const [fxPopoverOpen, setFxPopoverOpen] = useState(false);
  const [fxPopoverAlign, setFxPopoverAlign] = useState<"left" | "right">("left");
  const [mobileAccountOpen, setMobileAccountOpen] = useState(false);
  const [manualDrawerOpen, setManualDrawerOpen] = useState(false);
  const [inspectorTargetState, setInspectorTarget] = useState<InspectorTarget | null>(null);
  const fxPopoverPresence = useAnimatedPresence(fxPopoverOpen, 165);
  const mobileAccountPresence = useAnimatedPresence(mobileAccountOpen, 165);
  const fxPopoverRef = useRef<HTMLDivElement | null>(null);
  const fxTriggerBtnRef = useRef<HTMLButtonElement | null>(null);
  const mobileAccountRef = useRef<HTMLDivElement | null>(null);
  const inspectorRequestRef = useRef(0);

  useEffect(() => {
    if (typeof window.matchMedia !== "function") return;
    const mq = window.matchMedia("(max-width: 1024px)");
    const sync = () => {
      setIsCompactViewport(mq.matches);
      if (!mq.matches) setMobileAccountOpen(false);
    };
    sync();
    mq.addEventListener("change", sync);
    return () => mq.removeEventListener("change", sync);
  }, []);

  useEffect(() => {
    if (!mobileAccountOpen) return;
    function handleKeyDown(event: KeyboardEvent) {
      if (event.defaultPrevented) return;
      if (event.key === "Escape") setMobileAccountOpen(false);
    }
    function handlePointerDown(event: MouseEvent) {
      if (mobileAccountRef.current && !mobileAccountRef.current.contains(event.target as Node)) {
        setMobileAccountOpen(false);
      }
    }
    window.addEventListener("keydown", handleKeyDown);
    document.addEventListener("mousedown", handlePointerDown);
    return () => {
      window.removeEventListener("keydown", handleKeyDown);
      document.removeEventListener("mousedown", handlePointerDown);
    };
  }, [mobileAccountOpen]);

  useEffect(() => {
    if (!fxPopoverOpen) return;
    function updatePopoverAlign() {
      const root = fxPopoverRef.current;
      if (!root || window.innerWidth <= 1024) return;
      const rect = root.getBoundingClientRect();
      const popoverW = Math.min(356, window.innerWidth - 28);
      // Prefer opening rightward into the workspace so it never overlaps the left sidebar
      const fitsRight = rect.left + popoverW <= window.innerWidth - 16;
      const fitsLeft = rect.right - popoverW >= 256;
      setFxPopoverAlign(fitsRight || !fitsLeft ? "left" : "right");
    }
    updatePopoverAlign();
    function handleKeyDown(event: KeyboardEvent) {
      if (event.defaultPrevented) return;
      if (event.key === "Escape") {
        setFxPopoverOpen(false);
        fxTriggerBtnRef.current?.focus();
      }
    }
    function handlePointerDown(event: MouseEvent) {
      if (fxPopoverRef.current && !fxPopoverRef.current.contains(event.target as Node)) {
        setFxPopoverOpen(false);
      }
    }
    window.addEventListener("keydown", handleKeyDown);
    window.addEventListener("resize", updatePopoverAlign);
    document.addEventListener("mousedown", handlePointerDown);
    return () => {
      window.removeEventListener("keydown", handleKeyDown);
      window.removeEventListener("resize", updatePopoverAlign);
      document.removeEventListener("mousedown", handlePointerDown);
    };
  }, [fxPopoverOpen]);

  const openInspector = useLatestCallback(
    (documentId: string, opts?: InspectorOpenOptions) => {
      const request = ++inspectorRequestRef.current;
      const listed = documents?.find((doc) => doc.id === documentId);
      if (listed || !documentId) {
        setInspectorTarget(inspectorTarget(documentId, listed, opts));
        return;
      }
      // The original's headers tell what the file is, so its preview matches its type.
      void documentFileInfo(documentId)
        .catch(() => null)
        .then((file) => {
          if (request !== inspectorRequestRef.current) return;
          setInspectorTarget(inspectorTarget(documentId, undefined, opts, file));
        });
    },
  );

  const openSettings = useCallback(() => {
    inspectorRequestRef.current += 1;
    setManualDrawerOpen(false);
    setInspectorTarget(null);
    setMobileAccountOpen(false);
    setFxPopoverOpen(false);
    navigate("settings");
  }, [navigate]);

  const { sidebarCollapsed, copilotMinimized, analyticsCollapsed, uploadCollapsed, entrySort } =
    layout;
  const value = useMemo<PanelsState>(
    () => ({
      sidebarCollapsed,
      copilotMinimized,
      analyticsCollapsed,
      uploadCollapsed,
      entrySort,
      ...layoutToggles,
      isCompactViewport,
      fxPopoverOpen,
      setFxPopoverOpen,
      fxPopoverAlign,
      fxPopoverPresence,
      fxPopoverRef,
      fxTriggerBtnRef,
      mobileAccountOpen,
      setMobileAccountOpen,
      mobileAccountPresence,
      mobileAccountRef,
      manualDrawerOpen,
      setManualDrawerOpen,
      inspectorTarget: inspectorTargetState,
      setInspectorTarget,
      openInspector,
      openSettings,
    }),
    [
      sidebarCollapsed,
      copilotMinimized,
      analyticsCollapsed,
      uploadCollapsed,
      entrySort,
      layoutToggles,
      isCompactViewport,
      fxPopoverOpen,
      fxPopoverAlign,
      fxPopoverPresence,
      mobileAccountOpen,
      mobileAccountPresence,
      manualDrawerOpen,
      inspectorTargetState,
      openInspector,
      openSettings,
    ],
  );
  return <PanelsContext value={value}>{children}</PanelsContext>;
}

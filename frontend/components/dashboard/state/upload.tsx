"use client";

import {
  useEffect,
  useMemo,
  useRef,
  useState,
  type DragEvent,
  type FormEvent,
  type ReactNode,
  type RefObject,
} from "react";

import { api, errorMessage, getErrorStatus, type Draft, type LedgerDocument } from "@/lib/ledger";
import { useToast } from "../../toast";
import type { QueuedUploadFile, UploadBatchProgress } from "../types";
import { createWorkspaceContext } from "./context";
import { useDocuments } from "./documents";
import { useOverview } from "./overview";
import { usePanels } from "./panels";
import { useWorkspaceRoute } from "./route";
import { useDraftReview } from "./use-draft-review";
import { useLatestCallback } from "./use-latest-callback";
import { useSessionGuard } from "./use-session-guard";

const MAX_UPLOAD_BYTES = 8 * 1024 * 1024;

export type UploadState = {
  fileInputRef: RefObject<HTMLInputElement | null>;
  uploadCardRef: RefObject<HTMLElement | null>;
  queuedFiles: QueuedUploadFile[];
  dragging: boolean;
  setDragging: (next: boolean) => void;
  uploading: boolean;
  uploadBatchProgress: UploadBatchProgress | null;
  uploadElapsed: number;
  uploadError: string;
  uploadMessage: string;
  setUploadMessage: (message: string) => void;
  approvingAllPending: boolean;
  reviewing: boolean;
  reviewError: string;
  queueFiles: (files: File[]) => void;
  removeQueuedFile: (id: string) => void;
  drop: (event: DragEvent<HTMLDivElement>) => void;
  upload: (event: FormEvent<HTMLFormElement>) => void;
  openReview: (docId: string) => void;
  review: (id: string, decision: "approve" | "reject", draft: Draft | null) => void;
  approveAllReadyPending: () => void;
  /** Opens the file picker, moving to a view with the upload card first when needed. */
  triggerQuickUpload: () => void;
};

const [UploadContext, useUpload] = createWorkspaceContext<UploadState>("Upload");
export { useUpload };

function queuedFile(file: File, idx: number): QueuedUploadFile {
  return {
    id: "qf-" + Date.now() + "-" + idx + "-" + Math.random().toString(36).slice(2, 6),
    file,
    status: "queued",
  };
}

function syncFileInput(input: HTMLInputElement | null, files: File[]) {
  if (!input || typeof DataTransfer === "undefined") return;
  const transfer = new DataTransfer();
  for (const file of files) transfer.items.add(file);
  input.files = transfer.files;
}

export function UploadProvider({ children }: { children: ReactNode }) {
  const { toast } = useToast();
  const { view, navigate } = useWorkspaceRoute();
  const overview = useOverview();
  const documents = useDocuments();
  const { uploadCollapsed, setUploadCollapsed } = usePanels();
  const session = useSessionGuard();

  const [queuedFiles, setQueuedFiles] = useState<QueuedUploadFile[]>([]);
  const [dragging, setDragging] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [uploadBatchProgress, setUploadBatchProgress] = useState<UploadBatchProgress | null>(null);
  const [uploadElapsed, setUploadElapsed] = useState(0);
  const [uploadError, setUploadError] = useState("");
  const [uploadMessage, setUploadMessage] = useState("");
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const uploadCardRef = useRef<HTMLElement | null>(null);
  const uploadingRef = useRef(false);
  const pickAfterNavigationRef = useRef(false);
  const { reviewing, reviewError, setReviewError, approvingAllPending, ...reviews } =
    useDraftReview({ session, setUploadMessage, setUploadError });

  useEffect(() => {
    if (!uploading) {
      setUploadElapsed(0);
      return;
    }
    const timer = setInterval(() => setUploadElapsed((sec) => sec + 1), 1000);
    return () => clearInterval(timer);
  }, [uploading]);

  // The documents view mounts its upload card after the route change commits.
  useEffect(() => {
    if (view !== "documents" || !pickAfterNavigationRef.current) return;
    pickAfterNavigationRef.current = false;
    fileInputRef.current?.click();
  }, [view]);

  const triggerQuickUpload = useLatestCallback(() => {
    if (view !== "overview" && view !== "documents") {
      pickAfterNavigationRef.current = true;
      navigate("documents");
      return;
    }
    if (view === "overview" && uploadCollapsed) setUploadCollapsed(false);
    uploadCardRef.current?.scrollIntoView({ behavior: "smooth", block: "nearest" });
    fileInputRef.current?.click();
  });

  const queueFiles = useLatestCallback((files: File[]) => {
    if (files.length === 0) {
      setQueuedFiles([]);
      return;
    }
    setQueuedFiles(files.map(queuedFile));
    setUploadError("");
  });

  const removeQueuedFile = useLatestCallback((id: string) => {
    setQueuedFiles((prev) => {
      const next = prev.filter((item) => item.id !== id);
      syncFileInput(
        fileInputRef.current,
        next.map((item) => item.file),
      );
      return next;
    });
  });

  const drop = useLatestCallback((event: DragEvent<HTMLDivElement>) => {
    event.preventDefault();
    setDragging(false);
    const dropped = Array.from(event.dataTransfer.files ?? []);
    if (dropped.length === 0) return;
    syncFileInput(fileInputRef.current, dropped);
    queueFiles(dropped);
  });

  async function uploadOne(item: QueuedUploadFile, form: HTMLFormElement, startSession: number) {
    const controller = session.track();
    const body = new FormData();
    body.append("file", item.file);
    try {
      const document = await api<LedgerDocument>("/documents", {
        method: "POST",
        body,
        signal: controller.signal,
      });
      if (session.generation() !== startSession) return;
      documents.storeDocument(document);
      documents.reload();
      overview.reloadMeta();
      setReviewError("");
      documents.setReviewId(document.id);
      setUploadMessage("Draft ready for review.");
      toast({
        tone: "success",
        title: "Receipt parsed",
        description: `${document.filename} is ready to review.`,
      });
      setQueuedFiles([]);
      form.reset();
    } catch (error) {
      if (session.generation() !== startSession || controller.signal.aborted) return;
      const errText = errorMessage(error);
      setUploadError(errText);
      toast({ tone: "warning", title: "Upload failed", description: errText });
    } finally {
      session.release(controller);
    }
  }

  async function uploadBatch(
    items: QueuedUploadFile[],
    form: HTMLFormElement,
    startSession: number,
  ) {
    const controller = session.track();
    const live = () => session.generation() === startSession;
    let firstDocId: string | null = null;
    let succeeded = 0;
    let firstErrorText = "";
    const failedItems: QueuedUploadFile[] = [];
    const markQueued = (ids: Set<string>, patch: Partial<QueuedUploadFile>) =>
      setQueuedFiles((prev) => prev.map((q) => (ids.has(q.id) ? { ...q, ...patch } : q)));

    try {
      for (let idx = 0; idx < items.length; idx += 1) {
        if (!live() || controller.signal.aborted) return;
        const item = items[idx];
        setUploadBatchProgress({ current: idx + 1, total: items.length });
        markQueued(new Set([item.id]), { status: "extracting", error: undefined });
        const body = new FormData();
        body.append("file", item.file);
        try {
          const document = await api<LedgerDocument>("/documents", {
            method: "POST",
            body,
            signal: controller.signal,
          });
          if (!live()) return;
          documents.storeDocument(document);
          succeeded += 1;
          firstDocId ??= document.id;
          markQueued(new Set([item.id]), { status: "ready", documentId: document.id });
        } catch (error) {
          if (!live() || controller.signal.aborted) return;
          const errText = errorMessage(error);
          firstErrorText ||= errText;
          failedItems.push({ ...item, status: "error", error: errText });
          markQueued(new Set([item.id]), { status: "error", error: errText });
          const status = getErrorStatus(error);
          if (status === 401 || status === 429) {
            // The rest would fail the same way.
            const remaining = items.slice(idx + 1);
            for (const rem of remaining) {
              failedItems.push({ ...rem, status: "error", error: errText });
            }
            if (remaining.length > 0) {
              markQueued(new Set(remaining.map((r) => r.id)), { status: "error", error: errText });
            }
            break;
          }
        }
      }
      if (!live()) return;

      const failed = failedItems.length;
      if (succeeded > 0) {
        documents.reload();
        overview.reloadMeta();
        setReviewError("");
        if (firstDocId) documents.setReviewId(firstDocId);
        const batchMsg =
          failed > 0
            ? `${succeeded} ${succeeded === 1 ? "draft" : "drafts"} ready for review (${failed} failed).`
            : `${succeeded} drafts ready for review.`;
        setUploadMessage(batchMsg);
        toast({
          tone: failed > 0 ? "warning" : "success",
          title: failed > 0 ? "Upload completed with issues" : "Drafts ready for review",
          description: failed > 0 && firstErrorText ? `${batchMsg} ${firstErrorText}` : batchMsg,
        });
      }
      if (failed === 0) {
        setQueuedFiles([]);
        form.reset();
        return;
      }
      setQueuedFiles(failedItems);
      const summaryErr = firstErrorText || "Could not extract the failed files.";
      setUploadError(
        succeeded === 0
          ? summaryErr
          : `${failed} ${failed === 1 ? "file" : "files"} failed: ${summaryErr}`,
      );
      if (succeeded === 0) {
        toast({ tone: "warning", title: "Upload failed", description: summaryErr });
      }
    } finally {
      session.release(controller);
      if (live()) setUploadBatchProgress(null);
    }
  }

  const upload = useLatestCallback(async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (uploadingRef.current || uploading) return;
    const form = event.currentTarget;
    setUploadError("");
    setUploadMessage("");
    overview.setJumpMonth(null);

    let items = queuedFiles.filter((q) => q.status === "queued" || q.status === "error");
    if (items.length === 0) {
      items = Array.from(fileInputRef.current?.files ?? []).map(queuedFile);
      if (items.length > 0) setQueuedFiles(items);
    }
    if (items.length === 0) {
      setUploadError("Choose a non-empty file to upload.");
      return;
    }
    const emptyFile = items.find((item) => !item.file.size);
    if (emptyFile) {
      setUploadError(`"${emptyFile.file.name}" is empty. Choose a file with content.`);
      return;
    }
    const oversized = items.find((item) => item.file.size > MAX_UPLOAD_BYTES);
    if (oversized) {
      setUploadError(`"${oversized.file.name}" exceeds 8 MB. Choose documents up to 8 MB.`);
      return;
    }

    const startSession = session.generation();
    uploadingRef.current = true;
    setUploading(true);
    try {
      if (items.length === 1) await uploadOne(items[0], form, startSession);
      else await uploadBatch(items, form, startSession);
    } finally {
      if (session.generation() === startSession) {
        uploadingRef.current = false;
        setUploading(false);
      }
    }
  });

  const value = useMemo<UploadState>(
    () => ({
      fileInputRef,
      uploadCardRef,
      queuedFiles,
      dragging,
      setDragging,
      uploading,
      uploadBatchProgress,
      uploadElapsed,
      uploadError,
      uploadMessage,
      setUploadMessage,
      approvingAllPending,
      reviewing,
      reviewError,
      queueFiles,
      removeQueuedFile,
      drop,
      upload: (event) => void upload(event),
      openReview: reviews.openReview,
      review: (id, decision, draft) => void reviews.review(id, decision, draft),
      approveAllReadyPending: () => void reviews.approveAllReadyPending(),
      triggerQuickUpload,
    }),
    [
      queuedFiles,
      dragging,
      uploading,
      uploadBatchProgress,
      uploadElapsed,
      uploadError,
      uploadMessage,
      approvingAllPending,
      reviewing,
      reviewError,
      queueFiles,
      removeQueuedFile,
      drop,
      upload,
      reviews.openReview,
      reviews.review,
      reviews.approveAllReadyPending,
      triggerQuickUpload,
    ],
  );
  return <UploadContext value={value}>{children}</UploadContext>;
}

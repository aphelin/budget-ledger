"use client";

// Keeps the sidebar and command bar usable when one view fails to render.
export default function ViewError({ retry }: { error: unknown; retry: () => void }) {
  return (
    <div className="msg-error" role="alert">
      <span>This view could not be shown. </span>
      <button className="text-link-btn" type="button" onClick={retry}>
        Try again
      </button>
    </div>
  );
}

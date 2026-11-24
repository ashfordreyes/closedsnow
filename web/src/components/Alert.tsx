import type { ReactNode } from "react";

type Kind = "info" | "warning" | "error" | "success";

const STYLES: Record<Kind, string> = {
  info: "border-info bg-info-lighter",
  warning: "border-warning bg-warning-lighter",
  error: "border-error bg-error-lighter",
  success: "border-success bg-success-lighter",
};

// USWDS slim alert: colored left border carries the state, the heading says it in words.
export function Alert({ kind, heading, children }: { kind: Kind; heading?: string; children: ReactNode }) {
  return (
    <div className={`border-l-8 px-5 py-3 ${STYLES[kind]}`} role={kind === "error" ? "alert" : "status"}>
      {heading && <h2 className="mb-1 text-lg">{heading}</h2>}
      <div className="max-w-prose">{children}</div>
    </div>
  );
}

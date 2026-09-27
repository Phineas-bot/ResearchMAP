import type { ReactNode } from "react";

import { type BadgeTone, statusLabel, statusTone } from "./status";

export function Badge({
  tone,
  children,
}: {
  tone: BadgeTone;
  children: ReactNode;
}) {
  return <span className={`badge badge--${tone}`}>{children}</span>;
}

/** Workflow status with its text label; colour never carries the status alone. */
export function StatusBadge({ status }: { status: string }) {
  return <Badge tone={statusTone(status)}>{statusLabel(status)}</Badge>;
}

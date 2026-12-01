"use client";
import { useId, useState, type ReactNode } from "react";

/** usa-accordion (single section, bordered) driven by React instead of USWDS JS. The
 *  button keeps a live value summary so a collapsed group still reports its settings. */
export default function ControlGroup({ name, summary, children }: { name: string; summary: string; children: ReactNode }) {
  const [open, setOpen] = useState(false);
  const id = useId();
  return (
    <div className="usa-accordion usa-accordion--bordered control-group">
      <h2 className="usa-accordion__heading">
        <button type="button" className="usa-accordion__button" aria-expanded={open} aria-controls={id} onClick={() => setOpen((current) => !current)}>
          <span className="control-group-name">{name}</span>
          <span className="control-group-value">{summary}</span>
        </button>
      </h2>
      <div id={id} className="usa-accordion__content control-group-content" hidden={!open}>{children}</div>
    </div>
  );
}

"use client";
import { useId } from "react";

/** usa-range with its current value printed beside the label, so a slider always reports
 *  what it is set to without being dragged. */
export default function RangeField({ label, valueText, value, min, max, step, onChange }: {
  label: string; valueText: string; value: number; min: number; max: number; step: number; onChange: (next: number) => void;
}) {
  const id = useId();
  return (
    <>
      <label className="usa-label panel-label" htmlFor={id}>{label} <span className="panel-label-value">{valueText}</span></label>
      <input className="usa-range" id={id} type="range" min={min} max={max} step={step} value={value} onChange={(event) => onChange(Number(event.target.value))} />
    </>
  );
}

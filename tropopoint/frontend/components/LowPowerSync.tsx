"use client";
import { useEffect } from "react";
import { useLowPower } from "../lib/low-power";

/** Mirrors the low-power preference onto <html data-low-power> so CSS can react to it. */
export default function LowPowerSync() {
  const [lowPower] = useLowPower();
  useEffect(() => {
    if (lowPower) document.documentElement.dataset.lowPower = "true";
    else delete document.documentElement.dataset.lowPower;
  }, [lowPower]);
  return null;
}

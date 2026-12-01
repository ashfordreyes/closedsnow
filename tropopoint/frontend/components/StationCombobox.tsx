"use client";

import { useEffect, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import type { Station } from "../lib/api";

function displayLabel(station: Station) {
  return `${station.id} · ${station.name}`;
}

/** Wraps the substring of `text` matched by `needle` in a highlight span, per the design
 *  system's "matched substring in --color-primary" rule. */
function highlight(text: string, needle: string): ReactNode {
  if (!needle) return text;
  const index = text.toLowerCase().indexOf(needle.toLowerCase());
  if (index === -1) return text;
  return (
    <>
      {text.slice(0, index)}
      <mark>{text.slice(index, index + needle.length)}</mark>
      {text.slice(index + needle.length)}
    </>
  );
}

/** The searchable variant of the plain `<select>` recipe, for the 143-station catalog —
 *  too many options to scroll. Type to filter on station code or city name, arrow keys +
 *  Enter to commit, Escape to revert a half-typed query back to the current selection. */
export default function StationCombobox({ stations, value, onSelect, disabled }: {
  stations: Station[];
  value: Station | null;
  onSelect: (station: Station) => void;
  disabled?: boolean;
}) {
  const [query, setQuery] = useState(value ? displayLabel(value) : "");
  const [open, setOpen] = useState(false);
  const [activeIndex, setActiveIndex] = useState(0);
  const rootRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) setQuery(value ? displayLabel(value) : "");
  }, [value, open]);

  useEffect(() => {
    function onClickOutside(event: MouseEvent) {
      if (rootRef.current && !rootRef.current.contains(event.target as Node)) {
        setOpen(false);
      }
    }
    document.addEventListener("mousedown", onClickOutside);
    return () => document.removeEventListener("mousedown", onClickOutside);
  }, []);

  const needle = open ? query.trim().toLowerCase() : "";
  const matches = (needle
    ? stations.filter((station) => station.id.toLowerCase().includes(needle) || station.name.toLowerCase().includes(needle))
    : stations
  ).slice(0, 9);

  function commit(station: Station) {
    onSelect(station);
    setQuery(displayLabel(station));
    setOpen(false);
  }

  function onKeyDown(event: KeyboardEvent<HTMLInputElement>) {
    if (event.key === "ArrowDown") {
      event.preventDefault();
      setOpen(true);
      setActiveIndex((index) => Math.min(index + 1, matches.length - 1));
    } else if (event.key === "ArrowUp") {
      event.preventDefault();
      setActiveIndex((index) => Math.max(index - 1, 0));
    } else if (event.key === "Enter") {
      event.preventDefault();
      const chosen = matches[activeIndex];
      if (chosen) commit(chosen);
    } else if (event.key === "Escape") {
      setOpen(false);
      setQuery(value ? displayLabel(value) : "");
    }
  }

  return (
    <div className="station-combobox" ref={rootRef}>
      <label className="usa-label panel-label" htmlFor="station-combobox-input">Site</label>
        <input
          id="station-combobox-input"
          className="usa-input"
          type="text"
          role="combobox"
          aria-expanded={open}
          aria-autocomplete="list"
          aria-controls="station-combobox-list"
          value={query}
          disabled={disabled}
          placeholder="ICAO ID or site name"
          onFocus={() => { setOpen(true); setActiveIndex(0); }}
          onChange={(event) => { setQuery(event.target.value); setOpen(true); setActiveIndex(0); }}
          onKeyDown={onKeyDown}
        />
      {open && matches.length > 0 && (
        <ul className="station-combobox-list" id="station-combobox-list" role="listbox">
          {matches.map((station, index) => (
            <li
              key={station.id}
              role="option"
              aria-selected={index === activeIndex}
              className={index === activeIndex ? "active" : undefined}
              onMouseDown={(event) => { event.preventDefault(); commit(station); }}
              onMouseEnter={() => setActiveIndex(index)}
            >
              <span className="station-combobox-code">{highlight(station.id, needle)}</span>
              <span className="station-combobox-city">{highlight(station.name, needle)}</span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

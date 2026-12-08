import { useEffect, useState, type ReactNode } from "react";
import Icon, { ICONS } from "./Icon";
import { iconBtn } from "../../ui";
import { PHONE, useMediaQuery } from "../lib/media";

export type ControlSection = {
  id: string;
  title: string;
  /** An `ICONS` path; shown with the title in the collapsed rail and the phone tab bar. */
  icon: string;
  /** Short state shown on a closed section ("KLWX · REF", "3 on"). */
  summary?: string;
  content: ReactNode;
};

type Props = { sections: ControlSection[]; initiallyOpen: string[] };

/** Every map control in one place (ADR-0048): a docked left sidebar of collapsible sections
 *  on desktop, a bottom sheet with one tab per section on phones. One section list drives
 *  both, so they never drift apart. `#main-content` is the skip link's target. */
export default function ControlPanel(props: Props) {
  return useMediaQuery(PHONE) ? <Sheet {...props} /> : <Sidebar {...props} />;
}

function Sidebar({ sections, initiallyOpen }: Props) {
  const [collapsed, setCollapsed] = useState(false);
  const [open, setOpen] = useState(() => new Set(initiallyOpen));
  // A rail icon expands the sidebar on that section; move to it once it has rendered.
  const [reveal, setReveal] = useState<string | null>(null);
  useEffect(() => {
    if (!reveal) return;
    const summary = document.querySelector<HTMLElement>(`#control-${reveal} > summary`);
    summary?.scrollIntoView({ block: "nearest" });
    summary?.focus();
    setReveal(null);
  }, [reveal]);

  function setSectionOpen(id: string, isOpen: boolean) {
    setOpen((current) => {
      const next = new Set(current);
      if (isOpen) next.add(id);
      else next.delete(id);
      return next;
    });
  }

  if (collapsed) {
    return (
      <aside id="main-content" tabIndex={-1} aria-label="Map controls" className="flex w-[var(--rail-collapsed-width)] flex-none flex-col items-center gap-1 border-r border-storm-border-subtle bg-storm-panel py-2 focus:outline-none">
        <button type="button" className={iconBtn} aria-label="Expand map controls" title="Expand map controls" onClick={() => setCollapsed(false)}>
          <Icon d={ICONS.chevronRight} />
        </button>
        {sections.map((section) => (
          <button
            key={section.id}
            type="button"
            className="flex w-14 cursor-pointer flex-col items-center gap-1 rounded-sm py-2 text-xs text-storm-text-secondary hover:bg-storm-raised hover:text-storm-text"
            onClick={() => { setSectionOpen(section.id, true); setCollapsed(false); setReveal(section.id); }}
          >
            <Icon d={section.icon} />
            {section.title}
          </button>
        ))}
      </aside>
    );
  }

  return (
    <aside id="main-content" tabIndex={-1} aria-label="Map controls" className="flex w-[var(--rail-width)] flex-none flex-col border-r border-storm-border-subtle bg-storm-panel focus:outline-none">
      <div className="flex h-11 flex-none items-center justify-between border-b border-storm-border-subtle pl-4 pr-1.5">
        <span className="text-xs font-semibold text-storm-text-muted">Map controls</span>
        <button type="button" className={iconBtn} aria-label="Collapse map controls" title="Collapse map controls" onClick={() => setCollapsed(true)}>
          <Icon d={ICONS.chevronLeft} />
        </button>
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain">
        {sections.map((section) => (
          <details
            key={section.id}
            id={`control-${section.id}`}
            open={open.has(section.id)}
            onToggle={(event) => setSectionOpen(section.id, event.currentTarget.open)}
            className="group border-b border-storm-border-subtle"
          >
            <summary className="flex cursor-pointer list-none items-center gap-2 px-4 py-3 hover:bg-storm-raised [&::-webkit-details-marker]:hidden">
              <h2 className="flex-1 text-storm-sm font-semibold">{section.title}</h2>
              {section.summary && <span className="font-mono text-xs text-storm-text-muted group-open:hidden">{section.summary}</span>}
              <span className="text-storm-text-muted transition-transform group-open:rotate-180"><Icon d={ICONS.chevronDown} /></span>
            </summary>
            <div className="px-4 pb-4">{section.content}</div>
          </details>
        ))}
      </div>
    </aside>
  );
}

function Sheet({ sections }: Props) {
  // Starts closed so the phone opens on the map; a tab opens its section above the tab bar.
  const [active, setActive] = useState<string | null>(null);
  const current = sections.find((section) => section.id === active);
  return (
    <aside id="main-content" tabIndex={-1} aria-label="Map controls" className="flex max-h-[60dvh] flex-none flex-col border-t border-storm-border bg-storm-panel focus:outline-none">
      <section id="control-sheet" hidden={!current} aria-labelledby="control-sheet-title" className="min-h-0 flex-1 overflow-y-auto overscroll-contain px-4 pb-4">
        <div className="sticky top-0 z-10 -mx-4 flex items-center justify-between bg-storm-panel py-1 pl-4 pr-1">
          <h2 id="control-sheet-title" className="text-storm-sm font-semibold">{current?.title}</h2>
          <button type="button" className={iconBtn} aria-label="Hide map controls" title="Hide map controls" onClick={() => setActive(null)}>
            <Icon d={ICONS.chevronDown} />
          </button>
        </div>
        {current?.content}
      </section>
      <div className="grid flex-none border-t border-storm-border-subtle" style={{ gridTemplateColumns: `repeat(${sections.length}, minmax(0, 1fr))` }}>
        {sections.map((section) => (
          <button
            key={section.id}
            type="button"
            aria-expanded={active === section.id}
            aria-controls="control-sheet"
            className="flex min-h-14 cursor-pointer flex-col items-center justify-center gap-1 text-xs text-storm-text-secondary aria-expanded:bg-storm-raised aria-expanded:text-storm-primary"
            onClick={() => setActive(active === section.id ? null : section.id)}
          >
            <Icon d={section.icon} />
            {section.title}
          </button>
        ))}
      </div>
    </aside>
  );
}

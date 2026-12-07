// The five views. The underline slides between tabs (a Motion shared-layout animation).
import { useRef, type KeyboardEvent } from "react";
import { motion } from "motion/react";

export const TABS = [
  { id: "verdict", label: "Verdict" },
  { id: "audit", label: "Audit trail" },
  { id: "graph", label: "Evidence graph" },
  { id: "feedback", label: "Feedback" },
  { id: "errors", label: "Error attribution" },
] as const;

export type TabId = (typeof TABS)[number]["id"];

export default function Tabs({ active, errorCount, onChange }: { active: TabId; errorCount: number; onChange: (tab: TabId) => void }) {
  const buttons = useRef<Partial<Record<TabId, HTMLButtonElement | null>>>({});

  function onKeyDown(event: KeyboardEvent) {
    const index = TABS.findIndex((tab) => tab.id === active);
    let next = -1;
    if (event.key === "ArrowRight") next = (index + 1) % TABS.length;
    else if (event.key === "ArrowLeft") next = (index - 1 + TABS.length) % TABS.length;
    else if (event.key === "Home") next = 0;
    else if (event.key === "End") next = TABS.length - 1;
    if (next < 0) return;
    event.preventDefault();
    onChange(TABS[next].id);
    buttons.current[TABS[next].id]?.focus();
  }

  return (
    <div className="tabs" role="tablist" aria-label="Views" onKeyDown={onKeyDown}>
      {TABS.map((tab) => {
        const selected = tab.id === active;
        return (
          <button
            key={tab.id}
            type="button"
            role="tab"
            id={`tab-${tab.id}`}
            className="tab"
            aria-selected={selected}
            aria-controls={`panel-${tab.id}`}
            tabIndex={selected ? 0 : -1}
            ref={(element) => {
              buttons.current[tab.id] = element;
            }}
            onClick={() => onChange(tab.id)}
          >
            {tab.label}
            {tab.id === "errors" && errorCount > 0 && (
              <>
                <span className="tab__count" aria-hidden="true">
                  {errorCount}
                </span>
                <span className="sr-only"> ({errorCount} wrong decisions)</span>
              </>
            )}
            {selected && (
              <motion.span
                layoutId="tab-indicator"
                className="tab__indicator"
                transition={{ type: "spring", duration: 0.3, bounce: 0 }}
              />
            )}
          </button>
        );
      })}
    </div>
  );
}

"use client";

import { useState } from "react";

import type { Sweep } from "@/lib/review/api";

/** "Lines that may matter" (G6): other sentences in the document with this wave's words, each
 * jumping to its line. Follows the card in designs/G1WaveFlowRemove.dc.html and the phone's. */
const CAP = 8;

export function LinesThatMatter({ sweep, active, onPick, compact = false }: { sweep: Sweep; active: number; onPick: (n: number) => void; compact?: boolean }) {
  const [more, setMore] = useState(false);
  const shown = more ? sweep.lines : sweep.lines.slice(0, CAP);
  const hidden = sweep.lines.length - CAP;
  return (
    <section aria-label="Lines that may matter" className={`flex flex-col gap-1.5 ${compact ? "mt-[22px]" : ""}`}>
      <span className={`font-bold text-muted ${compact ? "text-[10px] tracking-[2.5px]" : "text-label-xs tracking-label"}`}>LINES THAT MAY MATTER</span>
      <span className={`text-muted ${compact ? "mb-1.5 text-label-xs leading-5" : "mb-2 text-body-sm leading-[22px]"}`}>
        Other lines in this document with this wave’s words: {sweep.words.join(", ")}.
      </span>
      {shown.map((l) => (
        <a
          key={l.n}
          href={`#${compact ? "ms" : "s"}${l.n}`}
          onClick={(e) => {
            e.preventDefault();
            onPick(l.n);
          }}
          className={`flex flex-col gap-2.5 text-foreground no-underline ${compact ? "-mx-4 rounded-[18px] px-4 py-3.5" : "-mx-[18px] rounded-2xl px-[18px] py-4"} ${active === l.n ? "bg-[rgb(63_191_167/0.1)]" : ""}`}
        >
          {l.tag ? (
            <span className="self-start rounded-full border border-review-yellow px-2.5 py-px text-label-xs font-semibold text-review-yellow">
              {l.tag === "recital" ? "Recital (WHEREAS)" : "Deleted by this bill"}
            </span>
          ) : null}
          <span className={`font-light ${compact ? "text-[15px] leading-[26px]" : "text-base leading-7"} ${l.tag === "deleted" ? "text-muted line-through decoration-1" : ""}`}>
            “{l.pre}
            <span className="rounded-[2px] bg-[rgb(63_191_167/0.35)] px-0.5">{l.mark}</span>
            {l.post}”
          </span>
          <span className={`font-semibold text-review-mint ${compact ? "text-label-xs" : "text-body-sm"}`}>Show in the bill {compact ? "↓" : "→"}</span>
        </a>
      ))}
      {hidden > 0 ? (
        <button type="button" onClick={() => setMore((v) => !v)} aria-expanded={more} className="uic-review-chip !min-h-8 self-start !px-4 !text-label-xs">
          {more ? "Show fewer" : `${hidden} more`}
        </button>
      ) : null}
      {sweep.total > sweep.lines.length && more ? (
        <p className="m-0 text-body-sm leading-6 text-muted">Showing the first {sweep.lines.length} of {sweep.total}. Search the document for the rest.</p>
      ) : null}
      {sweep.lines.length === 0 ? <p className="m-0 text-body-sm leading-6 text-muted">No other lines in this document use this wave’s words.</p> : null}
    </section>
  );
}

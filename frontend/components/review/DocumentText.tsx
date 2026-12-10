"use client";

import { Fragment } from "react";

import { splitTextBySearchQuery } from "@/lib/bill/highlight-search-text";
import type { DocBlock, Related } from "@/lib/review/api";

function Searchable({ text, query }: { text: string; query: string }) {
  if (!query.trim()) return <>{text}</>;
  return (
    <>
      {splitTextBySearchQuery(text, query).map((p, i) =>
        p.match ? (
          <mark key={i} data-search-hit="" className="rounded-sm bg-review-yellow px-0.5 text-background">
            {p.text}
          </mark>
        ) : (
          <Fragment key={i}>{p.text}</Fragment>
        ),
      )}
    </>
  );
}

/**
 * How a block near the top of a bill is set, as in the designs: heading lines (all caps, or
 * a "·" line like "116th CONGRESS · 1st Session") muted and centered, the bill's own title
 * ("House Resolution", "S. 336", "HOUSE BILL 25-1036") centered and bright, and the
 * "Relative to…" / "A bill for an act…" line in italics.
 */
export function blockKind(text: string, index: number): "head" | "title" | "subtitle" | null {
  if (index > 7) return null;
  const t = text.trim();
  if (!t || t.length > 140) return null;
  if (/^(relative to|a bill for an act|an act)\b/i.test(t) && t.length <= 160) return "subtitle";
  if (t.includes(" · ") && t.length <= 120) return "head";
  const billId = /\b(bill|resolution|act|memorial)\b.*\d|^[A-Z]{1,5}\.?\s?\d+[A-Z\d-]*$/i;
  if (t.length <= 48 && billId.test(t) && !/[.;:]$/.test(t)) return "title";
  const letters = t.replace(/[^A-Za-z]/g, "");
  if (letters.length >= 3 && letters === letters.toUpperCase() && t.length <= 120) return "head";
  if (index <= 4 && t.length <= 40 && /^[A-Z][a-z]+(\s[A-Z][a-z]+){0,4}$/.test(t)) return "title";
  return null;
}

const KIND_CLASS = { head: "uic-review-doc-head", title: "uic-review-doc-title", subtitle: "uic-review-doc-subtitle" } as const;

/** "Resolved," opening a resolving clause is set in italics (design). */
function WithResolved({ text, query }: { text: string; query: string }) {
  const m = /^(\s*)(resolved,)/i.exec(text);
  if (!m) return <Searchable text={text} query={query} />;
  return (
    <>
      {m[1]}
      <i>{m[2]}</i>
      <Searchable text={text.slice(m[0].length)} query={query} />
    </>
  );
}

/** The bill's text. Paragraphs holding a focus quote get an anchor (q1, q2…), the quote's
 * highlight, and an outline plus "↑ Back to quotes" when that quote is active. */
/** A stretch of a paragraph with lines that may matter (G6) anchored and, when picked, outlined. */
function WithSweeps({ text, offset, sweeps, activeSweep, sweepPrefix, query }: { text: string; offset: number; sweeps: DocBlock["sweeps"]; activeSweep: number; sweepPrefix: string; query: string }) {
  const marks = (sweeps ?? []).filter((m) => m.start >= offset && m.start < offset + text.length).sort((a, b) => a.start - b.start);
  const Lead = offset === 0 ? WithResolved : Searchable;
  if (!marks.length) return <Lead text={text} query={query} />;
  const out: React.ReactNode[] = [];
  let pos = 0;
  for (const m of marks) {
    const s = m.start - offset;
    const e = Math.min(text.length, Math.max(s, m.end - offset));
    if (s < pos) continue;
    out.push(pos === 0 ? <Lead key={`t${m.n}`} text={text.slice(0, s)} query={query} /> : <Searchable key={`t${m.n}`} text={text.slice(pos, s)} query={query} />);
    out.push(
      <span
        key={`s${m.n}`}
        id={`${sweepPrefix}${m.n}`}
        className={`scroll-mt-6 rounded-[6px] ${activeSweep === m.n ? "bg-[var(--color-review-focus-fill)] outline outline-1 outline-accent" : ""}`}
      >
        <Searchable text={text.slice(s, e)} query={query} />
      </span>,
    );
    pos = e;
  }
  out.push(<Searchable key="rest" text={text.slice(pos)} query={query} />);
  return <>{out}</>;
}

export function DocumentText({
  blocks,
  active,
  query,
  related,
  compact = false,
  idPrefix = "q",
  activeSweep = 0,
  sweepPrefix = "s",
}: {
  blocks: DocBlock[];
  active: number;
  query: string;
  related: Related | null;
  compact?: boolean;
  idPrefix?: string;
  /** The line that may matter (G6) picked last, outlined in the text. */
  activeSweep?: number;
  sweepPrefix?: string;
}) {
  return (
    <>
      {blocks.map((b, i) => {
        if (!b.quote) {
          const kind = blockKind(b.text, i);
          return (
            <p key={i} className={`m-0 whitespace-pre-line ${kind ? KIND_CLASS[kind] : ""}`}>
              {b.sweeps?.length ? (
                <WithSweeps text={b.text} offset={0} sweeps={b.sweeps} activeSweep={activeSweep} sweepPrefix={sweepPrefix} query={query} />
              ) : (
                <WithResolved text={b.text} query={query} />
              )}
            </p>
          );
        }
        const on = active === b.quote;
        const s = b.markStart ?? 0;
        const e = b.markEnd ?? 0;
        return (
          <p
            key={i}
            id={`${idPrefix}${b.quote}`}
            className={`my-1 scroll-mt-6 whitespace-pre-line rounded-[10px] ${compact ? "px-2.5 py-2" : "px-3.5 py-2.5"} ${on ? "bg-[var(--color-review-focus-fill)] outline outline-1 outline-accent" : ""}`}
          >
            {b.sweeps?.length ? (
              <WithSweeps text={b.text.slice(0, s)} offset={0} sweeps={b.sweeps} activeSweep={activeSweep} sweepPrefix={sweepPrefix} query={query} />
            ) : (
              <WithResolved text={b.text.slice(0, s)} query={query} />
            )}
            <span className="uic-review-quote-mark text-foreground">{b.text.slice(s, e)}</span>
            <WithSweeps text={b.text.slice(e)} offset={e} sweeps={b.sweeps} activeSweep={activeSweep} sweepPrefix={sweepPrefix} query={query} />
            {on ? (
              <a href="#quotes" className={`block font-semibold no-underline ${compact ? "mt-1.5 text-label-xs text-review-mint" : "mt-2 text-body-sm text-accent"}`}>
                ↑ Back to quotes
              </a>
            ) : null}
          </p>
        );
      })}
      {related ? (
        <div className="mt-5 flex flex-col gap-2.5 rounded-[var(--radius-review-quote)] border border-[rgb(123_237_216/0.5)] bg-[rgb(123_237_216/0.05)] px-6 py-5">
          <span className="text-[length:var(--text-review-label-mobile)] font-bold tracking-label text-review-mint">THIS BILL BUILDS ON AN EXISTING LAW</span>
          <span className="text-[17px] font-semibold leading-7 text-foreground">{related.title}</span>
          <span className="text-[length:var(--text-body-md)] leading-6 text-foreground-muted">{related.why}</span>
          <span className="text-[length:var(--text-review-field)] font-semibold leading-[26px] text-review-mint">{related.fact}</span>
          <span className="text-label-xs font-semibold text-muted">Source · {related.source}</span>
        </div>
      ) : null}
    </>
  );
}

"use client";

import { useCallback, useEffect, useState } from "react";

import { DetailsCard } from "@/components/review/DetailsCard";
import { FlagPanel } from "@/components/review/FlagDocument";
import { useReviewSession } from "@/components/review/ReviewSession";
import { WaterSection } from "@/components/review/ReviewWater";
import { Label, TierPill } from "@/components/review/ui";
import { reviewWater } from "@/lib/design/tokens";
import { reviewApi, type Bar, type Holding, type HoldingRow, type NightlyExplanation, type NightlyNote, type NightlyParked, type NightlyView, type Tier } from "@/lib/review/api";

/** Nightly → "Last night" (G3; G4 and G9 add the holding list and the 95% bar). Follows
 * designs/GapsNightly.dc.html: a summary first, then one card per document that needs a person,
 * showing only what needs fixing. Card rhythm: 48 52 52 padding, 48px between groups. */

const CARD = "uic-review-card box-border flex flex-col gap-8 px-[22px] pb-[30px] pt-7 lg:gap-12 lg:px-[52px] lg:pb-[52px] lg:pt-12";
const LABEL = "text-label-xs font-bold tracking-label";
const BODY = "m-0 max-w-[820px] text-[17px] leading-[30px] text-foreground-muted";
const META = "text-[13px] font-semibold leading-[22px] text-muted";
const CHIP = "uic-review-chip !min-h-11 !px-[22px] no-underline";

function stateName(s: string): string {
  return s ? s.charAt(0).toUpperCase() + s.slice(1) : "";
}

function lastRun(iso: string | null): string {
  if (!iso) return "";
  return new Date(iso).toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit" }).toUpperCase();
}

function Header({ label, title, meta, yellow = true }: { label: string; title: string; meta: string; yellow?: boolean }) {
  return (
    <div className="flex flex-col gap-[18px]">
      <span className={`${LABEL} ${yellow ? "text-review-yellow" : "text-muted"}`}>{label}</span>
      <h2 className="m-0 text-[22px] font-semibold leading-[32px] lg:text-[28px] lg:leading-[40px]">{title}</h2>
      <span className={META}>{meta}</span>
    </div>
  );
}

function ExplanationCard({ e, houseStyle, onChanged }: { e: NightlyExplanation; houseStyle: string[]; onChanged: () => Promise<void> }) {
  const [texts, setTexts] = useState<Record<string, string>>({});
  const [problems, setProblems] = useState<Record<string, string[]> | null>(null);
  const [showPassing, setShowPassing] = useState(false);
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<"fail" | "ok" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [savedPage, setSavedPage] = useState(false);
  const editing = Object.keys(texts).length > 0;
  const problemsOf = (field: string, fallback: string[]) => (problems ? problems[field] ?? [] : fallback);
  const failing = e.questions.filter((q) => q.failing);
  const passing = e.questions.filter((q) => !q.failing);

  const approve = async () => {
    if (busy) return;
    setBusy(true);
    setError(null);
    try {
      const r = await reviewApi.nightlyApprove(e.recordId, texts);
      setProblems(r.problems);
      setSavedPage(!!r.savedPage);
      setResult(r.approved ? "ok" : "fail");
      if (r.approved) await onChanged();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Something went wrong.");
    } finally {
      setBusy(false);
    }
  };

  const stillFailing = problems ? e.questions.filter((q) => (problems[q.field] ?? []).length) : [];
  const meta = [e.billId, stateName(e.state), "all six answers settled in the portal"].filter(Boolean).join(" · ");

  const item = (q: NightlyExplanation["questions"][number]) => {
    const own = problemsOf(q.field, q.problems);
    const open = q.field in texts;
    if (!q.failing && !open) {
      return (
        <div key={q.field} className="flex flex-col gap-2.5">
          <div className="flex items-center gap-3.5">
            <span className="text-[length:var(--text-body-md)] font-bold text-muted">{q.label}</span>
            {q.answer ? <TierPill tier={q.answer as Tier} size="sheet" /> : null}
          </div>
          <p className={`${BODY} !text-base !leading-7`}>{q.explanation}</p>
        </div>
      );
    }
    return (
      <div key={q.field} className={`flex flex-col gap-3.5 rounded-[20px] border px-[26px] py-6 ${own.length ? "border-review-yellow/60" : "border-review-card-border"}`}>
        <div className="flex items-center gap-3.5">
          <span className="text-[length:var(--text-body-md)] font-bold">{q.label}</span>
          {q.answer ? <TierPill tier={q.answer as Tier} size="sheet" /> : null}
        </div>
        {open ? (
          <textarea
            rows={5}
            aria-label={`Explanation for ${q.label}`}
            value={texts[q.field]}
            onChange={(ev) => setTexts({ ...texts, [q.field]: ev.target.value })}
            className="uic-review-field resize-y !rounded-2xl !py-3.5 !text-base !leading-7"
          />
        ) : (
          <p className={BODY}>{q.explanation}</p>
        )}
        {own.map((p) => (
          <p key={p} className="m-0 text-[length:var(--text-body-md)] font-semibold leading-6 text-review-yellow">
            {p}
          </p>
        ))}
        {!open && !e.approved ? (
          <button type="button" onClick={() => setTexts({ ...texts, [q.field]: q.explanation })} className="uic-review-chip uic-review-chip-yellow mt-1 !min-h-10 self-start !px-[22px]">
            Fix the explanation
          </button>
        ) : null}
      </div>
    );
  };

  return (
    <article aria-label={e.title || e.billId} className={CARD}>
      <Header label={`EXPLANATIONS TO FIX · ${e.failingCount} OF 6`} title={e.title || e.billId} meta={meta} />
      <div className="flex flex-col gap-4">
        <span className={`${LABEL} text-muted`}>WHAT THE CHECKS FOUND</span>
        <div className="flex flex-col gap-4">{failing.map(item)}</div>
        {showPassing ? <div className="flex flex-col gap-7 pt-3">{passing.map(item)}</div> : null}
        {passing.length ? (
          <button type="button" onClick={() => setShowPassing((v) => !v)} aria-expanded={showPassing} className={`${CHIP} mt-2 self-start`}>
            {showPassing ? `Hide the ${passing.length} that pass` : `Show the ${passing.length} that pass`}
          </button>
        ) : null}
      </div>
      {editing ? (
        <div className="flex flex-col gap-3.5 rounded-[20px] border border-review-card-border px-[26px] py-6">
          <span className={LABEL}>HOUSE STYLE</span>
          <ul className="m-0 flex list-disc flex-col gap-1.5 pl-5 text-[length:var(--text-body-md)] leading-6 text-foreground-muted">
            {houseStyle.map((h) => (
              <li key={h}>{h}</li>
            ))}
          </ul>
        </div>
      ) : null}
      {e.approved || result === "ok" ? (
        <p role="status" className="m-0 text-[length:var(--text-body-md)] font-semibold text-review-mint">
          {result === "ok" ? "Checks pass. Set to Approved with Flags open 0; it publishes at the next approval sync." : `Approved by ${e.approvedBy}. It publishes at the next approval sync.`}
        </p>
      ) : (
        <div className="flex flex-col gap-4">
          <div className="flex flex-wrap items-center gap-3.5">
            <button type="button" onClick={approve} aria-disabled={busy} className="uic-review-btn !px-8 !py-[15px]">
              {busy ? "CHECKING…" : "RECHECK AND APPROVE"}
            </button>
            {e.link ? (
              <a href={e.link} target="_blank" rel="noreferrer" className={CHIP}>
                Open the document
              </a>
            ) : null}
          </div>
          {result === "fail" && stillFailing.length ? (
            <p role="alert" className="m-0 text-[length:var(--text-body-md)] font-semibold leading-6 text-review-yellow">
              Still failing: {stillFailing.map((q) => q.label).join(", ")}. Nothing was published.
            </p>
          ) : null}
          {error ? (
            <p role="alert" className="m-0 text-[length:var(--text-body-md)] font-semibold leading-6 text-review-yellow">
              {error}
            </p>
          ) : null}
          {savedPage && result === "fail" ? (
            <p className="m-0 text-[13px] leading-[22px] text-muted">
              Quotes were checked against the saved page: last night’s text wasn’t kept for this document. A quote from a linked page can show as missing.
            </p>
          ) : null}
          <p className="m-0 text-[13px] leading-[22px] text-muted">Approving re-runs the nightly job’s own checks, then sets Review Status to Approved and Flags open to 0.</p>
        </div>
      )}
    </article>
  );
}

function ParkedCard({ p, isManager, meShort, onChanged }: { p: NightlyParked; isManager: boolean; meShort: string; onChanged: () => Promise<void> }) {
  const [open, setOpen] = useState<"none" | "source" | "flag">("none");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const tryAgain = async (undo = false) => {
    if (busy) return;
    setBusy(true);
    setError(null);
    try {
      await (undo ? reviewApi.nightlyTryAgainUndo(p.recordId) : reviewApi.nightlyTryAgain(p.recordId));
      await onChanged();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Something went wrong.");
    } finally {
      setBusy(false);
    }
  };
  const meta = [p.billId, stateName(p.state)].filter(Boolean).join(" · ");
  return (
    <article aria-label={p.title || p.billId} className={CARD}>
      <Header label={`PARKED AFTER ${p.failures} FAILED ${p.failures === 1 ? "NIGHT" : "NIGHTS"}`} title={p.title || p.billId} meta={meta} />
      <div className="flex flex-col gap-4">
        <span className={`${LABEL} text-muted`}>WHY</span>
        <p className={BODY}>{p.why ? p.why.charAt(0).toUpperCase() + p.why.slice(1) + (p.why.endsWith(".") ? "" : ".") : "The vote didn’t finish three nights in a row."}</p>
        {p.link ? (
          <a href={p.link} target="_blank" rel="noreferrer" className="text-[15px] text-review-mint underline underline-offset-4 [overflow-wrap:anywhere]">
            {p.link}
          </a>
        ) : null}
      </div>
      {p.flagged ? (
        <p role="status" className="m-0 text-[length:var(--text-body-md)] font-semibold text-review-yellow">
          Flagged as not belonging. It waits for a rule manager.
        </p>
      ) : p.queued ? (
        <div className="flex flex-col gap-4">
          <div role="status" className="flex flex-wrap items-center gap-3.5">
            <span className="text-[length:var(--text-body-md)] font-semibold text-review-mint">Queued for tonight’s run. Its failure count resets.</span>
            <button type="button" onClick={() => void tryAgain(true)} aria-disabled={busy} className={CHIP}>
              Undo
            </button>
          </div>
          {error ? (
            <p role="alert" className="m-0 text-[length:var(--text-body-md)] font-semibold text-review-yellow">
              {error}
            </p>
          ) : null}
        </div>
      ) : (
        <div className="flex flex-col gap-6">
          <div className="flex flex-wrap items-center gap-3.5">
            <button type="button" onClick={() => void tryAgain()} aria-disabled={busy} className="uic-review-btn !px-8 !py-[15px]">
              TRY AGAIN TONIGHT
            </button>
            <button type="button" onClick={() => setOpen(open === "source" ? "none" : "source")} aria-expanded={open === "source"} className={CHIP}>
              Fix the source
            </button>
            <button type="button" onClick={() => setOpen(open === "flag" ? "none" : "flag")} aria-expanded={open === "flag"} className={`${CHIP} !border-review-yellow !text-review-yellow`}>
              Doesn’t belong
            </button>
          </div>
          {open === "source" ? <DetailsCard itemId={`${p.recordId}:parked`} meShort={meShort} startEditing /> : null}
          {open === "flag" ? (
            <FlagPanel
              isManager={isManager}
              onCancel={() => setOpen("none")}
              onSend={async (reason, keep, note) => {
                try {
                  await reviewApi.flag(`${p.recordId}:parked`, { reason, keep, note });
                  setOpen("none");
                  await onChanged();
                  return null;
                } catch (err) {
                  return err instanceof Error ? err.message : "Something went wrong.";
                }
              }}
              onOpenDetails={() => setOpen("source")}
            />
          ) : null}
          {error ? (
            <p role="alert" className="m-0 text-[length:var(--text-body-md)] font-semibold text-review-yellow">
              {error}
            </p>
          ) : null}
        </div>
      )}
    </article>
  );
}

// The mock's column order and short names.
const HOLD_COLS: [string, string][] = [
  ["centering_indigenous_voices", "CENTERING"],
  ["survivor_relative_input", "SURVIVORS"],
  ["indigenous_representation", "REPR."],
  ["prevention_efforts", "PREVENTION"],
  ["mechanisms", "MECHANISMS"],
  ["gender_inclusive", "GENDER"],
];
const HOLD_GRID = "grid-cols-[minmax(0,1fr)_150px] lg:grid-cols-[minmax(0,1fr)_repeat(6,112px)_84px_170px]";
const TYPE_LABEL: Record<string, string> = { bill: "Bill", resolution: "Resolution", press_release: "Press release", other: "Other" };
const FIRST_ROWS = 10;

function HoldingRowView({ r, onChanged }: { r: HoldingRow; onChanged: () => Promise<void> }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const act = async (undo: boolean) => {
    if (busy) return;
    setBusy(true);
    setError(null);
    try {
      await (undo ? reviewApi.reviewNowUndo(r.recordId) : reviewApi.reviewNow(r.recordId));
      await onChanged();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Something went wrong.");
    } finally {
      setBusy(false);
    }
  };
  const days = r.waitedDays === null ? "—" : `${r.waitedDays} ${r.waitedDays === 1 ? "day" : "days"}`;
  return (
    <div className="border-b border-[rgb(255_255_255/0.06)] px-5 py-[22px] lg:px-7">
      <div className={`grid ${HOLD_GRID} items-center gap-3`}>
        <span className="flex min-w-0 flex-col gap-1">
          {r.link ? (
            <a href={r.link} target="_blank" rel="noreferrer" title={r.title} className="truncate font-mono text-[15px] font-semibold tracking-[0.15em] text-foreground no-underline hover:text-accent">
              {r.billId || r.title}
            </a>
          ) : (
            <span className="truncate font-mono text-[15px] font-semibold tracking-[0.15em]">{r.billId || r.title}</span>
          )}
          <span className="text-[13px] font-semibold text-muted">
            {r.state} · {TYPE_LABEL[r.type] ?? r.type}
            <span className="lg:hidden"> · waited {days}</span>
          </span>
        </span>
        {HOLD_COLS.map(([q]) => (
          <span key={q} className="hidden lg:block">
            {r.answers[q] ? <TierPill tier={r.answers[q] as Tier} size="sheet" /> : <span className="text-muted">—</span>}
          </span>
        ))}
        <span className="hidden text-[length:var(--text-body-md)] text-muted lg:block">{days}</span>
        <span className="flex items-center justify-end gap-2.5">
          {r.flagged ? (
            <span className="text-[13px] font-semibold text-review-yellow">Flagged</span>
          ) : r.placed ? (
            <span className="text-[13px] font-semibold text-review-mint">Goes in tonight</span>
          ) : r.asked ? (
            <>
              <span className="text-[13px] font-semibold text-review-mint">In tonight’s wave</span>
              <button type="button" onClick={() => void act(true)} aria-disabled={busy} className="uic-review-chip !min-h-[30px] !px-3 !text-label-xs">
                Undo
              </button>
            </>
          ) : (
            <button type="button" onClick={() => void act(false)} aria-disabled={busy} className="uic-review-chip !min-h-[34px] !px-4 !text-body-sm">
              Review now
            </button>
          )}
        </span>
      </div>
      {error ? (
        <p role="alert" className="m-0 mt-2 text-body-sm font-semibold text-review-yellow">
          {error}
        </p>
      ) : null}
    </div>
  );
}

function HoldingList({ holding, bar, onChanged }: { holding: Holding; bar: Bar | null; onChanged: () => Promise<void> }) {
  const [all, setAll] = useState(false);
  const rows = all ? holding.rows : holding.rows.slice(0, FIRST_ROWS);
  const more = holding.rows.length - rows.length;
  return (
    <section id="holding" aria-label="Waiting to publish on their own" className="flex scroll-mt-10 flex-col gap-7">
      <Label>WAITING TO PUBLISH ON THEIR OWN · {holding.total}</Label>
      {bar ? <BarCard bar={bar} /> : null}
      {holding.error ? <p className={BODY}>{holding.error}</p> : null}
      {holding.rows.length ? (
        <div className="uic-review-card overflow-clip">
          <div className={`grid ${HOLD_GRID} gap-3 border-b border-review-divider px-5 py-4 text-[length:var(--text-review-label-mobile)] font-bold tracking-label text-muted lg:px-7`}>
            <span>DOCUMENT</span>
            {HOLD_COLS.map(([q, label]) => (
              <span key={q} className="hidden lg:block">
                {label}
              </span>
            ))}
            <span className="hidden lg:block">WAITED</span>
            <span className="sr-only">Action</span>
          </div>
          {rows.map((r) => (
            <HoldingRowView key={r.recordId} r={r} onChanged={onChanged} />
          ))}
          <div className="flex flex-wrap items-center justify-between gap-4 px-5 py-5 lg:px-7">
            <span className="text-[length:var(--text-body-md)] text-muted">
              {more > 0 ? `${more} more waiting. ` : ""}“Review now” puts a document in tonight’s wave as a full review.
            </span>
            {more > 0 || all ? (
              <button type="button" onClick={() => setAll((v) => !v)} aria-expanded={all} className={CHIP}>
                {all ? "Show fewer" : `Show all ${holding.rows.length}`}
              </button>
            ) : null}
          </div>
        </div>
      ) : !holding.error ? (
        <p className={BODY}>Nothing is waiting. Documents every version agreed on wait here while agreed answers are being proven 95% right.</p>
      ) : null}
    </section>
  );
}

const pct = (x: number | null) => (x === null ? "—" : `${Math.round(x * 100)}%`);
/** Position on the bar's 80–100% scale (below 80 sits at the left edge). */
const at = (x: number) => `${Math.max(0, Math.min(1, (x - 0.8) / 0.2)) * 100}%`;
const TYPE_PLURAL: Record<string, string> = { bill: "bills", resolution: "resolutions", press_release: "press releases", other: "other" };

function BarCard({ bar }: { bar: Bar }) {
  const [showMisses, setShowMisses] = useState(false);
  const o = bar.overall;
  if (!o.answers) {
    return (
      <section aria-label="The 95% bar" className={`${CARD} !gap-4`}>
        <span className={`${LABEL} text-muted`}>THE {pct(bar.bar)} BAR</span>
        <p className={BODY}>
          No agreed answers have been checked blind yet. Full reviews in the waves build this up: each one compares a reviewer’s first answer with the answer every version agreed on.
        </p>
      </section>
    );
  }
  const types = Object.entries(bar.byType);
  return (
    <section aria-label="The 95% bar" className={CARD}>
      <div className="flex flex-col gap-[18px]">
        <span className={`${LABEL} text-muted`}>THE {pct(bar.bar)} BAR</span>
        <h2 className="m-0 text-[22px] font-semibold leading-[32px] lg:text-[28px] lg:leading-[40px]">Agreed answers are right {pct(o.accuracy)} of the time so far</h2>
        <span className="text-[13px] font-semibold leading-[22px] text-muted">
          {o.correct} of {o.answers} checked blind · {o.proven ? "proven" : "not proven yet"}
        </span>
      </div>
      <div className="flex flex-col gap-2.5">
        <div role="img" aria-label={`Rate ${pct(o.accuracy)}; 95% sure it’s between ${pct(o.low)} and ${pct(o.high)}; the bar is ${pct(bar.bar)}.`} className="relative h-3.5 rounded-[7px] bg-[rgb(255_255_255/0.11)]">
          <div className="absolute inset-y-0 rounded-[7px] bg-[rgb(63_191_167/0.35)]" style={{ left: at(o.low), right: `calc(100% - ${at(o.high)})` }} />
          <div className="absolute -inset-y-1.5 w-0.5 bg-review-yellow" style={{ left: at(bar.bar) }} />
          {o.accuracy !== null ? <div className="absolute top-0 size-3.5 -translate-x-1/2 rounded-full bg-accent" style={{ left: at(o.accuracy) }} /> : null}
        </div>
        <div aria-hidden="true" className="relative h-[18px] font-mono text-label-xs font-bold text-muted">
          <span className="absolute left-0">{o.low < 0.8 ? "≤80%" : "80%"}</span>
          <span className="absolute left-1/2 -translate-x-1/2">90%</span>
          <span className="absolute -translate-x-1/2 text-review-yellow" style={{ left: at(bar.bar) }}>
            {pct(bar.bar)}
          </span>
          <span className="absolute right-0">100%</span>
        </div>
        <p className="m-0 mt-2.5 text-[13px] leading-[22px] text-muted">
          The dot is the rate so far. The band is where the true rate sits, 95% sure. The yellow line is the bar; it’s proven once the whole band clears it. Each document type publishes without a person once its own band clears the line, so bills can go before press releases. This overall rate is for context.
        </p>
      </div>
      {types.length ? (
        <div className="flex flex-col gap-4">
          <span className={`${LABEL} text-muted`}>BY DOCUMENT TYPE · EACH IS PROVEN ON ITS OWN</span>
          <div className="flex flex-wrap gap-x-10 gap-y-3.5 text-[15px] leading-[26px]">
            {types.map(([t, s]) => (
              <span key={t}>
                <b className={`font-mono ${s.proven ? "text-accent" : s.accuracy !== null && s.accuracy < bar.bar ? "text-review-yellow" : ""}`}>{pct(s.accuracy)}</b>{" "}
                {TYPE_PLURAL[t] ?? t} <span className="text-muted">({s.answers})</span>
                {s.proven ? <span className="font-semibold text-review-mint"> · proven</span> : null}
              </span>
            ))}
          </div>
        </div>
      ) : null}
      {bar.misses?.length ? (
        <div className="flex flex-col gap-3">
          <button type="button" onClick={() => setShowMisses((v) => !v)} aria-expanded={showMisses} className={`${CHIP} self-start`}>
            {showMisses ? "Hide the misses" : `The ${bar.missCount} ${bar.missCount === 1 ? "miss" : "misses"}`}
          </button>
          {showMisses ? (
            <ul className="m-0 flex list-none flex-col gap-1.5 p-0 text-[length:var(--text-body-md)] leading-6 text-foreground-muted">
              {bar.misses.map((m) => (
                <li key={m.itemId}>
                  <span className="font-mono font-semibold text-foreground">{m.billId || m.itemId.split(":")[0]}</span> · {m.question}: agreed {m.agreed}, reviewer {m.reviewer}
                </li>
              ))}
            </ul>
          ) : null}
        </div>
      ) : null}
    </section>
  );
}

function noteText(n: NightlyNote): string {
  const who = n.billId || n.title || "A document";
  switch (n.kind) {
    case "changed":
      return `${who} was edited after last night’s vote, so tonight’s run votes it again. Nothing to do.`;
    case "source_changed":
      return `${who}’s source link was changed, so its answers came from the old document. Tonight’s run holds it for a fresh vote.`;
    case "set_aside":
      return `${who} is flagged as not belonging. A rule manager decides.`;
    default:
      return `${who}: ${n.why}.`;
  }
}

export function Nightly() {
  const { waterOn, me } = useReviewSession();
  const [view, setView] = useState<NightlyView | null>(null);
  const [holding, setHolding] = useState<Holding | null>(null);
  const [bar, setBar] = useState<Bar | null>(null);
  const [error, setError] = useState<string | null>(null);
  const loadHolding = useCallback(async () => {
    setHolding(await reviewApi.holding().catch(() => ({ rows: [], total: 0, error: "Couldn’t load the holding list." })));
  }, []);
  const load = useCallback(async () => {
    try {
      setView(await reviewApi.nightly());
      void loadHolding();
      reviewApi
        .bar()
        .then(setBar)
        .catch(() => undefined);
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Couldn’t load last night’s run.");
    }
  }, [loadHolding]);
  useEffect(() => {
    // Loading last night's results on mount is the point of this effect.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void load();
  }, [load]);

  const fixes = view?.explanations.filter((e) => !e.approved).length ?? 0;
  const parked = view?.parked.filter((p) => !p.queued && !p.flagged).length ?? 0;
  const summary = [fixes ? `${fixes} ${fixes === 1 ? "set" : "sets"} of explanations to fix` : "", parked ? `${parked} parked ${parked === 1 ? "page" : "pages"}` : ""]
    .filter(Boolean)
    .join(" · ");
  const anything = !!view && (view.explanations.length > 0 || view.parked.length > 0);

  return (
    <WaterSection level={Math.min(reviewWater.level.ruleChanges, 0.6)} strength="calm" on={waterOn}>
      <main className="relative z-[1] mx-auto box-border flex max-w-[85rem] flex-col gap-10 px-5 pb-[260px] pt-10 lg:gap-16 lg:px-10 lg:pt-[72px]">
        <div className="flex flex-col">
          <Label className="mb-[22px]">NIGHTLY{view?.lastRun ? ` · LAST RUN ${lastRun(view.lastRun)}` : ""}</Label>
          <h1 className="uic-review-title m-0">Last night</h1>
          <p className="uic-review-intro mb-0 mt-[18px] max-w-[620px]">What the nightly job couldn’t finish on its own, and what’s waiting to publish.</p>
        </div>
        {error ? <p className="uic-review-intro text-review-yellow">{error}</p> : null}
        {view ? (
          <div className="grid grid-cols-[repeat(auto-fit,minmax(280px,1fr))] gap-6">
            <a href="#needs" className={`${CARD} !gap-3.5 text-foreground no-underline`}>
              <span className={`${LABEL} text-review-yellow`}>NEEDS A PERSON</span>
              <span className="font-mono text-[44px] font-bold leading-[52px] text-review-yellow">{view.needsCount}</span>
              <span className="text-[15px] leading-[26px] text-foreground-muted">{summary || "Nothing needs a person this morning."}</span>
            </a>
            <a href="#holding" className={`${CARD} !gap-3.5 text-foreground no-underline`}>
              <span className={`${LABEL} text-muted`}>WAITING TO PUBLISH ON THEIR OWN</span>
              <span className="font-mono text-[44px] font-bold leading-[52px] text-accent">{holding ? holding.total : view.agreedWaiting}</span>
              <span className="text-[15px] leading-[26px] text-foreground-muted">
                Every version agreed. They wait until agreed answers are proven 95% right
                {bar?.overall.answers ? ` (${pct(bar.overall.accuracy)} overall so far)` : ""}. Each document type goes on its own once it’s proven.
              </span>
            </a>
          </div>
        ) : null}
        {view ? (
          <section id="needs" aria-label="Needs a person" className="flex scroll-mt-10 flex-col gap-7">
            <Label>NEEDS A PERSON</Label>
            {view.explanations.map((e) => (
              <ExplanationCard key={e.recordId} e={e} houseStyle={view.houseStyle} onChanged={load} />
            ))}
            {view.parked.map((p) => (
              <ParkedCard key={p.recordId} p={p} isManager={me.isRuleManager} meShort={me.shortName} onChanged={load} />
            ))}
            {!anything ? (
              <section className={`${CARD} !gap-4`}>
                <span className={`${LABEL} text-accent`}>ALL CLEAR</span>
                <p className={BODY}>Nothing needs a person this morning. Every finished document passed its checks.</p>
              </section>
            ) : null}
            {view.syncProblems ? (
              <p role="status" className="m-0 max-w-[820px] px-1 text-[15px] leading-[26px] text-review-yellow">
                {view.syncProblems} {view.syncProblems === 1 ? "row" : "rows"} of the review trail couldn’t reach Airtable after 10 tries. They’re kept in the portal; the server log says why.
              </p>
            ) : null}
            {view.notes.map((n) => (
              <p key={n.recordId + n.kind} className="m-0 max-w-[820px] px-1 text-[15px] leading-[26px] text-foreground-muted">
                <span className="font-semibold text-foreground">Also: </span>
                {noteText(n)}
              </p>
            ))}
          </section>
        ) : null}
        {holding ? <HoldingList holding={holding} bar={bar} onChanged={loadHolding} /> : null}
      </main>
    </WaterSection>
  );
}

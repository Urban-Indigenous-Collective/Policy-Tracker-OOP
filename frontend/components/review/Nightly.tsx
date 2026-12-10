"use client";

import { useCallback, useEffect, useState } from "react";

import { DetailsCard } from "@/components/review/DetailsCard";
import { FlagPanel } from "@/components/review/FlagDocument";
import { useReviewSession } from "@/components/review/ReviewSession";
import { WaterSection } from "@/components/review/ReviewWater";
import { Label, TierPill } from "@/components/review/ui";
import { reviewWater } from "@/lib/design/tokens";
import { reviewApi, type NightlyExplanation, type NightlyNote, type NightlyParked, type NightlyView, type Tier } from "@/lib/review/api";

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
  const [error, setError] = useState<string | null>(null);
  const load = useCallback(async () => {
    try {
      setView(await reviewApi.nightly());
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Couldn’t load last night’s run.");
    }
  }, []);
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
            <div className={`${CARD} !gap-3.5`}>
              <span className={`${LABEL} text-muted`}>WAITING TO PUBLISH ON THEIR OWN</span>
              <span className="font-mono text-[44px] font-bold leading-[52px] text-accent">{view.agreedWaiting}</span>
              <span className="text-[15px] leading-[26px] text-foreground-muted">Every version agreed. They publish on their own once agreed answers prove 95% right.</span>
            </div>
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
            {view.notes.map((n) => (
              <p key={n.recordId + n.kind} className="m-0 max-w-[820px] px-1 text-[15px] leading-[26px] text-foreground-muted">
                <span className="font-semibold text-foreground">Also: </span>
                {noteText(n)}
              </p>
            ))}
          </section>
        ) : null}
      </main>
    </WaterSection>
  );
}

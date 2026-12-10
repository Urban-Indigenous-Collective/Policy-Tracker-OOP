"use client";

import Link from "next/link";
import { useState } from "react";

import { FLAG_REASONS } from "@/components/review/FlagDocument";
import { useReviewSession } from "@/components/review/ReviewSession";
import { Label, ModelInfoNote, ModelInfoTip, RuleGrid } from "@/components/review/ui";
import { reviewApi, type FlagReason, type Rule, type WaveSummary } from "@/lib/review/api";

const PAGE = "relative z-[1] mx-auto box-border max-w-[85rem] px-5 pb-[200px] pt-6 lg:px-10 lg:pt-20";
const CARD = "uic-review-card box-border flex min-w-0 flex-col p-[var(--spacing-review-card-pad-mobile)] lg:p-[var(--spacing-review-card-pad)]";

export function WaveStart({
  rule,
  n,
  totalWaves,
  count,
  wavesDone,
  variant,
  onStart,
}: {
  rule: Rule;
  n: number;
  totalWaves: number;
  count: number;
  wavesDone: number;
  variant: "start" | "next";
  onStart: () => void;
}) {
  const [info, setInfo] = useState(false);
  return (
    <main className={`${PAGE} flex flex-wrap items-start gap-5 lg:gap-10`}>
      <section className={`${CARD} flex-[0_1_540px] max-lg:!px-6 max-lg:!pb-9 max-lg:!pt-8 lg:!pb-[52px]`}>
        <Label className="leading-[22px] max-lg:text-[length:var(--text-review-label-mobile)] lg:mb-6 lg:leading-[normal]">
          NEXT UP ·{" "}
          {variant === "start" ? (
            <>
              <span className="text-accent">
                {count} FLAGGED {count === 1 ? "BILL" : "BILLS"}
              </span>
              <span className="lg:hidden">
                <br />
              </span>
              <span className="hidden lg:inline"> · </span>
              WAVE {n} OF {totalWaves}
            </>
          ) : (
            <>
              <span className="text-accent">
                WAVE {n} OF {totalWaves}
              </span>{" "}
              · {wavesDone} {wavesDone === 1 ? "WAVE" : "WAVES"} DONE
            </>
          )}
        </Label>
        <h1 className="uic-review-title m-0 max-lg:mt-5 max-lg:text-[length:var(--text-review-title-mobile)] max-lg:leading-[var(--leading-review-title-mobile)]">{rule.title}</h1>
        <p className="uic-review-question mt-6 max-lg:text-[length:var(--text-review-question-sm)] max-lg:leading-[30px] lg:mt-9">{rule.question}</p>
        {variant === "start" ? (
          <>
            <Label className="mb-5 mt-10 max-lg:text-[length:var(--text-review-label-mobile)] lg:mb-7 lg:mt-14">HOW THIS WAVE WORKS</Label>
            <ol className="m-0 flex list-none flex-col gap-5 p-0 text-[length:var(--text-review-field)] leading-[26px] text-foreground-muted lg:gap-7 lg:text-[length:var(--text-review-body)] lg:leading-7">
              <Step n="01">
                <span className="lg:hidden">Answer from the focus quotes. Scroll the bill when you need more.</span>
                <span className="hidden lg:inline">Answer from the focus quote. Scroll the document beside it when you need more.</span>
              </Step>
              <Step n="02">
                <span className="flex flex-col gap-3 lg:block">
                  <span>
                    If the draft disagrees, UIC’s AI model pushes back once. You can reply once.
                    <ModelInfoTip open={info} onToggle={() => setInfo((v) => !v)} onHover={setInfo} />
                  </span>
                  <ModelInfoNote open={info} />
                </span>
              </Step>
              <Step n="03">Keep your answer or change it. If the rule itself seems wrong, propose a change to it. Then the next bill, same question.</Step>
            </ol>
          </>
        ) : (
          <>
            <Label className="mb-5 mt-10 max-lg:text-[length:var(--text-review-label-mobile)] lg:mb-7 lg:mt-14">SAME FLOW, NEW RULE</Label>
            <p className="m-0 text-[length:var(--text-review-field)] leading-[26px] text-foreground-muted lg:text-[length:var(--text-review-body)] lg:leading-7">
              Read the rule once here. On each bill it folds down to one line.
            </p>
          </>
        )}
        <button type="button" onClick={onStart} className="uic-review-btn mt-9 self-stretch max-lg:!h-[52px] max-lg:!py-0 lg:mt-12 lg:self-start">
          START WITH BILL 1
        </button>
      </section>
      <section className={`${CARD} flex-[1_1_560px] gap-6 max-lg:!px-6 max-lg:!pb-8 max-lg:!pt-7 lg:gap-8 lg:!px-[52px]`}>
        <span className="text-[length:var(--text-review-label-mobile)] font-bold tracking-label lg:text-label-xs">THE RULE</span>
        <div className="lg:hidden">
          <RuleGrid rule={rule} compact />
        </div>
        <div className="hidden lg:block">
          <RuleGrid rule={rule} />
        </div>
      </section>
    </main>
  );
}

function Step({ n, children }: { n: string; children: React.ReactNode }) {
  return (
    <li className="flex items-baseline gap-4 lg:gap-5">
      <span className="font-mono text-[length:var(--text-body-md)] font-bold text-accent lg:text-[length:var(--text-review-field)]">{n}</span>
      <span>{children}</span>
    </li>
  );
}

export function LockedBill({
  by,
  initials,
  place,
  billId,
  title,
  skipTo,
  onSkip,
  band,
}: {
  by: string;
  initials: string;
  place: string;
  billId: string;
  title: string;
  skipTo: number | null;
  onSkip: () => void;
  /** Desktop: the bill's header band stays above the locked card, as on any bill. */
  band?: React.ReactNode;
}) {
  const first = by.split(" ")[0];
  return (
    <>
      {band ? <div className="relative z-[1] mx-auto box-border hidden max-w-[85rem] px-10 lg:block">{band}</div> : null}
      <main className="relative z-[1] mx-auto box-border max-w-[85rem] px-5 pb-[360px] pt-10 lg:px-10 lg:pt-[var(--spacing-review-page-top)]">
        <section className={`${CARD} max-w-[640px] lg:!pb-[52px]`}>
          <div className="flex items-center gap-3.5">
            <span aria-hidden="true" className="inline-flex size-9 items-center justify-center rounded-full border-[1.5px] border-review-mint text-label-xs font-bold tracking-[0.05em] text-review-mint">
              {initials}
            </span>
            <span className="text-label-xs font-bold uppercase tracking-label text-review-mint">{by} has this bill open</span>
          </div>
          <span className="mt-10 font-roboto text-[length:var(--text-body-md)] font-semibold tracking-[0.1em] text-muted">{place}</span>
          <h2 className="mb-[22px] mt-5 break-words font-mono text-[length:var(--text-bill-number)] leading-[var(--leading-review-bill-number)]">
            <span className="uic-bill-number uic-review-bill-number text-accent">{billId}</span>
          </h2>
          <p className="m-0 text-[length:var(--text-review-intro)] font-medium leading-[var(--leading-review-intro)]">{title}</p>
          <p className="mb-0 mt-8 text-[length:var(--text-review-body)] leading-7 text-foreground-muted">
            It’s locked so two people don’t answer the same bill at once.{" "}
            {skipTo ? `Skip it for now. If ${first} leaves it, it comes back to you before the wave ends.` : `It comes back to you as soon as ${first} leaves it. This page checks every few seconds.`}
          </p>
          {skipTo ? (
            <button type="button" onClick={onSkip} className="uic-review-btn mt-11 self-start">
              SKIP TO BILL {skipTo}
            </button>
          ) : null}
        </section>
      </main>
    </>
  );
}

const HOW_CLASS: Record<string, string> = {
  agreed: "bg-accent text-foreground",
  changed: "bg-review-mint text-background",
  kept: "bg-foreground text-background",
  pending: "border border-review-yellow text-review-yellow",
  open: "border border-review-outline text-muted",
  aside: "border border-review-yellow text-review-yellow",
};

const SHORT_HOW: Record<string, string> = {
  agreed: "Agreed",
  changed: "Changed",
  kept: "Kept",
  pending: "Pending",
  open: "Open",
  aside: "Set aside",
};

const GRID = "grid-cols-[160px_120px_minmax(0,1fr)_110px_110px_110px_220px_96px]";

/** Flag a bill from the wave summary (G1): reasons, then send. Opens under its row. */
function SummaryFlagRow({ billId, isManager, onSend, onClose }: { billId: string; isManager: boolean; onSend: (reason: FlagReason) => Promise<string | null>; onClose: () => void }) {
  const [reason, setReason] = useState<FlagReason | null>(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const send = async () => {
    if (!reason || saving) return;
    setSaving(true);
    setError(null);
    const err = await onSend(reason);
    setSaving(false);
    if (err) setError(err);
  };
  return (
    <div className="flex flex-col gap-[18px] border-b border-[rgb(255_255_255/0.06)] px-7 pb-7 pt-6">
      <span className="text-label-xs font-bold tracking-label text-review-yellow">FLAG {billId}: DOESN’T BELONG</span>
      <div role="group" aria-label="Why it doesn’t belong" className="flex flex-wrap gap-2">
        {FLAG_REASONS.filter(([v]) => v !== "source").map(([v, l]) => (
          <button
            key={v}
            type="button"
            aria-pressed={reason === v}
            onClick={() => setReason(v as FlagReason)}
            className={`uic-review-chip !min-h-[var(--height-review-chip)] !px-[18px] ${reason === v ? "!border-review-yellow !bg-review-yellow !text-background" : ""}`}
          >
            {l}
          </button>
        ))}
      </div>
      <p className="m-0 max-w-[720px] text-[length:var(--text-body-md)] leading-6 text-foreground-muted">
        {isManager
          ? "You’re a rule manager, so this removes it now: its Pending row is set to Rejected, and the next approval sync deletes it."
          : "The rule managers get an email and a Slack message. It’s set aside, with its answer, until one of them decides."}
      </p>
      <div className="flex flex-wrap items-center gap-6">
        <button type="button" disabled={!reason} aria-disabled={saving} onClick={send} className="uic-review-btn !px-8 !py-[15px]">
          {saving ? (isManager ? "REMOVING…" : "SENDING…") : isManager ? "REMOVE IT" : "SEND TO RULE MANAGERS"}
        </button>
        <button type="button" onClick={onClose} className="min-h-11 text-body-sm font-semibold text-foreground underline underline-offset-4">
          Cancel
        </button>
      </div>
      {error ? (
        <p role="alert" className="m-0 text-body-sm font-semibold leading-[22px] text-review-yellow">
          {error}
        </p>
      ) : null}
    </div>
  );
}

export function WaveComplete({ summary: given, onNext, onAgain, onDone }: { summary: WaveSummary; onNext: () => void; onAgain: () => void; onDone: () => void }) {
  const [showAll, setShowAll] = useState(false);
  const { me } = useReviewSession();
  // Flagging from here refreshes the summary; a new summary from the flow starts fresh.
  const [local, setLocal] = useState<{ src: WaveSummary; s: WaveSummary }>({ src: given, s: given });
  const summary = local.src === given ? local.s : given;
  const [flagRow, setFlagRow] = useState<string | null>(null);
  const [undoError, setUndoError] = useState<string | null>(null);
  const refresh = async () => {
    const s = await reviewApi.summary(given.wave).catch(() => null);
    if (s) setLocal({ src: given, s });
  };
  const flag = async (itemId: string, reason: FlagReason): Promise<string | null> => {
    try {
      await reviewApi.flag(itemId, { reason, keep: "", note: "" });
      setFlagRow(null);
      await refresh();
      return null;
    } catch (e) {
      return e instanceof Error ? e.message : "Something went wrong.";
    }
  };
  const undoFlag = async (flagId: number) => {
    setUndoError(null);
    try {
      await reviewApi.undoFlag(flagId);
      await refresh();
    } catch (e) {
      setUndoError(e instanceof Error ? e.message : "Couldn’t undo it.");
    }
  };
  const t = summary.tallies;
  const MOBILE_FIRST = 4;
  const rows = summary.rows;
  return (
    <main className="relative z-[1] mx-auto box-border flex max-w-[85rem] flex-col gap-6 px-5 pb-[200px] pt-8 lg:gap-12 lg:px-10 lg:pt-[72px]">
      {/* Desktop heading */}
      <div className="hidden flex-wrap items-end justify-between gap-8 lg:flex">
        <div className="flex flex-col gap-3.5">
          <Label>
            WAVE {summary.n} OF {summary.totalWaves} COMPLETE
          </Label>
          <h1 className="m-0 font-mono text-[44px] font-bold leading-[50px] text-accent">{summary.title}</h1>
        </div>
        <div className="flex flex-wrap gap-10 font-mono text-[length:var(--text-review-intro)] font-bold">
          <span className="text-accent">{t.agreed} AGREED</span>
          <span className="text-review-mint">{t.changed} CHANGED</span>
          <span className="text-foreground">{t.kept} KEPT</span>
          {t.pending ? <span className="text-review-yellow">{t.pending} PENDING</span> : null}
        </div>
      </div>
      {/* Mobile heading card */}
      <section className={`${CARD} !px-7 !pb-10 !pt-9 lg:hidden`}>
        <span className="text-[length:var(--text-review-label-mobile)] font-bold tracking-label text-muted">
          WAVE {summary.n} OF {summary.totalWaves} COMPLETE
        </span>
        <h1 className="mb-0 mt-[18px] font-mono text-[length:var(--text-review-title-mobile)] font-bold leading-[var(--leading-review-title-mobile)] text-accent">{summary.title}</h1>
        <div className="mt-10 grid grid-cols-3 gap-x-4 gap-y-8">
          <Tally n={t.agreed} label="AGREED" className="text-accent" />
          <Tally n={t.changed} label="CHANGED" className="text-review-mint" />
          <Tally n={t.kept} label="KEPT" className="text-foreground" />
          {t.pending ? <Tally n={t.pending} label="PENDING" className="text-review-yellow" /> : null}
        </div>
      </section>

      {/* Desktop table */}
      <div className="uic-review-card hidden overflow-clip lg:block">
        <div className={`grid ${GRID} gap-4 border-b border-review-divider px-7 py-4 text-[length:var(--text-review-label-mobile)] font-bold tracking-label text-muted`}>
          <span>BILL</span>
          <span>BY</span>
          <span>TITLE</span>
          <span>FIRST</span>
          <span>DRAFT</span>
          <span>FINAL</span>
          <span>SETTLED BY</span>
          <span className="sr-only">Flag</span>
        </div>
        {rows.map((r) => {
          const aside = r.settled === "aside";
          return (
            <div key={r.itemId}>
              <div
                className={`grid ${GRID} items-center gap-4 border-b border-[rgb(255_255_255/0.06)] px-7 py-[18px] text-[length:var(--text-review-field)] leading-6`}
              >
                <span className={`font-mono font-semibold tracking-[0.15em] ${aside ? "text-muted" : ""}`}>{r.billId}</span>
                <span className={`text-[length:var(--text-body-md)] font-semibold ${r.mine ? "text-foreground" : "text-review-mint"}`}>{r.by ?? "—"}</span>
                <span className={`truncate ${aside ? "text-muted" : "text-foreground-muted"}`}>{r.title}</span>
                <span className={`font-mono ${aside ? "text-muted" : ""}`}>{r.first ?? "—"}</span>
                <span className={`font-mono ${aside ? "text-muted" : "text-accent"}`}>{aside ? "—" : r.draft}</span>
                <span className={`font-mono font-bold ${aside ? "text-muted" : ""}`}>{r.final ?? "—"}</span>
                <span className={`justify-self-start rounded-full px-4 py-[3px] text-label-xs font-semibold ${HOW_CLASS[r.settled]}`}>{r.how}</span>
                {aside ? (
                  r.mine && r.flagId ? (
                    <button type="button" onClick={() => void undoFlag(r.flagId!)} className="uic-review-chip justify-self-end !min-h-[30px] !px-3 !text-label-xs">
                      Undo
                    </button>
                  ) : (
                    <span />
                  )
                ) : (
                  <button
                    type="button"
                    aria-expanded={flagRow === r.itemId}
                    aria-label={`Flag ${r.billId} as not belonging`}
                    onClick={() => setFlagRow(flagRow === r.itemId ? null : r.itemId)}
                    className="uic-review-chip justify-self-end !min-h-[30px] !px-3 !text-label-xs"
                  >
                    Flag
                  </button>
                )}
              </div>
              {flagRow === r.itemId ? (
                <SummaryFlagRow billId={r.billId} isManager={me.isRuleManager} onSend={(reason) => flag(r.itemId, reason)} onClose={() => setFlagRow(null)} />
              ) : null}
            </div>
          );
        })}
        {undoError ? (
          <p role="alert" className="m-0 px-7 py-4 text-body-sm font-semibold text-review-yellow">
            {undoError}
          </p>
        ) : null}
        <Footer summary={summary} onNext={onNext} onAgain={onAgain} onDone={onDone} />
      </div>

      {/* Mobile cards */}
      <ul aria-label={`The ${rows.length} bills`} className="m-0 flex list-none flex-col gap-3 p-0 lg:hidden">
        {(showAll ? rows : rows.slice(0, MOBILE_FIRST)).map((r) => (
          <li key={r.itemId} className="uic-review-card box-border flex flex-col gap-3.5 px-6 pb-7 pt-[26px]">
            <span className="flex items-center justify-between gap-3">
              <span className="font-mono text-[17px] font-semibold tracking-[0.15em] text-accent">{r.billId}</span>
              <span className={`shrink-0 rounded-full px-3.5 py-[3px] text-label-xs font-semibold ${HOW_CLASS[r.settled]}`}>{SHORT_HOW[r.settled]}</span>
            </span>
            <span className="line-clamp-3 text-[length:var(--text-body-md)] leading-[23px] text-[rgb(255_255_255/0.85)]">{r.title}</span>
            <span className="grid grid-cols-3 gap-3 pt-1">
              <Cell label="FIRST" value={r.first ?? "—"} />
              <Cell label="DRAFT" value={r.draft} accent />
              <Cell label="FINAL" value={r.final ?? "—"} bold />
            </span>
            <span className="text-label-xs font-semibold text-muted">{r.by ? (r.mine ? "Answered by you" : `Answered by ${r.by}`) : "Not answered yet"}</span>
          </li>
        ))}
        {!showAll && rows.length > MOBILE_FIRST ? (
          <li>
            <button type="button" className="uic-review-btn uic-review-btn-outline w-full" onClick={() => setShowAll(true)}>
              SHOW ALL {rows.length}
            </button>
          </li>
        ) : null}
      </ul>
      <section className={`${CARD} gap-7 !px-7 !pb-9 !pt-8 lg:hidden`}>
        <Footer summary={summary} onNext={onNext} onAgain={onAgain} onDone={onDone} mobile />
      </section>
    </main>
  );
}

function Tally({ n, label, className }: { n: number; label: string; className: string }) {
  return (
    <div className="flex flex-col gap-1.5">
      <span className={`font-mono text-[28px] font-bold leading-8 ${className}`}>{n}</span>
      <span className="text-[length:var(--text-review-label-mobile)] font-bold tracking-label text-muted">{label}</span>
    </div>
  );
}

function Cell({ label, value, accent = false, bold = false }: { label: string; value: string; accent?: boolean; bold?: boolean }) {
  return (
    <span className="flex flex-col gap-1.5">
      <span className="text-[10px] font-bold tracking-[2px] text-muted">{label}</span>
      <span className={`font-mono text-[length:var(--text-review-field)] ${bold ? "font-bold" : "font-semibold"} ${accent ? "text-accent" : "text-foreground"}`}>{value}</span>
    </span>
  );
}

function Footer({ summary, onNext, onAgain, onDone, mobile = false }: { summary: WaveSummary; onNext: () => void; onAgain: () => void; onDone: () => void; mobile?: boolean }) {
  return (
    <div className={mobile ? "flex flex-col gap-7" : "flex flex-col gap-6 p-7"}>
      <p className="m-0 max-w-[720px] text-[length:var(--text-review-field)] font-light leading-[26px]">
        Every answer is saved with the reviewer’s name, their first answer and any exchange with UIC’s AI model.
      </p>
      <div className={mobile ? "flex flex-col gap-3.5" : "flex flex-wrap gap-3.5"}>
        {summary.nextWave ? (
          <button type="button" className={`uic-review-btn ${mobile ? "!h-[52px] !py-0" : ""}`} onClick={onNext}>
            NEXT WAVE · {(summary.nextWaveShort ?? "").toUpperCase()}
          </button>
        ) : (
          <button type="button" className={`uic-review-btn ${mobile ? "!h-[52px] !py-0" : ""}`} onClick={onDone}>
            ALL WAVES DONE
          </button>
        )}
        <button type="button" className={`uic-review-btn uic-review-btn-outline ${mobile ? "!h-[54px] !py-0" : "!px-9 !py-[17px]"}`} onClick={onAgain}>
          REVIEW THIS WAVE AGAIN
        </button>
      </div>
    </div>
  );
}

export function CaughtUp({
  totalWaves,
  ruleChangesWaiting,
  flagsWaiting = 0,
  isRuleManager,
}: {
  totalWaves: number;
  ruleChangesWaiting: number;
  flagsWaiting?: number;
  isRuleManager: boolean;
}) {
  return (
    <main className="relative z-[1] mx-auto box-border flex min-h-[min(calc(100vh-103px),960px)] max-w-[85rem] items-center justify-center px-5 py-20 lg:px-10">
      <section className={`${CARD} flex-[0_1_680px] lg:!p-14 lg:!pb-[60px]`}>
        <Label className="mb-6">{totalWaves ? `FRESH SET · ALL ${totalWaves} ${totalWaves === 1 ? "WAVE" : "WAVES"} DONE` : "NOTHING FLAGGED RIGHT NOW"}</Label>
        <h1 className="uic-review-title m-0">You’re caught up</h1>
        <p className="mb-0 mt-7 text-[20px] font-light leading-[34px] text-foreground">Every flagged field in this set has an answer.</p>
        <Label className="mb-6 mt-[52px]">WHAT HAPPENS NEXT</Label>
        <ol className="m-0 flex list-none flex-col gap-6 p-0 text-[length:var(--text-review-body)] leading-7 text-foreground-muted">
          <Step n="01">New bills are checked overnight. Anything flagged shows up here the next morning, grouped into waves.</Step>
          <Step n="02">Waves with nothing flagged are skipped, so you only see questions that need a person.</Step>
          {isRuleManager ? (
            <Step n="03">
              {ruleChangesWaiting === 0
                ? "No proposed rule changes are waiting for you."
                : `${ruleChangesWaiting} proposed rule ${ruleChangesWaiting === 1 ? "change is" : "changes are"} waiting for you.`}
              {flagsWaiting > 0 ? ` ${flagsWaiting} flagged ${flagsWaiting === 1 ? "document is" : "documents are"} waiting for a decision too.` : ""}
            </Step>
          ) : (
            <Step n="03">If you proposed a rule change, you’ll get an email when a rule manager decides.</Step>
          )}
        </ol>
        <div className="mt-12 flex flex-wrap gap-3.5">
          {isRuleManager && ruleChangesWaiting > 0 ? (
            <Link href="/review/rule-changes" className="uic-review-btn !px-11">
              REVIEW RULE CHANGES
            </Link>
          ) : isRuleManager && flagsWaiting > 0 ? (
            <Link href="/review/rule-changes?view=flags" className="uic-review-btn !px-11">
              REVIEW FLAGGED DOCUMENTS
            </Link>
          ) : null}
          <Link href="/" className="uic-review-btn uic-review-btn-outline !px-9 !py-[17px]">
            BACK TO THE MAP
          </Link>
        </div>
      </section>
    </main>
  );
}

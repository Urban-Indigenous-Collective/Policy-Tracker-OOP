"use client";

import { useEffect, useState } from "react";

import { DetailsCard } from "@/components/review/DetailsCard";
import { DocumentText } from "@/components/review/DocumentText";
import { FlagLink, FlagPanel } from "@/components/review/FlagDocument";
import { LinesThatMatter } from "@/components/review/LinesThatMatter";
import { ProposalSent, ProposeForm } from "@/components/review/ProposeForm";
import { useReviewSession } from "@/components/review/ReviewSession";
import { Bubble, CheckingLoader, ChoiceButtons, FoldedRule, Label, QuoteText, RuleOpenLines, Segments } from "@/components/review/ui";
import type { ItemState, Tier } from "@/lib/review/api";
import { doneText, type BillController } from "@/lib/review/use-bill";

export function billStatusText(c: BillController): string {
  const a = c.answer;
  if (!a) return c.pick ? `${c.pick} · not recorded yet` : "Not answered yet";
  if (a.status === "pending") return `Recorded: ${a.final} · pushback pending`;
  if (a.status === "recorded") return `Recorded: ${a.final}`;
  if (a.offline) return `${a.first} · UIC’s AI model is offline`;
  return `${a.first} · talking it through with UIC’s AI model`;
}

/** Keys: 1 2 3 answer, Enter records, ← → move between quotes. */
export function useBillKeys(c: BillController, quoteCount: number, active: number, setActive: (n: number) => void, enabled: boolean) {
  useEffect(() => {
    if (!enabled) return;
    const onKey = (e: KeyboardEvent) => {
      const tag = (e.target as HTMLElement | null)?.tagName ?? "";
      if (tag === "INPUT" || tag === "TEXTAREA" || e.metaKey || e.ctrlKey || e.altKey) return;
      const choices = c.detail?.rule.choices ?? [];
      if (c.stage === "answer") {
        const map: Record<string, Tier | undefined> = {
          "1": "Yes",
          "2": choices.includes("Somewhat") ? "Somewhat" : "No",
          "3": choices.includes("Somewhat") ? "No" : undefined,
        };
        const t = map[e.key];
        if (t && choices.includes(t)) {
          c.setPick(t);
          e.preventDefault();
          return;
        }
        if (e.key === "Enter" && c.pick) {
          e.preventDefault();
          void c.record();
          return;
        }
      }
      if ((e.key === "ArrowRight" || e.key === "ArrowLeft") && quoteCount > 0) {
        const cur = active || 0;
        const next = e.key === "ArrowRight" ? (cur % quoteCount) + 1 : ((cur + quoteCount - 2) % quoteCount) + 1;
        setActive(next);
        document.getElementById(`q${next}`)?.scrollIntoView({ block: "center", behavior: "smooth" });
        e.preventDefault();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [c, quoteCount, active, setActive, enabled]);
}

export function DesktopBill({
  c,
  waveN,
  totalWaves,
  isLast,
  onAdvance,
  liveSegments,
}: {
  c: BillController;
  waveN: number;
  totalWaves: number;
  isLast: boolean;
  onAdvance: () => void;
  /** The wave's latest item states (refreshed while you read); falls back to the bill's own. */
  liveSegments?: ItemState[];
}) {
  const d = c.detail!;
  const a = c.answer;
  const base = liveSegments && liveSegments.length === d.segments.length ? liveSegments : d.segments;
  const [ruleOpen, setRuleOpen] = useState(false);
  const [cited, setCited] = useState<Tier | null>(null);
  const [active, setActive] = useState(0);
  const [proposing, setProposing] = useState<"idle" | "form" | "sent">("idle");
  const [reply, setReply] = useState("");
  const [query, setQuery] = useState("");
  const [flagging, setFlagging] = useState(false);
  const [activeSweep, setActiveSweep] = useState(0);
  // "Wrong or dead source" opens the Details card for editing (remounts it in edit mode).
  const [detailsEdit, setDetailsEdit] = useState(0);
  const { me } = useReviewSession();
  useBillKeys(c, d.quotes.length, active, setActive, !flagging);

  const doneCount = base.filter((s) => s === "done").length + (c.stage === "done" && base[d.n - 1] !== "done" ? 1 : 0);
  const segments = base.map((s, i) => (i === d.n - 1 && c.stage === "done" ? "done" : s));
  const jobRunning = !!a?.job && (a.job.status === "queued" || a.job.status === "running");
  const modelSpoke = !!a?.exchange.some((m) => m.who === "model");
  const lastIsYou = a ? a.exchange[a.exchange.length - 1]?.who === "you" : false;
  const waitingForModel = a && c.stage === "thread" && lastIsYou && !a.offline && !a.failed;
  const draft = d.draft;

  // A citation lights up both what the model used: the rule line and its passage in the bill.
  const modelQuote = a?.exchange.filter((m) => m.who === "model").at(-1)?.quote ?? null;
  const citeRule = (t: Tier) => {
    setRuleOpen(true);
    setCited(t);
    if (modelQuote) setActive(modelQuote);
    document.getElementById("this-wave-rule")?.scrollIntoView({ block: "center", behavior: "smooth" });
  };
  const citeQuote = (n: number) => {
    setActive(n);
    document.getElementById(`q${n}`)?.scrollIntoView({ block: "center", behavior: "smooth" });
  };

  return (
    <div className="relative z-[1]">
      <div className="mx-auto box-border max-w-[85rem] px-10">
        <BillBand waveN={waveN} totalWaves={totalWaves} title={d.rule.title} question={d.rule.question} n={d.n} total={d.total} segments={segments} doneCount={doneCount} status={billStatusText(c)} />
      </div>

      <main className="mx-auto box-border flex max-w-[85rem] flex-wrap items-start gap-[var(--spacing-review-columns)] px-10 pb-[var(--spacing-review-page-bottom)] pt-[var(--spacing-review-page-top)]">
        <section className="uic-review-card box-border flex min-w-0 flex-[1_1_480px] flex-col gap-14 px-11 pb-12 pt-11">
          <div className="flex flex-col">
            <span className="font-roboto text-[length:var(--text-body-md)] font-semibold tracking-[0.1em] text-muted">{d.place}</span>
            <h2 className="mb-[22px] mt-5 break-words font-mono text-[length:var(--text-bill-number)] leading-[var(--leading-review-bill-number)]">
              <span className="uic-bill-number uic-review-bill-number text-accent">{d.billId}</span>
            </h2>
            <p className="m-0 max-w-[440px] text-[length:var(--text-review-intro)] font-medium leading-[var(--leading-review-intro)]">{d.title}</p>
            {c.stage === "answer" && !flagging ? <FlagLink onOpen={() => setFlagging(true)} /> : null}
          </div>

          {d.sentBack ? (
            <div className="flex flex-col gap-2.5 rounded-[var(--radius-review-panel)] border border-review-yellow/60 px-8 py-6">
              <span className="text-label-xs font-bold tracking-label text-review-yellow">SENT BACK FROM THE SITE · {d.sentBack.by.toUpperCase()}</span>
              <p className="m-0 text-[length:var(--text-body-md)] leading-6">“{d.sentBack.note}”</p>
            </div>
          ) : null}

          {flagging ? (
            <FlagPanel
              isManager={me.isRuleManager}
              onSend={c.flag}
              onCancel={() => setFlagging(false)}
              onOpenDetails={() => {
                setFlagging(false);
                setDetailsEdit((n) => n + 1);
                window.setTimeout(() => document.getElementById("details")?.scrollIntoView({ block: "start", behavior: "smooth" }), 50);
              }}
            />
          ) : null}

          <div id="this-wave-rule" className="flex scroll-mt-6 flex-col gap-[22px] rounded-[var(--radius-review-panel)] border border-review-card-border px-8 py-7">
            <div className="flex items-center justify-between gap-4">
              <span className="text-label-xs font-bold tracking-label">THIS WAVE&apos;S RULE</span>
              <button type="button" className="uic-review-chip uic-review-chip-sm" onClick={() => setRuleOpen((v) => !v)} aria-expanded={ruleOpen}>
                {ruleOpen ? "Collapse" : "Expand"}
              </button>
            </div>
            {ruleOpen ? <RuleOpenLines rule={d.rule} highlight={cited} /> : <FoldedRule rule={d.rule} />}
            {proposing === "idle" ? (
              <button
                type="button"
                className="uic-review-chip uic-review-chip-yellow !min-h-[var(--height-review-chip)] self-start !px-[22px]"
                onClick={() => {
                  setRuleOpen(true);
                  setProposing("form");
                }}
              >
                Propose a rule change
              </button>
            ) : null}
            {proposing === "form" && ruleOpen ? (
              <ProposeForm
                rule={d.rule}
                billId={d.billId}
                onCancel={() => setProposing("idle")}
                onSend={async (line, text, why) => {
                  const ok = await c.propose(line, text, why);
                  if (ok) setProposing("sent");
                  return ok;
                }}
              />
            ) : null}
            {proposing === "sent" && ruleOpen ? <ProposalSent /> : null}
          </div>

          <div id="quotes" className="flex scroll-mt-6 flex-col gap-1.5">
            <Label className="mb-2">FOCUS QUOTES</Label>
            {d.quotes.length === 0 ? <p className="m-0 text-[length:var(--text-review-field)] text-muted">No focus quote was saved for this field. Read the document beside it.</p> : null}
            {d.quotes.map((q, i) => (
              <a
                key={i}
                href={`#q${i + 1}`}
                onClick={() => setActive(i + 1)}
                className={`-mx-[18px] flex items-baseline gap-5 rounded-[var(--radius-review-quote)] px-[18px] py-4 text-foreground no-underline ${active === i + 1 ? "bg-[rgb(63_191_167/0.1)]" : ""}`}
              >
                <span className={`font-mono text-[length:var(--text-body-md)] font-bold tracking-[0.1em] ${active === i + 1 ? "text-review-mint" : "text-accent"}`}>
                  {String(i + 1).padStart(2, "0")}
                </span>
                <span className="flex flex-col gap-2.5">
                  <QuoteText q={q} />
                  {q.found !== false && d.hasText ? <span className="text-body-sm font-semibold text-review-mint">Show in the bill →</span> : null}
                </span>
              </a>
            ))}
          </div>

          {c.stage === "answer" && !flagging && d.sweep ? (
            <LinesThatMatter
              sweep={d.sweep}
              active={activeSweep}
              onPick={(n) => {
                setActiveSweep(n);
                document.getElementById(`s${n}`)?.scrollIntoView({ block: "center", behavior: "smooth" });
              }}
            />
          ) : null}

          {c.stage === "answer" && !flagging ? (
            <div className="uic-review-glass sticky bottom-6 z-[2] -mx-[22px] flex flex-col gap-5 rounded-[var(--radius-review-panel)] p-[22px]">
              <span className="text-label-xs font-bold tracking-label">YOUR ANSWER</span>
              <ChoiceButtons choices={d.rule.choices} value={c.pick} onPick={c.setPick} />
              {c.pick ? (
                <>
                  <label className="flex flex-col gap-2.5 text-body-sm font-semibold text-muted">
                    Why?
                    <input type="text" value={c.why} onChange={(e) => c.setWhy(e.target.value)} placeholder="One line on what decided it" className="uic-review-field" />
                  </label>
                  <div className="flex flex-wrap items-center gap-5">
                    <button type="button" onClick={() => void c.record()} disabled={!c.pick || c.busy} className="uic-review-btn !px-11 !py-4">
                      RECORD ANSWER
                    </button>
                    <span className="text-body-sm font-semibold text-muted">The draft stays hidden until you record yours.</span>
                  </div>
                </>
              ) : null}
              <span className="text-label-xs font-semibold text-muted">
                Keys: <b className="text-foreground">1</b> Yes ·{" "}
                {d.rule.choices.includes("Somewhat") ? (
                  <>
                    <b className="text-foreground">2</b> Somewhat · <b className="text-foreground">3</b> No
                  </>
                ) : (
                  <>
                    <b className="text-foreground">2</b> No
                  </>
                )}{" "}
                · <b className="text-foreground">Enter</b> record · <b className="text-foreground">← →</b> quotes
              </span>
            </div>
          ) : null}

          {c.stage === "thread" && a ? (
            <div className="flex flex-col gap-4">
              <div className="flex flex-wrap items-center gap-7">
                <span className="text-label-xs font-bold tracking-label">
                  YOU · <span className="font-mono text-[length:var(--text-review-body)] tracking-[0.1em]">{a.first}</span>
                </span>
                <span className="text-label-xs font-bold tracking-label text-accent">
                  DRAFT · <span className="font-mono text-[length:var(--text-review-body)] tracking-[0.1em]">{draft}</span>
                </span>
              </div>
              {a.exchange.map((m, i) => (
                <Bubble key={i} m={m} rule={d.rule} onCiteRule={citeRule} onCiteQuote={citeQuote} />
              ))}
              {a.offline && !modelSpoke ? <OfflineBox answer={a.first} planned={a.offlinePlanned} onRecord={() => void c.recordPending()} busy={c.busy} /> : null}
              {a.failed ? (
                <div role="status" className="flex flex-col gap-2.5 rounded-[var(--radius-review-bubble)] border border-[var(--color-review-warning-border)] px-[22px] py-5">
                  <span className="text-[length:var(--text-review-label-mobile)] font-bold tracking-label text-review-yellow">UIC’S AI MODEL COULDN’T ANSWER</span>
                  <div className="flex flex-wrap gap-3">
                    <button type="button" className="uic-review-chip uic-review-chip-accent" onClick={() => void c.retry()}>
                      Try again
                    </button>
                    <button type="button" className="uic-review-chip" onClick={() => void c.recordPending()}>
                      Record {a.first} for now
                    </button>
                  </div>
                </div>
              ) : null}
              {(jobRunning || waitingForModel) && !a.offline ? <CheckingLoader ahead={a.job?.ahead ?? 0} /> : null}
              {modelSpoke && !a.replied && !jobRunning ? (
                <form
                  className="flex items-center gap-2.5"
                  onSubmit={(e) => {
                    e.preventDefault();
                    void c.reply(reply);
                    setReply("");
                  }}
                >
                  <input
                    type="text"
                    value={reply}
                    onChange={(e) => setReply(e.target.value)}
                    placeholder="Push back, or ask why"
                    aria-label="Reply to UIC’s AI model"
                    className="uic-review-field min-w-0 flex-1"
                  />
                  <button
                    type="submit"
                    className="uic-review-btn !px-[26px] !py-0 !text-[length:var(--text-review-field)] !font-semibold !normal-case !tracking-normal min-h-[var(--height-review-field)]"
                  >
                    Send
                  </button>
                </form>
              ) : null}
              {modelSpoke && !jobRunning ? (
                <div className="flex flex-wrap gap-3 pt-1">
                  <button type="button" disabled={c.busy} className="uic-review-choice uic-review-tier-no !min-w-0" onClick={() => void c.settle("keep")}>
                    Keep {a.first}
                  </button>
                  <button type="button" disabled={c.busy} aria-pressed="true" className="uic-review-choice uic-review-tier-yes !min-w-0" onClick={() => void c.settle("change")}>
                    Change to {draft}
                  </button>
                </div>
              ) : null}
            </div>
          ) : null}

          {c.stage === "done" && a ? (
            <div className="flex flex-col gap-3.5">
              <span className="text-label-xs font-bold tracking-label text-accent">RECORDED</span>
              <p className="m-0 text-[22px] font-semibold leading-[34px]">{doneText(a).title}</p>
              <p className="m-0 text-[length:var(--text-review-field)] font-light leading-[26px]">{doneText(a).body}</p>
              <div className="mt-1.5 flex flex-wrap gap-3">
                <button type="button" onClick={onAdvance} className="uic-review-btn !px-11 !py-4">
                  {isLast ? "FINISH WAVE" : "NEXT BILL · SAME QUESTION"}
                </button>
                <button type="button" onClick={() => void c.undo()} className="uic-review-btn uic-review-btn-outline !px-8 !py-[15px]">
                  UNDO
                </button>
              </div>
            </div>
          ) : null}
          {c.error ? (
            <p role="alert" className="m-0 text-body-sm font-semibold text-review-yellow">
              {c.error}
            </p>
          ) : null}
        </section>

        {/* Details above the document; the column stretches to the row so the document still sticks. */}
        <div className="flex min-w-0 flex-[1.15_1_560px] flex-col gap-6 self-stretch">
        <div id="details" className="scroll-mt-6">
          <DetailsCard key={`${d.itemId}-${detailsEdit}`} itemId={d.itemId} meShort={me.shortName} startEditing={detailsEdit > 0} onSaved={() => void c.reload()} />
        </div>
        <aside
          aria-label="Full document"
          className="flex h-[960px] max-h-[calc(100vh-48px)] min-w-0 flex-col overflow-hidden rounded-[var(--radius-review-card)] border border-review-card-border bg-[rgb(0_0_0/0.9)] lg:sticky lg:top-6"
        >
          <div className="h-[3px] shrink-0 bg-accent" />
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-review-divider py-4 pl-6 pr-5">
            <div className="flex flex-col gap-0.5">
              <span className="text-label-xs font-bold tracking-label">FULL DOCUMENT</span>
              {d.docMeta ? <span className="text-label-xs font-semibold text-muted">{d.docMeta}</span> : null}
            </div>
            <div className="flex items-center gap-2.5">
              <input
                type="search"
                value={query}
                onChange={(e) => {
                  setQuery(e.target.value);
                  window.setTimeout(() => document.querySelector("[data-search-hit]")?.scrollIntoView({ block: "center" }), 0);
                }}
                placeholder="Search"
                aria-label="Search the document"
                className="uic-review-field !h-[34px] !min-h-0 !w-[150px] !px-4 !text-body-sm !font-normal"
              />
              {d.link ? (
                <a href={d.link} target="_blank" rel="noopener noreferrer" className="uic-review-chip box-content !min-h-0 h-[34px] !rounded-[19px] !px-3.5 !text-label-xs !text-foreground">
                  Official page
                </a>
              ) : null}
            </div>
          </div>
          <div className="flex flex-1 flex-col gap-3.5 overflow-y-auto px-10 pb-12 pt-8 text-[length:var(--text-review-doc)] leading-[var(--leading-review-doc)] text-foreground-muted">
            {d.hasText ? (
              <DocumentText blocks={d.blocks} active={active} query={query} related={d.related} activeSweep={activeSweep} />
            ) : (
              <p className="m-0">The full text isn’t saved for this bill. Use the focus quotes, or open the official page.</p>
            )}
          </div>
        </aside>
        </div>
      </main>
    </div>
  );
}

/** The band over a bill: wave and question on the left; bill number, progress and status on the right. */
export function BillBand({
  waveN,
  totalWaves,
  title,
  question,
  n,
  total,
  segments,
  doneCount,
  status,
}: {
  waveN: number;
  totalWaves: number;
  title: string;
  question: string;
  n: number;
  total: number;
  segments: string[];
  doneCount: number;
  status: string;
}) {
  return (
    <div className="flex flex-wrap items-end justify-between gap-12 border-b border-review-divider py-[72px]">
      <div className="flex flex-col">
        <Label className="mb-[22px]">
          WAVE {waveN} OF {totalWaves}
        </Label>
        <h1 className="uic-review-title m-0">{title}</h1>
        <p className="mb-0 mt-[18px] text-[length:var(--text-review-question-sm)] font-semibold leading-[var(--leading-review-question-sm)] text-foreground">{question}</p>
      </div>
      <div className="flex min-w-0 flex-[0_1_360px] flex-col items-end gap-4 pb-1.5">
        <span className="font-mono text-[length:var(--text-review-body)] font-bold tracking-[0.1em]">
          BILL {n} OF {total}
        </span>
        <Segments states={segments} current={n - 1} />
        <span className="text-body-sm font-semibold text-muted">
          {doneCount} done · {total - doneCount} to go
        </span>
        <span className="text-body-sm font-semibold text-review-mint">{status}</span>
      </div>
    </div>
  );
}

export function OfflineBox({ answer, planned, onRecord, busy, compact = false }: { answer: string; planned?: boolean; onRecord: () => void; busy: boolean; compact?: boolean }) {
  return (
    <div role="status" className={`flex flex-col gap-2.5 rounded-[var(--radius-review-bubble)] border border-[var(--color-review-warning-border)] ${compact ? "px-4 py-3.5" : "px-[22px] py-5"}`}>
      <span className="text-[length:var(--text-review-label-mobile)] font-bold tracking-label text-review-yellow">UIC’S AI MODEL IS OFFLINE</span>
      <p className={`m-0 ${compact ? "text-[length:var(--text-body-md)] leading-[23px]" : "text-[length:var(--text-review-field)] leading-[26px]"}`}>
        {planned ? "It’s busy with the overnight answer check, so it can’t push back right now." : "It can’t push back right now."} Record your answer for now and keep going. When it’s back, this bill
        comes back to you with its pushback, so you can keep or change your answer.
      </p>
      <div className="flex flex-wrap gap-3 pt-2">
        <button type="button" disabled={busy} onClick={onRecord} aria-pressed="true" className="uic-review-choice uic-review-tier-yes !min-w-0">
          Record {answer} for now
        </button>
      </div>
    </div>
  );
}

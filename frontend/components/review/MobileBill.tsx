"use client";

import { useRef, useState } from "react";

import { OfflineBox, billStatusText } from "@/components/review/DesktopBill";
import { DocumentText } from "@/components/review/DocumentText";
import { ProposalSent, ProposeForm } from "@/components/review/ProposeForm";
import { ReviewWater } from "@/components/review/ReviewWater";
import { DetailsSheetBody } from "@/components/review/DetailsCard";
import { FlagLink, FlagPanel } from "@/components/review/FlagDocument";
import { LinesThatMatter } from "@/components/review/LinesThatMatter";
import { useReviewSession } from "@/components/review/ReviewSession";
import { Bubble, CheckingLoader, ChoiceButtons, QuoteText, TierPill } from "@/components/review/ui";
import { reviewWater } from "@/lib/design/tokens";
import { STATE_NAMES } from "@/lib/map/state-codes";
import type { ItemState, Tier } from "@/lib/review/api";
import { doneText, type BillController } from "@/lib/review/use-bill";

/** "CALIFORNIA · 2019–2020 · RESOLUTION" -> "CA · 2019", as the mobile header shows it. */
export function shortPlace(place: string): string {
  const [state = "", when = ""] = place.split(" · ");
  const name = state.trim().toLowerCase();
  const code =
    name === "united states" || name === "federal"
      ? "US"
      : Object.entries(STATE_NAMES).find(([, n]) => n.toLowerCase() === name)?.[0] ?? state;
  const year = /\d{4}/.exec(when)?.[0] ?? when;
  return [code, year].filter(Boolean).join(" · ");
}

/**
 * Mobile bill screen: the page never scrolls, only the bill does. Water fills the bottom
 * third; the bill text sits on a frosted layer. The answer drawer drags or taps open and
 * closed with a springy overshoot (off under reduced motion, via `uic-review-drawer`).
 */
export function MobileBill({
  c,
  waterOn,
  isLast,
  onAdvance,
  liveSegments,
}: {
  c: BillController;
  waterOn: boolean;
  isLast: boolean;
  onAdvance: () => void;
  liveSegments?: ItemState[];
}) {
  const d = c.detail!;
  const a = c.answer;
  const base = liveSegments && liveSegments.length === d.segments.length ? liveSegments : d.segments;
  const [closed, setClosed] = useState(false);
  const [dragDy, setDragDy] = useState(0);
  const [dragging, setDragging] = useState(false);
  const [ruleOpen, setRuleOpen] = useState(false);
  const [cited, setCited] = useState<Tier | null>(null);
  const [active, setActive] = useState(0);
  const [proposing, setProposing] = useState<"idle" | "form" | "sent">("idle");
  const [reply, setReply] = useState("");
  const [flagging, setFlagging] = useState(false);
  const [activeSweep, setActiveSweep] = useState(0);
  const [details, setDetails] = useState<"closed" | "read" | "edit">("closed");
  const { me } = useReviewSession();
  const drag = useRef<{ y0: number; t0: number; moved: boolean; id: number; el: Element } | null>(null);
  const dragged = useRef(false);

  const jobRunning = !!a?.job && (a.job.status === "queued" || a.job.status === "running");
  const modelSpoke = !!a?.exchange.some((m) => m.who === "model");
  const lastIsYou = a ? a.exchange[a.exchange.length - 1]?.who === "you" : false;
  const segments = base.map((s, i) => (i === d.n - 1 && c.stage === "done" ? "done" : s));

  const goQuote = (n: number) => {
    setActive(n);
    setClosed(true);
    document.getElementById(`mq${n}`)?.scrollIntoView({ block: "center", behavior: "smooth" });
  };

  const transform = closed
    ? `translateY(calc(100% - var(--size-review-drawer-peek) + ${Math.max(-240, dragDy)}px))`
    : `translateY(${dragDy < 0 ? dragDy * 0.25 : dragDy}px)`;

  const collapsed = billStatusText(c).replace("talking it through with UIC’s AI model", "the AI model replied");

  return (
    // Full screen above the review nav and footer: the page never scrolls, only the bill.
    <div className="fixed inset-0 z-40 flex flex-col overflow-clip bg-background">
      <div className="relative z-[1] h-[3px] shrink-0 bg-accent" aria-hidden="true" />
      <div className="pointer-events-none absolute inset-0 z-0" aria-hidden="true">
        <ReviewWater level={reviewWater.level.mobileBill} strength="mobile" on={waterOn} />
      </div>

      <header className="relative z-[1] flex shrink-0 flex-col gap-2.5 border-b border-review-divider bg-background px-5 pb-3.5 pt-4">
        <div className="flex items-center justify-between gap-3">
          <span className="text-[length:var(--text-review-label-mobile)] font-bold uppercase tracking-[2.5px] text-accent">{d.rule.short}</span>
          <span className="flex gap-2">
            <button type="button" onClick={() => setDetails("read")} className="uic-review-chip !min-h-8 !px-3.5 !text-[length:var(--text-review-label-mobile)] !font-bold !tracking-[2px]">
              DETAILS
            </button>
            <button type="button" onClick={() => setRuleOpen(true)} className="uic-review-chip !min-h-8 !px-3.5 !text-[length:var(--text-review-label-mobile)] !font-bold !tracking-[2px]">
              RULE
            </button>
          </span>
        </div>
        <div className="flex items-baseline justify-between gap-3">
          <div className="flex min-w-0 items-baseline gap-3">
            <span className="truncate font-mono text-[22px] font-semibold tracking-[0.2em]">{d.billId}</span>
            <span className="shrink-0 font-roboto text-label-xs font-semibold tracking-[0.08em] text-muted">{shortPlace(d.place)}</span>
          </div>
          <span className="font-mono text-label-xs font-bold text-muted">
            {d.n} / {d.total}
          </span>
        </div>
        <div role="presentation" className="flex gap-1">
          {segments.map((s, i) => (
            <div key={i} className={`h-1 flex-1 rounded-sm ${s === "done" ? "bg-accent" : i === d.n - 1 ? "bg-foreground" : "bg-review-card-border"}`} />
          ))}
        </div>
      </header>

      <main
        aria-label="Bill"
        className={`uic-review-frost relative z-[1] flex min-h-0 flex-1 flex-col gap-3 overflow-y-auto px-5 pt-[22px] text-[length:var(--text-review-field)] leading-[26px] text-foreground-muted ${closed ? "pb-[120px]" : "pb-[380px]"}`}
      >
        {d.sentBack ? (
          <div className="flex flex-col gap-2 rounded-[18px] border border-review-yellow/60 px-4 py-3.5">
            <span className="text-[10px] font-bold tracking-[2.5px] text-review-yellow">SENT BACK FROM THE SITE · {d.sentBack.by.toUpperCase()}</span>
            <p className="m-0 text-[length:var(--text-body-md)] leading-[23px] text-foreground">“{d.sentBack.note}”</p>
          </div>
        ) : null}
        <section id="quotes" aria-label="Focus quotes" className="flex scroll-mt-3 flex-col gap-1.5 pt-1.5">
          <span className="mb-1.5 text-[10px] font-bold tracking-[2.5px] text-muted">FOCUS QUOTES</span>
          {d.quotes.map((q, i) => (
            <div key={i}>
              {i > 0 ? <div aria-hidden="true" className="h-px bg-[rgb(255_255_255/0.08)]" /> : null}
              <a
                href={`#mq${i + 1}`}
                onClick={(e) => {
                  e.preventDefault();
                  goQuote(i + 1);
                }}
                className={`-mx-4 flex flex-col gap-2.5 rounded-[var(--radius-review-bubble)] px-4 pb-4 pt-[18px] text-foreground no-underline ${active === i + 1 ? "bg-[rgb(63_191_167/0.1)]" : ""}`}
              >
                <span className={`font-mono text-body-sm font-bold tracking-[0.1em] ${active === i + 1 ? "text-review-mint" : "text-accent"}`}>{String(i + 1).padStart(2, "0")}</span>
                <QuoteText q={q} className="text-[length:var(--text-review-quote-mobile)] font-light leading-[var(--leading-review-quote-mobile)]" />
                {d.hasText ? <span className="text-label-xs font-semibold text-review-mint">Show in the bill ↓</span> : null}
              </a>
            </div>
          ))}
        </section>
        {c.stage === "answer" && d.sweep ? (
          <LinesThatMatter
            compact
            sweep={d.sweep}
            active={activeSweep}
            onPick={(n) => {
              setActiveSweep(n);
              document.getElementById(`ms${n}`)?.scrollIntoView({ block: "center", behavior: "smooth" });
            }}
          />
        ) : null}
        <div className="mb-2 mt-7 flex items-center gap-3 text-[10px] font-bold tracking-[2.5px] text-muted">
          <span>FULL TEXT</span>
          <span className="h-px flex-1 bg-[rgb(255_255_255/0.12)]" />
        </div>
        {d.hasText ? (
          <DocumentText blocks={d.blocks} active={active} query="" related={d.related} compact idPrefix="mq" activeSweep={activeSweep} sweepPrefix="ms" />
        ) : (
          <p className="m-0">The full text isn’t saved for this bill.{d.link ? " " : ""}{d.link ? <a href={d.link} target="_blank" rel="noopener noreferrer" className="text-review-mint">Open the official page</a> : null}</p>
        )}
      </main>

      <section
        aria-label="Your answer"
        data-state={closed ? "closed" : "open"}
        className="uic-review-glass uic-review-drawer absolute inset-x-0 bottom-[calc(-1*var(--size-review-drawer-overshoot))] z-[4] flex max-h-[640px] flex-col gap-3 rounded-t-[var(--radius-review-card)] !border-b-0 px-5 pb-[104px] shadow-[0_-12px_32px_rgba(0,0,0,0.35)] will-change-transform"
        style={{ transform, transition: dragging ? "none" : undefined }}
      >
        <div
          className="flex shrink-0 cursor-grab touch-none flex-col gap-1.5"
          onPointerDown={(e) => {
            drag.current = { y0: e.clientY, t0: performance.now(), moved: false, id: e.pointerId, el: e.currentTarget };
            dragged.current = false;
          }}
          onPointerMove={(e) => {
            const g = drag.current;
            if (!g) return;
            const dy = e.clientY - g.y0;
            if (Math.abs(dy) > 6) {
              if (!g.moved) {
                try {
                  (g.el as HTMLElement).setPointerCapture(g.id);
                } catch {
                  /* ignore */
                }
              }
              g.moved = true;
              dragged.current = true;
              setDragging(true);
              setDragDy(dy);
            }
          }}
          onPointerUp={(e) => {
            const g = drag.current;
            drag.current = null;
            if (!g || !g.moved) return;
            const dy = e.clientY - g.y0;
            const v = dy / Math.max(1, performance.now() - g.t0);
            let next = closed;
            if (dy > 60 || v > 0.5) next = true;
            else if (dy < -60 || v < -0.5) next = false;
            setDragging(false);
            setDragDy(0);
            setClosed(next);
          }}
          onPointerCancel={() => {
            drag.current = null;
            setDragging(false);
            setDragDy(0);
          }}
        >
          <button
            type="button"
            aria-expanded={!closed}
            aria-label={closed ? "Open your answer" : "Hide your answer"}
            onClick={() => {
              if (dragged.current) {
                dragged.current = false;
                return;
              }
              setClosed((v) => !v);
            }}
            className="flex h-[26px] w-full items-center justify-center"
          >
            <span className="h-1 w-10 rounded-sm bg-[rgb(255_255_255/0.35)]" />
          </button>
          <button type="button" tabIndex={-1} onClick={() => setClosed((v) => !v)} className="flex min-h-11 items-center justify-between gap-3 text-left text-foreground">
            <span className="flex flex-col gap-1">
              <span className="text-[10px] font-bold tracking-[2.5px] text-muted">YOUR ANSWER</span>
              <span className="text-[length:var(--text-body-md)] font-semibold">{collapsed}</span>
            </span>
            <span className="text-[length:var(--text-review-label-mobile)] font-bold tracking-[2px] text-review-mint">{closed ? "OPEN ↑" : "HIDE ↓"}</span>
          </button>
        </div>

        <div aria-hidden={closed} className={`flex flex-col gap-3 overflow-y-auto transition-opacity ${closed ? "opacity-0" : "opacity-100"}`}>
          {c.stage === "answer" ? (
            <>
              <span className="text-[10px] font-bold uppercase tracking-[2.5px] text-muted">{d.rule.question}</span>
              <ChoiceButtons choices={d.rule.choices} value={c.pick} onPick={c.setPick} size="sm" />
              {c.pick ? (
                <>
                  <input type="text" value={c.why} onChange={(e) => c.setWhy(e.target.value)} placeholder="Why? One line" aria-label="Why?" className="uic-review-field !min-h-11 !px-[18px] !text-[length:var(--text-body-md)]" />
                  <button type="button" disabled={c.busy} onClick={() => void c.record()} className="uic-review-btn !h-12 w-full !py-0">
                    RECORD ANSWER
                  </button>
                </>
              ) : null}
              <FlagLink onOpen={() => setFlagging(true)} />
            </>
          ) : null}

          {c.stage === "thread" && a ? (
            <>
              <div className="flex gap-[18px] text-[length:var(--text-review-label-mobile)] font-bold tracking-[2px]">
                <span>
                  YOU · <span className="font-mono text-[length:var(--text-body-md)]">{a.first}</span>
                </span>
                <span className="text-accent">
                  DRAFT · <span className="font-mono text-[length:var(--text-body-md)]">{d.draft}</span>
                </span>
              </div>
              {a.exchange
                .filter((m) => m.who === "model" || a.exchange.indexOf(m) > 0)
                .map((m, i) => (
                  <Bubble
                    key={i}
                    m={m}
                    rule={d.rule}
                    compact
                    onCiteRule={(t) => {
                      setCited(t);
                      setRuleOpen(true);
                    }}
                    onCiteQuote={goQuote}
                  />
                ))}
              {a.offline && !modelSpoke ? <OfflineBox answer={a.first} planned={a.offlinePlanned} onRecord={() => void c.recordPending()} busy={c.busy} compact /> : null}
              {(jobRunning || (lastIsYou && !a.offline && !a.failed)) && !a.offline ? <CheckingLoader ahead={a.job?.ahead ?? 0} compact /> : null}
              {a.failed ? (
                <div className="flex gap-2">
                  <button type="button" className="uic-review-chip uic-review-chip-accent" onClick={() => void c.retry()}>Try again</button>
                  <button type="button" className="uic-review-chip" onClick={() => void c.recordPending()}>Record {a.first} for now</button>
                </div>
              ) : null}
              {modelSpoke && !jobRunning ? (
                <>
                  <div className="grid grid-cols-2 gap-2">
                    <button type="button" disabled={c.busy} className="uic-review-choice uic-review-tier-no !min-h-11 !min-w-0 !px-2 !text-body-sm" onClick={() => void c.settle("keep")}>
                      Keep {a.first}
                    </button>
                    <button type="button" disabled={c.busy} aria-pressed="true" className="uic-review-choice uic-review-tier-yes !min-h-11 !min-w-0 !border-0 !px-2 !text-body-sm" onClick={() => void c.settle("change")}>
                      Change to {d.draft}
                    </button>
                  </div>
                  {!a.replied ? (
                    <form
                      onSubmit={(e) => {
                        e.preventDefault();
                        void c.reply(reply);
                        setReply("");
                      }}
                    >
                      <input type="text" value={reply} onChange={(e) => setReply(e.target.value)} placeholder="Push back, or ask why" aria-label="Reply to UIC’s AI model" enterKeyHint="send" className="uic-review-field !min-h-11 !px-[18px] !text-[length:var(--text-body-md)]" />
                    </form>
                  ) : null}
                </>
              ) : null}
            </>
          ) : null}

          {c.stage === "done" && a ? (
            <>
              <span className="text-[10px] font-bold tracking-[2.5px] text-accent">RECORDED</span>
              <p className="m-0 text-[17px] font-semibold leading-[26px]">{doneText(a).title}</p>
              <div className="grid grid-cols-[2fr_1fr] gap-2">
                <button type="button" onClick={onAdvance} className="uic-review-btn !h-12 !px-2 !py-0 !tracking-[2.5px]">
                  {isLast ? "FINISH WAVE" : "NEXT BILL"}
                </button>
                <button type="button" onClick={() => void c.undo()} className="uic-review-btn uic-review-btn-outline !h-12 !px-2 !py-0 !tracking-[2.5px]">
                  UNDO
                </button>
              </div>
            </>
          ) : null}
          {c.error ? <p role="alert" className="m-0 text-body-sm font-semibold text-review-yellow">{c.error}</p> : null}
        </div>
      </section>

      {flagging ? (
        <div className="absolute inset-0 z-[5] flex flex-col justify-end bg-[rgb(0_0_0/0.35)]" onClick={(e) => e.target === e.currentTarget && setFlagging(false)}>
          <div role="dialog" aria-modal="true" aria-label="This document doesn’t belong" className="uic-review-glass flex max-h-[85%] flex-col gap-4 overflow-y-auto rounded-t-[var(--radius-review-card)] !border-b-0 px-[22px] pb-[34px] pt-3 shadow-[0_-12px_32px_rgba(0,0,0,0.35)]">
            <div aria-hidden="true" className="h-1 w-10 self-center rounded-sm bg-[rgb(255_255_255/0.25)]" />
            <FlagPanel
              compact
              isManager={me.isRuleManager}
              onSend={c.flag}
              onCancel={() => setFlagging(false)}
              onOpenDetails={() => {
                setFlagging(false);
                setDetails("edit");
              }}
            />
          </div>
        </div>
      ) : null}

      {details !== "closed" ? (
        <div className="absolute inset-0 z-[5] flex flex-col justify-end bg-[rgb(0_0_0/0.35)]" onClick={(e) => e.target === e.currentTarget && setDetails("closed")}>
          <div role="dialog" aria-modal="true" aria-label="Details" className="uic-review-glass flex max-h-[85%] flex-col gap-4 overflow-y-auto rounded-t-[var(--radius-review-card)] !border-b-0 px-[22px] pb-[34px] pt-3 shadow-[0_-12px_32px_rgba(0,0,0,0.35)]">
            <div aria-hidden="true" className="h-1 w-10 self-center rounded-sm bg-[rgb(255_255_255/0.25)]" />
            <DetailsSheetBody itemId={d.itemId} billId={d.billId} meShort={me.shortName} startEditing={details === "edit"} onClose={() => setDetails("closed")} />
          </div>
        </div>
      ) : null}

      {ruleOpen ? (
        <div className="absolute inset-0 z-[5] flex flex-col justify-end bg-[rgb(0_0_0/0.35)]" onClick={(e) => e.target === e.currentTarget && setRuleOpen(false)}>
          <div role="dialog" aria-modal="true" aria-label="The rule" className="uic-review-glass flex max-h-[85%] flex-col gap-4 overflow-y-auto rounded-t-[var(--radius-review-card)] !border-b-0 px-[22px] pb-[34px] pt-3 shadow-[0_-12px_32px_rgba(0,0,0,0.35)]">
            <div aria-hidden="true" className="h-1 w-10 self-center rounded-sm bg-[rgb(255_255_255/0.25)]" />
            <div className="flex items-center justify-between">
              <span className="text-[length:var(--text-review-label-mobile)] font-bold uppercase tracking-[2.5px]">THE RULE · {d.rule.short}</span>
              <button type="button" onClick={() => setRuleOpen(false)} className="uic-review-chip !min-h-8 !px-3.5 !text-[length:var(--text-review-label-mobile)] !font-bold !tracking-[2px]">
                CLOSE
              </button>
            </div>
            <div className="flex flex-col gap-3.5 text-[length:var(--text-body-md)] leading-[23px]">
              {d.rule.lines.map((l) => (
                <div key={l.tier + l.text.slice(0, 10)} className={cited === l.tier ? "-mx-2 -my-1.5 rounded-[10px] bg-[var(--color-review-focus-fill)] px-2 py-1.5 outline outline-1 outline-accent" : ""}>
                  <span className="mb-1.5 inline-block">
                    <TierPill tier={l.tier} size="sheet" />
                  </span>
                  <br />
                  {l.phone ?? l.text}
                </div>
              ))}
            </div>
            <div className="flex flex-col gap-3.5 border-t border-review-divider pt-[18px]">
              {proposing === "idle" ? (
                <button type="button" onClick={() => setProposing("form")} className="uic-review-chip uic-review-chip-yellow !min-h-[var(--height-review-chip)] self-start !px-5">
                  Propose a rule change
                </button>
              ) : null}
              {proposing === "form" ? (
                <ProposeForm
                  compact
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
              {proposing === "sent" ? <ProposalSent compact /> : null}
            </div>
          </div>
        </div>
      ) : null}
    </div>
  );
}

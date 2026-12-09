"use client";

import type { ExchangeMessage, LineTier, Quote, Rule, Tier } from "@/lib/review/api";
import { TIER_CLASS } from "@/lib/review/api";
import { useReviewSession } from "@/components/review/ReviewSession";

export function Label({ children, className, as: As = "span" }: { children: React.ReactNode; className?: string; as?: "span" | "p" | "h2" | "h3" }) {
  return <As className={`uic-review-label ${className ?? ""}`}>{children}</As>;
}

/** size: "md" desktop, "card" mobile rule card (2px 18px), "sheet" mobile rule sheet (1px 14px, 12px). */
export function TierPill({ tier, size = "md" }: { tier: LineTier; size?: "md" | "card" | "sheet" }) {
  const sz = size === "card" ? "!px-[18px]" : size === "sheet" ? "!px-3.5 !py-px !text-label-xs !leading-[23px]" : "";
  return <span className={`uic-review-tier-pill ${TIER_CLASS[tier]} ${sz}`}>{tier === "New" ? "Added" : tier}</span>;
}

/** The full rule: tier pills beside each line (wave start, next wave). */
export function RuleGrid({ rule, compact = false }: { rule: Rule; compact?: boolean }) {
  if (compact) {
    return (
      <div className="flex flex-col gap-6 text-[length:var(--text-review-field)] leading-[1.625rem]">
        {rule.lines.map((l) => (
          <div key={l.tier + l.text.slice(0, 12)} className="flex flex-col gap-2.5">
            <TierPill tier={l.tier} size="card" />
            <span>{l.text}</span>
          </div>
        ))}
      </div>
    );
  }
  return (
    <div className="grid grid-cols-[130px_minmax(0,1fr)] items-start gap-x-7 gap-y-8 text-[length:var(--text-review-body)] leading-[var(--leading-review-body)]">
      {rule.lines.map((l) => (
        <RuleRow key={l.tier + l.text.slice(0, 12)} tier={l.tier} text={l.text} />
      ))}
    </div>
  );
}

function RuleRow({ tier, text }: { tier: LineTier; text: string }) {
  return (
    <>
      <TierPill tier={tier} />
      <span>{text}</span>
    </>
  );
}

const TIER_TEXT: Record<LineTier, string> = {
  Yes: "text-accent",
  Somewhat: "text-review-yellow",
  No: "text-foreground",
  New: "text-review-mint",
};

/** The rule on a bill screen, opened: bold tier names, a highlight on the cited line. */
export function RuleOpenLines({ rule, highlight }: { rule: Rule; highlight: LineTier | null }) {
  return (
    <div className="grid grid-cols-[92px_minmax(0,1fr)] gap-x-[18px] gap-y-3.5 text-[length:var(--text-body-md)] leading-6">
      {rule.lines.map((l) => (
        <RuleOpenRow key={l.tier + l.text.slice(0, 12)} tier={l.tier} text={l.bill ?? l.text} on={highlight === l.tier} />
      ))}
    </div>
  );
}

function RuleOpenRow({ tier, text, on }: { tier: LineTier; text: string; on: boolean }) {
  return (
    <>
      <span className={`font-bold ${TIER_TEXT[tier]}`}>{tier === "New" ? "Added" : tier}</span>
      <span
        id={`rule-line-${tier}`}
        className={`rounded-md ${on ? "bg-[var(--color-review-cite-fill)] outline outline-1 outline-offset-4 outline-accent" : ""}`}
      >
        {text}
      </span>
    </>
  );
}

/** The rule folded to one line ("**Yes** when …. Consultation from outside is **No**."). */
export function FoldedRule({ rule }: { rule: Rule }) {
  return (
    <p className="m-0 text-[length:var(--text-body-md)] leading-6 text-foreground-muted">
      {rule.folded.map((f, i) => (
        <span key={i}>
          <b className={f.tier === "Yes" ? "text-accent" : f.tier === "Somewhat" ? "text-review-yellow" : ""}>{f.tier}</b>
          {f.after}
        </span>
      ))}
    </p>
  );
}

export function QuoteText({ q, className }: { q: Quote; className?: string }) {
  return (
    <span className={className ?? "uic-review-quote"}>
      “{q.pre}
      <span className="uic-review-quote-mark">{q.mark}</span>
      {q.post}”
    </span>
  );
}

export function ChoiceButtons({
  choices,
  value,
  onPick,
  size = "lg",
}: {
  choices: Tier[];
  value: Tier | null;
  onPick: (t: Tier) => void;
  size?: "lg" | "sm";
}) {
  return (
    <div className={size === "sm" ? "grid grid-cols-3 gap-2" : "flex flex-wrap gap-3"} role="group" aria-label="Your answer">
      {choices.map((c) => (
        <button
          key={c}
          type="button"
          aria-pressed={value === c}
          onClick={() => onPick(c)}
          className={`uic-review-choice ${TIER_CLASS[c]} ${size === "sm" ? "!min-h-[46px] !min-w-0 !px-0 !text-[length:var(--text-body-md)]" : ""}`}
        >
          {c}
        </button>
      ))}
    </div>
  );
}

export function Bubble({
  m,
  rule,
  onCiteRule,
  onCiteQuote,
  compact = false,
}: {
  m: ExchangeMessage;
  rule?: Rule;
  onCiteRule?: (tier: Tier) => void;
  onCiteQuote?: (n: number) => void;
  compact?: boolean;
}) {
  const ai = m.who === "model";
  const hasLine = ai && m.ruleLine && !!rule?.lines.some((l) => l.tier === m.ruleLine);
  return (
    <div className={`flex flex-col ${compact ? "gap-2.5 rounded-2xl px-4 py-3.5" : "gap-2 px-5 py-4"} ${ai ? "uic-review-bubble-ai" : "uic-review-bubble-you"}`}>
      <span className={`font-bold text-muted ${compact ? "text-[10px] tracking-[2.5px]" : "text-[length:var(--text-review-label-mobile)] tracking-label"}`}>{ai ? "UIC’S AI MODEL" : "YOU"}</span>
      <p className={`m-0 ${compact ? "text-[length:var(--text-body-md)] leading-[23px]" : "text-[length:var(--text-review-field)] leading-[26px]"}`}>{m.text}</p>
      {ai && (hasLine || m.quote) ? (
        <div className={compact ? "flex flex-wrap items-start gap-2" : "mt-1 flex flex-wrap items-center gap-3.5 border-t border-[var(--color-review-ai-divider)] pt-1.5"}>
          {!compact ? <span className="pt-2.5 text-[length:var(--text-review-label-mobile)] font-bold tracking-label text-muted">THE MODEL USED</span> : null}
          {hasLine && onCiteRule ? (
            <button type="button" className={`uic-review-chip uic-review-chip-accent ${compact ? "uic-review-chip-xs" : "mt-2.5"}`} onClick={() => onCiteRule(m.ruleLine as Tier)}>
              The rule’s {m.ruleLine} line {compact ? "" : "↑"}
            </button>
          ) : null}
          {m.quote && onCiteQuote ? (
            // Design draws this one as a link with a border outside its height: 2px taller than the rule chip.
            <button type="button" className={`uic-review-chip uic-review-chip-accent ${compact ? "uic-review-chip-xs !min-h-[34px] !rounded-2xl" : "mt-2.5 !min-h-9"}`} onClick={() => onCiteQuote(m.quote as number)}>
              {compact ? "The passage ↑" : "The passage in the bill ↓"}
            </button>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}

export function CheckingLoader({ ahead, compact = false }: { ahead: number; compact?: boolean }) {
  if (ahead > 0) {
    return (
      <div role="status" className="flex flex-col gap-2 rounded-[var(--radius-review-bubble)] border border-review-card-border px-5 py-[18px]">
        <span className="text-[length:var(--text-review-label-mobile)] font-bold tracking-label">
          WAITING FOR UIC’S AI MODEL · {ahead} AHEAD OF YOU
        </span>
        <span className="text-body-sm leading-[22px] text-muted">It answers one reviewer at a time. Keep reading the bill while you wait.</span>
      </div>
    );
  }
  // Design: desktop 60px box + 1px border, faint fill, crest on the water; mobile 50px, no fill, no crest.
  return (
    <div
      role="status"
      aria-label="UIC’s AI model is checking the rule"
      className={`relative box-content overflow-hidden border border-[var(--color-review-ai-border)] ${
        compact ? "h-[50px] rounded-[var(--radius-review-quote)]" : "h-[60px] rounded-[var(--radius-review-bubble)] bg-[var(--color-review-checking-fill)]"
      }`}
    >
      <div className={compact ? "uic-review-fill uic-review-fill-flat" : "uic-review-fill"} />
      <span
        className={`absolute inset-0 flex items-center font-bold text-foreground ${
          compact ? "pl-4 text-[10px] tracking-[2.5px]" : "pl-5 text-[length:var(--text-review-label-mobile)] tracking-label"
        }`}
      >
        UIC’S AI MODEL IS CHECKING THE RULE
      </span>
    </div>
  );
}

export function Segments({ states, current }: { states: string[]; current: number }) {
  return (
    <div role="presentation" className="flex w-full gap-1.5">
      {states.map((s, i) => (
        <div
          key={i}
          className={`h-1.5 flex-1 rounded-[3px] ${s === "done" ? "bg-accent" : i === current ? "bg-foreground" : "bg-review-card-border"}`}
        />
      ))}
    </div>
  );
}

export function ModelInfoTip({ open, onToggle, onHover }: { open: boolean; onToggle: () => void; onHover?: (on: boolean) => void }) {
  return (
    <span className="relative -my-3 ml-1 inline-flex align-middle">
      <button
        type="button"
        aria-label="About UIC's AI model"
        aria-expanded={open}
        onClick={onToggle}
        onMouseEnter={() => onHover?.(true)}
        onMouseLeave={() => onHover?.(false)}
        className="inline-flex size-9 items-center justify-center"
      >
        <span className="box-border inline-block size-5 rounded-full border-[1.5px] border-accent text-center font-mono text-label-xs font-bold leading-[17px] text-accent">i</span>
      </button>
      {open ? (
        // Desktop: a popover under the "i". Phones get ModelInfoNote in the flow instead.
        <span
          role="tooltip"
          className="absolute left-1/2 top-10 z-10 box-content hidden w-80 -translate-x-1/2 flex-col gap-2 rounded-[var(--radius-review-quote)] border border-[var(--color-review-info-border)] bg-[var(--color-review-info)] px-5 py-[18px] text-body-sm font-normal leading-[22px] text-foreground-muted shadow-[0_12px_32px_rgb(0_0_0/0.6)] lg:flex"
        >
          <ModelInfoText />
        </span>
      ) : null}
    </span>
  );
}

function ModelInfoText() {
  // Follows REVIEW_MODEL_PRIMARY: Claude first for the big review push, Qwen otherwise.
  const { model } = useReviewSession();
  const label = <span className="text-[length:var(--text-review-label-mobile)] font-bold tracking-label text-accent">UIC&apos;S AI MODEL</span>;
  if (model.primary === "claude") {
    return (
      <>
        {label}
        <span>
          For this first big review push it&apos;s Claude Opus 5.5, made by Anthropic. If Claude can&apos;t be reached, Qwen answers
          instead: an open model UIC hosts on its own server.
        </span>
        <span>
          To check your answer, the bill&apos;s text, its focus quotes and your answer and reason go to Anthropic. Your name and email
          don&apos;t. After the push, UIC switches back to Qwen, so the data stays with UIC.
        </span>
      </>
    );
  }
  return (
    <>
      {label}
      <span>It&apos;s Qwen, an open model that UIC hosts on its own local server.</span>
      <span>
        Self-hosting makes it sovereign and sustainable. We stay in control of the data, and we aren&apos;t adding to the demand
        for data centers or the water they use for cooling.
      </span>
    </>
  );
}

/** Phones: the same text as a note under the step, not a popover. */
export function ModelInfoNote({ open }: { open: boolean }) {
  if (!open) return null;
  return (
    <span role="note" className="flex flex-col gap-2 rounded-[var(--radius-review-quote)] border border-[var(--color-review-info-border)] bg-[var(--color-review-info)] px-[18px] py-4 text-body-sm leading-[22px] lg:hidden">
      <ModelInfoText />
    </span>
  );
}


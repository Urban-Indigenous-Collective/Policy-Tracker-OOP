"use client";

import { useState } from "react";

import type { LineTier, Rule } from "@/lib/review/api";

/** "Propose a rule change": which line, the wording, why. Sent with the bill, its quotes and any exchange. */
export function ProposeForm({
  rule,
  billId,
  onSend,
  onCancel,
  compact = false,
}: {
  rule: Rule;
  billId: string;
  onSend: (line: LineTier, text: string, why: string) => Promise<boolean>;
  onCancel: () => void;
  compact?: boolean;
}) {
  const [line, setLine] = useState<LineTier | null>(null);
  const [text, setText] = useState("");
  const [why, setWhy] = useState("");
  const [busy, setBusy] = useState(false);
  const options: { tier: LineTier; label: string }[] = [
    ...rule.lines.filter((l) => l.tier !== "New").map((l) => ({ tier: l.tier, label: l.tier as string })),
    { tier: "New", label: compact ? "New line" : "A new line" },
  ];
  const ready = !!line && text.trim().length >= 8 && !busy;

  const send = async () => {
    if (!ready || !line) return;
    setBusy(true);
    await onSend(line, text.trim(), why.trim());
    setBusy(false);
  };

  return (
    // Compact (mobile rule sheet): the sheet's own divider sits above, so no second border here.
    <div className={`flex flex-col ${compact ? "gap-3.5" : "gap-6 border-t border-review-divider pt-7"}`}>
      <span className={`font-bold text-review-yellow ${compact ? "text-[10px] tracking-[2.5px]" : "text-label-xs tracking-label"}`}>PROPOSE A RULE CHANGE</span>
      <p className={`m-0 text-foreground-muted ${compact ? "text-body-sm leading-[21px]" : "-mt-2 text-[length:var(--text-body-md)] leading-6"}`}>
        For when the rule itself seems wrong, not just this bill.{" "}
        {compact ? "Rule managers approve, edit or reject each one." : "Only rule managers see proposals, and they approve, edit or reject each one."}
      </p>
      <div role="group" aria-label="Which line of the rule" className="flex flex-col gap-2.5">
        {!compact ? <span className="text-body-sm font-semibold text-muted">Which line</span> : null}
        <div className={`flex flex-wrap ${compact ? "gap-1.5" : "gap-2"}`}>
          {options.map((o) => (
            <button
              key={o.tier}
              type="button"
              aria-pressed={line === o.tier}
              onClick={() => setLine(o.tier)}
              className={`uic-review-chip ${line === o.tier ? "!border-review-yellow !bg-review-yellow !text-background" : ""} ${compact ? "!min-h-9 !rounded-[20px] !px-3.5 !text-label-xs" : "!min-h-[var(--height-review-chip)] !px-[18px]"}`}
            >
              {o.label}
            </button>
          ))}
        </div>
      </div>
      <label className="flex flex-col gap-2.5 text-body-sm font-semibold text-muted">
        {!compact ? "Proposed wording" : <span className="sr-only">Proposed wording</span>}
        <textarea
          rows={3}
          value={text}
          onChange={(e) => setText(e.target.value)}
          placeholder={compact ? "The wording you’d add or change" : "The sentence you’d add to the line, or the line as you’d rewrite it"}
          className={`uic-review-field ${compact ? "!rounded-2xl !px-4 !py-3 !text-[length:var(--text-body-md)] !leading-[22px]" : ""}`}
        />
      </label>
      <label className="flex flex-col gap-2.5 text-body-sm font-semibold text-muted">
        {!compact ? "Why, from this bill" : <span className="sr-only">Why, from this bill</span>}
        <input
          type="text"
          value={why}
          onChange={(e) => setWhy(e.target.value)}
          placeholder={compact ? "Why, from this bill" : "What in this bill made the rule feel wrong?"}
          className={`uic-review-field ${compact ? "!min-h-11 !px-[18px] !text-[length:var(--text-body-md)]" : ""}`}
        />
      </label>
      <p className={`m-0 text-muted ${compact ? "text-label-xs leading-5" : "text-body-sm leading-[22px]"}`}>
        Sent with it: {billId}, its focus quotes and any exchange {compact ? "" : "you had "}with UIC’s AI model.
      </p>
      <div className={compact ? "grid grid-cols-[2fr_1fr] gap-2" : "flex flex-wrap items-center gap-6"}>
        <button type="button" onClick={send} disabled={!ready} className={`uic-review-btn ${compact ? "!h-[46px] !px-2 !py-0 !text-[length:var(--text-review-label-mobile)] !tracking-[2px]" : "!px-8 !py-[15px]"}`}>
          SEND FOR REVIEW
        </button>
        {compact ? (
          <button type="button" onClick={onCancel} className="uic-review-btn uic-review-btn-outline !h-[46px] !px-2 !py-0 !text-[length:var(--text-review-label-mobile)] !tracking-[2px]">
            CANCEL
          </button>
        ) : (
          <button type="button" onClick={onCancel} className="min-h-11 text-body-sm font-semibold text-foreground underline underline-offset-4">
            Cancel
          </button>
        )}
      </div>
    </div>
  );
}

export function ProposalSent({ compact = false }: { compact?: boolean }) {
  return (
    <div className={`flex flex-col ${compact ? "gap-3.5" : "gap-2.5 border-t border-review-divider pt-7"}`}>
      <span className={`font-bold text-accent ${compact ? "text-[10px] tracking-[2.5px]" : "text-label-xs tracking-label"}`}>SENT FOR REVIEW</span>
      <p className={`m-0 text-[length:var(--text-body-md)] ${compact ? "leading-[23px] text-foreground" : "leading-6 text-foreground-muted"}`}>
        The rule managers get an email. Until they decide, answer by the rule as written.{compact ? "" : " You’ll get an email with their decision."}
      </p>
    </div>
  );
}

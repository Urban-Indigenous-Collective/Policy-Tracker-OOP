"use client";

import { useState } from "react";

import type { FlagReason, SetAside } from "@/lib/review/api";

/** "This document doesn't belong" (G1): any reviewer flags it, rule managers decide. Follows
 * designs/G1WaveFlowRemove.dc.html (desktop) and G1MobileBillRemove.dc.html (compact). */

export const FLAG_REASONS: [FlagReason | "source", string][] = [
  ["notmmip", "Not about MMIP"],
  ["dup", "Duplicate or repost"],
  ["notpolicy", "Not a policy document"],
  ["source", "Wrong or dead source"],
];
const LABEL: Record<string, string> = Object.fromEntries(FLAG_REASONS);
/** "flagged this document while you had it open: not about MMIP". */
export const REASON_AS: Record<FlagReason, string> = {
  notmmip: "not about MMIP",
  dup: "a duplicate or repost",
  notpolicy: "not a policy document",
};

const linkButton = "min-h-11 self-start p-0 text-body-sm font-semibold underline underline-offset-4";

export function FlagLink({ onOpen }: { onOpen: () => void }) {
  return (
    <button type="button" onClick={onOpen} className={`${linkButton} mt-3.5 text-muted`}>
      This document doesn’t belong
    </button>
  );
}

export function FlagPanel({
  isManager,
  onSend,
  onCancel,
  onOpenDetails,
  compact = false,
}: {
  isManager: boolean;
  /** Resolves to an error message, or null once it's saved. */
  onSend: (reason: FlagReason, keep: string, note: string) => Promise<string | null>;
  onCancel: () => void;
  /** Wrong or dead source goes to the document's details instead (G2), when that's built. */
  onOpenDetails?: () => void;
  compact?: boolean;
}) {
  const [step, setStep] = useState<"pick" | "confirm">("pick");
  const [reason, setReason] = useState<FlagReason | "source" | null>(null);
  const [keep, setKeep] = useState("");
  const [note, setNote] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const ready = !!reason && reason !== "source";

  const label = compact ? "text-[10px] tracking-[2.5px]" : "text-label-xs tracking-label";
  const body = compact ? "text-[length:var(--text-body-md)] leading-[23px]" : "text-[length:var(--text-body-md)] leading-6";
  // Compact sits in the phone's bottom sheet, which is its own box.
  const box = compact ? "flex flex-col gap-4 !border-0" : "flex flex-col gap-6 rounded-[var(--radius-review-panel)] border px-8 py-7";
  const head = (text: string) =>
    compact ? (
      <div className="flex items-center justify-between gap-3">
        <span className={`font-bold text-review-yellow ${label}`}>{text}</span>
        <button type="button" onClick={onCancel} className="uic-review-chip !min-h-8 !px-3.5 !text-[length:var(--text-review-label-mobile)] !font-bold !tracking-[2px]">
          CLOSE
        </button>
      </div>
    ) : (
      <span className={`font-bold text-review-yellow ${label}`}>{text}</span>
    );

  const send = async () => {
    if (!ready || saving || !reason) return;
    const r = reason as FlagReason;
    setSaving(true);
    setError(null);
    const err = await onSend(r, r === "dup" ? keep.trim() : "", note.trim());
    setSaving(false);
    if (err) setError(err);
  };

  if (step === "confirm" && reason && reason !== "source") {
    return (
      <div className={`${box} border-review-yellow/60`} role="region" aria-label="Confirm the flag">
        {head(isManager ? "REMOVE THIS DOCUMENT?" : "SEND TO THE RULE MANAGERS?")}
        <p className={`m-0 ${body}`}>
          {isManager
            ? "It leaves every wave now, and its row in Pending is set to Rejected. The next approval sync deletes the row and stops discovery from adding this link again. Until then you can undo."
            : "It’s set aside from every wave now. The rule managers get an email and a Slack message. If one approves, it’s removed from the tracker; if they decline, it comes back to this wave."}
        </p>
        <dl className="m-0 grid grid-cols-[92px_minmax(0,1fr)] gap-x-[18px] gap-y-2 text-[length:var(--text-body-md)] leading-6">
          <dt className="font-bold text-muted">Why</dt>
          <dd className="m-0">{LABEL[reason]}</dd>
          {reason === "dup" && keep.trim() ? (
            <>
              <dt className="font-bold text-muted">Kept</dt>
              <dd className="m-0 [overflow-wrap:anywhere]">{keep.trim()}</dd>
            </>
          ) : null}
          {note.trim() ? (
            <>
              <dt className="font-bold text-muted">Note</dt>
              <dd className="m-0">{note.trim()}</dd>
            </>
          ) : null}
        </dl>
        <div className={compact ? "grid grid-cols-[2fr_1fr] gap-2" : "mt-1.5 flex flex-wrap items-center gap-6"}>
          <button type="button" onClick={send} aria-disabled={saving} className={`uic-review-btn ${compact ? "!h-[46px] !px-2 !py-0 !text-[length:var(--text-review-label-mobile)] !tracking-[2px]" : "!px-8 !py-[15px]"}`}>
            {saving ? (isManager ? "REMOVING…" : "SENDING…") : isManager ? "REMOVE IT" : "SEND IT"}
          </button>
          <button
            type="button"
            onClick={() => {
              setStep("pick");
              setError(null);
            }}
            className={compact ? "uic-review-btn uic-review-btn-outline !h-[46px] !px-2 !py-0 !text-[length:var(--text-review-label-mobile)] !tracking-[2px]" : `${linkButton} text-foreground`}
          >
            {compact ? "BACK" : "Back"}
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

  return (
    <div className={`${box} border-review-card-border`} role="region" aria-label="This document doesn’t belong">
      {head(isManager ? "REMOVE FROM THE TRACKER" : "DOESN’T BELONG?")}
      <p className={`m-0 text-foreground-muted ${compact ? "" : "-mt-2"} ${body}`}>
        {isManager
          ? "You’re a rule manager, so this removes it now."
          : "For a document that isn’t MMIP policy, or that copies another record. A rule manager decides; until then it’s set aside from every wave."}
      </p>
      <div role="group" aria-label="Why it doesn’t belong" className="flex flex-col gap-2.5">
        {!compact ? <span className="text-body-sm font-semibold text-muted">Why</span> : null}
        <div className={`flex flex-wrap ${compact ? "gap-1.5" : "gap-2"}`}>
          {FLAG_REASONS.map(([v, l]) => (
            <button
              key={v}
              type="button"
              aria-pressed={reason === v}
              onClick={() => setReason(v)}
              className={`uic-review-chip ${reason === v ? "!border-review-yellow !bg-review-yellow !text-background" : ""} ${compact ? "!min-h-9 !rounded-[20px] !px-3.5 !text-label-xs" : "!min-h-[var(--height-review-chip)] !px-[18px]"}`}
            >
              {l}
            </button>
          ))}
        </div>
      </div>
      {reason === "dup" ? (
        <>
          <label className="flex flex-col gap-2.5 text-body-sm font-semibold text-muted">
            The record or link that’s kept
            <input type="text" value={keep} onChange={(e) => setKeep(e.target.value)} placeholder={compact ? "Its link or record (optional)" : "Its link, or the Pending record it repeats (optional)"} className="uic-review-field" />
          </label>
          <p className="m-0 -mt-1.5 text-body-sm leading-[22px] text-muted">
            A district version with its own local content isn’t a duplicate. Keep it, and give it the district’s state.
          </p>
        </>
      ) : null}
      {reason === "source" ? (
        <>
          <div className="flex flex-col gap-2.5 rounded-[18px] border border-review-yellow/60 px-[22px] py-5">
            <span className={`font-bold text-review-yellow ${label}`}>FIX THE SOURCE INSTEAD</span>
            <p className={`m-0 text-foreground-muted ${body}`}>
              A wrong or dead link isn’t a reason to remove the document. Point it at the right page, or at an archived copy, in the document’s details.
            </p>
            {onOpenDetails ? (
              <button type="button" onClick={onOpenDetails} className="uic-review-chip !min-h-10 self-start !border-accent !px-[22px] !text-accent">
                Open the details
              </button>
            ) : null}
          </div>
          <button type="button" onClick={onCancel} className={`${linkButton} text-foreground`}>
            Cancel
          </button>
        </>
      ) : (
        <>
          <label className="flex flex-col gap-2.5 text-body-sm font-semibold text-muted">
            Note (optional)
            <input type="text" value={note} onChange={(e) => setNote(e.target.value)} placeholder={compact ? "Anything to add" : "Anything the next person should know"} className="uic-review-field" />
          </label>
          <div className={compact ? "grid grid-cols-[2fr_1fr] gap-2" : "flex flex-wrap items-center gap-6"}>
            <button
              type="button"
              disabled={!ready}
              onClick={() => ready && setStep("confirm")}
              className={`uic-review-btn ${compact ? "!h-[46px] !px-2 !py-0 !text-[length:var(--text-review-label-mobile)] !tracking-[2px]" : "!px-8 !py-[15px]"}`}
            >
              CONTINUE
            </button>
            <button
              type="button"
              onClick={onCancel}
              className={compact ? "uic-review-btn uic-review-btn-outline !h-[46px] !px-2 !py-0 !text-[length:var(--text-review-label-mobile)] !tracking-[2px]" : `${linkButton} text-foreground`}
            >
              {compact ? "CANCEL" : "Cancel"}
            </button>
          </div>
        </>
      )}
    </div>
  );
}

export function flagDoneText(s: SetAside, hadAnswer: boolean): { label: string; body: string } {
  const why = LABEL[s.reason] ?? "";
  if (s.mine && s.direct) {
    return { label: "REMOVED FROM THE TRACKER", body: `${why}. It’s out of every wave. The next approval sync deletes it from Pending; until then you can undo.` };
  }
  if (s.mine) {
    const of = s.reason === "dup" && s.keep ? ` of ${s.keep}` : "";
    return { label: "SENT TO THE RULE MANAGERS", body: `${why}${of}. It’s set aside from every wave until a rule manager decides. You’ll get an email with their decision.` };
  }
  const lost = hadAnswer ? "" : " Nothing you entered on it was saved.";
  if (s.status === "approved") {
    return { label: `REMOVED BY ${s.by.toUpperCase()}`, body: `${s.by} removed this document from the tracker while you had it open: ${REASON_AS[s.reason]}.${lost}` };
  }
  return { label: `SET ASIDE BY ${s.by.toUpperCase()}`, body: `${s.by} flagged this document while you had it open: ${REASON_AS[s.reason]}. It’s waiting for a rule manager.${lost}` };
}

/** Replaces the bill once it's flagged: by you (with Undo) or by someone else. */
export function FlagDone({
  aside,
  place,
  billId,
  title,
  hadAnswer,
  onNext,
  onUndo,
  undoError,
  compact = false,
}: {
  aside: SetAside;
  place: string;
  billId: string;
  title: string;
  hadAnswer: boolean;
  onNext: () => void;
  onUndo: () => void;
  undoError: string | null;
  compact?: boolean;
}) {
  const t = flagDoneText(aside, hadAnswer);
  return (
    <section
      className={`uic-review-card box-border flex flex-col ${compact ? "px-6 pb-8 pt-7" : "max-w-[640px] px-12 pb-[52px] pt-12"}`}
      aria-live="polite"
    >
      <span className={`font-bold text-review-yellow ${compact ? "text-[10px] tracking-[2.5px]" : "text-label-xs tracking-label"}`}>{t.label}</span>
      <span className={`font-roboto font-semibold tracking-[0.1em] text-muted ${compact ? "mt-7 text-body-sm" : "mt-10 text-[length:var(--text-body-md)]"}`}>{place}</span>
      <h2 className={`break-words font-mono ${compact ? "mb-3 mt-3 text-[34px] leading-[40px]" : "mb-[22px] mt-5 text-[length:var(--text-bill-number)] leading-[var(--leading-review-bill-number)]"}`}>
        <span className="uic-bill-number uic-review-bill-number text-accent">{billId}</span>
      </h2>
      <p className={`m-0 font-medium ${compact ? "text-[length:var(--text-body-md)] leading-[23px]" : "text-[length:var(--text-review-intro)] leading-[var(--leading-review-intro)]"}`}>{title}</p>
      <p className={`m-0 text-foreground-muted ${compact ? "mt-6 text-[length:var(--text-body-md)] leading-[23px]" : "mt-8 text-base leading-7"}`}>{t.body}</p>
      <div className={compact ? "mt-8 grid grid-cols-[2fr_1fr] gap-2" : "mt-11 flex flex-wrap gap-3.5"}>
        <button type="button" onClick={onNext} className={`uic-review-btn ${compact ? "!h-[46px] !px-2 !py-0 !text-[length:var(--text-review-label-mobile)] !tracking-[2px]" : "!px-12 !py-[18px]"}`}>
          NEXT BILL
        </button>
        {aside.mine ? (
          <button
            type="button"
            onClick={onUndo}
            className={`uic-review-btn uic-review-btn-outline ${compact ? "!h-[46px] !px-2 !py-0 !text-[length:var(--text-review-label-mobile)] !tracking-[2px]" : "!px-9 !py-[17px]"}`}
          >
            UNDO
          </button>
        ) : null}
      </div>
      {undoError ? (
        <p role="alert" className="m-0 mt-4 text-body-sm font-semibold leading-[22px] text-review-yellow">
          {undoError}
        </p>
      ) : null}
    </section>
  );
}

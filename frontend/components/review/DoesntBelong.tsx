"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";

import { useReviewSession } from "@/components/review/ReviewSession";
import { Label } from "@/components/review/ui";
import { reviewApi, type Flag, type FlagQueue } from "@/lib/review/api";

/** Rule changes → "Doesn't belong" (G1): documents reviewers flagged, set aside until a rule
 * manager decides. Follows designs/GapsRuleChanges.dc.html: the Final proposal card's rhythm
 * (48 52 52 padding, 48px between groups, 12px label then 16px then the body). */

const BODY = "m-0 max-w-[820px] text-[17px] leading-[30px] text-foreground-muted";
const GROUP_LABEL = "text-label-xs font-bold tracking-label";
const CHIP = "uic-review-chip !min-h-11 !px-[22px] no-underline";

function meta(f: Flag): string {
  const state = (f.place || "")
    .split(" · ")[0]
    .toLowerCase()
    .replace(/\b\w/g, (ch) => ch.toUpperCase());
  const where = f.waves.length ? `set aside from ${f.waves.join(", ")}` : "";
  return [f.billId, state, f.docMeta, `flagged by ${f.by}`, f.ago, where].filter(Boolean).join(" · ");
}

function FlagCard({ f, onChanged, focus }: { f: Flag; onChanged: () => Promise<void>; focus: boolean }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const act = async (fn: () => Promise<unknown>) => {
    if (busy) return;
    setBusy(true);
    setError(null);
    try {
      await fn();
      await onChanged();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Something went wrong.");
    } finally {
      setBusy(false);
    }
  };
  const { me } = useReviewSession();
  const who = f.first || f.by;
  const decider = f.decidedBy && f.decidedBy === me.shortName ? "you" : f.decidedBy || f.by;
  const wave = f.waves.join(", ") || "its wave";
  return (
    <article
      id={`flag-${f.id}`}
      aria-label={f.title || f.billId}
      className={`uic-review-card box-border flex scroll-mt-10 flex-col gap-8 px-[22px] pb-[30px] pt-7 lg:gap-12 lg:px-[52px] lg:pb-[52px] lg:pt-12 ${focus ? "!border-accent" : ""}`}
    >
      <div className="flex flex-col">
        <span className={`${GROUP_LABEL} text-review-yellow`}>{f.reasonLabel.toUpperCase()}</span>
        <h2 className="m-0 mt-4 text-[22px] font-semibold leading-[32px] lg:text-[28px] lg:leading-[40px]">{f.title || f.billId}</h2>
        <p className="m-0 mt-3 text-[13px] leading-[22px] text-muted">{meta(f)}</p>
      </div>
      {f.keep || f.note ? (
        <div className="flex flex-col">
          <span className={`${GROUP_LABEL} text-muted`}>WHY</span>
          <div className="mt-4 flex flex-col gap-2">
            {f.keep ? <p className={BODY}>Kept instead: {f.keep}</p> : null}
            {f.note ? <p className={BODY}>“{f.note}”</p> : null}
          </div>
        </div>
      ) : null}
      {f.status === "waiting" ? (
        <div className="flex flex-col gap-4">
          <div className="flex flex-wrap items-center gap-3.5">
            <button type="button" aria-disabled={busy} onClick={() => void act(() => reviewApi.decideFlag(f.id, "approve"))} className="uic-review-btn !px-8 !py-[15px]">
              APPROVE · REMOVE IT
            </button>
            <button type="button" aria-disabled={busy} onClick={() => void act(() => reviewApi.decideFlag(f.id, "decline"))} className="uic-review-btn uic-review-btn-outline !px-8 !py-[14px]">
              DECLINE · BACK TO THE WAVE
            </button>
            {f.link ? (
              <a href={f.link} target="_blank" rel="noreferrer" className={CHIP}>
                Open the document
              </a>
            ) : null}
          </div>
          <p className="m-0 max-w-[820px] text-[13px] leading-[22px] text-muted">
            Approving sets its Pending row to Rejected (backed up first). The next approval sync deletes the row and stops discovery from adding the link again.
          </p>
        </div>
      ) : (
        <div role="status" className="flex flex-wrap items-center gap-3.5">
          {f.status === "approved" ? (
            <span className="inline-flex rounded-full border border-review-yellow px-[15px] py-0.5 text-label-xs font-semibold text-review-yellow">
              Removed by {decider}
            </span>
          ) : (
            <span className="inline-flex rounded-full bg-foreground px-[15px] py-0.5 text-label-xs font-semibold text-background">Kept</span>
          )}
          <span className="text-[length:var(--text-body-md)] text-muted">
            {f.status === "approved"
              ? `Rejected in Pending; gone at the next approval sync.${f.direct ? "" : ` ${who} gets an email.`}`
              : `Back in ${wave}. ${who} gets an email.`}
          </span>
          <button type="button" aria-disabled={busy} onClick={() => void act(() => reviewApi.undoFlag(f.id))} className={CHIP}>
            Undo
          </button>
        </div>
      )}
      {error ? (
        <p role="alert" className="m-0 -mt-4 text-body-sm font-semibold leading-[22px] text-review-yellow lg:-mt-8">
          {error}
        </p>
      ) : null}
    </article>
  );
}

export function DoesntBelong({ focusId, proposedCount }: { focusId: number | null; proposedCount: number }) {
  const [queue, setQueue] = useState<FlagQueue | null>(null);
  const [error, setError] = useState<string | null>(null);
  const load = useCallback(async () => {
    try {
      setQueue(await reviewApi.flags());
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Couldn’t load flagged documents.");
    }
  }, []);
  useEffect(() => {
    // Loading the queue on mount is the point of this effect.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void load();
  }, [load]);
  useEffect(() => {
    if (queue && focusId) document.getElementById(`flag-${focusId}`)?.scrollIntoView({ block: "start", behavior: "smooth" });
  }, [queue, focusId]);

  const items = queue ? [...queue.waiting, ...queue.recent] : [];
  return (
    <main className="relative z-[1] mx-auto box-border flex max-w-[85rem] flex-col gap-10 px-5 pb-[260px] pt-10 lg:gap-14 lg:px-10 lg:pt-[72px]">
      <div className="flex flex-col">
        <Label className="mb-[22px]">RULE CHANGES · FOR RULE MANAGERS</Label>
        <h1 className="uic-review-title m-0">Doesn’t belong</h1>
        <p className="uic-review-intro mb-0 mt-[18px] max-w-[620px]">
          Documents reviewers flagged as not MMIP policy, a duplicate, or not a policy document. Each is set aside from the waves until one of you decides.
        </p>
      </div>
      {error ? <p className="uic-review-intro text-review-yellow">{error}</p> : null}
      {queue && items.length ? (
        <div className="flex max-w-[920px] flex-col gap-8">
          {items.map((f) => (
            <FlagCard key={f.id} f={f} onChanged={load} focus={f.id === focusId} />
          ))}
        </div>
      ) : null}
      {queue && !items.length ? (
        <section className="uic-review-card box-border flex max-w-[920px] flex-col px-[22px] pb-[30px] pt-7 lg:px-[52px] lg:pb-[52px] lg:pt-12">
          <span className={`${GROUP_LABEL} text-accent`}>NOTHING FLAGGED</span>
          <p className={`${BODY} mt-4`}>No documents are waiting. When a reviewer flags one, you get an email and a Slack message.</p>
        </section>
      ) : null}
      <div className="flex max-w-[920px] flex-wrap items-center justify-between gap-4 px-1">
        <span className="text-[15px] leading-[26px] text-foreground-muted">
          {proposedCount === 0
            ? "No proposed rule changes are waiting."
            : `${proposedCount} proposed rule ${proposedCount === 1 ? "change is" : "changes are"} waiting too.`}
        </span>
        <Link href="/review/rule-changes" className={CHIP}>
          Open rule changes
        </Link>
      </div>
    </main>
  );
}

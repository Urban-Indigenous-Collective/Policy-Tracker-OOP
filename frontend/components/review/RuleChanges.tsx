"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useCallback, useEffect, useState } from "react";

import { DoesntBelong } from "@/components/review/DoesntBelong";
import { useReviewSession } from "@/components/review/ReviewSession";
import { WaterSection } from "@/components/review/ReviewWater";
import { Bubble, Label, QuoteText } from "@/components/review/ui";
import { reviewWater } from "@/lib/design/tokens";
import { reviewApi, type Proposal, type ProposalQueue } from "@/lib/review/api";

const TIER_TEXT: Record<string, string> = { Yes: "text-accent", Somewhat: "text-review-yellow", No: "", New: "text-review-mint" };

function when(iso: string): string {
  const d = new Date(iso);
  const mins = Math.round((Date.now() - d.getTime()) / 60000);
  if (mins < 60) return mins <= 1 ? "just now" : `${mins} minutes ago`;
  const hours = Math.round(mins / 60);
  if (hours < 24) return hours === 1 ? "1 hour ago" : `${hours} hours ago`;
  const days = Math.round(hours / 24);
  if (days === 1) return "yesterday";
  if (days < 14) return `${days} days ago`;
  return d.toLocaleDateString("en-US", { month: "short", day: "numeric" });
}

export function RuleChanges() {
  const { waterOn } = useReviewSession();
  const params = useSearchParams();
  const [queue, setQueue] = useState<ProposalQueue | null>(null);
  const [sel, setSel] = useState<number | null>(null);
  const [decidedHere, setDecidedHere] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [flagsWaiting, setFlagsWaiting] = useState(0);
  const flagParam = Number(params.get("flag")) || null;
  const flagView = params.get("view") === "flags" || !!flagParam;

  const load = useCallback(async () => {
    try {
      const q = await reviewApi.proposals();
      setQueue(q);
      reviewApi
        .flags()
        .then((f) => setFlagsWaiting(f.waitingCount))
        .catch(() => undefined);
      setSel((cur) => {
        if (cur && q.waiting.some((p) => p.id === cur)) return cur;
        const wanted = Number(params.get("id"));
        if (wanted && q.waiting.some((p) => p.id === wanted)) return wanted;
        return q.waiting[0]?.id ?? null;
      });
    } catch (e) {
      setError(e instanceof Error ? e.message : "Couldn’t load rule changes.");
    }
  }, [params]);

  useEffect(() => {
    // Loading the queue on mount is the point of this effect.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void load();
  }, [load]);

  const level = reviewWater.level.ruleChanges + reviewWater.level.ruleChangesPerDecision * decidedHere;
  const current = queue?.waiting.find((p) => p.id === sel) ?? null;

  if (flagView) {
    return (
      <WaterSection level={Math.min(level, 0.6)} strength="calm" on={waterOn}>
        <DoesntBelong focusId={flagParam} proposedCount={queue?.proposedCount ?? 0} />
      </WaterSection>
    );
  }

  return (
    <WaterSection level={Math.min(level, 0.6)} strength="calm" on={waterOn}>
      <main className="relative z-[1] mx-auto box-border flex max-w-[85rem] flex-col gap-10 px-5 pb-[260px] pt-10 lg:gap-[72px] lg:px-10 lg:pt-[72px]">
        <div className="uic-review-card flex flex-wrap items-end justify-between gap-10 p-[var(--spacing-review-card-pad-mobile)] lg:!border-0 lg:!bg-transparent lg:p-0">
          <div className="flex flex-col">
            <Label className="mb-[22px]">RULE CHANGES</Label>
            <h1 className="uic-review-title m-0">Waiting on you</h1>
            <p className="uic-review-intro mb-0 mt-[18px] max-w-[620px]">
              Proposed changes to the rules, from every wave. Only rule managers see these, and each one comes with an email.
            </p>
          </div>
          {queue ? (
            <div className="flex flex-wrap gap-10 pb-1.5 font-mono text-[length:var(--text-review-intro)] font-bold">
              <span className="text-review-yellow">{queue.proposedCount} PROPOSED</span>
              <span className="text-accent">{queue.decidedCount} DECIDED</span>
            </div>
          ) : null}
        </div>
        {error ? <p className="uic-review-intro text-review-yellow">{error}</p> : null}

        {flagsWaiting > 0 ? (
          <div className="uic-review-card flex flex-wrap items-center justify-between gap-4 !rounded-[var(--radius-review-panel)] px-[26px] py-5">
            <span className="text-[length:var(--text-review-field)] leading-[26px]">
              <span className="font-bold text-review-yellow">{flagsWaiting}</span> {flagsWaiting === 1 ? "document" : "documents"} flagged as not belonging{" "}
              {flagsWaiting === 1 ? "is" : "are"} waiting too.
            </span>
            <Link href="/review/rule-changes?view=flags" className="uic-review-chip !min-h-11 !px-[22px] no-underline">
              Open them
            </Link>
          </div>
        ) : null}

        {queue ? (
          <div className="flex flex-wrap items-start gap-10">
            <section aria-label="Waiting" className="flex min-w-0 flex-[0_1_440px] flex-col gap-3">
              <Label className="mb-2">WAITING</Label>
              {queue.waiting.length === 0 ? (
                <div className="uic-review-card px-[26px] py-6 text-[length:var(--text-review-field)] text-foreground-muted">Nothing is waiting. New proposals arrive here and by email.</div>
              ) : null}
              {queue.waiting.map((p) => (
                <button
                  key={p.id}
                  type="button"
                  aria-pressed={p.id === sel}
                  onClick={() => setSel(p.id)}
                  className={`uic-review-card box-border flex w-full flex-col gap-3 !rounded-[var(--radius-review-panel)] px-[26px] py-6 text-left text-foreground ${p.id === sel ? "!border-accent" : ""}`}
                >
                  <span className="flex flex-wrap items-center gap-3">
                    <span className="rounded-full border border-review-yellow px-3 py-[3px] text-[10px] font-bold tracking-[2px] text-review-yellow">PROPOSED CHANGE</span>
                    <span className="text-[length:var(--text-review-label-mobile)] font-bold uppercase tracking-label text-muted">{p.waveTitle}</span>
                  </span>
                  <span className="text-[17px] font-semibold leading-[27px]">{p.title}</span>
                  <span className="text-body-sm font-semibold text-muted">
                    {p.by}
                    {p.billId ? ` · from ${p.billId}` : ""} · {when(p.createdAt)}
                  </span>
                  {p.status !== "proposed" ? (
                    <span className={`text-body-sm font-semibold ${p.status === "approved" ? "text-accent" : "text-foreground"}`}>
                      {p.status === "approved" ? "Approved · reviewers see it now" : "Rejected"}
                    </span>
                  ) : null}
                </button>
              ))}
            </section>
            {current ? (
              <ProposalDetail
                key={current.id}
                p={current}
                onDecided={async () => {
                  setDecidedHere((n) => n + 1);
                  await load();
                }}
                onUndone={async () => {
                  setDecidedHere((n) => Math.max(0, n - 1));
                  await load();
                }}
              />
            ) : null}
          </div>
        ) : null}

        {queue ? <DecidedTable decided={queue.decided} /> : null}
      </main>
    </WaterSection>
  );
}

function ProposalDetail({ p, onDecided, onUndone }: { p: Proposal; onDecided: () => Promise<void>; onUndone: () => Promise<void> }) {
  const [editing, setEditing] = useState(false);
  const [editText, setEditText] = useState(`${p.before ? `${p.before} ` : ""}${p.added ?? ""}`);
  const [note, setNote] = useState("");
  const [checked, setChecked] = useState<number[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const lineName = p.line === "New" ? "NEW" : p.line.toUpperCase();

  const decide = async (decision: "approve" | "reject") => {
    setBusy(true);
    setError(null);
    try {
      await reviewApi.decide(p.id, { decision, finalText: decision === "approve" && editing ? editText : undefined, note, reopen: decision === "approve" ? checked : [] });
      await onDecided();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Couldn’t save the decision.");
    } finally {
      setBusy(false);
    }
  };

  const undo = async () => {
    setBusy(true);
    try {
      await reviewApi.undoDecision(p.id);
      await onUndone();
    } finally {
      setBusy(false);
    }
  };

  const reN = p.reopened?.length ?? 0;
  return (
    <section aria-label="Selected item" className="uic-review-card box-border flex min-w-0 flex-[1_1_640px] flex-col gap-12 p-[var(--spacing-review-card-pad-mobile)] lg:px-[52px] lg:pb-[52px] lg:pt-12">
      <div className="flex flex-col gap-[18px]">
        <div className="flex flex-wrap items-center gap-4">
          <span className="rounded-full border border-review-yellow px-3.5 py-1 text-[length:var(--text-review-label-mobile)] font-bold tracking-label text-review-yellow">PROPOSED CHANGE</span>
          <span className="text-label-xs font-bold uppercase tracking-label text-muted">
            {p.waveTitle} · {lineName} LINE
          </span>
        </div>
        <h2 className="m-0 text-[28px] font-semibold leading-10">{p.title}</h2>
        <span className="text-body-sm font-semibold text-muted">
          {p.by}
          {p.billId ? ` · from ${p.billId}` : ""} · {when(p.createdAt)}
        </span>
      </div>

      <div className="flex flex-col gap-4">
        <Label>{p.line === "New" ? "THE NEW LINE" : `THE ${lineName} LINE, WITH THE CHANGE`}</Label>
        {editing ? (
          <label className="flex flex-col gap-2.5 text-body-sm font-semibold text-muted">
            The line as you’d accept it
            <textarea rows={5} value={editText} onChange={(e) => setEditText(e.target.value)} className="uic-review-field !text-[length:var(--text-review-body)] !leading-7" />
          </label>
        ) : (
          <>
            <p className="m-0 text-[17px] leading-[30px] text-foreground-muted">
              {p.before ? `${p.before} ` : ""}
              <span className="border-b border-review-mint bg-[var(--color-review-new-wording-fill)] px-0.5 text-review-mint">{p.added}</span>
            </p>
            <span className="text-label-xs font-semibold text-muted">Mint is the wording {p.first} would add.</span>
          </>
        )}
        {p.conflict ? (
          <div className="flex flex-col gap-1.5 rounded-[var(--radius-review-quote)] border border-[var(--color-review-warning-border)] px-[22px] py-[18px]">
            <span className="text-[length:var(--text-review-label-mobile)] font-bold tracking-label text-review-yellow">CONFLICTS WITH AN EARLIER CHANGE</span>
            <span className="text-[length:var(--text-review-field)] leading-[26px]">{p.conflict}</span>
          </div>
        ) : null}
      </div>

      {p.why ? (
        <div className="flex flex-col gap-3.5">
          <Label>WHY</Label>
          <p className="m-0 text-[17px] font-light leading-[30px]">“{p.why}”</p>
        </div>
      ) : null}

      {p.source?.billId ? (
        <div className="flex flex-col gap-3.5">
          <Label>WHERE IT CAME FROM</Label>
          <div className="flex flex-col gap-3.5 rounded-[var(--radius-review-panel)] border border-review-card-border px-[30px] py-[26px]">
            <div className="flex flex-wrap items-baseline gap-[18px]">
              <span className="font-mono text-[20px] font-semibold tracking-[0.2em] text-accent">{p.source.billId}</span>
              <span className="font-roboto text-label-xs font-semibold tracking-[0.1em] text-muted">{p.source.place}</span>
            </div>
            {p.source.quote ? <QuoteText q={p.source.quote} className="text-[17px] font-light leading-[30px]" /> : null}
            <p className="m-0 text-[length:var(--text-body-md)] leading-6 text-muted">{p.source.story}</p>
            {p.exchange && p.exchange.some((m) => m.who === "model") ? (
              <details className="text-[length:var(--text-body-md)]">
                <summary className="cursor-pointer font-semibold text-review-mint">The exchange with UIC’s AI model</summary>
                <div className="mt-3 flex flex-col gap-3">
                  {p.exchange.map((m, i) => (
                    <Bubble key={i} m={{ ...m, ruleLine: undefined, quote: undefined }} compact />
                  ))}
                </div>
              </details>
            ) : null}
          </div>
        </div>
      ) : null}

      <div className="flex flex-col gap-3.5">
        <Label>RECORDED ANSWERS THIS COULD CHANGE</Label>
        {p.status === "proposed" && (p.affected?.length ?? 0) > 0 ? (
          <>
            <div className="flex flex-col gap-1">
              {p.affected!.map((a) => {
                const on = checked.includes(a.answerId);
                return (
                  <button
                    key={a.answerId}
                    type="button"
                    aria-pressed={on}
                    onClick={() => setChecked((c) => (on ? c.filter((x) => x !== a.answerId) : [...c, a.answerId]))}
                    className="-mx-3.5 flex min-h-[60px] items-center gap-[18px] rounded-[14px] px-3.5 py-2.5 text-left text-foreground"
                  >
                    <span
                      aria-hidden="true"
                      className={`inline-flex size-[22px] flex-none items-center justify-center rounded-md ${on ? "border border-review-mint bg-review-mint" : "border-[1.5px] border-review-outline"}`}
                    >
                      {on ? (
                        <svg width="14" height="14" viewBox="0 0 14 14" fill="none" stroke="#000" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
                          <path d="M3 7.5l2.6 2.6L11 4.5" />
                        </svg>
                      ) : null}
                    </span>
                    <span className="flex min-w-0 flex-1 flex-col gap-0.5">
                      <span className="text-[length:var(--text-review-field)] font-semibold leading-6">{a.title}</span>
                      <span className="text-body-sm font-semibold text-muted">{a.place}</span>
                    </span>
                    <span className="font-mono text-[length:var(--text-review-field)] font-bold">{a.answer}</span>
                  </button>
                );
              })}
            </div>
            <p className="m-0 text-body-sm leading-[22px] text-muted">Checked answers go back into their wave to be answered again once you accept.</p>
          </>
        ) : p.status === "proposed" ? (
          <p className="m-0 text-[length:var(--text-review-field)] leading-[26px] text-foreground-muted">No recorded answers would change. This spells out how the line is already read.</p>
        ) : (
          <p className="m-0 text-[length:var(--text-review-field)] leading-[26px] text-foreground-muted">
            {reN === 0 ? "No answers went back." : `${reN} recorded ${reN === 1 ? "answer" : "answers"} went back into ${reN === 1 ? "its" : "their"} wave.`}
          </p>
        )}
      </div>

      <div className="flex flex-col gap-[22px] border-t border-review-divider pt-10">
        {p.status === "proposed" ? (
          <>
            <label className="flex flex-col gap-2.5 text-body-sm font-semibold text-muted">
              Note to {p.first} (optional)
              <input type="text" value={note} onChange={(e) => setNote(e.target.value)} placeholder="Emailed with your decision" className="uic-review-field" />
            </label>
            <div className="flex flex-wrap gap-3">
              <button type="button" disabled={busy} onClick={() => void decide("approve")} className="uic-review-btn !px-10 !py-[17px]">
                {editing ? "APPROVE YOUR WORDING" : "APPROVE"}
              </button>
              <button type="button" disabled={busy} onClick={() => setEditing((v) => !v)} className="uic-review-btn uic-review-btn-outline !px-8 !py-4">
                {editing ? "CANCEL EDIT" : "EDIT WORDING"}
              </button>
              <button type="button" disabled={busy} onClick={() => void decide("reject")} className="uic-review-btn uic-review-btn-outline !px-8 !py-4">
                REJECT
              </button>
            </div>
            <p className="m-0 max-w-[620px] text-body-sm leading-[22px] text-muted">
              Approving shows the new line to reviewers now. It reaches UIC’s AI model at the next release, after a run against the answer key.
            </p>
          </>
        ) : p.status === "approved" ? (
          <>
            <span className="text-label-xs font-bold tracking-label text-accent">APPROVED</span>
            <p className="m-0 max-w-[640px] text-[length:var(--text-review-body)] leading-7">
              Reviewers see the new line now. It goes into UIC’s AI model’s prompt at the next release.
              {reN ? ` ${reN === 1 ? "1 recorded answer went back into its wave." : `${reN} recorded answers went back into their wave.`}` : ""}
            </p>
            <button type="button" disabled={busy} onClick={() => void undo()} className="uic-review-btn uic-review-btn-outline self-start !px-8 !py-[15px]">
              UNDO
            </button>
          </>
        ) : (
          <>
            <span className="text-label-xs font-bold tracking-label">REJECTED</span>
            <p className="m-0 max-w-[640px] text-[length:var(--text-review-body)] leading-7">The rule stays as written. {p.first} gets an email with your decision and note.</p>
            <button type="button" disabled={busy} onClick={() => void undo()} className="uic-review-btn uic-review-btn-outline self-start !px-8 !py-[15px]">
              UNDO
            </button>
          </>
        )}
        {error ? <p role="alert" className="m-0 text-body-sm font-semibold text-review-yellow">{error}</p> : null}
      </div>
    </section>
  );
}

function DecidedTable({ decided }: { decided: Proposal[] }) {
  if (decided.length === 0) return null;
  return (
    <section aria-label="Decided" className="uic-review-card flex flex-col overflow-clip">
      <div className="flex flex-wrap items-end justify-between gap-6 px-7 pb-3 pt-8">
        <Label>DECIDED</Label>
        <span className="max-w-[620px] text-body-sm font-semibold leading-[22px] text-muted">
          Approved changes reach reviewers right away, and UIC’s AI model at the next release, after a run against the answer key.
        </span>
      </div>
      <div className="overflow-x-auto">
        <table className="w-full min-w-[820px] border-separate border-spacing-0">
          <thead>
            <tr className="text-left text-[length:var(--text-review-label-mobile)] font-bold tracking-label text-muted">
              {[
                ["DECIDED", "9%"],
                ["WAVE · LINE", "17%"],
                ["CHANGE", "34%"],
                ["FROM", "10%"],
                ["PROPOSED BY", "11%"],
                ["STATUS", "19%"],
              ].map(([h, w], i) => (
                <th key={h} scope="col" style={{ width: w }} className={`border-b border-review-divider px-5 py-[18px] align-bottom font-bold ${i === 0 ? "pl-7" : ""} ${i === 5 ? "pr-7" : ""}`}>
                  {h}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {decided.map((p, i) => {
              const last = i === decided.length - 1;
              const td = `px-5 py-[22px] align-top text-[length:var(--text-review-field)] leading-6 ${last ? "" : "border-b border-[rgb(255_255_255/0.06)]"}`;
              return (
                <tr key={p.id}>
                  <td className={`${td} pl-7 font-mono text-muted`}>{p.decidedDate}</td>
                  <td className={td}>
                    {p.waveTitle} · <b className={TIER_TEXT[p.line]}>{p.line === "New" ? "New line" : p.line}</b>
                  </td>
                  <td className={td}>{p.change}</td>
                  <td className={`${td} font-mono font-semibold tracking-[0.1em] ${p.billId ? "" : "text-muted"}`}>{p.billId || "—"}</td>
                  <td className={td}>{p.by}</td>
                  <td className={`${td} pr-7`}>
                    {p.status === "approved" ? (
                      <span className="flex flex-col gap-1">
                        <span className="font-semibold text-accent">Reviewers see it now</span>
                        <span className="text-body-sm text-muted">{p.promptStatus === "released" ? "Prompt: in use" : "Prompt: next release"}</span>
                      </span>
                    ) : (
                      <span className="flex flex-col gap-1">
                        <span className="font-semibold">Rejected</span>
                        {p.note ? <span className="text-body-sm text-muted">{p.note}</span> : null}
                      </span>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </section>
  );
}

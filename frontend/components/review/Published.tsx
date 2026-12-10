"use client";

import { useSearchParams } from "next/navigation";
import { useCallback, useEffect, useState } from "react";

import { useReviewSession } from "@/components/review/ReviewSession";
import { WaterSection } from "@/components/review/ReviewWater";
import { Label, TierPill } from "@/components/review/ui";
import { reviewWater } from "@/lib/design/tokens";
import { reviewApi, type LiveHit, type PublishedItem, type PublishedView, type Tier } from "@/lib/review/api";

/** Published (G8: what went live last night; G5: send any live record back). Follows
 * designs/GapsPublished.dc.html: one card per document with the Final card rhythm. */

const CARD = "uic-review-card box-border flex flex-col gap-8 px-[22px] pb-[30px] pt-7 lg:gap-12 lg:px-[52px] lg:pb-[52px] lg:pt-12";
const LABEL = "text-label-xs font-bold tracking-label";
const BODY = "m-0 max-w-[820px] text-[17px] leading-[30px] text-foreground-muted";
const CHIP = "uic-review-chip !min-h-11 !px-[22px] no-underline";
const EXPLAIN_FIRST = 2;
// The mock's answer order and short names.
const ANSWER_COLS: [string, string][] = [
  ["centering_indigenous_voices", "CENTERING"],
  ["survivor_relative_input", "SURVIVORS"],
  ["indigenous_representation", "REPR."],
  ["prevention_efforts", "PREVENTION"],
  ["mechanisms", "MECHANISMS"],
  ["gender_inclusive", "GENDER"],
];

function time(iso: string | null): string {
  if (!iso) return "";
  return new Date(iso).toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit" }).toLowerCase();
}

/** "Send back for review": a note, then the send. Shared by the cards and the search. */
function SendBackForm({ liveId, keyName, onDone, onCancel }: { liveId: string; keyName?: string; onDone: () => Promise<void>; onCancel: () => void }) {
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const send = async () => {
    if (busy) return;
    setBusy(true);
    setError(null);
    try {
      await reviewApi.sendBack(liveId, note.trim(), keyName);
      await onDone();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Something went wrong.");
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="flex flex-col gap-4 rounded-[20px] border border-review-yellow/60 px-[26px] py-6">
      <span className={`${LABEL} text-review-yellow`}>SEND BACK FOR REVIEW</span>
      <p className="m-0 max-w-[720px] text-[length:var(--text-body-md)] leading-6 text-foreground-muted">
        It stays on the site until the next approval sync, then moves back to Pending. The next nightly run votes it again and puts it in a wave.
      </p>
      <label className="flex flex-col gap-2.5 text-body-sm font-semibold text-muted">
        What’s wrong
        <input type="text" value={note} onChange={(e) => setNote(e.target.value)} placeholder="So the next reviewer knows what to look at" className="uic-review-field" />
      </label>
      <div className="flex flex-wrap items-center gap-6">
        <button type="button" onClick={send} disabled={note.trim().length < 4} aria-disabled={busy} className="uic-review-btn !px-8 !py-[15px]">
          {busy ? "SENDING…" : "SEND IT BACK"}
        </button>
        <button type="button" onClick={onCancel} className="min-h-11 text-body-sm font-semibold text-foreground underline underline-offset-4">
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

function PublishedCard({ it, me, onChanged }: { it: PublishedItem; me: string; onChanged: () => Promise<void> }) {
  const [all, setAll] = useState(false);
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const ordered = ANSWER_COLS.map(([q]) => it.questions.find((x) => x.field === q)).filter((x): x is PublishedItem["questions"][number] => !!x);
  const shown = all ? ordered : ordered.slice(0, EXPLAIN_FIRST);
  const act = async (fn: () => Promise<unknown>) => {
    setError(null);
    try {
      await fn();
      await onChanged();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Something went wrong.");
    }
  };
  const place = [it.state.toUpperCase(), it.session].filter(Boolean).join(" · ");
  const meta = [it.billId, it.status === "awaiting_sync" ? "approved, goes live at the next approval sync" : `published ${time(it.publishedAt)}`, it.approvedBy !== "the nightly job" ? `approved by ${it.approvedBy}` : ""]
    .filter(Boolean)
    .join(" · ");
  const byMe = (who: string | null) => (who && who === me ? "you" : who);
  return (
    <article aria-label={it.title || it.billId} className={CARD}>
      <div className="flex flex-col gap-[18px]">
        <span className={`${LABEL} text-muted`}>{place}</span>
        <h2 className="m-0 text-[22px] font-semibold leading-[32px] lg:text-[28px] lg:leading-[40px]">{it.title || it.billId}</h2>
        <span className="text-[13px] font-semibold leading-[22px] text-muted">{meta}</span>
      </div>
      <div className="flex flex-col gap-4">
        <span className={`${LABEL} text-muted`}>ANSWERS</span>
        <div className="grid grid-cols-3 gap-x-6 gap-y-5 lg:grid-cols-6">
          {ANSWER_COLS.map(([q, label]) => {
            const a = it.questions.find((x) => x.field === q)?.answer;
            return (
              <span key={q} className="flex flex-col items-start gap-2">
                <span className="text-[length:var(--text-review-label-mobile)] font-bold tracking-label text-muted">{label}</span>
                {a ? <TierPill tier={a as Tier} size="sheet" /> : <span className="text-muted">—</span>}
              </span>
            );
          })}
        </div>
      </div>
      <div className="flex flex-col gap-4">
        <span className={`${LABEL} text-muted`}>EXPLANATIONS</span>
        <div className="flex flex-col gap-6">
          {shown.map((q) => (
            <p key={q.field} className={BODY}>
              <b className="font-semibold text-foreground">{q.label}.</b> {q.explanation || "No explanation saved."}
            </p>
          ))}
        </div>
        {it.questions.length > EXPLAIN_FIRST ? (
          <button type="button" onClick={() => setAll((v) => !v)} aria-expanded={all} className={`${CHIP} mt-2 self-start`}>
            {all ? "Fewer explanations" : `All ${it.questions.length} explanations`}
          </button>
        ) : null}
      </div>
      {it.status === "sent_back" || it.sentBackBy ? (
        <div role="status" className="flex flex-wrap items-center gap-3.5">
          <span className="inline-flex rounded-full border border-review-yellow px-[15px] py-0.5 text-label-xs font-semibold text-review-yellow">Sent back by {byMe(it.sentBackBy) || "a reviewer"}</span>
          <span className="text-[length:var(--text-body-md)] text-muted">Back in a wave after the next approval sync and nightly run, as a full review with your note.</span>
          {it.sentBackBy === me && it.liveId ? (
            <button type="button" onClick={() => void act(() => reviewApi.sendBackUndo(it.liveId))} className={CHIP}>
              Undo
            </button>
          ) : null}
        </div>
      ) : sending && it.liveId ? (
        <SendBackForm liveId={it.liveId} keyName={it.key} onCancel={() => setSending(false)} onDone={onChanged} />
      ) : (
        <div className="flex flex-wrap items-center gap-3.5">
          {it.lookedRight ? (
            <>
              <span className="text-[length:var(--text-body-md)] font-semibold text-review-mint">Looked right to {byMe(it.lookedRight)}</span>
              <button type="button" onClick={() => void act(() => reviewApi.looksRight(it.key, false))} className={CHIP}>
                Undo
              </button>
            </>
          ) : (
            <button type="button" onClick={() => void act(() => reviewApi.looksRight(it.key, true))} className="uic-review-btn !px-8 !py-[15px]">
              LOOKS RIGHT
            </button>
          )}
          {it.liveId ? (
            <button type="button" onClick={() => setSending(true)} className={`${CHIP} !border-review-yellow !text-review-yellow`}>
              Send back
            </button>
          ) : (
            <span className="text-body-sm text-muted">Send back once it’s on the site.</span>
          )}
          {it.sitePath ? (
            <a href={it.sitePath} target="_blank" rel="noreferrer" className={CHIP}>
              On the site ↗
            </a>
          ) : null}
        </div>
      )}
      {error ? (
        <p role="alert" className="m-0 -mt-4 text-body-sm font-semibold text-review-yellow lg:-mt-8">
          {error}
        </p>
      ) : null}
    </article>
  );
}

function SendBackAny({ startId }: { startId: string | null }) {
  const [q, setQ] = useState("");
  const [hits, setHits] = useState<LiveHit[] | null>(null);
  const [open, setOpen] = useState<string | null>(startId);
  const [done, setDone] = useState<string[]>([]);
  const [error, setError] = useState<string | null>(null);
  const find = async () => {
    setError(null);
    try {
      setHits((await reviewApi.searchLive(q)).results);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Something went wrong.");
    }
  };
  return (
    <section id="send-back" aria-label="Send back any live record" className="flex scroll-mt-10 flex-col gap-7">
      <Label>SEND BACK ANY LIVE RECORD</Label>
      <div className={`${CARD} !gap-6`}>
        <form
          className="flex flex-wrap items-end gap-3.5"
          onSubmit={(e) => {
            e.preventDefault();
            void find();
          }}
        >
          <label className="flex min-w-[260px] flex-1 flex-col gap-2.5 text-body-sm font-semibold text-muted">
            Bill number or words from the title
            <input type="search" value={q} onChange={(e) => setQ(e.target.value)} className="uic-review-field" />
          </label>
          <button type="submit" disabled={q.trim().length < 2} className="uic-review-btn !px-8 !py-[15px]">
            FIND
          </button>
        </form>
        {error ? <p className="m-0 text-body-sm font-semibold text-review-yellow">{error}</p> : null}
        {open && !hits?.some((h) => h.liveId === open) ? (
          done.includes(open) ? (
            <p role="status" className="m-0 text-[length:var(--text-body-md)] font-semibold text-review-mint">Sent back. It’s in a wave after the next approval sync and nightly run.</p>
          ) : (
            <SendBackForm liveId={open} onCancel={() => setOpen(null)} onDone={async () => setDone((d) => [...d, open])} />
          )
        ) : null}
        {hits ? (
          hits.length ? (
            <div className="flex flex-col">
              {hits.map((h) => (
                <div key={h.liveId} className="flex flex-col gap-4 border-t border-review-divider py-5 first:border-t-0">
                  <div className="flex flex-wrap items-center justify-between gap-4">
                    <span className="flex min-w-0 flex-col gap-1">
                      <span className="font-mono text-[15px] font-semibold tracking-[0.15em]">{h.billId || "—"}</span>
                      <span className="text-[length:var(--text-body-md)] text-foreground-muted">
                        {h.title} · {h.state}
                      </span>
                    </span>
                    {done.includes(h.liveId) || h.status === "Send Back to Pending" ? (
                      <span className="text-body-sm font-semibold text-review-mint">On its way back</span>
                    ) : (
                      <button type="button" onClick={() => setOpen(h.liveId)} className={`${CHIP} !border-review-yellow !text-review-yellow`}>
                        Send back
                      </button>
                    )}
                  </div>
                  {open === h.liveId && !done.includes(h.liveId) ? (
                    <SendBackForm liveId={h.liveId} onCancel={() => setOpen(null)} onDone={async () => setDone((d) => [...d, h.liveId])} />
                  ) : null}
                </div>
              ))}
            </div>
          ) : (
            <p className={BODY}>Nothing on the site matches.</p>
          )
        ) : null}
        <p className="m-0 text-[13px] leading-[22px] text-muted">
          Any record on the site, not only last night’s. Signed-in reviewers also get a Send back link on the public bill page.
        </p>
      </div>
    </section>
  );
}

export function Published() {
  const { waterOn, me } = useReviewSession();
  const params = useSearchParams();
  const [view, setView] = useState<PublishedView | null>(null);
  const [error, setError] = useState<string | null>(null);
  const load = useCallback(async () => {
    try {
      setView(await reviewApi.published());
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Couldn’t load what was published.");
    }
  }, []);
  useEffect(() => {
    // Loading last night's published documents on mount is the point of this effect.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void load();
  }, [load]);
  const startId = params.get("send");
  useEffect(() => {
    if (startId) document.getElementById("send-back")?.scrollIntoView({ block: "start" });
  }, [startId, view]);

  return (
    <WaterSection level={Math.min(reviewWater.level.ruleChanges, 0.6)} strength="calm" on={waterOn}>
      <main className="relative z-[1] mx-auto box-border flex max-w-[85rem] flex-col gap-10 px-5 pb-[260px] pt-10 lg:gap-16 lg:px-10 lg:pt-[72px]">
        <div className="flex flex-col">
          <Label className="mb-[22px]">PUBLISHED{view?.publishedAt ? ` · LAST NIGHT ${time(view.publishedAt).toUpperCase()}` : ""}</Label>
          <h1 className="uic-review-title m-0">What went live</h1>
          <p className="uic-review-intro mb-0 mt-[18px] max-w-[620px]">
            Documents the nightly job approved and published, with their explanations. Skim them, and send back anything that reads wrong.
          </p>
        </div>
        {error || view?.error ? <p className="uic-review-intro text-review-yellow">{error || view?.error}</p> : null}
        {view ? (
          <section aria-label="Published last night" className="flex flex-col gap-7">
            <Label>PUBLISHED LAST NIGHT · {view.items.length}</Label>
            {view.items.map((it) => (
              <PublishedCard key={it.key} it={it} me={me.shortName} onChanged={load} />
            ))}
            {!view.items.length && !view.error ? (
              <section className={`${CARD} !gap-4`}>
                <span className={`${LABEL} text-accent`}>NOTHING NEW</span>
                <p className={BODY}>Nothing was published last night.</p>
              </section>
            ) : null}
          </section>
        ) : null}
        <SendBackAny startId={startId} />
      </main>
    </WaterSection>
  );
}

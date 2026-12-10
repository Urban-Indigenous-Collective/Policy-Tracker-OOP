"use client";

import { useCallback, useEffect, useState, useSyncExternalStore } from "react";

import { BillBand, DesktopBill } from "@/components/review/DesktopBill";
import { FlagDone } from "@/components/review/FlagDocument";
import { MobileBill } from "@/components/review/MobileBill";
import { useReviewSession } from "@/components/review/ReviewSession";
import { WATER_DURING_BILLS_ON, WaterSection } from "@/components/review/ReviewWater";
import { CaughtUp, LockedBill, WaveComplete, WaveStart } from "@/components/review/WaveScreens";
import { reviewWater } from "@/lib/design/tokens";
import { reviewApi, type WaveDetail, type WaveOverview, type WaveSummary } from "@/lib/review/api";
import { useBill } from "@/lib/review/use-bill";

type Phase =
  | { kind: "loading" }
  | { kind: "start"; wave: WaveDetail; variant: "start" | "next" }
  | { kind: "bill"; wave: WaveDetail; itemId: string; again: boolean }
  | { kind: "complete"; summary: WaveSummary }
  | { kind: "done" }
  | { kind: "error"; message: string };

const MOBILE_QUERY = "(max-width: 767px)";

function useIsMobile(): boolean {
  return useSyncExternalStore(
    (cb) => {
      const mq = window.matchMedia(MOBILE_QUERY);
      mq.addEventListener("change", cb);
      return () => mq.removeEventListener("change", cb);
    },
    () => window.matchMedia(MOBILE_QUERY).matches,
    () => false,
  );
}

export function WaveFlow() {
  const { me, waterOn, setHeaderNote } = useReviewSession();
  const mobile = useIsMobile();
  const [overview, setOverview] = useState<WaveOverview | null>(null);
  const [phase, setPhase] = useState<Phase>({ kind: "loading" });
  const [skipped, setSkipped] = useState<string[]>([]);

  const begin = useCallback(async () => {
    try {
      const ov = await reviewApi.overview();
      setOverview(ov);
      const link = readLink();
      const linked = link ? await linkedPhase(ov, link) : null;
      clearLink();
      if (linked) {
        setPhase(linked);
        return;
      }
      if (!ov.current) {
        setPhase({ kind: "done" });
        return;
      }
      const wave = await reviewApi.wave(ov.current);
      const resuming = wave.items.some((i) => i.state === "back" || i.state === "mine" || i.state === "done");
      if (resuming && wave.next) setPhase({ kind: "bill", wave, itemId: wave.next, again: false });
      else setPhase({ kind: "start", wave, variant: "start" });
    } catch (e) {
      setPhase({
        kind: "error",
        message: e instanceof Error ? e.message : "Couldn't load your waves.",
      });
    }
  }, []);

  useEffect(() => {
    // Loading the reviewer's waves on mount is the point of this effect.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void begin();
  }, [begin]);

  const [seenAgain, setSeenAgain] = useState<string[]>([]);

  const advance = useCallback(
    async (fromWave: WaveDetail, again: boolean, extraSkip: string[] = [], justLeft?: string) => {
      const toComplete = async () => {
        const summary = await reviewApi.summary(fromWave.wave);
        setSkipped([]);
        setSeenAgain([]);
        setPhase({ kind: "complete", summary });
      };
      if (again) {
        // Going over the wave again: walk your own bills once each, in order.
        const seen = justLeft ? [...seenAgain, justLeft] : seenAgain;
        setSeenAgain(seen);
        const w = await reviewApi.wave(fromWave.wave, [], true);
        const nextItem = w.items.find((i) => (i.state === "again" || i.state === "open" || i.state === "back" || i.state === "mine") && !seen.includes(i.itemId));
        if (!nextItem) return toComplete();
        setPhase({
          kind: "bill",
          wave: w,
          itemId: nextItem.itemId,
          again: true,
        });
        return;
      }
      const skip = [...skipped, ...extraSkip];
      const w = await reviewApi.wave(fromWave.wave, skip);
      const remaining = w.items.filter((i) => i.state !== "done");
      if (!w.next || remaining.length === 0) return toComplete();
      setPhase({ kind: "bill", wave: w, itemId: w.next, again: false });
    },
    [skipped, seenAgain],
  );

  // The wave screens name the set in the nav, where WAVES would be (design: "FRESH SET").
  const inWaves = phase.kind === "start" || phase.kind === "bill" || phase.kind === "complete";
  useEffect(() => {
    setHeaderNote(inWaves ? "FRESH SET" : null);
    return () => setHeaderNote(null);
  }, [inWaves, setHeaderNote]);

  // Each new screen (wave start, next bill, wave complete) opens at the top.
  const screenKey = phase.kind === "bill" ? `bill:${phase.itemId}` : phase.kind;
  useEffect(() => {
    window.scrollTo({ top: 0 });
  }, [screenKey]);

  const ov = overview;
  const totalWaves = ov?.totalWaves ?? 0;

  // Water level shows progress through the set: each wave's share fills as its bills are
  // recorded. It runs from 15% (nothing done) to 85% (all done) so wave 1 still has water.
  const progress = (done: number) => 0.15 + 0.7 * Math.min(1, Math.max(0, done));
  let level: number = reviewWater.level.allWavesDone;
  let strength: "full" | "calm" = "full";
  if (phase.kind === "start") {
    level = progress(((phase.wave.n || 1) - 1) / Math.max(1, phase.wave.totalWaves));
  } else if (phase.kind === "bill") {
    const w = phase.wave;
    const done = w.items.filter((i) => i.state === "done").length;
    level = progress(((w.n || 1) - 1 + done / Math.max(1, w.items.length)) / Math.max(1, w.totalWaves));
    strength = "calm";
  } else if (phase.kind === "complete") {
    level = progress(phase.summary.n / Math.max(1, phase.summary.totalWaves));
  }
  const billWater = waterOn && WATER_DURING_BILLS_ON;

  if (phase.kind === "loading") return <main className="min-h-[70vh]" aria-busy="true" />;
  if (phase.kind === "error") {
    return (
      <main className="mx-auto max-w-[85rem] px-10 py-20">
        <p className="uic-review-intro">{phase.message}</p>
      </main>
    );
  }

  if (phase.kind === "bill" && mobile) {
    return <BillStep phase={phase} mobile waterOn={billWater} onAdvance={advance} onSkip={(id) => setSkipped((s) => [...s, id])} skipped={skipped} />;
  }

  return (
    <WaterSection level={level} strength={strength} on={phase.kind === "bill" ? billWater : waterOn}>
      {phase.kind === "start" ? (
        <WaveStart
          rule={phase.wave.rule}
          n={phase.wave.n}
          totalWaves={phase.wave.totalWaves}
          count={phase.wave.items.length}
          wavesDone={(ov?.waves ?? []).filter((w) => w.open === 0 && w.back === 0).length}
          variant={phase.variant}
          onStart={() => {
            setSkipped([]);
            const first = phase.wave.next ?? phase.wave.items[0]?.itemId;
            if (first)
              setPhase({
                kind: "bill",
                wave: phase.wave,
                itemId: first,
                again: false,
              });
          }}
        />
      ) : null}
      {phase.kind === "bill" ? <BillStep phase={phase} mobile={false} waterOn={billWater} onAdvance={advance} onSkip={(id) => setSkipped((s) => [...s, id])} skipped={skipped} /> : null}
      {phase.kind === "complete" ? (
        <WaveComplete
          summary={phase.summary}
          onNext={async () => {
            if (!phase.summary.nextWave) return;
            const w = await reviewApi.wave(phase.summary.nextWave);
            setOverview(await reviewApi.overview());
            setPhase({ kind: "start", wave: w, variant: "next" });
          }}
          onAgain={async () => {
            const w = await reviewApi.wave(phase.summary.wave, [], true);
            const first = w.items.find((i) => i.state === "again" || i.state === "open")?.itemId;
            setSeenAgain([]);
            if (first) setPhase({ kind: "bill", wave: w, itemId: first, again: true });
          }}
          onDone={() => void begin()}
        />
      ) : null}
      {phase.kind === "done" ? <CaughtUp totalWaves={totalWaves} ruleChangesWaiting={ov?.ruleChangesWaiting ?? 0} flagsWaiting={ov?.flagsWaiting ?? 0} isRuleManager={me.isRuleManager} /> : null}
    </WaterSection>
  );
}

/**
 * Deep link from Slack: /review?wave=<field key>&record=<Pending record id>. Either part may be
 * left out. Dropped from the address bar once it has been followed, so a reload or the DONE
 * button goes back to the reviewer's own next wave.
 */
type ReviewLink = { wave: string | null; record: string | null };

const WAVE_KEY = /^[a-z][a-z_]{0,60}$/;
const RECORD_ID = /^rec[A-Za-z0-9]{1,40}$/;

function readLink(): ReviewLink | null {
  const params = new URLSearchParams(window.location.search);
  const rawWave = params.get("wave");
  const rawRecord = params.get("record");
  const wave = rawWave && WAVE_KEY.test(rawWave) ? rawWave : null;
  const record = rawRecord && RECORD_ID.test(rawRecord) ? rawRecord : null;
  return wave || record ? { wave, record } : null;
}

function clearLink(): void {
  const params = new URLSearchParams(window.location.search);
  if (!params.has("wave") && !params.has("record")) return;
  params.delete("wave");
  params.delete("record");
  const rest = params.toString();
  window.history.replaceState(window.history.state, "", `${window.location.pathname}${rest ? `?${rest}` : ""}`);
}

const NEEDS_WORK = new Set(["open", "back", "mine"]);

/**
 * Where a link lands: the record's bill in that wave while it still needs an answer; otherwise
 * that wave's start screen, or its summary once every bill in it is answered. A record without a
 * wave opens its first bill that still needs an answer. A bill someone already recorded never
 * opens as a fresh bill. Null (an unknown or empty wave, or a record with nothing left) falls
 * back to the reviewer's own next wave.
 */
async function linkedPhase(ov: WaveOverview, link: ReviewLink): Promise<Phase | null> {
  const present = ov.waves.map((w) => w.wave);
  if (link.wave) {
    if (!present.includes(link.wave)) return null;
    const wave = await reviewApi.wave(link.wave);
    const item = link.record ? wave.items.find((i) => i.itemId === `${link.record}:${link.wave}`) : undefined;
    if (item && NEEDS_WORK.has(item.state)) return { kind: "bill", wave, itemId: item.itemId, again: false };
    if (wave.items.some((i) => NEEDS_WORK.has(i.state))) return { kind: "start", wave, variant: "start" };
    return { kind: "complete", summary: await reviewApi.summary(link.wave) };
  }
  for (const key of present) {
    const wave = await reviewApi.wave(key);
    const item = wave.items.find((i) => i.itemId === `${link.record}:${key}`);
    if (item && NEEDS_WORK.has(item.state)) return { kind: "bill", wave, itemId: item.itemId, again: false };
  }
  return null;
}

const LIVE_WAVE_MS = 15_000;

function BillStep({
  phase,
  mobile,
  waterOn,
  onAdvance,
  onSkip,
  skipped,
}: {
  phase: Extract<Phase, { kind: "bill" }>;
  mobile: boolean;
  waterOn: boolean;
  onAdvance: (wave: WaveDetail, again: boolean, extraSkip?: string[], justLeft?: string) => Promise<void>;
  onSkip: (itemId: string) => void;
  skipped: string[];
}) {
  const c = useBill(phase.itemId);
  const d = c.detail;
  // Others answer bills in this wave while you read: refresh it every 15s so the progress bar,
  // the counts and the FINISH WAVE label stay true. Kept per phase.wave (a new wave starts fresh).
  const [live, setLive] = useState<{ src: WaveDetail; wave: WaveDetail }>({ src: phase.wave, wave: phase.wave });
  const wave = live.src === phase.wave ? live.wave : phase.wave;
  useEffect(() => {
    const src = phase.wave;
    const t = window.setInterval(() => {
      if (document.hidden) return;
      reviewApi
        .wave(src.wave, skipped, phase.again)
        .then((w) => setLive({ src, wave: w }))
        .catch(() => undefined);
    }, LIVE_WAVE_MS);
    return () => window.clearInterval(t);
  }, [phase.wave, phase.again, skipped]);
  const liveSegments = wave.items.map((i) => (i.state === "again" ? "done" : i.state));

  // Last bill of the wave for me: nothing else open, mine or skipped.
  const others = wave.items.filter((i) => i.itemId !== phase.itemId && (i.state === "open" || i.state === "back" || i.state === "mine" || (phase.again && i.state === "again")));
  const isLast = others.length === 0;

  // Flagged as not belonging (G1), by you or by someone else while you had it open.
  if (c.aside) {
    const done = (
      <FlagDone
        aside={c.aside}
        place={d?.place ?? c.aside.place}
        billId={d?.billId ?? c.aside.billId}
        title={d?.title ?? c.aside.title}
        hadAnswer={!!c.answer}
        onNext={() => void onAdvance(wave, phase.again, [], phase.itemId)}
        onUndo={() => void c.undoFlag()}
        undoError={c.flagError}
        compact={mobile}
      />
    );
    if (mobile) return <main className="relative z-[1] box-border px-4 pb-24 pt-6">{done}</main>;
    return (
      <div className="relative z-[1]">
        <main className="mx-auto box-border max-w-[85rem] px-10 pb-[var(--spacing-review-page-bottom)] pt-[var(--spacing-review-page-top)]">{done}</main>
      </div>
    );
  }

  if (!d) {
    return (
      <main className="min-h-[70vh]" aria-busy="true">
        {c.error ? <p className="mx-auto max-w-[85rem] px-10 py-20 text-review-yellow">{c.error}</p> : null}
      </main>
    );
  }

  if (d.lockedBy) {
    const skipTarget = wave.items.find((i) => i.itemId !== d.itemId && (i.state === "open" || i.state === "back" || i.state === "mine") && !skipped.includes(i.itemId));
    return (
      <LockedBill
        by={d.lockedBy.name}
        initials={d.lockedBy.initials}
        place={d.place}
        billId={d.billId}
        title={d.title}
        skipTo={skipTarget ? skipTarget.n : null}
        band={
          <BillBand
            waveN={wave.n}
            totalWaves={wave.totalWaves}
            title={d.rule.title}
            question={d.rule.question}
            n={d.n}
            total={d.total}
            segments={liveSegments}
            doneCount={liveSegments.filter((x) => x === "done").length}
            status={`${d.lockedBy.name} is working on this bill`}
          />
        }
        onSkip={() => {
          onSkip(d.itemId);
          void onAdvance(wave, phase.again, [d.itemId]);
        }}
      />
    );
  }

  const advance = () => void onAdvance(wave, phase.again, [], phase.itemId);
  if (mobile) return <MobileBill c={c} waterOn={waterOn} isLast={isLast} onAdvance={advance} liveSegments={liveSegments} />;
  return <DesktopBill c={c} waveN={wave.n} totalWaves={wave.totalWaves} isLast={isLast} onAdvance={advance} liveSegments={liveSegments} />;
}

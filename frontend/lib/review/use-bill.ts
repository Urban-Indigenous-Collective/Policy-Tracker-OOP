"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { reviewApi, ReviewApiError, type Answer, type FlagReason, type ItemDetail, type LineTier, type SetAside, type Tier } from "@/lib/review/api";

const HEARTBEAT_MS = 15_000;
const JOB_POLL_MS = 1_500;
const PENDING_POLL_MS = 20_000;

export type Stage = "answer" | "thread" | "done";

export function stageOf(a: Answer | null): Stage {
  if (!a) return "answer";
  if (a.status === "recorded" || a.status === "pending") return "done";
  return "thread";
}

/** Everything one bill screen needs: the bill, its lock, the answer and the exchange. */
export function useBill(itemId: string | null) {
  const [detail, setDetail] = useState<ItemDetail | null>(null);
  const [answer, setAnswer] = useState<Answer | null>(null);
  const [pick, setPick] = useState<Tier | null>(null);
  const [why, setWhy] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  /** Flagged as not belonging (G1), by you or by someone else while you had it open. */
  const [aside, setAside] = useState<SetAside | null>(null);
  const [flagError, setFlagError] = useState<string | null>(null);
  const openedRef = useRef<string | null>(null);

  const load = useCallback(async (id: string) => {
    const d = await reviewApi.openItem(id);
    setDetail(d);
    setAnswer(d.answer);
    if (d.answer) setPick(d.answer.first);
    return d;
  }, []);

  // Open the bill (takes its lock); release it when leaving.
  useEffect(() => {
    if (!itemId) return;
    let alive = true;
    openedRef.current = itemId;
    // Clearing the previous bill's state when the bill changes is intended.
    /* eslint-disable react-hooks/set-state-in-effect */
    setDetail(null);
    setAnswer(null);
    setPick(null);
    setWhy("");
    setError(null);
    setAside(null);
    setFlagError(null);
    /* eslint-enable react-hooks/set-state-in-effect */
    load(itemId).catch((e) => {
      if (!alive) return;
      // Someone flagged it before you got here: show who, not an error.
      if (e instanceof ReviewApiError && e.code === "set_aside") {
        reviewApi
          .heartbeat(itemId)
          .then((r) => (alive && r.setAside ? setAside(r.setAside) : setError(e.message)))
          .catch(() => alive && setError(e.message));
        return;
      }
      setError(e instanceof Error ? e.message : "Couldn't open the bill.");
    });
    const leave = () => {
      void reviewApi.leave(itemId).catch(() => undefined);
    };
    window.addEventListener("pagehide", leave);
    return () => {
      alive = false;
      window.removeEventListener("pagehide", leave);
      leave();
    };
  }, [itemId, load]);

  // Heartbeat while open; re-check every 15 s while someone else has it.
  const locked = !!detail?.lockedBy;
  useEffect(() => {
    if (!itemId || !detail) return;
    const t = window.setInterval(() => {
      if (locked) {
        load(itemId).catch((e) => {
          if (e instanceof ReviewApiError && e.code === "set_aside") {
            reviewApi
              .heartbeat(itemId)
              .then((r) => r.setAside && setAside(r.setAside))
              .catch(() => undefined);
          }
        });
      } else {
        reviewApi
          .heartbeat(itemId)
          .then((r) => {
            if (r.setAside) setAside(r.setAside);
          })
          .catch(() => undefined);
      }
    }, HEARTBEAT_MS);
    return () => window.clearInterval(t);
  }, [itemId, detail, locked, load]);

  // Follow the model job while it runs; while offline/pending, check back now and then.
  const jobActive = !!answer?.job && (answer.job.status === "queued" || answer.job.status === "running");
  const waitingOffline = answer?.status === "open" && !!answer.offline;
  useEffect(() => {
    if (!answer || (!jobActive && !waitingOffline)) return;
    const t = window.setTimeout(
      () => {
        reviewApi
          .getAnswer(answer.id)
          .then(setAnswer)
          .catch(() => undefined);
      },
      jobActive ? JOB_POLL_MS : PENDING_POLL_MS,
    );
    return () => window.clearTimeout(t);
  }, [answer, jobActive, waitingOffline]);

  const run = useCallback(async <T,>(fn: () => Promise<T>): Promise<T | null> => {
    setBusy(true);
    setError(null);
    try {
      return await fn();
    } catch (e) {
      setError(e instanceof ReviewApiError || e instanceof Error ? e.message : "Something went wrong.");
      return null;
    } finally {
      setBusy(false);
    }
  }, []);

  const record = useCallback(async () => {
    if (!itemId || !pick || busy) return;
    const a = await run(() => reviewApi.answer(itemId, pick, why));
    if (a) {
      setAnswer(a);
      // The draft is shown once an answer is recorded.
      const d = await reviewApi.openItem(itemId).catch(() => null);
      if (d) setDetail(d);
    }
  }, [itemId, pick, why, busy, run]);

  const reply = useCallback(
    async (text: string) => {
      if (!answer) return;
      const a = await run(() => reviewApi.reply(answer.id, text));
      if (a) setAnswer(a);
    },
    [answer, run],
  );

  const settle = useCallback(
    async (choice: "keep" | "change") => {
      if (!answer) return;
      const a = await run(() => reviewApi.settle(answer.id, choice));
      if (a) setAnswer(a);
    },
    [answer, run],
  );

  const recordPending = useCallback(async () => {
    if (!answer) return;
    const a = await run(() => reviewApi.recordPending(answer.id));
    if (a) setAnswer(a);
  }, [answer, run]);

  const retry = useCallback(async () => {
    if (!answer) return;
    const a = await run(() => reviewApi.retry(answer.id));
    if (a) setAnswer(a);
  }, [answer, run]);

  const undo = useCallback(async () => {
    if (!answer || !itemId) return;
    const ok = await run(() => reviewApi.undo(answer.id));
    if (ok) {
      setAnswer(null);
      setPick(null);
      setWhy("");
      await load(itemId).catch(() => undefined);
    }
  }, [answer, itemId, load, run]);

  const propose = useCallback(
    async (line: LineTier, text: string, reason: string) => {
      if (!itemId) return false;
      const r = await run(() => reviewApi.propose({ itemId, line, text, why: reason, answerId: answer?.id }));
      return !!r;
    },
    [itemId, answer, run],
  );

  const flag = useCallback(
    async (reason: FlagReason, keep: string, note: string): Promise<string | null> => {
      if (!itemId) return "No bill open.";
      try {
        const f = await reviewApi.flag(itemId, { reason, keep, note });
        setFlagError(null);
        setAside({
          flagId: f.id,
          billId: f.billId,
          title: f.title,
          place: f.place,
          by: f.by,
          mine: true,
          reason: f.reason,
          reasonLabel: f.reasonLabel,
          keep: f.keep,
          status: f.status === "approved" ? "approved" : "waiting",
          direct: f.direct,
        });
        return null;
      } catch (e) {
        return e instanceof Error ? e.message : "Something went wrong.";
      }
    },
    [itemId],
  );

  const undoFlag = useCallback(async () => {
    if (!aside || !itemId) return;
    try {
      await reviewApi.undoFlag(aside.flagId);
      setAside(null);
      setFlagError(null);
      await load(itemId).catch(() => undefined);
    } catch (e) {
      setFlagError(e instanceof Error ? e.message : "Couldn’t undo it.");
    }
  }, [aside, itemId, load]);

  return {
    detail,
    answer,
    aside,
    flag,
    undoFlag,
    flagError,
    stage: stageOf(answer),
    pick,
    setPick: (t: Tier) => {
      if (stageOf(answer) === "answer") setPick(t);
    },
    why,
    setWhy,
    busy,
    error,
    record,
    reply,
    settle,
    recordPending,
    retry,
    undo,
    propose,
    reload: () => (itemId ? load(itemId) : Promise.resolve(null)),
  };
}

export type BillController = ReturnType<typeof useBill>;

export function doneText(a: Answer): { title: string; body: string } {
  const final = a.final ?? a.first;
  if (a.status === "pending" || a.settled === "pending") {
    return {
      title: `${final}, recorded · pushback pending`,
      body: "When UIC’s AI model is back, this bill comes back to you with its pushback. You can keep or change your answer then.",
    };
  }
  if (a.settled === "agreed") return { title: `${final}. You and the draft agree`, body: "Saved with your name and your reason. No pushback needed." };
  if (a.settled === "kept") return { title: `${final}, kept over the draft`, body: "Saved with the exchange, so the answer key shows how it was settled." };
  return { title: `Changed to ${final}`, body: "Saved with your first answer and the exchange, so the answer key shows how it was settled." };
}

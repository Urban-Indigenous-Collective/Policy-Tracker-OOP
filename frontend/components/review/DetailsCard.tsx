"use client";

import { useCallback, useEffect, useState } from "react";

import { reviewApi, ReviewApiError, type Details } from "@/lib/review/api";

/** A document's details beyond the six answers (G2): State, Name, Categories, Summary and the
 * source link. Read-only until Edit; saves straight to the Pending row. Follows the Details
 * card in designs/G1WaveFlowRemove.dc.html and the DETAILS sheet in G1MobileBillRemove. */

const LINK_BAD = "The link has to start with http:// or https://.";

function looksLikeLink(s: string): boolean {
  return /^https?:\/\/\S{4,}$/.test(s.trim());
}

function savedWhen(iso: string): string {
  const mins = Math.round((Date.now() - new Date(iso).getTime()) / 60000);
  if (mins <= 1) return "just now";
  if (mins < 60) return `${mins} minutes ago`;
  const hours = Math.round(mins / 60);
  if (hours < 24) return hours === 1 ? "an hour ago" : `${hours} hours ago`;
  return new Date(iso).toLocaleDateString("en-US", { month: "short", day: "numeric" });
}

export function DetailsCard({
  itemId,
  meShort,
  startEditing = false,
  compact = false,
  onSaved,
  onEditingChange,
}: {
  itemId: string;
  meShort: string;
  /** Opened from "Wrong or dead source": go straight to editing. */
  startEditing?: boolean;
  compact?: boolean;
  onSaved?: (d: Details) => void;
  onEditingChange?: (editing: boolean) => void;
}) {
  const [d, setD] = useState<Details | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [editing, setEditingState] = useState(startEditing);
  const setEditing = (on: boolean) => {
    setEditingState(on);
    onEditingChange?.(on);
  };
  const [form, setForm] = useState({ state: "", name: "", categories: [] as string[], summary: "", link: "" });
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [linkBad, setLinkBad] = useState(false);
  const [justSaved, setJustSaved] = useState(false);
  const [linkChanged, setLinkChanged] = useState(false);

  const fill = useCallback((x: Details) => setForm({ state: x.state, name: x.name, categories: x.categories, summary: x.summary, link: x.link }), []);

  useEffect(() => {
    let alive = true;
    reviewApi
      .details(itemId)
      .then((x) => {
        if (!alive) return;
        setD(x);
        fill(x);
      })
      .catch((e) => alive && setLoadError(e instanceof Error ? e.message : "Couldn’t load the details."));
    return () => {
      alive = false;
    };
  }, [itemId, fill]);

  const save = async () => {
    if (saving || !d) return;
    if (!looksLikeLink(form.link)) {
      setLinkBad(true);
      return;
    }
    setSaving(true);
    setError(null);
    setLinkBad(false);
    const loaded = { state: d.state, name: d.name, categories: d.categories, summary: d.summary, link: d.link };
    try {
      const x = await reviewApi.saveDetails(itemId, { loaded, value: form });
      setD(x);
      fill(x);
      setEditing(false);
      setJustSaved(true);
      setLinkChanged(!!x.changed?.includes("Bill Overview (Link)"));
      onSaved?.(x);
    } catch (e) {
      const msg = e instanceof Error ? e.message : "Something went wrong.";
      if (msg === LINK_BAD) setLinkBad(true);
      else setError(msg);
      // Someone changed the row underneath: load it again, keeping only what you changed.
      if (e instanceof ReviewApiError && e.code === "changed") {
        const fresh = await reviewApi.details(itemId).catch(() => null);
        if (fresh) {
          const mine = (k: keyof typeof form) => JSON.stringify(form[k]) !== JSON.stringify(loaded[k]);
          setD(fresh);
          setForm({
            state: mine("state") ? form.state : fresh.state,
            name: mine("name") ? form.name : fresh.name,
            categories: mine("categories") ? form.categories : fresh.categories,
            summary: mine("summary") ? form.summary : fresh.summary,
            link: mine("link") ? form.link : fresh.link,
          });
        }
      }
    } finally {
      setSaving(false);
    }
  };

  const label = compact ? "text-[10px] font-bold tracking-[2.5px]" : "text-label-xs font-bold tracking-label";
  const fieldLabel = "flex flex-col gap-2.5 text-body-sm font-semibold text-muted";
  const field = `uic-review-field ${compact ? "!min-h-11 !px-[18px] !text-[length:var(--text-body-md)]" : ""}`;
  const grid = `m-0 grid ${compact ? "grid-cols-[84px_minmax(0,1fr)] gap-x-3.5 gap-y-3 text-body-sm leading-[21px]" : "grid-cols-[92px_minmax(0,1fr)] gap-x-[18px] gap-y-3.5 text-[length:var(--text-body-md)] leading-6"}`;

  const body = (
    <>
      {loadError ? (
        <p role="alert" className="m-0 text-body-sm font-semibold text-review-yellow">
          {loadError}
        </p>
      ) : null}
      {!d && !loadError ? <p className="m-0 text-body-sm text-muted">Loading…</p> : null}
      {d && !editing ? (
        <>
          <dl className={grid}>
            <dt className="font-bold text-muted">State</dt>
            <dd className="m-0">{d.stateText}</dd>
            <dt className="font-bold text-muted">Name</dt>
            <dd className="m-0">{d.name || "—"}</dd>
            <dt className="font-bold text-muted">Categories</dt>
            <dd className="m-0">{d.categories.length ? d.categories.join(", ") : "None"}</dd>
            <dt className="font-bold text-muted">Summary</dt>
            <dd className="m-0 whitespace-pre-line text-foreground-muted">{d.summary || "—"}</dd>
            <dt className="font-bold text-muted">Source</dt>
            <dd className="m-0 [overflow-wrap:anywhere]">
              {d.link ? (
                <a href={d.link} target="_blank" rel="noreferrer" className="text-review-mint underline underline-offset-4">
                  {d.link}
                </a>
              ) : (
                "—"
              )}
            </dd>
          </dl>
          {justSaved && d.lastEdit ? (
            <span role="status" className="text-body-sm font-semibold text-review-mint">
              Saved to Pending {savedWhen(d.lastEdit.at)}, by {d.lastEdit.by === meShort ? "you" : d.lastEdit.by}.{" "}
              {linkChanged
                ? "The answers came from the old link, so tonight’s run holds this document for a person."
                : "Tonight’s run keeps your edits."}
            </span>
          ) : null}
        </>
      ) : null}
      {d && editing ? (
        <div className={`flex flex-col ${compact ? "gap-4" : "gap-5"}`}>
          <label className={fieldLabel}>
            State
            <select value={form.state} onChange={(e) => setForm({ ...form, state: e.target.value })} className={field}>
              {d.states.map((s) => (
                <option key={s.code} value={s.code}>
                  {s.code === "National" || s.code === "US" ? s.name : `${s.code} · ${s.name}`}
                </option>
              ))}
            </select>
          </label>
          <p className="m-0 -mt-2.5 text-body-sm leading-[22px] text-muted">A U.S. Attorney district posting takes its district’s state, even when it repeats a national release.</p>
          <label className={fieldLabel}>
            Name
            <input type="text" value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} className={field} />
          </label>
          <div role="group" aria-label="Categories" className="flex flex-col gap-2.5">
            <span className="text-body-sm font-semibold text-muted">Categories</span>
            <div className={`flex flex-wrap ${compact ? "gap-1.5" : "gap-2"}`}>
              {d.categoryChoices.map((c) => {
                const on = form.categories.includes(c);
                return (
                  <button
                    key={c}
                    type="button"
                    aria-pressed={on}
                    onClick={() => setForm({ ...form, categories: on ? form.categories.filter((x) => x !== c) : [...form.categories, c] })}
                    className={`uic-review-chip ${on ? "!border-accent !bg-accent !text-foreground" : ""} ${compact ? "!min-h-9 !rounded-[20px] !px-3.5 !text-label-xs" : "!min-h-10 !px-[18px]"}`}
                  >
                    {c}
                  </button>
                );
              })}
            </div>
            {d.otherCategories.length ? (
              <p className="m-0 text-body-sm leading-[22px] text-muted">Changing the categories also rewrites {d.otherCategories.length} old {d.otherCategories.length === 1 ? "entry" : "entries"} as plain names.</p>
            ) : null}
          </div>
          <label className={fieldLabel}>
            Summary
            <textarea rows={compact ? 5 : 4} value={form.summary} onChange={(e) => setForm({ ...form, summary: e.target.value })} className={`uic-review-field resize-y ${compact ? "!rounded-2xl !px-4 !py-3 !text-[length:var(--text-body-md)] !leading-[22px]" : ""}`} />
          </label>
          <label className={fieldLabel}>
            Source link
            <input
              type="url"
              inputMode="url"
              value={form.link}
              onChange={(e) => {
                setForm({ ...form, link: e.target.value });
                setLinkBad(false);
              }}
              aria-invalid={linkBad}
              className={field}
            />
          </label>
          {linkBad ? (
            <p role="alert" className="m-0 -mt-2.5 text-body-sm font-semibold leading-[22px] text-review-yellow">
              {LINK_BAD}
            </p>
          ) : null}
          <div className={compact ? "grid grid-cols-[2fr_1fr] gap-2" : "flex flex-wrap items-center gap-6"}>
            <button type="button" onClick={save} aria-disabled={saving} className={`uic-review-btn ${compact ? "!h-[46px] !px-2 !py-0 !text-[length:var(--text-review-label-mobile)] !tracking-[2px]" : "!px-8 !py-[15px]"}`}>
              {saving ? "SAVING…" : "SAVE"}
            </button>
            <button
              type="button"
              onClick={() => {
                setEditing(false);
                setError(null);
                setLinkBad(false);
                fill(d);
              }}
              className={compact ? "uic-review-btn uic-review-btn-outline !h-[46px] !px-2 !py-0 !text-[length:var(--text-review-label-mobile)] !tracking-[2px]" : "min-h-11 text-body-sm font-semibold text-foreground underline underline-offset-4"}
            >
              {compact ? "CANCEL" : "Cancel"}
            </button>
          </div>
          {error ? (
            <p role="alert" className="m-0 text-body-sm font-semibold leading-[22px] text-review-yellow">
              {error}
            </p>
          ) : null}
          <p className="m-0 text-body-sm leading-[22px] text-muted">Saves straight to the Pending row. Your answers to this wave’s question are separate.</p>
        </div>
      ) : null}
    </>
  );

  if (compact) return <div className="flex flex-col gap-4">{body}</div>;
  return (
    <section aria-label="Details" className="uic-review-card box-border flex flex-col gap-[22px] !rounded-[var(--radius-review-card)] px-8 py-7">
      <div className="flex items-center justify-between gap-4">
        <span className={label}>DETAILS</span>
        {d && !editing ? (
          <button
            type="button"
            onClick={() => {
              setEditing(true);
              setJustSaved(false);
            }}
            className="uic-review-chip !min-h-8 !px-4 !text-label-xs"
          >
            Edit
          </button>
        ) : null}
      </div>
      {body}
    </section>
  );
}

/** The phone's DETAILS sheet: read first, Edit inside. */
export function DetailsSheetBody({ itemId, billId, meShort, startEditing, onClose }: { itemId: string; billId: string; meShort: string; startEditing?: boolean; onClose: () => void }) {
  const [editing, setEditing] = useState(!!startEditing);
  // Remount only to start editing; a save or cancel stays in the same card (keeps "Saved").
  const [opened, setOpened] = useState(0);
  return (
    <>
      <div className="flex items-center justify-between gap-3">
        <span className="text-[length:var(--text-review-label-mobile)] font-bold uppercase tracking-[2.5px]">DETAILS · {billId}</span>
        <span className="flex gap-2">
          {!editing ? (
            <button
              type="button"
              onClick={() => {
                setEditing(true);
                setOpened((n) => n + 1);
              }}
              className="uic-review-chip !min-h-8 !px-3.5 !text-[length:var(--text-review-label-mobile)] !font-bold !tracking-[2px]">
              EDIT
            </button>
          ) : null}
          <button type="button" onClick={onClose} className="uic-review-chip !min-h-8 !px-3.5 !text-[length:var(--text-review-label-mobile)] !font-bold !tracking-[2px]">
            CLOSE
          </button>
        </span>
      </div>
      <DetailsCard key={opened} itemId={itemId} meShort={meShort} startEditing={editing} compact onEditingChange={setEditing} />
    </>
  );
}

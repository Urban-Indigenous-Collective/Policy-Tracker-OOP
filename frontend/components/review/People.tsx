"use client";

import { useCallback, useEffect, useState, type FormEvent } from "react";

import { useReviewSession } from "@/components/review/ReviewSession";
import { WaterSection } from "@/components/review/ReviewWater";
import { Label } from "@/components/review/ui";
import { reviewWater } from "@/lib/design/tokens";
import { reviewApi, type PersonRow } from "@/lib/review/api";

function ago(iso: string | null): string {
  if (!iso) return "—";
  const mins = Math.round((Date.now() - new Date(iso).getTime()) / 60000);
  if (mins < 5) return "Now";
  if (mins < 60) return `${mins} minutes ago`;
  const h = Math.round(mins / 60);
  if (h < 24) return h === 1 ? "1 hour ago" : `${h} hours ago`;
  const d = Math.round(h / 24);
  if (d === 1) return "Yesterday";
  if (d < 14) return `${d} days ago`;
  return new Date(iso).toLocaleDateString("en-US", { month: "short", day: "numeric" });
}

function RoleChip({ role }: { role: PersonRow["role"] }) {
  if (role === "owner") return <span className="rounded-full bg-accent px-4 py-0.5 text-body-sm font-semibold text-foreground">Owner</span>;

  if (role === "admin") return <span className="rounded-full border border-review-mint px-[15px] py-px text-body-sm font-semibold text-review-mint">Admin</span>;
  return <span className="rounded-full border border-[rgb(255_255_255/0.6)] px-[15px] py-px text-body-sm font-semibold">Reviewer</span>;
}

export function People() {
  const { me, waterOn } = useReviewSession();
  const [rows, setRows] = useState<PersonRow[] | null>(null);
  const [canAppoint, setCanAppoint] = useState(false);
  const [canOwners, setCanOwners] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [email, setEmail] = useState("");
  const [name, setName] = useState("");
  const [role, setRole] = useState<"reviewer" | "admin">("reviewer");
  const [ends, setEnds] = useState("");
  const [sentTo, setSentTo] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [confirming, setConfirming] = useState<{ id: number; kind: "end" | "cancel" } | null>(null);

  const load = useCallback(async () => {
    try {
      const r = await reviewApi.people();
      setRows(r.people);
      setCanAppoint(r.canAppointRuleManagers);
      setCanOwners(r.canManageOwners);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Couldn’t load people.");
    }
  }, []);

  useEffect(() => {
    // Loading the list on mount is the point of this effect.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void load();
  }, [load]);

  const act = async (fn: () => Promise<unknown>) => {
    setBusy(true);
    setError(null);
    try {
      await fn();
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : "That didn’t work.");
    } finally {
      setBusy(false);
      setConfirming(null);
    }
  };

  const invite = async (e: FormEvent) => {
    e.preventDefault();
    if (!email.includes("@")) return;
    setBusy(true);
    setError(null);
    try {
      const r = await reviewApi.invite({ email, name, role, accessEnds: ends || null });
      setSentTo(r.email);
      setEmail("");
      setName("");
      setEnds("");
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "The invite didn’t send.");
    } finally {
      setBusy(false);
    }
  };

  const ok = email.includes("@") && !busy;
  // Row actions: 40px pills; ending access or cancelling an invite is yellow (design).
  const smallBtn = "uic-review-chip !min-h-10 whitespace-nowrap";
  const dangerBtn = "uic-review-chip uic-review-chip-yellow !min-h-10 whitespace-nowrap";

  return (
    <WaterSection level={reviewWater.level.people} strength="calm" on={waterOn}>
      <main className="relative z-[1] mx-auto box-border flex max-w-[85rem] flex-col gap-10 px-5 pb-[260px] pt-10 lg:gap-[72px] lg:px-10 lg:pt-[72px]">
        <div className="uic-review-card flex flex-col p-[var(--spacing-review-card-pad-mobile)] lg:!border-0 lg:!bg-transparent lg:p-0">
          <Label className="mb-[22px]">PEOPLE</Label>
          <h1 className="uic-review-title m-0">Who can review</h1>
          <p className="uic-review-intro mb-0 mt-[18px] max-w-[640px]">Anyone who signs in with a UIC Google account is an admin. Admins invite everyone else.</p>
        </div>

        <div className="flex flex-wrap items-stretch gap-10">
          <form onSubmit={invite} aria-label="Invite someone" className="uic-review-card box-border flex min-w-0 flex-[0_1_540px] flex-col gap-7 p-[var(--spacing-review-card-pad-mobile)] lg:p-[var(--spacing-review-card-pad)] lg:pb-[52px]">
            <span className="text-label-xs font-bold tracking-label">INVITE SOMEONE</span>
            <label className="flex flex-col gap-2.5 text-body-sm font-semibold text-muted">
              Email
              <input type="email" required value={email} onChange={(e) => setEmail(e.target.value)} placeholder="name@example.com" className="uic-review-field" />
            </label>
            <label className="flex flex-col gap-2.5 text-body-sm font-semibold text-muted">
              Name
              <input type="text" value={name} onChange={(e) => setName(e.target.value)} placeholder="So the team knows who answered" className="uic-review-field" />
            </label>
            <div role="group" aria-label="Role" className="flex flex-col gap-2.5">
              <span className="text-body-sm font-semibold text-muted">Role</span>
              <div className="flex flex-wrap gap-2.5">
                {(["reviewer", "admin"] as const).map((r) => (
                  <button
                    key={r}
                    type="button"
                    aria-pressed={role === r}
                    onClick={() => setRole(r)}
                    className={`uic-review-chip !min-h-11 min-w-[120px] justify-center !px-6 !text-[length:var(--text-body-md)] ${role === r ? "!border-accent !bg-accent" : ""}`}
                  >
                    {r === "reviewer" ? "Reviewer" : "Admin"}
                  </button>
                ))}
              </div>
            </div>
            <label className="flex flex-col gap-2.5 text-body-sm font-semibold text-muted">
              Access ends (optional)
              <input type="date" value={ends} onChange={(e) => setEnds(e.target.value)} className="uic-review-field max-w-[240px] [color-scheme:dark]" />
              <span className="font-medium">For interns. Their sign-in stops working after this date.</span>
            </label>
            <div className="mt-1 flex flex-col gap-4">
              <button type="submit" disabled={!ok} className="uic-review-btn self-start !px-10 !py-[17px]">
                SEND INVITE
              </button>
              {sentTo ? (
                <p role="status" className="m-0 text-[length:var(--text-body-md)] font-semibold leading-6 text-review-mint">
                  Invite sent to {sentTo}. The link works for 7 days.
                </p>
              ) : (
                <p className="m-0 text-body-sm leading-[22px] text-muted">
                  They get an email with a link to set a password. If the address is a Google account, they can sign in with Google instead.
                </p>
              )}
            </div>
          </form>

          <section aria-label="Who can do what" className="uic-review-card box-border flex min-w-0 flex-[1_1_560px] flex-col gap-8 p-[var(--spacing-review-card-pad-mobile)] lg:px-[52px] lg:py-12">
            <span className="text-label-xs font-bold tracking-label">WHO CAN DO WHAT</span>
            <div className="grid grid-cols-1 items-start gap-x-7 gap-y-3 text-[length:var(--text-review-body)] leading-7 sm:grid-cols-[130px_minmax(0,1fr)] sm:gap-y-8">
              <span className="justify-self-start rounded-full bg-accent px-5 py-0.5 text-body-sm font-semibold leading-[22px]">Owner</span>
              <span>Everything an admin can do, plus choosing rule managers and other owner admins. There’s always at least one.{me.isOwner ? " You’re one." : ""}</span>
              <span className="justify-self-start rounded-full border border-review-mint px-[19px] py-px text-body-sm font-semibold leading-[22px] text-review-mint">Admin</span>
              <span>Invites people, makes reviewers admins and ends access. Anyone with a UIC Google account is one. Also reviews and proposes rule changes.</span>
              <span className="justify-self-start rounded-full border border-[rgb(255_255_255/0.6)] px-[19px] py-px text-body-sm font-semibold leading-[22px]">Reviewer</span>
              <span>Reviews waves and proposes rule changes.</span>
              <span className="justify-self-start whitespace-nowrap rounded-full border border-review-yellow px-[19px] py-px text-body-sm font-semibold leading-[22px] text-review-yellow">Rule manager</span>
              <span>Gets an email for every proposed rule change and can approve, edit or reject it. Owner admins choose them case by case. Keep this list short.</span>
            </div>
            <p className="m-0 border-t border-review-divider pt-7 text-[length:var(--text-body-md)] leading-6 text-muted">
              When someone leaves UIC and their Google account is turned off, their access here ends with it.
            </p>
          </section>
        </div>

        {error ? <p role="alert" className="m-0 text-[length:var(--text-body-md)] font-semibold text-review-yellow">{error}</p> : null}

        {rows ? (
          <section aria-label="Everyone" className="uic-review-card flex flex-col overflow-clip">
            <Label className="px-7 pb-3 pt-8">EVERYONE · {rows.length}</Label>
            <div className="overflow-x-auto">
              <table className="w-full min-w-[900px] border-separate border-spacing-0 text-left">
                <thead>
                  <tr className="text-[length:var(--text-review-label-mobile)] tracking-label text-muted">
                    {[
                      ["PERSON", "25%"],
                      ["SIGNS IN WITH", "14%"],
                      ["ROLE", "12%"],
                      ["ACCESS", "16%"],
                      ["LAST ACTIVE", "11%"],
                      ["", "22%"],
                    ].map(([h, w], i) => (
                      <th key={i} scope="col" style={{ width: w }} className={`border-b border-review-divider px-5 py-[18px] align-bottom font-bold ${i === 0 ? "pl-7" : ""} ${i === 5 ? "pr-7" : ""}`}>
                        {h || <span className="sr-only">Actions</span>}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {rows.map((p, i) => {
                    const td = `px-5 py-[22px] align-middle text-[length:var(--text-review-field)] leading-6 ${i === rows.length - 1 ? "" : "border-b border-[rgb(255_255_255/0.06)]"}`;
                    const confirm = confirming?.id === p.id ? confirming.kind : null;
                    // Admins manage everyone but owners; owner admins manage owners too, and their own
                    // rule-manager and owner grants (the server keeps at least one owner).
                    const canManage = me.isAdmin && (p.role !== "owner" || canOwners) && (!p.isMe || canOwners);
                    return (
                      <tr key={p.id}>
                        <th scope="row" className={`${td} pl-7 font-normal`}>
                          <span className="flex flex-col gap-0.5">
                            <span className="font-semibold">{p.name || p.shortName}</span>
                            <span className="text-body-sm text-muted">{p.email}</span>
                          </span>
                        </th>
                        <td className={`${td} ${p.status === "invited" ? "text-muted" : ""}`}>{p.signsInWith}</td>
                        <td className={td}>
                          {/* One pill sits inline in the cell's 24px line; several stack in a column (design). */}
                          {!p.automatic && !p.ruleManager ? (
                            <RoleChip role={p.role} />
                          ) : (
                          <span className="flex flex-col items-start gap-1.5">
                            <RoleChip role={p.role} />
                            {p.automatic ? <span className="text-label-xs font-semibold text-muted">Automatic</span> : null}
                            {p.ruleManager ? <span className="whitespace-nowrap rounded-full border border-review-yellow px-[15px] py-px text-label-xs font-semibold text-review-yellow">Rule manager</span> : null}
                          </span>
                          )}
                        </td>
                        <td className={`${td} ${p.role === "owner" ? "text-muted" : ""}`}>
                          <span className="flex flex-col gap-0.5">
                            <span>{p.access}</span>
                            {p.linkNote ? <span className="text-body-sm text-muted">{p.linkNote}</span> : null}
                          </span>
                        </td>
                        <td className={`${td} ${p.lastActive ? "" : "text-muted"}`}>{p.isMe ? "Now" : ago(p.lastActive)}</td>
                        <td className={`${td} pr-7`}>
                          {confirm ? (
                            <span className="flex flex-col gap-2">
                              <span className="text-body-sm font-semibold text-review-yellow">{confirm === "end" ? `End ${p.shortName}’s access?` : "Cancel this invite?"}</span>
                              <span className="flex flex-wrap gap-2">
                                <button
                                  type="button"
                                  disabled={busy}
                                  className={dangerBtn}
                                  onClick={() => void act(() => (confirm === "end" ? reviewApi.endAccess(p.id) : reviewApi.cancelInvite(p.id)))}
                                >
                                  {confirm === "end" ? "End access" : "Cancel invite"}
                                </button>
                                <button type="button" className={smallBtn} onClick={() => setConfirming(null)}>
                                  Keep
                                </button>
                              </span>
                            </span>
                          ) : canManage ? (
                            <span className="flex flex-wrap gap-2">
                              {p.status === "invited" ? (
                                <>
                                  <button type="button" disabled={busy} className={smallBtn} onClick={() => void act(() => reviewApi.resendInvite(p.id))}>
                                    Resend
                                  </button>
                                  <button type="button" className={dangerBtn} onClick={() => setConfirming({ id: p.id, kind: "cancel" })}>
                                    Cancel invite
                                  </button>
                                </>
                              ) : (
                                <>
                                  {!p.automatic && p.role !== "owner" && !p.isMe ? (
                                    <button type="button" disabled={busy} className={smallBtn} onClick={() => void act(() => reviewApi.setRole(p.id, p.role === "admin" ? "reviewer" : "admin"))}>
                                      {p.role === "admin" ? "Make reviewer" : "Make admin"}
                                    </button>
                                  ) : null}
                                  {canAppoint ? (
                                    <button type="button" disabled={busy} className={smallBtn} onClick={() => void act(() => reviewApi.setRuleManager(p.id, !p.ruleManager))}>
                                      {p.ruleManager ? "Remove rule manager" : "Make rule manager"}
                                    </button>
                                  ) : null}
                                  {canOwners && (p.role === "owner" || p.status === "active") ? (
                                    <button type="button" disabled={busy} className={smallBtn} onClick={() => void act(() => reviewApi.setOwner(p.id, p.role !== "owner"))}>
                                      {p.role === "owner" ? "Remove owner" : "Make owner"}
                                    </button>
                                  ) : null}
                                  {!p.automatic && !p.isMe ? (
                                    <button type="button" className={dangerBtn} onClick={() => setConfirming({ id: p.id, kind: "end" })}>
                                      End access
                                    </button>
                                  ) : null}
                                </>
                              )}
                            </span>
                          ) : null}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </section>
        ) : null}
      </main>
    </WaterSection>
  );
}

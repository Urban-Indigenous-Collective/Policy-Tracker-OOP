/**
 * Review panel API (`/api/review/*` on Flask, same origin). The session lives in httpOnly
 * cookies, so nothing here touches tokens. Every write sends `X-Review-Request: 1`.
 */

export type Tier = "Yes" | "Somewhat" | "No";
export type LineTier = Tier | "New";

export type Me = {
  id: number;
  email: string;
  name: string;
  shortName: string;
  role: "owner" | "admin" | "reviewer";
  isAdmin: boolean;
  isRuleManager: boolean;
  isOwner: boolean;
  isUic: boolean;
  accessEnds: string | null;
  waterOn: boolean | null;
};

/** primary: "claude" while pushback goes to Claude on Austin's Mac first (Qwen as fallback), "qwen" otherwise. */
export type ModelStatus = { online: boolean; reason: string; primary?: "claude" | "qwen" };

/** text: the full line; bill / phone: shorter wording for the rule opened on a bill and the phone rule sheet. */
export type RuleLine = { tier: LineTier; text: string; bill?: string; phone?: string; changed: string | null };

export type Rule = {
  wave: string;
  title: string;
  short: string;
  question: string;
  choices: Tier[];
  folded: { tier: Tier; after: string }[];
  lines: RuleLine[];
};

export type Quote = { pre: string; mark: string; post: string; found?: boolean };

/** sweeps: lines that may matter (G6) inside this paragraph, anchored as s1, s2… */
export type DocBlock = { text: string; quote?: number; markStart?: number; markEnd?: number; sweeps?: { n: number; start: number; end: number }[] };

/** Lines that may matter (G6): other sentences with the wave's keywords. */
/** tag: "recital" (a WHEREAS clause) or "deleted" (inside amendment markup, not in force). */
export type Sweep = { words: string[]; lines: { n: number; pre: string; mark: string; post: string; tag: "" | "recital" | "deleted" }[]; total: number };

export type ExchangeMessage = {
  who: "you" | "model";
  text: string;
  ruleLine?: Tier;
  quote?: number | null;
  at?: string;
};

export type ModelJob = {
  id: number;
  kind: "pushback" | "reply";
  status: "queued" | "running" | "done" | "offline" | "failed";
  ahead: number;
  running: boolean;
};

export type Answer = {
  id: number;
  itemId: string;
  first: Tier;
  final: Tier | null;
  draft: Tier;
  why: string;
  exchange: ExchangeMessage[];
  replied: boolean;
  settled: "" | "agreed" | "changed" | "kept" | "pending";
  status: "open" | "pending" | "ready" | "recorded" | "undone" | "reopened";
  mine: boolean;
  by: string;
  job: ModelJob | null;
  offline?: boolean;
  offlineReason?: string;
  /** Offline for the overnight answer check (planned), not a fault. */
  offlinePlanned?: boolean;
  failed?: boolean;
};

export type ItemState = "open" | "mine" | "back" | "done" | "again";

export type ItemCard = {
  itemId: string;
  n: number;
  billId: string;
  title: string;
  place: string;
  state: ItemState;
};

export type WaveOverview = {
  waves: {
    wave: string;
    n: number;
    title: string;
    question: string;
    total: number;
    done: number;
    open: number;
    back: number;
  }[];
  current: string | null;
  totalWaves: number;
  ruleChangesWaiting: number;
  /** Documents flagged as not belonging, waiting for a rule manager (0 for everyone else). */
  flagsWaiting: number;
};

export type WaveDetail = {
  wave: string;
  n: number;
  totalWaves: number;
  rule: Rule;
  items: ItemCard[];
  next: string | null;
  complete: boolean;
  nextWave: string | null;
};

export type Related = { title: string; why: string; fact: string; source: string };

export type ItemDetail = {
  itemId: string;
  wave: string;
  n: number;
  total: number;
  billId: string;
  place: string;
  title: string;
  link: string;
  docMeta: string;
  quotes: Quote[];
  blocks: DocBlock[];
  hasText: boolean;
  related: Related | null;
  /** Sent back from the site (G5): the reviewer's note is why it's up for review. */
  sentBack: { by: string; note: string; at: string } | null;
  sweep: Sweep;
  rule: Rule;
  lockedBy: { name: string; initials: string } | null;
  segments: ItemState[];
  answer: Answer | null;
  answeredBy: string | null;
  draft?: Tier;
};

export type SummaryRow = {
  itemId: string;
  billId: string;
  title: string;
  by: string | null;
  mine: boolean;
  first: Tier | null;
  draft: Tier;
  final: Tier | null;
  /** aside: flagged as not belonging (G1); kept in the summary, out of the tallies. */
  settled: "agreed" | "changed" | "kept" | "pending" | "open" | "aside";
  how: string;
  flagId?: number;
};

export type WaveSummary = {
  wave: string;
  n: number;
  totalWaves: number;
  title: string;
  tallies: { agreed: number; changed: number; kept: number; pending: number };
  rows: SummaryRow[];
  nextWave: string | null;
  nextWaveTitle: string | null;
  nextWaveShort: string | null;
};

export type Proposal = {
  id: number;
  wave: string;
  waveTitle: string;
  line: LineTier;
  title: string;
  by: string;
  first: string;
  createdAt: string;
  status: "proposed" | "approved" | "rejected";
  decidedAt: string | null;
  decidedDate: string;
  billId: string;
  change: string;
  note: string;
  promptStatus: "next_release" | "released";
  reopenedCount: number;
  before?: string;
  added?: string;
  why?: string;
  conflict?: string;
  source?: { billId: string; place: string; title: string; quote: Quote | null; story: string };
  exchange?: ExchangeMessage[];
  affected?: { answerId: number; title: string; place: string; answer: Tier }[];
  reopened?: number[];
};

export type ProposalQueue = {
  waiting: Proposal[];
  decided: Proposal[];
  proposedCount: number;
  decidedCount: number;
};

/** A document's details beyond the six answers (G2), as the Pending row has them. */
export type Details = {
  recordId: string;
  state: string;
  stateText: string;
  name: string;
  categories: string[];
  otherCategories: string[];
  summary: string;
  link: string;
  states: { code: string; name: string }[];
  categoryChoices: string[];
  lastEdit: { by: string; at: string } | null;
  changed?: string[];
};

export type DetailsForm = { state: string; name: string; categories: string[]; summary: string; link: string };

/** Nightly → needs a person (G3). */
export type NightlyQuestion = { field: string; label: string; answer: Tier | ""; explanation: string; problems: string[]; failing: boolean };
export type NightlyExplanation = {
  recordId: string;
  title: string;
  state: string;
  billId: string;
  why: string;
  link: string;
  questions: NightlyQuestion[];
  failingCount: number;
  approved: boolean;
  approvedBy: string;
};
export type NightlyParked = {
  recordId: string;
  title: string;
  state: string;
  billId: string;
  link: string;
  failures: number;
  why: string;
  queued: boolean;
  inWave: boolean;
  /** Flagged as not belonging (G1): waits for a rule manager instead. */
  flagged: boolean;
};
export type NightlyNote = { recordId: string; title: string; state: string; billId: string; kind: string; why: string };
export type NightlyView = {
  lastRun: string | null;
  night: string;
  explanations: NightlyExplanation[];
  parked: NightlyParked[];
  notes: NightlyNote[];
  needsCount: number;
  agreedWaiting: number;
  houseStyle: string[];
  /** Rows that gave up on Airtable's review tables after 10 tries (G7); kept in the portal. */
  syncProblems?: number;
};
/** savedPage: last night's text wasn't kept for this row, so quotes were checked against the saved page. */
/** The holding list (G4): documents every version agreed on, waiting for the 95% bar. */
export type HoldingRow = {
  recordId: string;
  billId: string;
  title: string;
  state: string;
  type: string;
  answers: Record<string, Tier | "">;
  waitedDays: number | null;
  asked: boolean;
  /** A night already took the request: it goes in the next wave (no Undo). */
  placed: boolean;
  flagged: boolean;
  link: string;
};
export type Holding = { rows: HoldingRow[]; total: number; questions?: { field: string; label: string }[]; error?: string };

/** Published (G8) and send-backs (G5). */
export type PublishedItem = {
  key: string;
  liveId: string;
  sitePath: string;
  status: "live" | "awaiting_sync" | "sent_back";
  billId: string;
  title: string;
  state: string;
  session: string;
  link: string;
  publishedAt: string;
  approvedBy: string;
  questions: { field: string; label: string; answer: Tier | ""; explanation: string }[];
  lookedRight: string | null;
  sentBackBy: string | null;
};
export type PublishedView = { night: string; publishedAt: string | null; items: PublishedItem[]; error?: string };
export type LiveHit = { liveId: string; billId: string; title: string; state: string; status: string };

/** The 95% bar (G9): agreed answers vs reviewers' blind first answers (agreement_bar.progress). */
export type BarSummary = { answers: number; correct: number; accuracy: number | null; low: number; high: number; proven: boolean };
export type Bar = {
  bar: number;
  overall: BarSummary;
  byType: Record<string, BarSummary>;
  missCount: number;
  misses?: { itemId: string; billId: string; question: string; docType: string; agreed: string; reviewer: string }[];
};

export type NightlyCheck = { problems: Record<string, string[]>; pass: boolean; savedPage?: boolean; approved?: boolean; removedSentences?: string[] };

export type FlagReason = "notmmip" | "dup" | "notpolicy";

/** A document flagged as not belonging, as the person who has it open sees it. */
export type SetAside = {
  flagId: number;
  billId: string;
  title: string;
  place: string;
  by: string;
  mine: boolean;
  reason: FlagReason;
  reasonLabel: string;
  keep: string;
  status: "waiting" | "approved";
  direct: boolean;
};

export type Flag = {
  id: number;
  recordId: string;
  reason: FlagReason;
  reasonLabel: string;
  billId: string;
  title: string;
  place: string;
  docMeta: string;
  link: string;
  keep: string;
  note: string;
  by: string;
  first: string;
  ago: string;
  createdAt: string;
  waves: string[];
  status: "waiting" | "approved" | "declined" | "withdrawn";
  direct: boolean;
  decidedBy: string;
  decidedAt: string | null;
  mine: boolean;
};

export type FlagQueue = { waiting: Flag[]; recent: Flag[]; waitingCount: number };

export type PersonRow = {
  id: number;
  name: string;
  shortName: string;
  email: string;
  signsInWith: string;
  role: "owner" | "admin" | "reviewer";
  automatic: boolean;
  ruleManager: boolean;
  status: "invited" | "active" | "ended";
  access: string;
  linkNote: string;
  accessEnds: string | null;
  lastActive: string | null;
  isMe: boolean;
};

export type TokenInfo = {
  state: "ok" | "expired" | "used" | "invalid";
  kind?: "invite" | "reset";
  email?: string;
  name?: string;
  invitedBy?: string | null;
  accessEnds?: string | null;
  ended?: boolean;
};

export class ReviewApiError extends Error {
  status: number;
  code: string;
  constructor(status: number, code: string, message: string) {
    super(message);
    this.status = status;
    this.code = code;
  }
}

const BASE = `${process.env.NEXT_PUBLIC_API_BASE ?? ""}/api/review`;

async function call<T>(path: string, init?: { method?: "GET" | "POST"; body?: unknown; keepalive?: boolean }): Promise<T> {
  const method = init?.method ?? "GET";
  const res = await fetch(`${BASE}${path}`, {
    method,
    credentials: "same-origin",
    cache: "no-store",
    keepalive: init?.keepalive,
    headers: {
      Accept: "application/json",
      ...(method === "POST" ? { "Content-Type": "application/json", "X-Review-Request": "1" } : {}),
    },
    body: method === "POST" ? JSON.stringify(init?.body ?? {}) : undefined,
  });
  let data: unknown = null;
  try {
    data = await res.json();
  } catch {
    data = null;
  }
  if (!res.ok) {
    const d = (data ?? {}) as { error?: string; message?: string };
    throw new ReviewApiError(res.status, d.error ?? "error", d.message ?? `Something went wrong (${res.status}).`);
  }
  return data as T;
}

const enc = encodeURIComponent;

export const reviewApi = {
  authConfig: () => call<{ google: boolean }>("/auth/config"),
  notice: () => call<{ kind: string | null; email: string | null }>("/auth/notice"),
  signIn: (email: string, password: string) => call<{ me: Me }>("/auth/password", { method: "POST", body: { email, password } }),
  requestReset: (email: string) => call<{ ok: true }>("/auth/reset-request", { method: "POST", body: { email } }),
  tokenInfo: (token: string) => call<TokenInfo>(`/auth/token?token=${enc(token)}`),
  setPassword: (token: string, password: string) => call<{ me: Me }>("/auth/token", { method: "POST", body: { token, password } }),
  signOut: () => call<{ ok: true }>("/auth/sign-out", { method: "POST" }),
  googleStartUrl: (next = "/review") => `${BASE}/auth/google/start?next=${enc(next)}`,

  me: () => call<{ me: Me; model: ModelStatus }>("/me"),
  setWater: (on: boolean) => call<{ waterOn: boolean }>("/me/water", { method: "POST", body: { on } }),

  overview: () => call<WaveOverview>("/waves"),
  wave: (wave: string, skip: string[] = [], again = false) =>
    call<WaveDetail>(`/waves/${enc(wave)}?skip=${enc(skip.join(","))}${again ? "&again=1" : ""}`),
  summary: (wave: string) => call<WaveSummary>(`/waves/${enc(wave)}/summary`),
  openItem: (itemId: string) => call<ItemDetail>(`/items/${enc(itemId)}/open`, { method: "POST" }),
  heartbeat: (itemId: string) =>
    call<{ lockedBy: ItemDetail["lockedBy"]; setAside: SetAside | null }>(`/items/${enc(itemId)}/heartbeat`, { method: "POST" }),
  leave: (itemId: string) => call<{ ok: true }>(`/items/${enc(itemId)}/leave`, { method: "POST", keepalive: true }),
  answer: (itemId: string, answer: Tier, why: string) => call<Answer>(`/items/${enc(itemId)}/answer`, { method: "POST", body: { answer, why } }),
  getAnswer: (id: number) => call<Answer>(`/answers/${id}`),
  reply: (id: number, text: string) => call<Answer>(`/answers/${id}/reply`, { method: "POST", body: { text } }),
  retry: (id: number) => call<Answer>(`/answers/${id}/retry`, { method: "POST" }),
  settle: (id: number, choice: "keep" | "change") => call<Answer>(`/answers/${id}/settle`, { method: "POST", body: { choice } }),
  recordPending: (id: number) => call<Answer>(`/answers/${id}/pending`, { method: "POST" }),
  undo: (id: number) => call<{ ok: true }>(`/answers/${id}/undo`, { method: "POST" }),

  propose: (body: { itemId: string; line: LineTier; text: string; why: string; answerId?: number }) =>
    call<{ id: number }>("/proposals", { method: "POST", body }),
  proposals: () => call<ProposalQueue>("/proposals"),
  decide: (id: number, body: { decision: "approve" | "reject"; finalText?: string; note: string; reopen: number[] }) =>
    call<Proposal>(`/proposals/${id}/decide`, { method: "POST", body }),
  undoDecision: (id: number) => call<Proposal>(`/proposals/${id}/undo`, { method: "POST" }),

  flag: (itemId: string, body: { reason: FlagReason; keep: string; note: string }) =>
    call<Flag>(`/items/${enc(itemId)}/flag`, { method: "POST", body }),
  flags: () => call<FlagQueue>("/flags"),
  nightly: () => call<NightlyView>("/nightly"),
  nightlyRecheck: (recordId: string, explanations: Record<string, string>) =>
    call<NightlyCheck>(`/nightly/${enc(recordId)}/recheck`, { method: "POST", body: { explanations } }),
  nightlyApprove: (recordId: string, explanations: Record<string, string>) =>
    call<NightlyCheck>(`/nightly/${enc(recordId)}/approve`, { method: "POST", body: { explanations } }),
  nightlyTryAgain: (recordId: string) => call<{ queued: boolean }>(`/nightly/${enc(recordId)}/try-again`, { method: "POST" }),
  holding: () => call<Holding>("/nightly/holding"),
  bar: () => call<Bar>("/nightly/bar"),
  published: () => call<PublishedView>("/published"),
  looksRight: (key: string, on: boolean) => call<{ lookedRight: string | null }>(`/published/${enc(key)}/looks-right`, { method: "POST", body: { on } }),
  searchLive: (q: string) => call<{ results: LiveHit[] }>(`/live/search?q=${enc(q)}`),
  sendBack: (liveId: string, note: string, key = "") => call<{ sentBack: boolean }>(`/live/${enc(liveId)}/send-back`, { method: "POST", body: { note, key } }),
  sendBackUndo: (liveId: string) => call<{ sentBack: boolean }>(`/live/${enc(liveId)}/send-back/undo`, { method: "POST" }),
  reviewNow: (recordId: string) => call<{ queued: boolean }>(`/nightly/${enc(recordId)}/review-now`, { method: "POST" }),
  reviewNowUndo: (recordId: string) => call<{ queued: boolean }>(`/nightly/${enc(recordId)}/review-now/undo`, { method: "POST" }),
  nightlyTryAgainUndo: (recordId: string) => call<{ queued: boolean }>(`/nightly/${enc(recordId)}/try-again/undo`, { method: "POST" }),
  details: (itemId: string) => call<Details>(`/items/${enc(itemId)}/details`),
  /** loaded: the values the card opened with; only fields you changed are written, and only while the row still has them. */
  saveDetails: (itemId: string, body: { loaded: DetailsForm; value: DetailsForm }) =>
    call<Details>(`/items/${enc(itemId)}/details`, { method: "POST", body }),
  decideFlag: (id: number, decision: "approve" | "decline") => call<Flag>(`/flags/${id}/decide`, { method: "POST", body: { decision } }),
  undoFlag: (id: number) => call<Flag>(`/flags/${id}/undo`, { method: "POST" }),

  people: () => call<{ people: PersonRow[]; canAppointRuleManagers: boolean; canManageOwners: boolean }>("/people"),
  invite: (body: { email: string; name: string; role: "reviewer" | "admin"; accessEnds: string | null }) =>
    call<{ ok: true; email: string }>("/people/invite", { method: "POST", body }),
  setRole: (id: number, role: "reviewer" | "admin") => call<{ ok: true }>(`/people/${id}/role`, { method: "POST", body: { role } }),
  setRuleManager: (id: number, on: boolean) => call<{ ok: true }>(`/people/${id}/rule-manager`, { method: "POST", body: { on } }),
  setOwner: (id: number, on: boolean) => call<{ ok: true }>(`/people/${id}/owner`, { method: "POST", body: { on } }),
  endAccess: (id: number) => call<{ ok: true }>(`/people/${id}/end`, { method: "POST" }),
  cancelInvite: (id: number) => call<{ ok: true }>(`/people/${id}/cancel-invite`, { method: "POST" }),
  resendInvite: (id: number) => call<{ ok: true }>(`/people/${id}/resend`, { method: "POST" }),
};

export const TIER_CLASS: Record<LineTier, string> = {
  Yes: "uic-review-tier-yes",
  Somewhat: "uic-review-tier-somewhat",
  No: "uic-review-tier-no",
  New: "uic-review-tier-new",
};

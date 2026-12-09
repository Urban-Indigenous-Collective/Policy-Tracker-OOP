"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useRef, useState, type FormEvent } from "react";

import { ReviewWater } from "@/components/review/ReviewWater";
import { reviewWater } from "@/lib/design/tokens";
import { reviewApi, ReviewApiError, type TokenInfo } from "@/lib/review/api";

/** Full-screen water with the card centered on it. Sign-in has its own, full version of the wave. */
export function SignInFrame({ children }: { children: React.ReactNode }) {
  // iOS 26 Safari fills the strip under the home indicator, the fade behind its floating bar
  // and the status-bar strip with the body's background colour (not page content). Use the deep
  // water's colour while sign-in is open, so the water fades into it instead of into black.
  // iOS 26 Safari (checked in the 26.5 simulator):
  // - it draws ordinary page content behind its floating bar, but clips fixed elements above it
  //   and paints the bars opaque from a fixed element touching an edge, so the water is page
  //   content, not position: fixed;
  // - the strips it keeps (status bar, home indicator) take the body's background colour, so
  //   that's the deep water's colour while sign-in is open;
  // - the page runs the large viewport (lvh) to reach behind the bar, which makes it ~40pt taller
  //   than the visible area. A scroll would shrink the bar and uncover the screen below the page,
  //   so while the content fits, the drag is blocked (the documented app-shell approach; iOS
  //   ignores overflow: hidden on body for touch scrolling).
  const shellRef = useRef<HTMLDivElement | null>(null);
  useEffect(() => {
    const body = document.body;
    const html = document.documentElement;
    const before = [body.style.backgroundColor, html.style.overscrollBehavior];
    body.style.backgroundColor = "var(--color-review-signin-edge)";
    html.style.overscrollBehavior = "none";
    const content = shellRef.current;
    let fits = true;
    const measure = () => {
      fits = !content || content.getBoundingClientRect().height <= window.innerHeight + 1;
      if (fits && window.scrollY) window.scrollTo(0, 0);
    };
    // One-finger drags only: a pinch has to stay free, for zooming in to read and back out.
    const block = (e: TouchEvent) => {
      if (fits && e.touches.length === 1 && e.cancelable) e.preventDefault();
    };
    measure();
    const ro = new ResizeObserver(measure);
    if (content) ro.observe(content);
    window.addEventListener("resize", measure);
    document.addEventListener("touchmove", block, { passive: false });
    return () => {
      ro.disconnect();
      window.removeEventListener("resize", measure);
      document.removeEventListener("touchmove", block);
      [body.style.backgroundColor, html.style.overscrollBehavior] = before;
    };
  }, []);
  return (
    <div className="uic-review-root uic-review-signin relative flex min-h-lvh flex-1 flex-col overflow-clip bg-review-sky text-foreground">
      {/* Design layers: a still gradient of the water, the moving water, then a 24% black veil. */}
      <div className="uic-review-signin-sky pointer-events-none absolute inset-0" aria-hidden="true" />
      <div className="pointer-events-none absolute inset-0" aria-hidden="true">
        <ReviewWater level={reviewWater.level.signIn} strength="full" on variant="signIn" />
      </div>
      <div className="pointer-events-none absolute inset-0 bg-[rgb(0_0_0/0.24)]" aria-hidden="true" />
      <div ref={shellRef} className="relative z-[2] flex min-h-dvh flex-col pb-[env(safe-area-inset-bottom)] pl-[env(safe-area-inset-left)] pr-[env(safe-area-inset-right)] pt-[env(safe-area-inset-top)]">
        <div className="h-[3px] bg-accent" aria-hidden="true" />
        <header className="flex items-center px-5 py-3 lg:justify-between lg:px-20 lg:py-[26px]">
          <span className="hidden text-label-xs font-bold tracking-label lg:inline">MMIP POLICY TRACKER</span>
          <Link href="/" className="inline-flex min-h-11 items-center text-[length:var(--text-review-label-mobile)] font-bold tracking-label !text-foreground no-underline lg:min-h-0 lg:text-label-xs">
            <span className="lg:hidden">←&nbsp;</span>BACK TO THE MAP
          </Link>
        </header>
        <main className="flex flex-1 items-center justify-center px-5 pb-10 lg:px-0 lg:pb-4">
          <section className="uic-review-card box-border flex w-full max-w-[460px] flex-col !bg-[rgb(0_0_0/0.9)] px-6 pb-7 pt-8 text-center lg:w-[460px] lg:px-11 lg:pb-9 lg:pt-10">
            <span className="self-center">
              <span className="uic-review-logo-crop">
                {/* eslint-disable-next-line @next/next/no-img-element -- cropped with CSS, not resized */}
                <img src="/brand/uic-logo.png" alt="" />
              </span>
            </span>
            {children}
          </section>
        </main>
      </div>
    </div>
  );
}

function GoogleMark() {
  return (
    <svg viewBox="0 0 24 24" width="20" height="20" aria-hidden="true" className="shrink-0">
      <path fill="#4285F4" d="M22.56 12.25c0-.78-.07-1.53-.2-2.25H12v4.26h5.92c-.26 1.37-1.04 2.53-2.21 3.31v2.77h3.57c2.08-1.92 3.28-4.74 3.28-8.09z" />
      <path fill="#34A853" d="M12 23c2.97 0 5.46-.98 7.28-2.66l-3.57-2.77c-.98.66-2.23 1.06-3.71 1.06-2.86 0-5.29-1.93-6.16-4.53H2.18v2.84C3.99 20.53 7.7 23 12 23z" />
      <path fill="#FBBC05" d="M5.84 14.09c-.22-.66-.35-1.36-.35-2.09s.13-1.43.35-2.09V7.07H2.18C1.43 8.55 1 10.22 1 12s.43 3.45 1.18 4.93l2.85-2.22.81-.62z" />
      <path fill="#EA4335" d="M12 5.38c1.62 0 3.06.56 4.21 1.64l3.15-3.15C17.45 2.09 14.97 1 12 1 7.7 1 3.99 3.47 2.18 7.07l3.66 2.84c.87-2.6 3.3-4.53 6.16-4.53z" />
    </svg>
  );
}

function GoogleButton({ label, next, short = false }: { label: string; next: string; short?: boolean }) {
  return (
    // The design's outlined buttons are links: 52px inside a 1px border, 54px in all.
    <a href={reviewApi.googleStartUrl(next)} className={`uic-review-btn uic-review-btn-outline mt-7 !gap-3.5 !px-0 !py-0 ${short ? "!h-[52px]" : "!h-[54px]"}`}>
      <GoogleMark />
      {label}
    </a>
  );
}

function Or() {
  return (
    <div className="my-[18px] flex items-center gap-4 text-[length:var(--text-review-label-mobile)] font-bold tracking-label text-muted">
      <span className="h-px flex-1 bg-review-card-border" />
      OR
      <span className="h-px flex-1 bg-review-card-border" />
    </div>
  );
}

function TextLink({ onClick, children }: { onClick: () => void; children: React.ReactNode }) {
  return (
    <button type="button" onClick={onClick} className="min-h-11 self-center text-[length:var(--text-body-md)] font-semibold text-review-mint hover:text-foreground">
      {children}
    </button>
  );
}

function Fine({ children }: { children: React.ReactNode }) {
  return <p className="mb-0 mt-4 border-t border-review-divider pt-4 text-body-sm font-semibold leading-[22px] text-muted">{children}</p>;
}

const NOTICE_TEXT: Record<string, string> = {
  google_failed: "Google sign-in didn’t go through. Try again.",
  google_cancelled: "Google sign-in was cancelled.",
  google_unavailable: "Google sign-in isn’t set up yet. Use email and password.",
  slow_down: "Too many tries. Wait a few minutes and try again.",
};

type View = "signin" | "notInvited" | "forgot" | "sent";

export function SignInScreen() {
  const router = useRouter();
  const params = useSearchParams();
  const next = (() => {
    const raw = params.get("next") ?? "/review";
    return raw.startsWith("/review") && !raw.startsWith("//") ? raw : "/review";
  })();
  const notice = params.get("notice");
  const [view, setView] = useState<View>(notice === "not_invited" ? "notInvited" : "signin");
  const [emailOpen, setEmailOpen] = useState(false);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [googleEmail, setGoogleEmail] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(notice && NOTICE_TEXT[notice] ? NOTICE_TEXT[notice] : null);

  useEffect(() => {
    if (notice !== "not_invited") return;
    reviewApi
      .notice()
      .then((n) => setGoogleEmail(n.email))
      .catch(() => undefined);
  }, [notice]);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await reviewApi.signIn(email, password);
      router.replace(next);
    } catch (err) {
      setError(err instanceof ReviewApiError ? err.message : "Couldn’t sign in.");
    } finally {
      setBusy(false);
    }
  };

  const sendReset = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    try {
      await reviewApi.requestReset(email);
    } catch {
      /* same screen either way */
    } finally {
      setBusy(false);
      setView("sent");
    }
  };

  return (
    <SignInFrame>
      {view === "signin" ? (
        <>
          <h1 className="mb-0 mt-[22px] text-[20px] font-semibold leading-7">Urban Indigenous Collective</h1>
          <p className="mb-0 mt-2.5 text-[length:var(--text-review-label-mobile)] font-bold tracking-label text-accent">MMIP POLICY TRACKER · REVIEW</p>
          <GoogleButton label="SIGN IN WITH GOOGLE" next={next} />
          <Or />
          {emailOpen ? (
            <form onSubmit={submit} className="mb-1.5 flex flex-col gap-2.5 text-left">
              <input type="email" autoComplete="email" required placeholder="Email" aria-label="Email" value={email} onChange={(e) => setEmail(e.target.value)} className="uic-review-field" />
              <input type="password" autoComplete="current-password" required placeholder="Password" aria-label="Password" value={password} onChange={(e) => setPassword(e.target.value)} className="uic-review-field" />
              <button type="submit" disabled={busy} className="uic-review-btn mt-1 min-h-[52px] !py-0">
                SIGN IN
              </button>
              <button type="button" onClick={() => setView("forgot")} className="mt-0.5 inline-flex min-h-11 items-center self-center text-body-sm font-semibold text-review-mint hover:text-foreground lg:min-h-0">
                Forgot password?
              </button>
            </form>
          ) : null}
          <TextLink onClick={() => setEmailOpen((v) => !v)}>{emailOpen ? "Hide email sign-in" : "Sign in with email"}</TextLink>
          {error ? <p role="alert" className="mb-0 mt-2 text-body-sm font-semibold text-review-yellow">{error}</p> : null}
          <Fine>
            Access is by invitation.
            <br />
            Ask your UIC lead to add your email.
          </Fine>
        </>
      ) : null}

      {view === "notInvited" ? (
        <>
          <h1 className="mb-0 mt-[22px] text-[20px] font-semibold leading-7">This Google account isn’t on the invite list</h1>
          {googleEmail ? <p className="mb-0 mt-4 text-[length:var(--text-review-field)] font-semibold text-foreground">{googleEmail}</p> : null}
          <p className="mb-0 mt-3 text-[length:var(--text-body-md)] leading-6 text-muted">If you were invited with a different address, sign in with that one.</p>
          {/* A button in the design, so 52px with its border */}
          <GoogleButton label="TRY ANOTHER GOOGLE ACCOUNT" next={next} short />
          <Or />
          <TextLink
            onClick={() => {
              setView("signin");
              setEmailOpen(true);
              setError(null);
            }}
          >
            Sign in with email instead
          </TextLink>
          <Fine>
            Not invited yet? Ask your UIC lead to add your email.
            <br />
            <Link href="/" className="mt-1.5 inline-block text-review-mint no-underline">
              Back to the map
            </Link>
          </Fine>
        </>
      ) : null}

      {view === "forgot" ? (
        <>
          <h1 className="mb-0 mt-[22px] text-[20px] font-semibold leading-7">Reset your password</h1>
          <p className="mb-0 mt-3 text-[length:var(--text-body-md)] leading-6 text-muted">Enter the email you were invited with. We’ll send a link to set a new password.</p>
          <form onSubmit={sendReset} className="mt-6 flex flex-col gap-2.5 text-left">
            <input type="email" autoComplete="email" required placeholder="Email" aria-label="Email" value={email} onChange={(e) => setEmail(e.target.value)} className="uic-review-field" />
            <button type="submit" disabled={busy} className="uic-review-btn mt-1 min-h-[52px] !py-0">
              SEND RESET LINK
            </button>
          </form>
          <span className="mt-2.5 self-center">
            <TextLink onClick={() => setView("signin")}>Back to sign in</TextLink>
          </span>
        </>
      ) : null}

      {view === "sent" ? (
        <>
          <p className="mb-0 mt-[22px] text-[length:var(--text-review-label-mobile)] font-bold tracking-label text-accent">CHECK YOUR EMAIL</p>
          <h1 className="mb-0 mt-3 text-[20px] font-semibold leading-7">A reset link is on its way</h1>
          <p className="mb-0 mt-3 text-[length:var(--text-body-md)] leading-6 text-muted">If that address is on the invite list, the link arrives in a few minutes. It works for one hour.</p>
          <span className="mt-5 self-center">
            <TextLink onClick={() => setView("signin")}>Back to sign in</TextLink>
          </span>
        </>
      ) : null}
    </SignInFrame>
  );
}

function prettyDate(raw: string | null | undefined): string {
  if (!raw) return "";
  const d = new Date(`${raw.slice(0, 10)}T12:00:00`);
  return d.toLocaleDateString("en-US", { month: "long", day: "numeric", year: "numeric" });
}

export function SetPasswordScreen() {
  const router = useRouter();
  const params = useSearchParams();
  const token = params.get("token") ?? "";
  const [info, setInfo] = useState<TokenInfo | null>(null);
  const [pw, setPw] = useState("");
  const [pw2, setPw2] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!token) {
      // No token in the link: show the expired-link state straight away.
      // eslint-disable-next-line react-hooks/set-state-in-effect
      setInfo({ state: "invalid" });
      return;
    }
    reviewApi
      .tokenInfo(token)
      .then(setInfo)
      .catch(() => setInfo({ state: "invalid" }));
  }, [token]);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (pw.length < 12) return setError("Use at least 12 characters.");
    if (pw !== pw2) return setError("The two passwords don’t match.");
    setBusy(true);
    setError(null);
    try {
      await reviewApi.setPassword(token, pw);
      router.replace("/review");
    } catch (err) {
      setError(err instanceof ReviewApiError ? err.message : "Couldn’t set your password.");
      setBusy(false);
    }
  };

  if (!info) return <SignInFrame><p className="mt-6 text-muted">Checking your link…</p></SignInFrame>;

  const reset = info.kind === "reset";
  if (info.state !== "ok" || info.ended) {
    return (
      <SignInFrame>
        <h1 className="mb-0 mt-[22px] text-[20px] font-semibold leading-7">{reset ? "This reset link has expired" : "This invite link has expired"}</h1>
        <p className="mb-0 mt-3 text-[length:var(--text-body-md)] leading-6 text-muted">
          {info.ended
            ? "Your access has ended. Ask a UIC admin if you still need it."
            : reset
              ? "Reset links work once, for one hour. Ask for a new one from the sign-in page."
              : `Invite links work once, for 7 days. Ask ${info.invitedBy ?? "your UIC lead"} or another admin to send a new one.`}
        </p>
        {reset && !info.ended ? (
          <Link href="/review/sign-in" className="uic-review-btn uic-review-btn-outline mt-7 !h-[54px] !gap-3.5 !py-0">
            BACK TO SIGN IN
          </Link>
        ) : (
          <Link href="/" className="uic-review-btn uic-review-btn-outline mt-7 !h-[54px] !gap-3.5 !py-0">
            BACK TO THE MAP
          </Link>
        )}
      </SignInFrame>
    );
  }

  const first = (info.name ?? "").split(" ")[0];
  return (
    <SignInFrame>
      <p className="mb-0 mt-[22px] text-[length:var(--text-review-label-mobile)] font-bold tracking-label text-accent">MMIP POLICY TRACKER · REVIEW</p>
      <h1 className="mb-0 mt-3 text-[20px] font-semibold leading-7">{reset ? "Set a new password" : first ? `Welcome, ${first}` : "Welcome"}</h1>
      <p className="mb-0 mt-3 text-[length:var(--text-body-md)] leading-6 text-muted">
        {reset ? "Choose a new password for the review panel." : `${info.invitedBy ?? "UIC"} invited you to review bills. Set a password to finish.`}
      </p>
      <form onSubmit={submit} className="mt-6 flex flex-col gap-2.5 text-left">
        <input type="email" value={info.email ?? ""} readOnly aria-label="Email" className="uic-review-field !text-muted" />
        <input type="password" autoComplete="new-password" placeholder="New password" aria-label="New password" value={pw} onChange={(e) => setPw(e.target.value)} className="uic-review-field" />
        <input type="password" autoComplete="new-password" placeholder="Type it again" aria-label="Type the new password again" value={pw2} onChange={(e) => setPw2(e.target.value)} className="uic-review-field" />
        <span className="pl-6 text-label-xs font-semibold text-muted">At least 12 characters.</span>
        <button type="submit" disabled={busy} className="uic-review-btn mt-2 min-h-[52px] !py-0">
          {reset ? "SET PASSWORD AND SIGN IN" : "SET PASSWORD AND START"}
        </button>
        {error ? <p role="alert" className="m-0 text-body-sm font-semibold text-review-yellow">{error}</p> : null}
      </form>
      {!reset ? (
        <Fine>
          {info.accessEnds ? (
            <>
              Your access ends {prettyDate(info.accessEnds)}.
              <br />
            </>
          ) : null}
          If this address is a Google account, you can sign in with Google instead.
        </Fine>
      ) : null}
    </SignInFrame>
  );
}

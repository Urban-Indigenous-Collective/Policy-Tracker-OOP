"use client";

import Image from "next/image";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";

import { TopBorder } from "@/components/layout/TopBorder";
import { WATER_SITE_ON } from "@/components/review/ReviewWater";
import { reviewApi, ReviewApiError, type Me, type ModelStatus } from "@/lib/review/api";

type Session = {
  me: Me;
  model: ModelStatus;
  /** The reviewer's WATER switch combined with the site-wide setting. */
  waterOn: boolean;
  setWaterOn: (on: boolean) => void;
  refresh: () => Promise<void>;
  /** Muted note the wave screens show in the nav in place of WAVES ("FRESH SET"). */
  headerNote: string | null;
  setHeaderNote: (note: string | null) => void;
};

const SessionContext = createContext<Session | null>(null);

export function useReviewSession(): Session {
  const s = useContext(SessionContext);
  if (!s) throw new Error("useReviewSession outside ReviewSession");
  return s;
}

/** Signed-in area: loads the reviewer, sends anyone signed out to sign-in. */
export function ReviewSession({ children }: { children: React.ReactNode }) {
  const router = useRouter();
  const pathname = usePathname() ?? "/review";
  const [state, setState] = useState<{ me: Me; model: ModelStatus } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [localWater, setLocalWater] = useState<boolean | null>(null);
  const [headerNote, setHeaderNote] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const data = await reviewApi.me();
      setState(data);
    } catch (e) {
      if (e instanceof ReviewApiError && e.status === 401) {
        const next = typeof window !== "undefined" ? window.location.pathname + window.location.search : pathname;
        router.replace(`/review/sign-in?next=${encodeURIComponent(next)}`);
        return;
      }
      setError(e instanceof Error ? e.message : "Couldn't load the review panel.");
    }
  }, [pathname, router]);

  useEffect(() => {
    // Loading the reviewer on mount is the point of this effect.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void load();
  }, [load]);

  const saved = state?.me.waterOn;
  // A missing or non-boolean saved value means on.
  const personal = localWater ?? (typeof saved === "boolean" ? saved : true);
  const value = useMemo<Session | null>(() => {
    if (!state) return null;
    return {
      me: state.me,
      model: state.model,
      waterOn: WATER_SITE_ON && personal,
      setWaterOn: (on: boolean) => {
        setLocalWater(on);
        void reviewApi.setWater(on).catch(() => undefined);
      },
      refresh: load,
      headerNote,
      setHeaderNote,
    };
  }, [state, personal, load, headerNote]);

  if (error) {
    return (
      <main className="mx-auto flex min-h-[60vh] max-w-[85rem] items-center px-10">
        <p className="uic-review-intro">{error}</p>
      </main>
    );
  }
  if (!value) {
    return <main className="min-h-[70vh]" aria-busy="true" />;
  }
  return (
    <SessionContext.Provider value={value}>
      <ReviewHeader />
      {children}
    </SessionContext.Provider>
  );
}

function WaterSwitch({ className }: { className?: string }) {
  const { waterOn, setWaterOn } = useReviewSession();
  if (!WATER_SITE_ON) return null;
  return (
    <button
      type="button"
      role="switch"
      aria-checked={waterOn}
      aria-label="Water background"
      onClick={() => setWaterOn(!waterOn)}
      className={className ?? "inline-flex min-h-11 items-center gap-3 text-foreground"}
    >
      <span className="text-label-xs font-bold tracking-label">WATER</span>
      <span className="uic-review-switch" aria-hidden="true" />
    </button>
  );
}

function ReviewHeader() {
  const { me, headerNote } = useReviewSession();
  const pathname = usePathname() ?? "/review";
  const router = useRouter();
  const [menuOpen, setMenuOpen] = useState(false);

  const signOut = async () => {
    try {
      await reviewApi.signOut();
    } finally {
      router.replace("/review/sign-in");
    }
  };

  const link = (href: string, label: string) => {
    const current = href === "/review" ? pathname === "/review" : pathname.startsWith(href);
    return (
      <Link
        key={href}
        href={href}
        aria-current={current ? "page" : undefined}
        className={`text-label-xs font-bold tracking-label no-underline ${current ? "text-accent" : "text-foreground hover:text-accent"}`}
      >
        {label}
      </Link>
    );
  };

  const ruleChangesCurrent = pathname.startsWith("/review/rule-changes");

  return (
    <>
      <TopBorder />
      <header className="mx-auto box-border flex max-w-[85rem] flex-wrap items-center justify-between gap-5 px-5 py-3 lg:px-10 lg:py-[30px]">
        <div className="flex items-center gap-3 lg:gap-4">
          <Image src="/brand/uic-logo.png" alt="Urban Indigenous Collective" width={40} height={40} className="size-8 object-contain lg:size-10" />
          <span className="text-[length:var(--text-review-label-mobile)] font-bold tracking-label lg:hidden">
            MMIP <span className="text-accent">REVIEW</span>
          </span>
          <span className="hidden text-label-xs font-bold tracking-label lg:inline">MMIP POLICY TRACKER</span>
          <span className="hidden text-label-xs font-bold tracking-label text-accent lg:inline">REVIEW</span>
        </div>
        {/* Pages first, then WATER and SIGN OUT, then the one teal button last, at the right edge.
            ml-auto + justify-end keep the group at the right if a narrow window wraps it. */}
        <nav aria-label="Review" className="ml-auto hidden flex-wrap items-center justify-end gap-x-6 gap-y-2 lg:flex xl:gap-x-7">
          {headerNote && pathname === "/review" ? (
            <span className="text-label-xs font-bold tracking-label text-muted">{headerNote}</span>
          ) : (
            link("/review", "WAVES")
          )}
          {link("/review/nightly", "NIGHTLY")}
          {link("/review/published", "PUBLISHED")}
          {me.isAdmin ? link("/review/people", "PEOPLE") : null}
          <WaterSwitch />
          <button type="button" onClick={signOut} className="text-label-xs font-bold tracking-label text-foreground hover:text-accent">
            SIGN OUT
          </button>
          {me.isRuleManager ? (
            <Link
              href="/review/rule-changes"
              aria-current={ruleChangesCurrent ? "page" : undefined}
              className="uic-review-btn uic-review-btn-nav"
            >
              RULE CHANGES
            </Link>
          ) : null}
        </nav>
        <button
          type="button"
          className="min-h-11 min-w-11 px-2 text-[length:var(--text-review-label-mobile)] font-bold tracking-label lg:hidden"
          aria-expanded={menuOpen}
          aria-controls="review-menu"
          onClick={() => setMenuOpen((v) => !v)}
        >
          {menuOpen ? "CLOSE" : "MENU"}
        </button>
      </header>
      {menuOpen ? (
        <nav
          id="review-menu"
          aria-label="Review"
          className="uic-review-card relative z-20 mx-5 flex flex-col !bg-[rgb(0_0_0/0.9)] px-6 py-2 lg:hidden"
        >
          {[
            ["/review", "WAVES", true],
            ["/review/nightly", "NIGHTLY", true],
            ["/review/published", "PUBLISHED", true],
            ["/review/rule-changes", "RULE CHANGES", me.isRuleManager],
            ["/review/people", "PEOPLE", me.isAdmin],
          ]
            .filter(([, , show]) => show)
            .map(([href, label]) => (
              <Link
                key={href as string}
                href={href as string}
                onClick={() => setMenuOpen(false)}
                className="flex min-h-[52px] items-center border-b border-review-divider text-label-xs font-bold tracking-label text-foreground no-underline"
              >
                {label as string}
              </Link>
            ))}
          <WaterSwitch className="flex min-h-[52px] items-center justify-between border-b border-review-divider text-foreground" />
          <button type="button" onClick={signOut} className="flex min-h-[52px] items-center text-label-xs font-bold tracking-label text-foreground">
            SIGN OUT
          </button>
        </nav>
      ) : null}
    </>
  );
}

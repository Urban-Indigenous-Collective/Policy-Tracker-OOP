import type { Metadata } from "next";

/**
 * Privacy notice for the review panel's Google sign-in. Google's OAuth consent screen needs a
 * public privacy-policy URL; this page is that URL. It's deliberately not linked from any menu
 * (the review panel is an internal tool) and not indexed.
 */
export const metadata: Metadata = {
  title: "Privacy",
  robots: { index: false, follow: false },
};

const CONTACT = "austin@urbanindigenouscollective.org";

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="flex flex-col gap-3">
      <h2 className="font-mono text-[length:var(--text-review-intro)] font-bold text-accent">{title}</h2>
      <div className="flex flex-col gap-3 text-[length:var(--text-review-body)] leading-[var(--leading-review-body)] text-foreground-muted">{children}</div>
    </section>
  );
}

export default function PrivacyPage() {
  return (
    <article className="mx-auto flex max-w-[44rem] flex-col gap-10 py-10 lg:py-16">
      <header className="flex flex-col gap-4">
        <p className="text-label-xs font-bold uppercase tracking-label text-muted">MMIP Policy Tracker</p>
        <h1 className="font-mono text-[length:var(--text-hero-fluid)] font-bold leading-hero text-accent">Privacy</h1>
        <p className="text-[length:var(--text-review-intro)] font-light leading-[var(--leading-review-intro)] text-foreground">
          The public map and policy list don’t ask you to sign in. This page covers the review panel, where people invited by
          Urban Indigenous Collective (UIC) sign in to check flagged answers.
        </p>
      </header>

      <Section title="What we collect when you sign in">
        <p>
          If you sign in with Google, Google shares your name, your email address and your Google account ID with us. We ask
          only for those (the <code className="font-mono text-body-sm">openid</code>, <code className="font-mono text-body-sm">email</code> and{" "}
          <code className="font-mono text-body-sm">profile</code> permissions). For UIC staff accounts, Google also tells us the
          account belongs to UIC’s Google Workspace. We don’t receive your Google password or any other Google data, and we
          don’t keep a Google access token.
        </p>
        <p>If you sign in with email and a password, we keep your email address and a one-way hash of your password, never the password itself.</p>
        <p>
          While you’re signed in we keep a session record and set cookies that only keep you signed in and complete Google
          sign-in. To slow down
          password guessing, we briefly record the network address a sign-in attempt came from; those records are deleted
          after a day.
        </p>
      </Section>

      <Section title="What you record">
        <p>
          The review panel saves the answers you record, your reason, the draft answer, any exchange with UIC’s AI model, and
          any rule changes you propose, with your name, so UIC can see how each answer was settled. We also note when you were
          last active.
        </p>
      </Section>

      <Section title="How it’s used">
        <p>
          Your sign-in details are used only to check that you’re on UIC’s invite list and to label the answers you record.
          We don’t sell or share them, use them for advertising, or contact you except for review-panel email: your invite,
          password resets, and decisions on rule changes you proposed. The review panel doesn’t load analytics.
        </p>
      </Section>

      <Section title="Where it’s kept">
        <p>
          Your account, sessions and proposals are kept on UIC’s own server. Recorded answers are also saved in UIC’s Airtable
          base, where the bills are tracked. UIC’s AI model is usually Qwen, which runs on that same server, so the exchanges with
          it stay with UIC. During a big review push UIC may use Claude, made by Anthropic, instead. Then, to check an answer, the
          bill’s text, its focus quotes and the reviewer’s answer and reason are sent to Anthropic, but not the reviewer’s name or
          email.
        </p>
      </Section>

      <Section title="Removing your access or your data">
        <p>
          An admin can end your access at any time, and access for interns ends on the date set when they were invited. To ask
          for your account details to be deleted, email{" "}
          <a href={`mailto:${CONTACT}`} className="text-accent underline underline-offset-4">
            {CONTACT}
          </a>
          . Answers you recorded may be kept as part of the record of how each bill was reviewed.
        </p>
      </Section>

      <p className="text-body-sm text-muted">Urban Indigenous Collective · Last updated December 9, 2026</p>
    </article>
  );
}

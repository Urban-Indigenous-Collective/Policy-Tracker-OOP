import type { Metadata } from "next";

/** The signed-in review area: never indexed (also sent as X-Robots-Tag; not in the sitemap). */
export const metadata: Metadata = {
  title: "Review",
  robots: { index: false, follow: false, nocache: true, googleBot: { index: false, follow: false } },
};

/** Signed-in, client-rendered pages: they wait on the session, so skip instant-navigation validation. */
export const instant = false;

export default function ReviewLayout({ children }: { children: React.ReactNode }) {
  return children;
}

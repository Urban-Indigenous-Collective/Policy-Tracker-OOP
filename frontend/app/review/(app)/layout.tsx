import { SiteFooter } from "@/components/layout/SiteFooter";
import { ReviewSession } from "@/components/review/ReviewSession";

/** Waits on the session in the browser: opt this segment out of instant-navigation validation (see app/review/layout.tsx). */
export const instant = false;

export default function ReviewAppLayout({ children }: { children: React.ReactNode }) {
  return (
    <>
      <div className="uic-review-root flex-[1_0_auto]">
        <ReviewSession>{children}</ReviewSession>
      </div>
      <SiteFooter />
    </>
  );
}

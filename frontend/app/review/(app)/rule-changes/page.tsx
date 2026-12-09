import { Suspense } from "react";

import { RuleChanges } from "@/components/review/RuleChanges";

/** Waits on the session in the browser: opt this segment out of instant-navigation validation (see app/review/layout.tsx). */
export const instant = false;

export const metadata = { title: "Rule changes · Review" };

export default function ReviewRuleChangesPage() {
  return (
    <Suspense fallback={<main className="min-h-[70vh]" aria-busy="true" />}>
      <RuleChanges />
    </Suspense>
  );
}

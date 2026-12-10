import { Suspense } from "react";

import { Nightly } from "@/components/review/Nightly";

/** Waits on the session in the browser: opt this segment out of instant-navigation validation (see app/review/layout.tsx). */
export const instant = false;

export const metadata = { title: "Last night · Review" };

export default function ReviewNightlyPage() {
  return (
    <Suspense fallback={<main className="min-h-[70vh]" aria-busy="true" />}>
      <Nightly />
    </Suspense>
  );
}

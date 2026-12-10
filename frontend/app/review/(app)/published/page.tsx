import { Suspense } from "react";

import { Published } from "@/components/review/Published";

/** Waits on the session in the browser: opt this segment out of instant-navigation validation (see app/review/layout.tsx). */
export const instant = false;

export const metadata = { title: "Published · Review" };

export default function ReviewPublishedPage() {
  return (
    <Suspense fallback={<main className="min-h-[70vh]" aria-busy="true" />}>
      <Published />
    </Suspense>
  );
}

import { Suspense } from "react";

import { SignInScreen } from "@/components/review/SignInScreens";

/** Waits on the session in the browser: opt this segment out of instant-navigation validation (see app/review/layout.tsx). */
export const instant = false;

export const metadata = { title: "Sign in · Review" };

export default function ReviewSignInPage() {
  return (
    <Suspense fallback={<div className="min-h-dvh bg-review-sky" />}>
      <SignInScreen />
    </Suspense>
  );
}

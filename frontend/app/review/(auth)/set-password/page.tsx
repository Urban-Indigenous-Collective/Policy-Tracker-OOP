import { Suspense } from "react";

import { SetPasswordScreen } from "@/components/review/SignInScreens";

/** Waits on the session in the browser: opt this segment out of instant-navigation validation (see app/review/layout.tsx). */
export const instant = false;

export const metadata = { title: "Set password · Review" };

export default function ReviewSetPasswordPage() {
  return (
    <Suspense fallback={<div className="min-h-dvh bg-review-sky" />}>
      <SetPasswordScreen />
    </Suspense>
  );
}

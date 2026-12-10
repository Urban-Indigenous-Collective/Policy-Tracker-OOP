"use client";

import { useEffect, useState } from "react";

/** For signed-in reviewers only (G5): a quiet "Send back for review" link to the portal. The
 * uic_reviewer cookie is a hint set at sign-in, holding no secret; the portal checks the session. */
export function ReviewerSendBack({ recordId }: { recordId: string }) {
  const [reviewer, setReviewer] = useState(false);
  useEffect(() => {
    // Reading a cookie only the browser has is the point of this effect.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setReviewer(/(?:^|;\s*)uic_reviewer=1(?:;|$)/.test(document.cookie));
  }, []);
  if (!reviewer || !recordId) return null;
  return (
    <p className="mt-section-sm text-sm text-muted">
      Reviewer:{" "}
      <a href={`/review/published?send=${encodeURIComponent(recordId)}`} className="underline underline-offset-4 hover:text-foreground">
        Send back for review
      </a>
    </p>
  );
}

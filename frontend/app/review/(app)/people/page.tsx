import { People } from "@/components/review/People";

/** Waits on the session in the browser: opt this segment out of instant-navigation validation (see app/review/layout.tsx). */
export const instant = false;

export const metadata = { title: "People · Review" };

export default function ReviewPeoplePage() {
  return <People />;
}

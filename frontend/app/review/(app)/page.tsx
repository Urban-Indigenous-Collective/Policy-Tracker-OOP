import { WaveFlow } from "@/components/review/WaveFlow";

/** Waits on the session in the browser: opt this segment out of instant-navigation validation (see app/review/layout.tsx). */
export const instant = false;

export default function ReviewWavesPage() {
  return <WaveFlow />;
}

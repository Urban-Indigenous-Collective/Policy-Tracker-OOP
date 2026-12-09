import type { Viewport } from "next";

/**
 * Sign-in and set-password: the water fills the whole iPhone screen. viewport-fit=cover lets the
 * page run under the notch and home-indicator areas (reported as needed on iOS 26 devices; the
 * 26.5 simulator draws there either way). The water is ordinary page content, since Safari clips
 * fixed and sticky elements above its toolbar; SignInFrame pads its content by the safe-area insets.
 */
export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
  viewportFit: "cover",
};

/** Waits on the session in the browser: opt this segment out of instant-navigation validation (see app/review/layout.tsx). */
export const instant = false;

export default function ReviewAuthLayout({ children }: { children: React.ReactNode }) {
  return children;
}

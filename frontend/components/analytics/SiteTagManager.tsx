import { GoogleTagManager } from "@next/third-parties/google";

/** GTM container (loads GA4 and other tags configured in Tag Manager).
 * Public pages and embeds only: the signed-in review area never loads it, because its URLs
 * can carry one-time invite and reset tokens. */
const gtmId = process.env.NEXT_PUBLIC_GTM_ID?.trim() || "";

export function SiteTagManager() {
  return gtmId ? <GoogleTagManager gtmId={gtmId} /> : null;
}

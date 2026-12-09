import { fetchPublicSitemap } from "@/lib/api/client";
import { absoluteUrl } from "@/lib/seo/site-url";

export type SitemapEntry = {
  url: string;
  lastModified?: Date;
};

/** The signed-in review area is never listed (its pages are also noindex). */
export function isPrivatePath(path: string): boolean {
  return path === "/review" || path.startsWith("/review/") || path.startsWith("/api/");
}

/** All indexable public routes from Flask snapshot (`GET /api/v1/sitemap`). */
export async function collectPublicSitemapEntries(): Promise<SitemapEntry[]> {
  try {
    const payload = await fetchPublicSitemap({ base: "server" });
    const lastModified = payload.generatedAt
      ? new Date(payload.generatedAt)
      : undefined;
    return payload.paths.filter((path) => !isPrivatePath(path)).map((path) => ({
      url: absoluteUrl(path),
      lastModified,
    }));
  } catch {
    return [{ url: absoluteUrl("/") }];
  }
}

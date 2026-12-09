import { SiteTagManager } from "@/components/analytics/SiteTagManager";
import { SiteShell } from "@/components/layout/SiteShell";

export default function SiteLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <>
      <SiteTagManager />
      <SiteShell>{children}</SiteShell>
    </>
  );
}

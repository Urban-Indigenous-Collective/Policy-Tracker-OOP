"use client";

import { useEffect, useRef } from "react";

import { reviewWater, reviewWaterSurfaceY } from "@/lib/design/tokens";

export type WaterStrength = "full" | "calm" | "mobile";

type Props = {
  /** Target water level as a share of the visible layer height (0–1). Eased toward. */
  level: number;
  strength: WaterStrength;
  /** False paints plain black (the reviewer's WATER switch, or the env settings). */
  on: boolean;
  /** Sign-in: the whole screen is the water's sky, no darkening overlay. */
  variant?: "page" | "signIn";
  className?: string;
};

/**
 * Canvas water. Rules: `.cursor/rules/review-water.mdc`. The level is measured against the
 * part of the layer that's actually on screen, so a tall window doesn't hide the water.
 */
export function ReviewWater({ level, strength, on, variant = "page", className }: Props) {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const targetRef = useRef(level);
  const onRef = useRef(on);
  const strengthRef = useRef(strength);

  useEffect(() => {
    targetRef.current = level;
    onRef.current = on;
    strengthRef.current = strength;
  }, [level, on, strength]);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const reduced = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ?? false;
    let current = targetRef.current;
    const t0 = performance.now();
    let raf = 0;

    // Sizes come from ResizeObserver, never from per-frame layout reads: reading the page's
    // position each frame made the water line follow the scroll (and lag it on phones).
    let w = canvas.clientWidth;
    let h = canvas.clientHeight;
    const wrap = variant === "page" ? canvas.parentElement?.parentElement : null;
    let wrapH = wrap ? wrap.clientHeight : 0;
    const ro = new ResizeObserver(() => {
      w = canvas.clientWidth;
      h = canvas.clientHeight;
      if (wrap) wrapH = wrap.clientHeight;
    });
    ro.observe(canvas);
    if (wrap) ro.observe(wrap);

    const paint = (now: number) => {
      const ctx = canvas.getContext("2d");
      if (!ctx) return;
      const dpr = Math.min(window.devicePixelRatio || 1, reviewWater.maxDevicePixelRatio);
      if (!w || !h) return;
      if (canvas.width !== Math.floor(w * dpr) || canvas.height !== Math.floor(h * dpr)) {
        canvas.width = Math.floor(w * dpr);
        canvas.height = Math.floor(h * dpr);
      }
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      const sky = variant === "signIn" ? reviewWater.signInBackground : "#000";
      if (!onRef.current) {
        ctx.fillStyle = sky;
        ctx.fillRect(0, 0, w, h);
        return;
      }
      const target = targetRef.current;
      current += reduced ? target - current : (target - current) * reviewWater.levelEasePerFrame;

      // Measure the level against the part of the layer the content covers: a page shorter
      // than the window clips the layer, so a level taken from the full window would hide
      // the water. The content's height doesn't change on scroll, so the line holds still.
      const layerH = wrap ? Math.max(1, h - reviewWater.overhangPx) : h;
      const visible = wrap && wrapH ? Math.min(layerH, wrapH) : layerH;
      const s = reviewWater.strength[strengthRef.current];
      const amp = Math.min(s.ampOfHeight * h, s.ampMaxPx) * s.ampScale;
      const refW = strengthRef.current === "mobile" ? reviewWater.referenceWidthMobilePx : reviewWater.referenceWidthPx;
      const t = reduced ? 0 : (now - t0) / 1000;
      const top = visible * (1 - current);
      const step = Math.max(2, Math.floor(w / reviewWater.samplesPerWidth));
      const y = (x: number, tt: number, rest: number, a: number) => reviewWaterSurfaceY(x, tt, rest, a, refW, reduced);

      ctx.fillStyle = sky;
      ctx.fillRect(0, 0, w, h);

      ctx.beginPath();
      ctx.moveTo(0, h);
      for (let x = 0; x <= w; x += step) ctx.lineTo(x, y(x, t, top, amp));
      ctx.lineTo(w, h);
      ctx.closePath();
      const g = ctx.createLinearGradient(0, top - amp * 1.2, w * 0.85, h);
      for (const [stop, color] of reviewWater.gradientStops) g.addColorStop(stop, color);
      ctx.fillStyle = g;
      ctx.fill();

      const back = reviewWater.backWave;
      ctx.beginPath();
      ctx.moveTo(0, h);
      for (let x = 0; x <= w; x += step) ctx.lineTo(x, y(x, t * back.timeScale + back.timeOffset, top + h * back.dropOfHeight, amp * back.ampScale));
      ctx.lineTo(w, h);
      ctx.closePath();
      ctx.fillStyle = back.fill;
      ctx.fill();

      ctx.beginPath();
      for (let x = 0; x <= w; x += step) {
        const yy = y(x, t, top, amp);
        if (x === 0) ctx.moveTo(x, yy);
        else ctx.lineTo(x, yy);
      }
      ctx.strokeStyle = reviewWater.crest.stroke;
      ctx.lineWidth = reviewWater.crest.width;
      ctx.stroke();

      ctx.fillStyle = s.overlay;
      ctx.fillRect(0, 0, w, h);
    };

    const loop = (now: number) => {
      if (!document.hidden) paint(now);
      raf = requestAnimationFrame(loop);
    };
    raf = requestAnimationFrame(loop);
    return () => {
      cancelAnimationFrame(raf);
      ro.disconnect();
    };
  }, [variant]);

  return <canvas ref={canvasRef} aria-hidden="true" className={className ?? "block h-full w-full"} />;
}

/** Build-time switches (`NEXT_PUBLIC_*` are inlined at build). On unless set to off. */
function envOn(raw: string | undefined): boolean {
  const v = (raw ?? "").trim().toLowerCase();
  return !(v === "0" || v === "false" || v === "off" || v === "no");
}

export const WATER_SITE_ON = envOn(process.env.NEXT_PUBLIC_REVIEW_WATER);
export const WATER_DURING_BILLS_ON = envOn(process.env.NEXT_PUBLIC_REVIEW_WATER_DURING_BILLS);

/**
 * Water section: wrapper (`overflow: clip`) with the layer pinned to the window, a fade
 * above the footer, and the content above both.
 */
export function WaterSection({
  level,
  strength,
  on,
  children,
  className,
}: {
  level: number;
  strength: WaterStrength;
  on: boolean;
  children: React.ReactNode;
  className?: string;
}) {
  const wrapRef = useRef<HTMLDivElement | null>(null);
  const layerRef = useRef<HTMLDivElement | null>(null);
  // Scroll range for the layer's scroll timeline (review.css): from where the section's top
  // reaches the window's top until the layer's bottom meets the section's bottom.
  useEffect(() => {
    const wrap = wrapRef.current;
    const layer = layerRef.current;
    if (!wrap || !layer) return;
    const measure = () => {
      const start = Math.round(wrap.getBoundingClientRect().top + window.scrollY);
      const travel = Math.max(0, wrap.clientHeight - layer.offsetHeight);
      layer.style.setProperty("--uic-water-start", `${start}px`);
      layer.style.setProperty("--uic-water-end", `${start + Math.max(travel, 1)}px`);
      layer.style.setProperty("--uic-water-travel", `${travel}px`);
    };
    measure();
    const ro = new ResizeObserver(measure);
    ro.observe(wrap);
    ro.observe(layer);
    ro.observe(document.body);
    window.addEventListener("resize", measure);
    return () => {
      ro.disconnect();
      window.removeEventListener("resize", measure);
    };
  }, []);
  return (
    <div ref={wrapRef} className={`uic-review-water-wrap ${className ?? ""}`}>
      <div ref={layerRef} className="uic-review-water-layer" aria-hidden="true">
        <ReviewWater level={level} strength={strength} on={on} />
      </div>
      <div className="uic-review-water-fade" aria-hidden="true" />
      <div className="uic-review-water-content">{children}</div>
    </div>
  );
}

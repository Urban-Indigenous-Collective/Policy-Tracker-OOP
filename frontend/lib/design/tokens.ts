/**
 * Programmatic tokens (SVG attributes, typed maps). CSS/Tailwind source of truth:
 * `tokens.css` — update both when values change.
 *
 * Map category fills: `mapFillForCategory()` in `lib/map/map-category-fill.ts`.
 */

/**
 * Hex from `frontend/public/ui/legend-*.svg`.
 */
export const policyStatusColor = {
  passed: "#3fbfa7",
  passedAdditional: "#7bedd8",
  /** legend-pending.svg circle */
  pendingBase: "#7bedd8",
  /** legend-pending.svg diagonal strokes; `--color-status-pending` for UI badges */
  pendingStripe: "#f8cf4d",
  failedAdditional: "#fadd82",
  failed: "#f8cf4d",
} as const;

export const MAP_PENDING_PATTERN_ID = "uic-map-pending-pattern";

export const mapInteraction = {
  /** Darker than unlisted fill so shared edges read on #212121 (Figma export uses black). */
  stroke: "#000000",
  strokeWidth: "1.5",
  /** Dim non-selected states when one state is selected (see `--opacity-inactive`). */
  inactiveOpacity: "0.4",
  /** Hover/focus darken via CSS `filter: brightness(...)`. */
  hoverBrightness: 0.82,
  /** No Live row in API — usa.svg idle (#212121); not a legend category. */
  unlistedFill: "#212121",
} as const;

/** @deprecated Prefer Tailwind utilities from tokens.css */
export const layout = {
  artboardMaxPx: 1512,
  navInsetPx: 76,
  contentInsetPx: 123,
  contentGutterRightPx: 76,
  contentMapMaxPx: 1133,
  titleMaxPx: 394,
  titleInsetPx: 47,
  introMaxPx: 607,
  heroColumnGapPx: 103,
  filterInsetFromContentPx: 57,
  legendWidthPx: 351,
  /** Figma 161:3145 — state drawer width */
  stateDrawerWidthPx: 508,
  stateDrawerContentInsetPx: 63,
  stateDrawerBillRowWidthPx: 400,
  stateDrawerBillColIdPx: 158,
  stateDrawerBillColTitlePx: 239,
} as const;

/**
 * Review panel water (canvas-drawn). Rules: `.cursor/rules/review-water.mdc`.
 * Source: "MMIP Tracker Review Panel" design canvas, Finals page. Ported from ShockTalk's
 * provider sign-in liquid wave, in UIC's teal-to-blue.
 */
export const reviewWater = {
  /** Linear gradient from (0, top - amp * 1.2) to (width * 0.85, height). */
  gradientStops: [
    [0, "#7bedd8"],
    [0.22, "#3fbfa7"],
    [0.55, "#1f7fae"],
    [1, "#0b2f57"],
  ] as const,
  /** Second, darker wave behind the first: time * 0.92 + 0.8, amplitude * 0.75. */
  backWave: { fill: "rgba(11,47,87,0.4)", timeScale: 0.92, timeOffset: 0.8, ampScale: 0.75, dropOfHeight: 0.08 },
  crest: { stroke: "rgba(200,255,244,0.35)", width: 2 },
  /** Wave shape: four sines over this reference width, with these cycle lengths (seconds). */
  referenceWidthPx: 1500,
  referenceWidthMobilePx: 700,
  fastCycleS: 5,
  slowCycleS: 24,
  /**
   * Full: wave start, wave complete, next wave, all waves done.
   * Calm: bill screens, rule changes, People, mobile bill screen.
   */
  strength: {
    full: { ampOfHeight: 0.07, ampMaxPx: 60, ampScale: 1, overlay: "rgba(0,0,0,0.24)" },
    calm: { ampOfHeight: 0.07, ampMaxPx: 60, ampScale: 0.6, overlay: "rgba(0,0,0,0.42)" },
    mobile: { ampOfHeight: 0.05, ampMaxPx: 40, ampScale: 1, overlay: "rgba(0,0,0,0.24)" },
  },
  /**
   * Water level as a share of the visible layer height (see the rule file: measure against
   * the part of the layer that's actually on screen, not the full window).
   */
  level: {
    waveStart: 2 / 6,
    /** Rises from waveStart toward waveDone as bills are recorded. */
    waveDone: 3 / 6,
    nextWave: 3 / 6,
    allWavesDone: 0.5,
    ruleChanges: 0.26,
    /** Added to ruleChanges for each proposal decided on the page. */
    ruleChangesPerDecision: 0.04,
    people: 0.3,
    mobileBill: 1 / 3,
    signIn: 0.5,
  },
  /** Share of the remaining gap to the target level closed each frame. */
  levelEasePerFrame: 0.025,
  maxDevicePixelRatio: 2,
  /** px the water layer runs past the large viewport (--size-review-water-overhang, 6rem); the level ignores it. */
  overhangPx: 96,
  /** Sample every max(2, floor(width / samplesPerWidth)) px along the surface. */
  samplesPerWidth: 220,
  signInBackground: "#050b10",
} as const;

/** Height of the water surface at x (px), time t (s), given the resting line and amplitude. */
export function reviewWaterSurfaceY(
  x: number,
  t: number,
  restingY: number,
  amp: number,
  referenceWidth: number = reviewWater.referenceWidthPx,
  reducedMotion = false,
): number {
  const u = (x / referenceWidth) * Math.PI * 2;
  const a1 = reducedMotion ? 0 : t * ((Math.PI * 2) / reviewWater.fastCycleS);
  const a2 = reducedMotion ? 0 : t * ((Math.PI * 2) / reviewWater.slowCycleS);
  return (
    restingY +
    Math.sin(u + a1) * amp +
    Math.sin(u * 2.15 - a1 * 1.15) * amp * 0.55 +
    Math.sin(u * 0.55 + a2) * amp * 0.4 +
    Math.sin(u * 3.1 + a2 * 0.85) * amp * 0.22 +
    Math.cos(a1 * 0.5) * amp * 0.12
  );
}

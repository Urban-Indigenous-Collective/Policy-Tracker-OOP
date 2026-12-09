import { useLayoutEffect, type RefObject } from "react";

/**
 * Keep a single-line heading (white-space: nowrap) inside its box: render at
 * the stylesheet size, and only if it overflows, shrink the font just enough
 * to fit. Letter-spacing should be in em so it shrinks with the font.
 */
export function useFitOneLine(
  ref: RefObject<HTMLElement | null>,
  text: string,
): void {
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;

    const fit = () => {
      el.style.fontSize = "";
      const available = el.clientWidth;
      const needed = el.scrollWidth;
      if (available <= 0 || needed <= available) return;
      const base = parseFloat(getComputedStyle(el).fontSize);
      // Floor to a tenth of a pixel so rounding never tips it back over.
      const size = Math.floor(((base * available) / needed) * 10) / 10;
      el.style.fontSize = `${size}px`;
    };

    fit();
    const ro = new ResizeObserver(fit);
    if (el.parentElement) ro.observe(el.parentElement);
    let cancelled = false;
    document.fonts?.ready.then(() => {
      if (!cancelled) fit();
    });
    return () => {
      cancelled = true;
      ro.disconnect();
    };
  }, [ref, text]);
}

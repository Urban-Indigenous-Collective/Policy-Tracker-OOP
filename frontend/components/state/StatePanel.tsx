"use client";

import {
  useEffect,
  useId,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from "react";

import { DrawerTopBorder } from "@/components/state/DrawerTopBorder";
import {
  StateDrawerFilterButton,
  StateDrawerFilterMenu,
} from "@/components/state/StateDrawerFilter";
import { StateDrawerSearch } from "@/components/state/StateDrawerSearch";
import { StateBillList } from "@/components/state/StateBillList";
import { StateSubscribeBell } from "@/components/state/StateSubscribeBell";
import { StateSubscribeModal } from "@/components/state/StateSubscribeModal";
import { trackFilterChange } from "@/lib/analytics/events";
import { useDebouncedSearchTrack } from "@/lib/analytics/use-debounced-search-track";
import { emptyStatePoliciesMessage } from "@/lib/state/empty-state-policies-message";
import type { DrawerFilterKey } from "@/lib/state/drawer-eval-filters";
import type { DrawerTopicFilterKey } from "@/lib/state/drawer-topic-filters";
import { filterDrawerBills } from "@/lib/state/filter-drawer-bills";
import {
  filterBillsForMapLayer,
  type MapLayerSelection,
} from "@/lib/map/bill-layers";
import { useStateBills } from "@/lib/api/hooks";
import { isStateSubscribeEnabled } from "@/lib/api/subscriptions";
import type { PublicStateBillsResponse } from "@/lib/api/types";
import type { LegendCategory } from "@/lib/map/legend";
import { stateCategoryTitleClass } from "@/lib/map/state-category-title-class";
import { NATIONAL_STATE_CODE } from "@/lib/api/state-code";
import { STATE_NAMES } from "@/lib/map/state-codes";
import { drawerSlideStyle } from "@/lib/state/drawer-motion";
import { useFitOneLine } from "@/lib/state/use-fit-one-line";

type StatePanelProps = {
  stateCode: string;
  stateCategory?: LegendCategory;
  mapLayerMode: MapLayerSelection;
  onClose: () => void;
  onCloseBill?: () => void;
  billPanelOpen?: boolean;
  initialBills?: PublicStateBillsResponse | null;
  slideIn?: boolean;
  onSlideTransitionEnd?: (event: React.TransitionEvent<HTMLElement>) => void;
};

export function StatePanel({
  stateCode,
  stateCategory,
  onClose,
  onCloseBill,
  billPanelOpen = false,
  mapLayerMode,
  initialBills = null,
  slideIn = true,
  onSlideTransitionEnd,
}: StatePanelProps) {
  const titleId = useId();
  const searchId = useId();
  const panelRef = useRef<HTMLElement>(null);
  const metaRowRef = useRef<HTMLDivElement>(null);
  const policiesCountRef = useRef<HTMLParagraphElement>(null);
  const titleRef = useRef<HTMLHeadingElement>(null);
  const [searchQuery, setSearchQuery] = useState("");
  const [evalFilters, setEvalFilters] = useState<DrawerFilterKey[]>([]);
  const [topicFilters, setTopicFilters] = useState<DrawerTopicFilterKey[]>([]);
  const [filtersOpen, setFiltersOpen] = useState(false);
  const [subscribeOpen, setSubscribeOpen] = useState(false);
  /** Match Filter→bell gap to Policies→Filter gap. */
  const [metaControlGapPx, setMetaControlGapPx] = useState<number | null>(null);
  const filterTrayId = useId();
  const subscribeEnabled = isStateSubscribeEnabled();
  const { data, isLoading, isError, error } = useStateBills(stateCode, {
    initialData: initialBills,
  });
  useDebouncedSearchTrack(searchQuery, "state_drawer", { stateCode });
  const dismissBillLatch = useRef(false);

  function onEvalFiltersChange(next: DrawerFilterKey[]) {
    setEvalFilters(next);
    trackFilterChange({
      context: "state_drawer",
      filterType: "eval",
      filters: next,
      stateCode,
    });
  }

  function onTopicFiltersChange(next: DrawerTopicFilterKey[]) {
    setTopicFilters(next);
    trackFilterChange({
      context: "state_drawer",
      filterType: "topic",
      filters: next,
      stateCode,
    });
  }
  const [prevResetKey, setPrevResetKey] = useState(
    () => `${stateCode}:${mapLayerMode}`,
  );
  const resetKey = `${stateCode}:${mapLayerMode}`;
  if (resetKey !== prevResetKey) {
    setPrevResetKey(resetKey);
    setSearchQuery("");
    setEvalFilters([]);
    setTopicFilters([]);
    setFiltersOpen(false);
    setSubscribeOpen(false);
  }

  useEffect(() => {
    if (!billPanelOpen) {
      dismissBillLatch.current = false;
    }
  }, [billPanelOpen]);

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key !== "Escape") return;
      // Subscribe modal handles Escape itself (and tracks abandon).
      if (subscribeOpen) return;
      if (filtersOpen) {
        setFiltersOpen(false);
        return;
      }
      if (billPanelOpen && !dismissBillLatch.current) {
        dismissBillLatch.current = true;
        onCloseBill?.();
        return;
      }
      onClose();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [subscribeOpen, filtersOpen, billPanelOpen, onClose, onCloseBill]);

  useEffect(() => {
    if (billPanelOpen) return;
    panelRef.current?.focus({ preventScroll: true });
  }, [billPanelOpen, stateCode]);

  const name =
    stateCode === NATIONAL_STATE_CODE
      ? "NATIONAL"
      : (STATE_NAMES[stateCode] ?? stateCode).toUpperCase();
  useFitOneLine(titleRef, name);
  const allBills = useMemo(
    () => filterBillsForMapLayer(data?.bills ?? [], mapLayerMode),
    [data?.bills, mapLayerMode],
  );
  const filteredBills = useMemo(
    () => filterDrawerBills(allBills, searchQuery, evalFilters, topicFilters),
    [allBills, searchQuery, evalFilters, topicFilters],
  );
  const policyCount = allBills.length;
  const hasPolicies = policyCount > 0;
  const filtersActive =
    evalFilters.length > 0 ||
    topicFilters.length > 0 ||
    searchQuery.trim().length > 0;
  const shownCount = filtersActive ? filteredBills.length : policyCount;
  const titleColorClass = hasPolicies
    ? stateCategoryTitleClass(stateCategory)
    : "text-foreground";

  const effectiveMetaControlGapPx =
    hasPolicies && subscribeEnabled ? metaControlGapPx : null;

  useLayoutEffect(() => {
    if (!hasPolicies || !subscribeEnabled) return;
    const row = metaRowRef.current;
    const policies = policiesCountRef.current;
    if (!row || !policies) return;

    const measure = () => {
      // Phones right-align FILTER + bell with a fixed gap (max-sm:gap-3).
      if (window.matchMedia("(max-width: 39.999rem)").matches) {
        setMetaControlGapPx(null);
        return;
      }
      const raw = getComputedStyle(row)
        .getPropertyValue("--spacing-drawer-filter-from-content")
        .trim();
      const rootFontPx = parseFloat(
        getComputedStyle(document.documentElement).fontSize,
      );
      let filterLeftPx = row.getBoundingClientRect().left;
      if (raw.endsWith("rem")) {
        filterLeftPx += parseFloat(raw) * rootFontPx;
      } else if (raw.endsWith("px")) {
        filterLeftPx += parseFloat(raw);
      } else {
        filterLeftPx += 12.125 * rootFontPx;
      }
      const gap = filterLeftPx - policies.getBoundingClientRect().right;
      setMetaControlGapPx(Number.isFinite(gap) ? Math.max(0, gap) : null);
    };

    // Defer so the layout effect only subscribes; setState runs from the observer/rAF callback.
    const rafId = requestAnimationFrame(measure);
    const ro = new ResizeObserver(measure);
    ro.observe(row);
    ro.observe(policies);
    return () => {
      cancelAnimationFrame(rafId);
      ro.disconnect();
    };
  }, [hasPolicies, subscribeEnabled, shownCount, name]);

  return (
    <aside
      ref={panelRef}
      data-mmip-state-panel
      onPointerDown={(event) => event.stopPropagation()}
      tabIndex={-1}
      role="dialog"
      aria-modal="false"
      aria-labelledby={titleId}
      onTransitionEnd={onSlideTransitionEnd}
      style={drawerSlideStyle(slideIn)}
      className={`fixed inset-y-0 right-0 z-[110] flex w-full max-w-[100vw] flex-col overflow-x-visible border-l border-surface-border bg-background outline-none transition-transform motion-reduce:transition-none sm:max-w-none sm:w-state-drawer ${
        slideIn ? "translate-x-0" : "translate-x-full"
      }`}
    >
      <div className="min-h-0 flex-1 overflow-x-visible overflow-y-auto overscroll-contain">
        <DrawerTopBorder />
        <div className="relative px-drawer-x pt-drawer-header-pt pb-8 max-sm:px-6 max-sm:pt-10">
          <button
            type="button"
            onClick={onClose}
            aria-label="Close"
            className="absolute top-drawer-header-pt right-drawer-x max-sm:top-10 max-sm:right-6 flex size-drawer-dismiss cursor-pointer items-center justify-center outline-none hover:opacity-80 focus-visible:ring-2 focus-visible:ring-accent"
          >
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img
              src="/ui/dismiss.svg"
              alt=""
              width={28}
              height={28}
              className="size-drawer-dismiss"
              aria-hidden
            />
          </button>

          <div className="flex w-full max-w-drawer-content flex-col">
          <h2
            ref={titleRef}
            id={titleId}
            className={`uic-drawer-state-title text-drawer-state-title font-mono font-bold leading-drawer-state-title mt-drawer-title-mt max-sm:mt-12 ${titleColorClass}`}
          >
            {name}
          </h2>

          <div
            ref={metaRowRef}
            className="relative mt-drawer-meta-mt min-h-drawer-filter-pill"
          >
            <p
              ref={policiesCountRef}
              className="uic-drawer-policies-count w-max"
              aria-live="polite"
            >
              {isLoading && !data ? "…" : shownCount} POLICIES
            </p>
            {hasPolicies ? (
              <div
                className="absolute top-0 left-drawer-filter-from-content flex items-center max-sm:left-auto max-sm:right-0 max-sm:gap-3"
                style={
                  subscribeEnabled && effectiveMetaControlGapPx != null
                    ? { gap: `${effectiveMetaControlGapPx}px` }
                    : undefined
                }
              >
                <StateDrawerFilterButton
                  open={filtersOpen}
                  active={evalFilters.length > 0 || topicFilters.length > 0}
                  controlsId={filterTrayId}
                  stateCategory={stateCategory}
                  placement="toolbar"
                  onToggle={() => setFiltersOpen((open) => !open)}
                />
                {subscribeEnabled ? (
                  <StateSubscribeBell
                    label={`Subscribe to updates for ${name}`}
                    onClick={() => setSubscribeOpen(true)}
                  />
                ) : null}
              </div>
            ) : subscribeEnabled ? (
              <div className="absolute top-0 right-0">
                <StateSubscribeBell
                  label={`Subscribe to updates for ${name}`}
                  onClick={() => setSubscribeOpen(true)}
                />
              </div>
            ) : null}
            {hasPolicies ? (
              <StateDrawerFilterMenu
                id={filterTrayId}
                open={filtersOpen}
                selected={evalFilters}
                selectedTopics={topicFilters}
                stateCategory={stateCategory}
                onChange={onEvalFiltersChange}
                onTopicsChange={onTopicFiltersChange}
                onClose={() => setFiltersOpen(false)}
              />
            ) : null}
          </div>

          {hasPolicies ? (
            <StateDrawerSearch
              id={searchId}
              value={searchQuery}
              onChange={setSearchQuery}
              className="max-sm:mt-8"
            />
          ) : null}

          <div
            className={
              hasPolicies
                ? "mt-drawer-list-mt max-sm:mt-8"
                : "mt-drawer-search-mt max-sm:mt-8"
            }
          >
            {isLoading && !data ? (
              <p className="uic-drawer-bill-body-regular text-muted" aria-live="polite">
                Loading policies…
              </p>
            ) : null}
            {isError ? (
              <p className="uic-drawer-bill-body-regular text-red-400" role="alert">
                {error instanceof Error ? error.message : "Could not load bills."}
              </p>
            ) : null}
            {data && !hasPolicies ? (
              <p className="uic-drawer-bill-body-regular text-foreground" aria-live="polite">
                {emptyStatePoliciesMessage(stateCode)}
              </p>
            ) : null}
            {data && hasPolicies ? (
              <StateBillList
                stateCode={stateCode}
                bills={filteredBills}
                emptyMessage={
                  searchQuery.trim()
                    ? "No policies match your search."
                    : evalFilters.length || topicFilters.length
                      ? "No policies match the selected filters."
                      : undefined
                }
              />
            ) : null}
          </div>
          </div>
        </div>
      </div>
      {subscribeEnabled && subscribeOpen ? (
        <StateSubscribeModal
          key={stateCode}
          stateCode={stateCode}
          open
          source="state_drawer"
          onClose={() => setSubscribeOpen(false)}
        />
      ) : null}
    </aside>
  );
}

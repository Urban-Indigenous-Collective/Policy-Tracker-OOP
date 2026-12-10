# Design tokens (UIC MMIP frontend)

Single source of truth for the reusable design system:

| Layer | Path | Use |
|--------|------|-----|
| **CSS / Tailwind** | [`lib/design/tokens.css`](../lib/design/tokens.css) | `@theme` utilities (`text-accent`, `px-content-inset`, `text-hero`, `text-status-pending`, …) and `@layer components` patterns (`uic-nav-link`, …) |
| **JS / SVG** | [`lib/design/tokens.ts`](../lib/design/tokens.ts) | Map stroke/fill, opacity — must stay in sync with `tokens.css` |

## Rules for new UI

1. **No raw hex or arbitrary `[NNpx]`** in components unless Figma needs a one-off; add a token first.
2. **Status / map colors** → `policyStatusColor` + `text-status-*` / `bg-status-*` utilities.
3. **Layout from Figma 160:2142** → spacing/size tokens (`nav-inset`, `content-inset`, `max-w-map`, …).
4. **Repeated typography** → `uic-*` component classes or `text-label-xs` + `tracking-label`.

### Figma 160:2142 reference values

| Element | Spec |
|--------|------|
| Intro body | Montserrat SemiBold **13px**, **24px** line-height (`leading-body-sm`) |
| Nav / donate / filters | Montserrat Bold **12px**, **3px** tracking (`tracking-label`) |
| Donate pill | `py-3.5` / `px-10`, `rounded-full`, `#3fbfa7`, white 12px label — see `DonateLink` |

## State drawer (Figma `161:3059`, search bar `239:6616`)

| Token | Value |
|--------|--------|
| `--width-state-drawer` | 523px (`w-state-drawer max-w-[100vw]`) |
| `--spacing-drawer-x` | 63px horizontal inset |
| Typography | `uic-drawer-state-title` (34px / bold mono), `uic-drawer-policies-count`, `uic-drawer-bill-id`, `uic-drawer-bill-session` (14px, 0.1em tracking) above the description, `uic-drawer-bill-body-regular` (16px / 28px leading) |
| Bill row | grid 158px + 40px gap + title col; row width `--width-drawer-content` (397px) |
| Chrome | `/ui/dismiss.svg`; status pill `--width/height-drawer-status-pill`; FILTER pill 95×23 with 14px inset, centered label + `--tracking-drawer-filter` end-padding; filter menu stays inside the content gutters |
| Site top bar | `--height-top-border` (3px teal accent) — `TopBorder` |
| Drawer top stripe | `--height-drawer-top-border` (~22px), `uic-drawer-top-border` / `DrawerTopBorder` |
| Drawer search | `--color-drawer-search` → `bg-drawer-search`, `--spacing-drawer-search-mt` (54px), `uic-drawer-search-input` |

## Policy list (Figma MacBook Pro 14" - 35)

| Token | Value |
|--------|--------|
| `--spacing-policy-list-top` | 56px below nav band |
| FILTER pill | Same as drawer: `--tracking-drawer-filter` (0.41em), `uic-drawer-filter-pill-label` on inner span |
| `--height-policy-list-toolbar-row` | 38px filter/search control row (`202:6591`) |
| `--spacing-policy-list-toolbar-to-content` | 48px below toolbar row before first state title (`202:6522`: filter row y=200 → title y=248) |
| `--max-width-policy-list` | 1260px content column (394 + 317 + 549) |
| `--spacing-policy-list-col-gap` | 317px between state title block and bill rows |
| `--spacing-policy-list-section-gap` | 199px below each state block (last bill or view-more → next title; Figma `202:6522`) |
| `--spacing-policy-list-section` | deprecated alias of `--spacing-policy-list-section-gap` |
| `--spacing-policy-list-header-to-rows` | 44px below stats before bill list (mobile stack) |
| `--spacing-policy-list-expand-mt` / `-label-gap` | View-more label and chevron spacing (`expand-mt` 97px / 6.0625rem above centered expand row) |
| `--tracking-policy-list-expand` | 7.38px — `uic-policy-list-expand-label` (Figma `202:6586`; centered on full section via `lg:col-span-2`) |
| Bill rows | Full width of the right grid column (~549px at 1260px content); id/pill column reuses drawer tokens (`--width-drawer-bill-col-id`, `--spacing-drawer-bill-col-gap`); title uses remaining `1fr` — not capped at `--width-drawer-content` |

## Bill detail (Figma `161:4181`, MacBook Pro 14" - 20)

| Token / class | Value |
|--------|--------|
| Panel frame | `--width-bill-panel` (1004px on the 1512 frame). At large breakpoints it fills from the left edge to the state drawer and slides with the drawer motion. Dismiss offset is `--spacing-bill-panel-pt`. |
| Content column | `--max-width-bill-panel` (893px) with `--spacing-bill-inset` (111px) left and `--spacing-bill-dismiss-end` (57px) right |
| Bill number | `uic-bill-number` — Roboto Mono SemiBold 55px, 30% tracking, accent |
| Title | `uic-bill-title` — Montserrat Medium 18 / 31, max 408px |
| Pills | `uic-bill-pill` — 25px outline, 13px semibold, 30px radius, 14px gap. Status uses `StatusBadge` + `text-status-*`. Qualitative pills use accent and the stored answer. |
| Summary / Pros / Cons | `uic-bill-detail-grid` — shared two-column grid (`uic-bill-summary-label` + `uic-bill-summary-body`); 110px column gap; body max 473px |
| Metadata rows | Same grid with `uic-bill-detail-grid--meta`; `uic-bill-meta-label` / `uic-bill-meta-body` (18 / 31) |
| Search | `--size-bill-search` (18px) accent icon linking to the official overview |

## Review panel (signed-in review area)

Source: the "MMIP Tracker Review Panel" design canvas, Finals page. Handoff spec:
`session_exports/2026-12-09/review-panel/SPEC.md` (local, git-ignored). Element-by-element rules
(sizes, states, desktop vs mobile, what the first build got wrong):
`.cursor/rules/review-panel-design.mdc`. Water rules: `.cursor/rules/review-water.mdc`. Use these tokens and classes; don't copy raw values out of the
mock files. The tokens live in `tokens.css`; the `uic-review-*` classes live in
[`lib/design/review.css`](../lib/design/review.css), imported after Tailwind inside `@layer utilities` with
`:where()` selectors. That beats preflight's margin/padding/border reset (which is what the earlier
`@layer components` placement lost to), and keeps them at zero specificity, so a plain utility on the same
element overrides them (`px-8`, `lg:pb-[52px]`). Keep `-webkit-backdrop-filter` before `backdrop-filter`:
the CSS pipeline keeps only the last of the pair.

| Token / class | Value |
|--------|--------|
| `uic-review-card` | Content card on the water: `--color-review-card` (black 88%), 1px `--color-review-card-border` (white 14%), `--radius-review-card` (24px). Rounded on purpose, unlike the public site's square panels. |
| `uic-review-glass` | Sticky answer panel, mobile drawer and rule sheet: `--color-review-glass` (black 78%) + `--blur-review-glass` (16px). Flat, no gradient. |
| `uic-review-frost` | Mobile bill screen text layer over the water: `--color-review-frost` (black 30%) + `--blur-review-frost` (14px) |
| `uic-review-label` | 12px bold, 3px tracking, uppercase, muted (11px on mobile: `--text-review-label-mobile`). Labels go inside the card they label, never on bare water. |
| `uic-review-title` | Wave and page titles: Roboto Mono bold 36 / 44, accent (28 / 36 on mobile) |
| `uic-review-question` | Wave question: white, semibold, 20 / 34 (18 / 31 on bill screens: `--text-review-question-sm`) |
| `uic-review-intro` | Intro line under page titles: white, light, 18 / 31 |
| `uic-review-quote` + `uic-review-quote-mark` | Focus quotes: light 19 / 33 (17 / 29 on mobile); highlighted words `--color-review-quote-mark` (accent 35%) |
| Active quote / passage | 1px accent outline + `--color-review-focus-fill` (accent 8%) |
| `uic-review-bubble-ai` / `-you` | Chat with UIC's AI model: accent 8% fill + accent 50% border; reviewer: white 6% fill + white 10% border; `--radius-review-bubble` (18px) |
| Bill number | Reuse `uic-bill-number` (Roboto Mono SemiBold 55px, 0.3em, accent) |
| Colors | `--color-review-mint` #7bedd8, `--color-review-yellow` #f8cf4d (rule changes, Somewhat, warnings), `--color-review-field` (inputs, white 11%), `--color-review-new-wording-fill`, `--color-review-warning-border` |
| Buttons and chips | Full pills (`rounded-full`); primary is accent with white 12px bold 3px-tracked text |
| Page rhythm | `--spacing-review-page-top` (88px), `--spacing-review-page-bottom` (220px, room for the water), `--spacing-review-columns` (80px), `--spacing-review-card-pad` (48px; 28px on mobile) |
| Water | `uic-review-water-wrap` (`overflow: clip`), `uic-review-water-layer` (pinned to the window), `uic-review-water-content`, `uic-review-water-fade` (180px eased fade above the footer). Canvas values and the surface formula: `reviewWater` and `reviewWaterSurfaceY()` in `lib/design/tokens.ts`. |
| `uic-review-drawer` | Mobile answer drawer spring: open `--ease-review-drawer-open` 0.6s, close `--ease-review-drawer-close` 0.42s; 184px peek (`--size-review-drawer-peek`); runs 80px past the bottom edge (`--size-review-drawer-overshoot`). No transition under reduced motion. |
| `uic-review-btn` / `-outline` | Primary accent pill (12px bold, 3px tracking, caps); outline variant on `--color-review-outline`. Disabled = field fill, muted text. Padding `--spacing-review-btn-y` / `-x`. |
| `uic-review-field` | Inputs and textareas: `--color-review-field`, full pill, `--height-review-field` (47px), 15px light, no border; browser focus ring (sign-in fields differ, see `uic-review-signin`) |
| `uic-review-choice` + `uic-review-tier-*` | Yes / Somewhat / No / new-line chips: outline in the tier color, filled when `aria-pressed`. Tiers: `--color-review-tier-yes` (accent, white text), `-somewhat` (yellow, black), `-no` (white, black); new line uses mint |
| `uic-review-tier-pill` | Filled tier label in the rule's lines |
| `uic-review-chip` (`-accent`, `-yellow`) | Small outlined pill: Expand, citation buttons, row actions, "Propose a rule change" |
| `uic-review-fill` | "Checking the rule" loader: accent-to-deep fill rising in its box, with a wave crest sliding along its top; still at 60% under reduced motion |
| `uic-footer-nav-pill--current` | Footer REVIEW pill inside the review area (accent outline and text, "you are here") |
| `uic-review-logo-crop` | Sign-in card logo: the square logo asset cropped to its artwork, 88×109 |
| `uic-review-root` | Root of every review screen: `line-height: normal`, as the design canvas renders (Tailwind's preflight sets 1.5) |
| `uic-review-bill-number` | With `uic-bill-number`: the design's 64px line (`--leading-review-bill-number`) |
| `uic-review-doc-head` / `-title` / `-subtitle` | Document pane: all-caps heading lines (Roboto 13px semibold, 0.05em, muted; 11px on mobile), the title (17px semibold white; 16px on mobile), the italic subtitle, all centered |
| `uic-review-chip-sm` / `-xs` | Expand / Collapse (32px, 12px) and the mobile drawer's citation buttons (32px, 12px, 12px padding) |
| `--color-review-sky` | Sign-in screens: dark sky above the full-screen water (#050b10) |
| `uic-review-signin` | Sign-in screens: fields get a 1px clear border that turns accent on focus and 50% white placeholders; links mint, white on hover; outlined buttons turn accent on hover |
| `uic-review-signin-sky` | Sign-in: the still gradient of the water behind the moving canvas (a 24% black veil sits on top) |
| `uic-review-fill-flat` | Mobile "checking the rule" loader: the rising fill without the crest |
| Links on review pages | Accent, `--color-review-link-hover` (#5ecdb9) on hover; zero specificity, so component classes win |
| `--color-review-placeholder` | Review field placeholders: the browser grey the design shows (#757575) |
| `--color-review-checking-fill` | Desktop checking loader box (accent 6%) |
| `--color-review-cite-fill` | Rule line the model cited, opened on a bill (accent 16%, accent outline 4px out) |
| `--color-review-ai-divider` | Line above "THE MODEL USED" in the model's message (accent 25%) |
| `--color-review-info` / `-border` | About UIC's AI model: popover on desktop (320px, shadow 0 12px 32px black 60%), note under the step on phones (#0b0b0b, accent 60%) |
| `--size-review-water-overhang` | How far the water layer runs past the large viewport (6rem). iOS Safari's shrunk bar shows more than `lvh`; the level ignores the overhang (`reviewWater.overhangPx`). |
| `--color-review-signin-edge` | Sign-in screens: the body background while open, which iOS 26 Safari paints into the status-bar and home-indicator strips |
| `--color-review-divider` | Hairlines between rows and under the mobile bill header (white 10%) |

### Review panel: working rules

- **New review UI:**
  - Mock it as a `.dc.html` in the Finals style and render it with the real runtime (`dc-runtime.js` = `support.js`).
  - Build only from these tokens and classes.
  - Compare the build to the mock element by element (computed size, padding, border, colour, font, position), desktop 1512 wide and mobile 402 × 874.
- **No new colours, radii, type sizes or spacing values** without adding a token here first. There's no red: errors and warnings use `--color-review-yellow`.
- **Fields are 16px on touch screens** (`(pointer: coarse)`), or iOS Safari zooms the page on focus and keeps the zoom.
- **Nothing that must reach the bottom of an iPhone screen may be `position: fixed` or sticky.** iOS 26 Safari clips those at the layout viewport. Use ordinary content: `min-h-lvh` for full-screen pages, or the water's scroll timeline for a layer pinned to the window.


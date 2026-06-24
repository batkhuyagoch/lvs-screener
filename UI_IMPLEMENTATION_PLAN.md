# LVS Dashboard — UI/UX Implementation Plan

Derived from the Apple HIG critique at `/Users/hugo/.claude/plans/now-create-a-analysis-curious-cookie.md`.

## Context

Scope: the Flask/FastAPI web layer at `/Users/hugo/lvs-screener/web/templates/` and `/Users/hugo/lvs-screener/web_app.py`. All global CSS currently lives inline in `base.html:7-76`. Constraint: keep the zero-JS-framework stance where possible; add vanilla JS only for sort/filter/pagination where it is load-bearing. Do not introduce Tailwind, Bootstrap, or a build step — the stack's minimalism is a feature. Ship in six phases; each phase is independently mergeable.

Target end state: the dashboard passes Lighthouse Accessibility ≥ 95, renders cleanly at 375 / 768 / 1024 / 1440, supports dark mode, and surfaces the primary decision (signal + conviction) first with diagnostics behind disclosure.

---

## Phase 1 — Design tokens, type scale, dark mode

**Goal:** extract the palette/type/spacing into CSS custom properties, add `prefers-color-scheme: dark`, and align to an Apple-style type ladder. Foundation for everything else.

**Files:**
- `web/templates/base.html:7-76` (rewrite the `<style>` block).

**Changes:**

1. Replace literal hex values with custom properties under `:root`:
   ```css
   :root {
     --bg: #f9fafb; --surface: #fff; --surface-2: #f3f4f6;
     --text: #111827; --text-2: #6b7280; --text-3: #9ca3af;
     --accent: #2563eb; --pos: #16a34a; --neg: #dc2626;
     --border: #e5e7eb; --shadow-1: 0 1px 3px rgba(0,0,0,.04);
     --shadow-2: 0 4px 16px rgba(0,0,0,.08);
     --radius: 8px; --radius-sm: 6px;
     --space-1: 4px; --space-2: 8px; --space-3: 12px; --space-4: 16px; --space-6: 24px;
     --dur: 180ms; --ease: cubic-bezier(.2,.8,.2,1);
   }
   @media (prefers-color-scheme: dark) {
     :root {
       --bg: #0b0d10; --surface: #141820; --surface-2: #1b2029;
       --text: #f5f7fa; --text-2: #aab2bd; --text-3: #7a828e;
       --border: #262c36; --shadow-1: 0 1px 3px rgba(0,0,0,.4);
     }
   }
   ```
2. Rewrite type scale with `rem` (Body 1rem=17px, Caption .75rem, Title-2 1.375rem, Large-Title 2rem). Set `html { font-size: 100% }` so OS Dynamic Type propagates.
3. Swap every raw hex in the existing rules to tokens; nothing else changes visually on light mode.

**Verification:** toggle macOS Appearance, reload every page, confirm no unreadable areas. No regressions in Lighthouse.

---

## Phase 2 — Accessibility baseline

**Goal:** pass WCAG 2.1 AA on contrast, focus, and semantics.

**Files:**
- `base.html` (style block + nav markup).
- Every table in `_picks_table.html`, `scans.html`, `backtests.html`, `backtest_detail.html`, `sectors.html`, `portfolio.html`, `scan_detail.html`.

**Changes:**

1. Fix contrast: `.muted` changes from `#9ca3af` → token `--text-2` (`#6b7280`, ratio ≥ 4.6:1 on `--bg`). Keep `--text-3` only for decorative text over high-contrast chips.
2. Add focus styles (tokens already introduced):
   ```css
   :focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; border-radius: 3px; }
   a:focus-visible, button:focus-visible { outline-offset: 3px; }
   ```
3. Add `scope="col"` to every `<th>` and a `<caption class="sr-only">` describing each table. Introduce a utility:
   ```css
   .sr-only { position:absolute; width:1px; height:1px; padding:0; margin:-1px; overflow:hidden; clip:rect(0,0,0,0); white-space:nowrap; border:0; }
   ```
4. Add `aria-label` to tag chips conveying severity where color is the primary signal. In `_picks_table.html:40`:
   ```jinja
   <span class="tag {{ sig_class }}" aria-label="Signal: {{ sig }}">{{ sig }}</span>
   ```
5. Add `prefers-reduced-motion: reduce` gate around all transitions introduced in Phase 3.

**Verification:** Lighthouse Accessibility ≥ 95. VoiceOver (`Cmd+F5`) walks each `_picks_table` row reading "Rank 1, ticker AAPL, signal BUY, composite 72.3" intelligibly. Tab through every page — every interactive element shows an outline.

---

## Phase 3 — Affordances: hover, buttons, transitions

**Goal:** fix the invisible row hover, introduce a real button component, add 180ms transitions.

**Files:**
- `base.html` (styles + nav markup).
- All templates that use `<a>` for navigation actions (`home.html`, `scan_detail.html`, `scans.html`, `backtests.html`, `backtest_detail.html`, `portfolio.html`).

**Changes:**

1. Fix `tr:hover td`:
   ```css
   tbody tr { transition: background-color var(--dur) var(--ease); }
   tbody tr:hover td { background: var(--surface-2); }
   ```
2. Button component:
   ```css
   .btn { display:inline-flex; align-items:center; gap:6px; padding:6px 12px;
          background: var(--surface-2); color: var(--text); border:1px solid var(--border);
          border-radius: 999px; font-size: .8125rem; font-weight:600;
          transition: background var(--dur) var(--ease), transform var(--dur) var(--ease); }
   .btn:hover { background: var(--border); text-decoration:none; }
   .btn:active { transform: scale(.97); }
   .btn.primary { background: var(--accent); color:#fff; border-color: transparent; }
   ```
3. Replace the arrow-glyph links:
   - `home.html:9` `<a href="/scan/{{ scan_id }}">permalink</a>` → `<a class="btn" href="…">Permalink</a>`.
   - `home.html:10` "N total scans" → `<a class="btn" href="/scans">All scans</a>`.
   - Every `← back to list` → `<a class="btn" href="…">← Back</a>`.
   - Every `view →` link inside history tables → keep as plain link (cross-reference), but add `aria-label="View scan {{id}}"`.
4. Wrap `<main>` in a `transition: opacity var(--dur) var(--ease)` so route changes feel intentional.
5. Gate all transitions: `@media (prefers-reduced-motion: reduce) { *, *::before, *::after { transition: none !important; animation: none !important; } }`.

**Verification:** hover a row — background changes visibly. Tab to the "Permalink" button — capsule style, focus ring, press feedback. Reduced-motion OS setting disables transitions.

---

## Phase 4 — Sticky header + responsive layout

**Goal:** responsive at 375 / 768 / 1024 / 1440; sticky header with blur; nav collapses gracefully.

**Files:**
- `base.html` (header markup + CSS).
- `_picks_table.html`, `scan_detail.html` (add table wrapper for overflow + card-list fallback).

**Changes:**

1. Sticky header:
   ```css
   header { position: sticky; top: 0; z-index: 10;
            background: color-mix(in srgb, var(--surface) 80%, transparent);
            backdrop-filter: saturate(180%) blur(20px);
            -webkit-backdrop-filter: saturate(180%) blur(20px); }
   ```
   Note: keep a solid `--surface` background as fallback for browsers without `backdrop-filter`.
2. Responsive `<main>`:
   ```css
   main { max-width: 1400px; padding: 0 var(--space-4); }
   @media (min-width: 1024px) { main { padding: 0 var(--space-6); } }
   .prose { max-width: 680px; } /* opt-in for reading-width pages */
   ```
3. Nav overflow strategy — on ≤ 640px wrap into a horizontal scroller:
   ```css
   header nav { overflow-x: auto; scrollbar-width: none; scroll-snap-type: x mandatory; }
   header nav::-webkit-scrollbar { display: none; }
   header nav a { scroll-snap-align: start; white-space: nowrap; }
   ```
4. Wide-table overflow: wrap every `<table>` at the template call site in `<div class="table-wrap">` and add:
   ```css
   .table-wrap { overflow-x: auto; border-radius: var(--radius-sm);
                 box-shadow: var(--shadow-1); }
   .table-wrap > table { box-shadow: none; }
   ```
5. Phone card-list fallback for `_picks_table`: add a duplicate `<ul class="pick-cards">` hidden at ≥ 640px, shown below. Keep the table for tablet/desktop; on phones show a compact card per pick with ticker + signal + composite only.

**Verification:** Chrome DevTools responsive mode at 375/768/1024/1440 — no horizontal scroll except inside `.table-wrap`. Header remains visible while scrolling `scan_detail.html`.

---

## Phase 5 — Data UX: progressive disclosure, sort, filter, pagination

**Goal:** tame the 11-column picks table and the unpaginated "full universe" table.

**Files:**
- `web/templates/_picks_table.html` — progressive disclosure.
- `web/templates/scan_detail.html` — sort/filter/pagination.
- `web_app.py` — accept `?page=`, `?sort=`, `?sector=` query params on the `/scan/{id}` route.
- New: `web/static/app.js` (first JS file; served via a `StaticFiles` mount).

**Changes:**

1. In `_picks_table.html`, split columns into **Primary** (Rank, Ticker, Sector-pill, Price, Score, Size, Signal) and **Diagnostics** (Moat, Piot, Mom, Qual). Wrap diagnostic columns with `class="diag"` on both `<th>` and `<td>`. Add a toggle in the containing page:
   ```html
   <label class="btn"><input type="checkbox" id="diag-toggle" checked> Diagnostics</label>
   ```
   Tiny JS:
   ```js
   document.getElementById('diag-toggle').addEventListener('change', e => {
     document.querySelectorAll('.diag').forEach(el => el.hidden = !e.target.checked);
   });
   ```
   Persist preference via `localStorage.setItem('diag', …)`.
2. Remove the redundant gray sector text in `_picks_table.html:33` — keep the colored pill only; move the sector name into a `title="…"` tooltip on the pill.
3. For `scan_detail.html`'s full-universe table, move paging/sorting server-side in `web_app.py`:
   - Accept `page` (default 1), `per_page` (default 100, max 500), `sort` (default `-composite`), `sector` (optional).
   - Slice the list before rendering; pass `total`, `page`, `pages` to the template.
   - Render a sticky filter row above the table with a `<select>` for sector, `<select>` for sort, and prev/next `.btn` links that preserve the other params.
4. Add column-header click-to-sort affordance (anchor `<a>` inside `<th>` with arrow indicating current direction) — no JS, server-side only.

**Verification:**
- Toggle "Diagnostics" off → columns disappear, reload preserves state.
- `/scan/{id}?sector=Technology&sort=-composite&page=2` returns page 2 of tech picks sorted desc.
- `/scan/{id}` without params still renders the default top-100 view.

---

## Phase 6 — Error & empty states + info-architecture polish

**Goal:** replace raw error text with friendly states; give the home page a real hero.

**Files:**
- `portfolio.html`, `sectors.html` — wrap yfinance-dependent sections in a try/except in the route, pass a `data_error` string to the template.
- `web_app.py` — add the `data_error` path.
- `empty.html` — generalize so `portfolio.html` and `sectors.html` can include it with a custom `title`/`body`/`action`.
- `home.html` — add a hero strip.

**Changes:**

1. New partial `web/templates/_error_card.html`:
   ```jinja
   <div class="card error-card">
     <h3>Data unavailable</h3>
     <p class="muted">{{ message }}</p>
     <a class="btn" href="{{ retry_url }}">Retry</a>
   </div>
   ```
   Include from `portfolio.html` / `sectors.html` when `data_error` is truthy.
2. `home.html` hero:
   ```html
   <section class="hero">
     <h1>Latest scan</h1>
     <p class="sub">{{ timestamp }} · {{ scan.investor_type or 'regime-adaptive' }} profile · {{ scan.valid }} of {{ scan.scanned }} scored</p>
     <div class="hero-actions">
       <a class="btn primary" href="/scan/{{ scan_id }}">Open full scan</a>
       <a class="btn" href="/scans">All scans ({{ scan_count }})</a>
     </div>
   </section>
   ```
   Drop the current `.sub` comma-soup block.
3. Preserve scroll on list→detail→back by adding a tiny inline script to `base.html`:
   ```html
   <script>history.scrollRestoration = 'manual';
   window.addEventListener('beforeunload', () => sessionStorage.setItem('sy_'+location.pathname, scrollY));
   window.addEventListener('load', () => { const y = sessionStorage.getItem('sy_'+location.pathname); if (y) scrollTo(0, +y); });</script>
   ```

**Verification:**
- Stop the internet, reload `/sectors` → friendly error card with a Retry button, no stack trace.
- Scroll halfway down `/scans`, click into a scan, click "← Back" → scroll position restored.
- Home page shows two buttons and a single clean metadata line.

---

## Critical files (reference)

- `/Users/hugo/lvs-screener/web/templates/base.html` — shell, all CSS, nav (touched every phase).
- `/Users/hugo/lvs-screener/web/templates/_picks_table.html` — biggest UX ROI (Phase 2, 3, 5).
- `/Users/hugo/lvs-screener/web/templates/scan_detail.html` — sort/filter/pagination (Phase 5).
- `/Users/hugo/lvs-screener/web/templates/home.html` — hero (Phase 6).
- `/Users/hugo/lvs-screener/web/templates/portfolio.html`, `sectors.html` — error states (Phase 6).
- `/Users/hugo/lvs-screener/web_app.py` — new query params + error-path handling (Phase 5, 6).
- `/Users/hugo/lvs-screener/web/static/app.js` (new, Phase 5) — only if the diagnostics toggle ships with JS.

## Reusable pieces already in place (don't re-implement)

- Semantic tag classes `.tag.buy/.strong/.hold/.avoid/.distress/.leading/.lagging/.neutral` in `base.html:61-68`.
- `.num` tabular-nums utility in `base.html:48`.
- `.grid` auto-fit responsive grid in `base.html:47`.
- `.kv` definition-list layout in `base.html:72-74`.

## Dependency order

Phase 1 → Phase 2 (tokens needed for contrast fixes) → Phase 3 (tokens needed for buttons/transitions) → Phase 4 (sticky/responsive — independent but benefits from buttons for collapsed nav) → Phase 5 (data UX — depends on `.btn` and `.table-wrap`) → Phase 6 (polish — depends on `.btn` and partials).

Phases 1–3 can be one PR (foundation). Phases 4–6 can ship independently.

## Verification plan (end-to-end)

1. `uvicorn web_app:app --reload` — walk all five nav pages in light + dark mode.
2. Resize 375 / 768 / 1024 / 1440 — no unintended horizontal scroll.
3. Keyboard-only pass: every page fully navigable, focus ring visible.
4. `Cmd+F5` VoiceOver on `_picks_table` — first row reads rank → ticker → signal → composite.
5. Lighthouse (mobile + desktop): Accessibility ≥ 95, Best Practices ≥ 95, Performance unchanged.
6. Enable macOS "Reduce Motion" → no transitions fire.
7. Kill network, reload `/sectors` and `/portfolio` → friendly error cards, not stack traces.
8. `/scan/{id}?sector=Technology&sort=-composite&page=2` returns the expected slice.
9. Toggle diagnostics → columns hide, localStorage persists on reload.
10. Scroll `/scans`, enter a detail, press Back → scroll restored.

## Out of scope (deferred)

- Chart/visualization additions (sparklines for momentum, sector heatmap) — separate initiative.
- Real-time updates (SSE/WebSocket) — separate initiative.
- Migration to a SPA or component framework — explicitly rejected; keep the zero-framework posture.
- Locale-aware number formatting — noted in the audit but not worth plumbing until users request it.

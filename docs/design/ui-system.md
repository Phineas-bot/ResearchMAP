# Ledger UI system

Ledger is the approved visual system for the ResearchMAP workspace. It is calm and plain on purpose: warm off-white surfaces, navy text, one teal accent, and colour used mainly for workflow status. Every screen is built from the tokens and components described here.

- **Approved design:** the Ledger page of the design canvas, linked from issue #59 (RM-026). The canvas is private to its owner; rendered copies of its screens are in [`screens/`](screens/) and listed under [Reference screens](#reference-screens).
- **Scope:** the authenticated workspace, and the public portal. The project owner approved Ledger as the interim public design on issue #36 (RM-071), so public pages use the same tokens and components. A dedicated public design may replace it later.

## Where things live

| Path | Contents |
| --- | --- |
| `frontend/src/design/tokens.css` | Every colour, type, space, radius and layout token. The only stylesheet allowed to contain raw colour values. |
| `frontend/src/design/fonts.ts`, `fonts.css` | Self-hosted IBM Plex, and the metric-matched fallback faces. |
| `frontend/src/design/base.css` | Element defaults, focus ring, skip link, `.visually-hidden`. |
| `frontend/src/design/institution.ts`, `InstitutionProvider.tsx` | The institution slot: logo, name and accent. |
| `frontend/src/ui/` | Shared components and `ui.css`. |
| `frontend/src/app/` | App shell, dashboard and routes. |
| `frontend/src/design/design.test.ts` | Contrast checks for every token pairing, and the raw-colour check. |
| `frontend/src/a11y.test.tsx` | axe checks on every restyled screen. |
| `docs/design/screens/` | Images of the approved Ledger screens. |

Import order is fixed in `main.tsx`: fonts, tokens, base, components, shell, then feature stylesheets.

## Tokens

Components use semantic tokens only, for example `var(--color-text-muted)`, never `#515c6c`. `design.test.ts` fails when any other stylesheet, inline `style`, or SVG `fill`/`stroke` uses a raw colour (hex, `rgb()`, `hsl()` and similar, or a named colour). It also fails when a font family, text size or corner radius is not a token; only `inherit`, `0`, and `50%` for circles are allowed.

### Colour

| Token | Value | Use |
| --- | --- | --- |
| `--color-page` | `#f9f8f3` | Page background |
| `--color-surface` | `#fefdfb` | Panels, inputs, header |
| `--color-sunken` | `#f3f1ea` | Table headers, quoted feedback, grant-role form |
| `--color-border` / `--color-hairline` | `#d9d6cd` / `#ebe8df` | Panel borders / dividers inside panels |
| `--color-text` | `#10223c` | Headings and body text |
| `--color-text-body` | `#33415a` | Long explanatory text |
| `--color-text-muted` | `#515c6c` | Secondary text, hints, metadata |
| `--color-input-border` | `#7f8792` | Input and secondary-button borders (3:1 against every surface) |
| `--color-inverse-fill` / `--color-inverse-text` | text / surface | Selected segment, current revision chip |
| `--color-accent` | `#0c6785` | Links, primary buttons, focus ring, active navigation. Institutions may override it. |
| `--color-accent-strong`, `--color-accent-soft` | derived with `color-mix()` | Hover, and selected or highlighted backgrounds |
| `--color-focus` | accent | Focus indicators |

**Workflow status** uses a text, fill and border token for each status.

| Status | Badge label | Text | Fill | Border |
| --- | --- | --- | --- | --- |
| `draft` | Draft | `#575e69` | `#ebeff4` | `#cfd5de` |
| `submitted` | Submitted | `#2e5e9a` | `#e4f0ff` | `#bcd3f0` |
| `under_review` | In review | `#815b1f` | `#fdf1d8` | `#ecd9a8` |
| `revision_requested` | Revision requested | `#a24e10` | `#ffebde` | `#f0c8ab` |
| `approved` | Approved | `#2c6d3e` | `#e3f6e6` | `#b9dfc3` |
| `rejected` | Rejected | `#a43b38` | `#ffeae8` | `#f1c9c6` |

**Feedback** tokens (`--color-error-*`, `--color-warning-*`, `--color-success-*`, `--color-info-*`) style problems and notices. **Advisory** tokens (`--color-advisory-text` `#605378`, `--color-advisory-fill` `#f7f5fb`, `--color-advisory-border` `#b9afcf`) are reserved for AI, similarity and compliance output.

### Type

IBM Plex Sans for the interface and IBM Plex Mono for identifiers only. Both are self-hosted through `@fontsource`, so no font request leaves the deployment. Only the weights in use are loaded (Sans 400, 500, 600, 700; Mono 400, 500), and browsers download only the character subsets a page needs.

| Token | Size | Use |
| --- | --- | --- |
| `--text-2xs` | 12px | Advisory label, revision chips |
| `--text-xs` | 13px | Metadata, hints, badges |
| `--text-sm` | 14px | Labels, table text, buttons |
| `--text-md` | 15px | Inputs, row titles, section titles |
| `--text-base` | 16px | Body |
| `--text-writing` | 16.5px | Writing fields and long text (line height `--leading-writing`, 1.7) |
| `--text-lg` | 17px | Card titles, product name |
| `--text-xl` | 19px | Empty and error state titles, phone page titles |
| `--text-2xl` | 24px | Page titles |
| `--text-3xl` | 28px | Sign-in title, homepage figures, phone homepage title |
| `--text-display` | 36px | The public homepage heading only (RM-097) |
| `--text-identifier` | 0.92em | Monospace identifiers, relative to the text around them |

**Fallback faces.** `fonts.css` defines "IBM Plex Sans Fallback" (local Arial or Helvetica) and "IBM Plex Mono Fallback" (local Courier New or Consolas), scaled to Plex's metrics so text does not reflow when the web font arrives. The values were measured in headless Edge against the self-hosted files on 27 September 2026:

| Face | `size-adjust` | `ascent-override` | `descent-override` |
| --- | --- | --- | --- |
| Sans fallback, measured against Arial | 100.7% | 101.8% | 27.3% |
| Mono fallback, measured against Courier New | 100% | 102.5% | 27.5% |

### Space, shape and layout

- **Space:** `--space-1` (4px) to `--space-12` (48px), plus `--space-1-5` (6px). Use gaps on flex and grid containers rather than margins.
- **Radii:** 3px (`--radius-sm`) for chips, 4px (`--radius-md`) for controls and badges, 6px (`--radius-lg`) for panels. Pills are only used for phone filters.
- **Controls:** 36px buttons and 42px inputs on desktop; 44px buttons and 48px inputs on phones (`--touch-target` is 44px).
- **Page:** content is at most 1280px wide, with a 32px gutter (16px on phones). Side panels are `--aside-width` (372px).
- **Breakpoints:** 960px stacks side panels under the main column, 900px turns row lists into cards, and 640px switches to the phone layout.

## Design rules

1. **Detail by role.** Researchers see status, the next step and one line of history first; the dashboard's "Your next step" card is the pattern. Coordinator and reviewer views show full attribution by default.
2. **Times.** Under a week, show relative times ("2 hours ago"); older, show the date ("11 Sep", with the year when it differs). Full history and coordinator views show exact timestamps. Use `When` and `ExactTime` from `ui/When.tsx`; they use `formatWhen` and `formatExact` in `ui/time.ts`.
3. **Monospace only for identifiers**, such as revision numbers (`r3`) and support references. `Rev` renders `r3` for sighted users and "revision 3" for screen readers.
4. **Writing fields** use 16.5px text with a 1.7 line height: the `input--writing` class for editing and `revision__writing` for reading.
5. **Advisory evidence** (AI, similarity, compliance) always uses `AdvisoryPanel`: a dashed outline, the Advisory label, the revision it ran on, an out-of-date warning when the proposal has changed since, and the line "Informs review. It never approves or rejects a proposal." Recorded facts use solid panels, and inferred matches use the dashed style. Similarity is a value from 0 to 1 shown with `SimilarityBar`, with no pass mark, colour scale or labels such as "high". The only labels are the three evaluated ones of paraphrase similarity (RM-106, ADR-018): Verbatim (`attention` badge), Paraphrase (`warning`) and Related topic (`neutral`), always with their word and with the measured thresholds stated in "About this analysis".
6. **Visibility is always stated.** Every proposal view says who can see it. The wording comes from `features/proposals/visibility.ts`, which follows the approved policy in `docs/api/proposals.md`.
7. **Status colours** follow the status table, always with a text label, and every text pairing meets WCAG AA (enforced by `design.test.ts`).
8. **Phones.** One top bar with a menu; tables become stacked cards; supporting panels collapse (`Disclosure`); filters with nothing in them are hidden; primary form actions sit in a sticky bottom bar (`form-actions--sticky`); breadcrumbs become a single back link. Collapsing unchanged fields applies once revision comparison exists.

## Reference screens

These images are the approved Ledger mockups, rendered from the design canvas. They show what finished screens look like; open them before building or changing a screen. The written rules and the shared components remain the source of truth, and this document wins where an image differs from it.

- Names, titles and dates are sample data.
- The dashed "[University logo]" box marks the institution slot.
- Build only what an issue asks for. Several things in the images are deliberately not built yet; they are listed after the table.

| Screen | Desktop, 1280px | Phone, 390px | Built |
| --- | --- | --- | --- |
| Dashboard | [desktop-dashboard](screens/desktop-dashboard.png) | [phone-dashboard](screens/phone-dashboard.png) | Yes (RM-026) |
| Sign-in | [desktop-sign-in](screens/desktop-sign-in.png) | [phone-sign-in](screens/phone-sign-in.png), after a failed sign-in | Yes |
| Proposal list | [desktop-proposal-list](screens/desktop-proposal-list.png) | [phone-proposal-list](screens/phone-proposal-list.png) | Yes |
| Proposal list: empty, loading, error | [empty](screens/desktop-proposal-list-empty.png), [loading](screens/desktop-proposal-list-loading.png), [error](screens/desktop-proposal-list-error.png) | | Yes |
| Proposal editor, for a proposal returned for revision | [desktop-proposal-editor](screens/desktop-proposal-editor.png) | [phone-proposal-editor](screens/phone-proposal-editor.png) | Partly (RM-023): drafts, the coordinator's feedback and "Resubmit for review" |
| Proposal editor with validation errors | [desktop-proposal-editor-errors](screens/desktop-proposal-editor-errors.png) | | Yes |
| Coordinator review queue | [desktop-review-queue](screens/desktop-review-queue.png) | | Partly (RM-021 to RM-023): the list, the filter, the To review, Awaiting resubmission and Decided tabs, the Related work column, and a page per proposal with its Decision panel. Its layout also serves the research portfolio (RM-025), and its summary pills are built as `SummaryPill`. |
| Related-work report, as a coordinator sees it | [desktop-related-work-report](screens/desktop-related-work-report.png) | [phone-related-work-report](screens/phone-related-work-report.png) | Yes (RM-022), as the Evidence tab of the proposal and review pages |
| Related-work check states and queue pills | [desktop-related-work-states](screens/desktop-related-work-states.png) | | Yes (RM-022) |
| Discover | [desktop-discover](screens/desktop-discover.png) | | No: RM-050 (#29), RM-052 (#31) |
| Collaboration requests | [desktop-collaboration](screens/desktop-collaboration.png) | | Yes (RM-061), with a New request page built from the list toolbar, row list and form patterns |
| Public research portal | | | Yes (RM-071), with no reference image: built from the Discover search, the result cards, PageHeader, solid panels with .facts, and the four data states, as the approved interim public design |
| Public homepage, signed out | [desktop-public-home](screens/desktop-public-home.png) | [phone-public-home](screens/phone-public-home.png) | Yes (RM-097). The owner approved this mockup on 6 October 2026, including the hero band, the key-figures row, the card grid and the explore panels. RM-114 (#127) added the photo slideshow, the changing research areas, the figure lists and gentle motion; that design was approved on 15 October 2026 and is recorded on the issue. |

Shown in the images but not built yet:

- **Header:** the search box arrives with Discover (RM-050, #29), and the notifications bell with RM-072 (#37). The Submissions, Discover and Collaboration navigation items, and counts such as "Proposals 3", arrive with their screens.
- **Dashboard:** the deadline banner and recent activity have no API yet. The research works panel shows the active role's counts as summary pills (RM-025). The stage tracker and activity timeline are built as `StageTracker` and `Timeline`, and used on the ResearchWork page (RM-024).
- **Proposal workflow:** the proposal's progress tracker, changes since the reviewed revision and collapsed unchanged fields are not built yet. Statuses, the coordinator's feedback and "Resubmit for review" are built (RM-021, RM-023).
- **Evidence:** the editor's Edit, History and Evidence tabs are built as a detail page (Current revision, Full history and Evidence tabs) with a separate edit page. The related-work check panel sits beside the revision trail (RM-022).
- **Keywords:** the images show keyword chips; the built form uses one comma-separated field.
- **Review queue:** the proposal reviewer column, "Assign reviewer" and the preview panel beside the list are not built: V1 policy has the coordinator decide proposals, and reviewer assignment for submissions comes with RM-041. The Decided tab lists all decided proposals rather than "this term". Each queued proposal opens on its own read-only page instead of the preview panel. The Related work column shows the check's state; "Ready" replaces the image's "4 related" until an evaluated threshold exists.
- **Collaboration:** the request panel shows the other person's name without their study level or department, which the API does not expose. Its closing line says the decision is recorded and shown to the other person; it does not promise a notification until RM-072 (#37) delivers them. Recognition is recorded through the API only; its management screen and the ResearchWork Recognition tab need an approved design.
- **Sign-in:** the Help link and the footer links (accessibility statement, privacy notice, service status) wait for those pages to exist.
- **Public homepage:** the line above the heading ("ICT University · Yaoundé") and the example searches under the search box are sample content and are not built. The heading uses the institution's name. The figures, records, areas and faculties are sample data.

## Components

| Component | File | Use |
| --- | --- | --- |
| `Button` | `ui/Button.tsx` | `primary` for the main action on a page, `secondary` for the others, `ghost` for low-emphasis actions in rows, `danger` for access-removing actions, `advisory` only for actions inside advisory evidence, such as "Run again". `asChild` styles a router `Link`. |
| `Badge`, `StatusBadge` | `ui/Badge.tsx` | Workflow status with its label (`status.ts` maps API values). Use `Badge` tones for other states, such as Active and Inactive. |
| `Field`, `SelectInput`, `PasswordInput` | `ui/Field.tsx` | Label, hint, control and inline error, wired with `aria-describedby` and `aria-invalid`. `PasswordInput` has a Show/Hide toggle. |
| `ErrorSummary` | `ui/ErrorSummary.tsx` | Lists every problem after a failed submit, linked to its field. It takes focus each time `focusKey` changes. |
| `SegmentedControl` | `ui/SegmentedControl.tsx` | One choice from a short set, such as a list filter (Radix Toggle Group; arrow keys move between options). |
| `Tabs` | `ui/Tabs.tsx` | Views of one object, such as a proposal's current revision and its full history (Radix Tabs). |
| Row lists | `.rows` in `ui.css` | A table on desktop and cards on phones. Feature stylesheets set `--rows-columns`. The visual header row is `aria-hidden`, so each row must read on its own. |
| `EmptyState` | `ui/States.tsx` | Explains why a view is empty and offers the next action. |
| `Skeleton` | `ui/States.tsx` | Loading placeholders shaped like the content; screen readers hear the label once. |
| `ProblemNotice` | `ui/States.tsx` | A failure: what happened, an optional retry, and "Reference: …" with the request ID. |
| `Notice` | `ui/States.tsx` | Success, warning or information that is not a failure. |
| `AdvisoryPanel` | `ui/AdvisoryPanel.tsx` | Rule 5, for every automated finding. Before a result exists (not run, running, couldn't run) pass `provenance` instead of `ranOnRevision`; `outOfDate` gives a reason other than a newer revision, such as a changed model. Evidence that isn't about a proposal passes its own `disclaimer`, such as a metadata suggestion's. |
| `SimilarityBar` | `ui/SimilarityBar.tsx` | A similarity from 0 to 1 as a bar and its value, with no thresholds. |
| Advisory pill and tag | `.advisory-pill` and `.advisory-tag` in `ui.css` | The state of an advisory check in a list (`--none`, `--stale`, `--failed` variants), and the dashed "Advisory" tag beside a tab label. |
| Decision panel | `features/reviews/DecisionPanel.tsx` | The coordinator's decision: a `SegmentedControl` for the outcome, a rationale `Field` with a character count, `ErrorSummary`, and a warning `Notice` for final outcomes. Afterwards it shows the recorded decision as a solid record. |
| Revision feedback | `.feedback` in `features/proposals/proposals.css` | A coordinator's revision request as the researcher sees it: who and when in the revision colour, then their words, as in the approved editor screen. |
| Facts list | `.facts` in `ui.css` | Label and value pairs in a solid panel, such as "About this check". |
| Related-work check and report | `features/evidence/` | `CheckPanel` shows a check's state and next action; the report lists match cards (dashed, ranked, with topic, method, technology and context evidence and an excerpt) beside "About this check", "How to read it" and "Earlier runs". |
| `RevisionTrail` | `ui/RevisionTrail.tsx` | Saved revisions, newest first, with visibility and links; can show unsaved edits. |
| `StageTracker` | `ui/StageTracker.tsx` | Ordered stages with the current one marked, as in the approved dashboard: dots and labels on wide screens, one bar per stage and "Stage n of m" on phones. States are done, current, upcoming and skipped; skipped stages read "Not needed". |
| `Timeline` | `ui/Timeline.tsx` | Dated events joined by a line, newest first, as in the dashboard's "Recent activity": a title, a muted line naming who and when, and an optional quote. Dot tones are accent, neutral (the start) and attention. |
| `SummaryPill` | `ui/SummaryPill.tsx` | A count that opens the records behind it, as in the review queue's summary. `info`, `attention` and `warning` tones for counts that ask for action; `neutral` otherwise. The count is always the total of the list it opens. |
| People panel | `features/research_works/TeamPanel.tsx` | A ResearchWork's current team and earlier members with their periods. For the coordinator, assign, replace and end controls, each opening an inline form with a searchable list of eligible people and, when something ends, a reason `Field`. |
| Research portfolio | `features/research_works/ResearchPortfolioPage.tsx` | The active role's views of ResearchWorks, laid out like the review queue: `SegmentedControl` tabs with counts, the research filter bar, then a row list. The view and filters are in the URL, so counts elsewhere link straight to them. |
| Research filter bar | `features/semesters/ResearchFilterBar.tsx`, `.filter-bar` in `ui.css` | RM-105, approved on #122. A `sunken` bar above a staff list: a Research type `SegmentedControl` (All, BSc, Master's, Faculty research) and a Semester `SelectInput` (All semesters, each semester as "Fall 2026 · 2026-27" newest first, No semester), each with a small muted label, and the list's count at the end. It stacks on phones. The choice is in the URL (`type`, `semester`). When the filter matches nothing, the `EmptyState` offers "Show every research type and semester". Used on the portfolio, the proposal review queue, research reviews and publication requests; coverage keeps its own filter panel with a Semester select. |
| Meta chips | `.chip--meta` in `ui.css` | RM-105. A row's research type and semester beside its owner or department: a small bordered, muted `chip`, quieter than a status `Badge`. `ResearchChips` renders both. |
| By research type | `features/research_works/ResearchTypeSummary.tsx`, `.type-cards` in `shell.css` | RM-105, on the staff dashboard's main column above "Your workspace". A section head with a Semester `SelectInput` (the current semester by default), then one bordered card per research type (BSc projects, Master's theses, Faculty research) in three columns, one column below 1100px. Each card lists the role's views with their counts for that type; each count links to the filtered portfolio and equals its total. |
| Deliverables | `features/submissions/DeliverablesSection.tsx` | A ResearchWork's required submissions as a `.checklist`: each requirement with its state in words (naming the exact version submitted, or "no file attached" for work submitted before files), missing and corrections-requested items marked, and a "Next deliverable" badge. Under each requirement: its Version list and, for participants while it is open, an "Upload file" button that opens the upload form inline, like "Add output". A closing line states who can see unsubmitted and submitted versions. |
| File field | `.file-input` in `ui.css`, inside `Field` | A native file input, so every platform keeps its own picker and announces the chosen file. The hint names the accepted types and the size limit. Checked before anything is sent; errors go to `ErrorSummary` and the field. While sending, the submit button reads "Uploading…" and a status line names the file. No drag-and-drop and no progress bar (approved on issue #23). |
| Version list | `features/submissions/VersionList.tsx` | Immutable file versions, newest first, in the style of `RevisionTrail`: a mono `v2` chip (solid once submitted), the filename, a state `Badge` (Scanning, Scan unavailable, Ready, Rejected) and a Submitted badge, then size, uploader, time and a shortened mono SHA-256 with the full value on hover. Scanning, Scan unavailable and Rejected explain themselves in a line below. Only clean versions the viewer may see get a Download link; a clean PDF also gets a View link before it, which opens the file in a new tab (RM-103). On the research review page, the Exact submitted file panel's head button is View for a PDF (Download then sits beside the file name as a `link-quiet` link) and Download otherwise. While any version is scanning, the list refreshes every 5 seconds (approved on issue #23). |
| Document metadata | `features/metadata_validation/MetadataSection.tsx` | The registered title as a fact, then per submission: its validated title, abstract and keywords as solid `.facts` (with validator, time and revision), each pending suggestion in an `AdvisoryPanel` (its version in mono, page and characters, how it was found, and the extracted text shown only as text), and decided or replaced suggestions as a list with status badges. Validators open a decision form inside the panel, laid out like the Decision panel: a `SegmentedControl` (Accept, Correct, Reject; no Accept when nothing was found), a corrected-value `Field`, a rationale `Field` with a character count, and `ErrorSummary` (RM-033). |
| Research classification | `features/research_works/ClassificationSection.tsx` | RM-096, after Document metadata and following its pattern. One `panel` each for Research areas and Technologies: the verified terms as `.facts`, then a row list with each entry's name, a status `Badge` (Awaiting verification, Verified, Rejected; plus Inactive term), the proposer and the decider with time and note. The work's assigned supervisor opens the decision form inside a research-area row (RM-101; technologies are verified when proposed, so they show no decider and offer no actions): a `SegmentedControl` (Verify, Reject), a note `Field` with a character count, and `ErrorSummary`; decided entries offer Reconsider. While no supervisor is assigned, a `muted` line under the research areas says their proposals wait. Researchers withdraw undecided research areas with a `ghost` button and propose with a `SelectInput` of active terms not yet on the work. Current, cited AI area suggestions appear as `advisory` "Use suggestion" buttons that only fill in the choice (RM-081). |
| Similarity evidence | `features/similarity/ParaphraseReport.tsx` | RM-106, approved on #111, inside the Similarity `AdvisoryPanel`. A `sunken` coverage summary: the share of compared text that matches projects the viewer can see, a bar split into Verbatim and Paraphrase, and a legend with the passages compared and the source count. Then one row per source project (a native `details`, the first open): title, strongest label badge, coverage, pairs shown and research type. Each pair shows its label, a translation `chip` when the languages differ, one `SimilarityBar` for the score behind the label, both passages side by side (shared words marked with `--color-accent-soft` in Verbatim pairs only) with page links, and any AI explanation in the dashed advisory style. "About this analysis" lists the corpus, exclusions, models and thresholds. Earlier chunk reports stay under "Earlier runs" with an "Earlier method" badge. |
| Compliance evidence | `features/compliance/CompliancePanel.tsx` | Under each clean version in the Version list, one `AdvisoryPanel` per check, newest first: a status `Badge` (Queued, Checking, Checked, Check failed, No standard applies; "Checked" stays neutral), the time the standard was selected for, then each rule in configured order with an outcome `Badge` (Pass, Fail, Not evaluated), its severity, and `.facts` for Expected, Found and, for a matched section, Where. Rules that rely on extracted structure say it is unverified. The disclaimer says it gives no grade and makes no academic decision. Participants get "Run pre-submission check" on unsubmitted versions and "Retry check" on a retryable failure (RM-040). |
| AI assistance | `features/ai_assistance/` | Under each clean version in the Version list, beside Compliance evidence: once the version's text is ready, `ghost` actions (Summarise, Suggest metadata, Suggest research areas, Summarise changes since the earlier version) and a line stating who sees the result, then one `AdvisoryPanel` per report, newest first. Each has a status `Badge` (Queued, Ready, Couldn't run, No changes; "Ready" stays neutral), the requester, each suggestion with a "Cited" or "Unsupported" `Badge` and its cited excerpts as quotes with version, page and characters, and a `Disclosure` with the model, instructions, policy, passages read and recorded limitations. Out-of-date reports use the panel's `outOfDate` line. When assistance is off, one muted line says so and that manual validation still works. In the metadata decision form, an `advisory` "Use AI suggestion" button copies a cited, current suggestion into Correct; the person still saves. On Discover, each related work has "Explain relationship", private to the person who asked (RM-081). |
| Published literature | `features/literature/PublishedLiterature.tsx` | RM-115, approved on #128. On the owner's Evidence tab, below the related-work check, one `AdvisoryPanel` titled "Published literature" with its own disclaimer (from OpenAlex, not ResearchMAP records, never approves or rejects). Before a search it says what leaves ("Sends this revision's title and keywords to OpenAlex. Nothing else leaves ResearchMAP.", with the `send` icon) and offers an `advisory` "Find published literature" button. Results show an "External · OpenAlex" chip and the exact query, then a bordered ordered list: mono rank, the title linking out in a new tab with the `external` icon, the first three authors and "et al.", and a meta line with year, venue, tabular citation count and an "Open access" link styled with the success tokens. States: not run, searching, couldn't run (with reference and "Try again"), daily limit (no action), no results, out of date via `outOfDate` with "Search again with rN", and turned off (one muted line). The aside adds "About this search": source and adapter version, what was sent, when, how many results of how many, and the 7-day reuse. |
| User guide and help assistant | `features/public_portal/ReadingPages.tsx`, `GuideMarkdown.tsx`, `features/help/HelpAsk.tsx` | RM-118, approved on #137. `/docs` renders the guide from `GET /api/v1/guide` in the reading layout; `GuideMarkdown` turns its small Markdown subset (paragraphs, numbered and bullet lists, `> ` callouts as `reading__callout`, **bold**, *italic*, `code`) into elements, never HTML. Between the heading and the first section, an `AdvisoryPanel` titled "Ask about ResearchMAP" (provenance "Uses this guide", disclaimer "The guide below is the reference…"): the standard form (React Hook Form and Zod): an `ErrorSummary` ("Nothing was sent."), an "Ask about using ResearchMAP" `Field` with an example as its hint, and `form-actions` with an `advisory` "Ask" button; server field errors appear on the field. "Looking in the guide…" while it works, then up to five answers newest first, each a bordered card with the question in semibold, the answer through `GuideMarkdown`, and "From the guide:" section links. A `send`-icon line says what leaves. States: signed out ("Sign in to ask"), turned off (one muted line), not covered (with the university contact), about your account, hourly limit and unavailable (both `advisory__stale` with a reason and what to do). |
| Ask this thesis | `features/thesis_questions/AskThesis.tsx` | RM-119, approved on #138. On a review case, between "Exact submitted file" and the evidence grid, at full width: an `AdvisoryPanel` titled "Ask this thesis" (provenance "Version N", disclaimer "Answers point to passages to check. They never grade, approve or reject; the decision is yours."). A lock line "Only you see your questions"; four starter chips (pill buttons, advisory colour on hover) that ask at once; the standard form (React Hook Form and Zod): an `ErrorSummary` ("Nothing was sent."), a "Ask this version" `Field` with an example as its hint, and `form-actions` with an `advisory` "Ask" button ("Asking…" while sending); server field errors appear on the field. Questions newest first, each a bordered card: the question in semibold with its time, then "Reading the matching pages…" while queued (polled every 3 seconds), or the statements with mono citation chips `[n]` linking to their passage, an attention `Badge` "Unsupported" on a statement without one, a "k of m statements cited" `Badge`, and the cited passages as a hairline-topped list: `[n]`, the excerpt in italics, "page N" and "Open page N" into the PDF viewer in a new tab. States: not found, declined ("Judging it is your decision, recorded in the review form."), unavailable, out of date (`advisory__stale`, naming both versions), hourly limit (`advisory__stale`), turned off (one muted line). A `send`-icon line says what leaves. |
| Historical import | `features/imports/` | For research administrators and the department's approvers (RM-082): a list of batches as a row list with a state `Badge`, and for research administrators a "Stage a batch" form (`SelectInput` department, name `Field`, manifest file field that confirms the record count, server manifest errors in `ErrorSummary`). A batch page has `PageHeader`, a `StageTracker` (Staged, Validated, Approved, Committed), a solid dry-run `.facts` panel, a Next step panel (Validate, Commit with a warning `Notice`, Mark superseded), the Decision panel pattern for the approver, and one solid panel per record with status and file `Badge`s, `.facts` for people, areas and file, and a `.checklist` of blocking problems. Each problem carries its fix inline: an account search with Map buttons, an area `SelectInput`, or a rationale form for "Not a duplicate" and "Exclude record". Committed records show processing, search and graph progress badges and a link to the imported work. |
| Public homepage | `features/public_portal/HomePage.tsx` | RM-097, at `/` for everyone; the workspace dashboard is at `/workspace`. Its own header: the institution slot (`Brand`, home `/`), "Browse research" (hidden on phones) and a `primary` *Sign in*, or *Go to your workspace* when signed in. Then a sunken hero band (the institution's heading in `--text-display`, the changing research areas, the introduction, and a 52px search box that opens the public search), with the hero photo slideshow in its right half when photos are configured; key figures as one row split by hairlines, only from 10 published works: "published works" links to Browse research, and research areas and faculties open their figure lists; "Recently published" as six result cards in a grid (three, two, then one column), summaries cut to three lines; a "For students and staff" panel, with its photo when one is configured; the visibility statement; and the public footer. Count rows are 44px links with the number on the right, read as "74 published works". The "Explore by research area" and "Explore by faculty and department" sections were removed on 15 October 2026 (owner, #127): the figure lists give the same links, and below 10 published works the Browse research page filters by area and faculty. |
| Spreadsheet staging | `features/imports/SpreadsheetStageForm.tsx` | RM-095. In "Stage a batch", a `SegmentedControl` (Spreadsheet, Manifest (JSON)); Spreadsheet is the default. A link downloads the CSV template; `SelectInput` department, batch name `Field`, spreadsheet and multiple record-file fields. Row problems go to `ErrorSummary` as "Row N: …"; a status line reports checking, staging and "Uploading n of m files…". |
| Reference data | `features/reference_data/ReferenceDataPage.tsx` | RM-095. For Research Administrators: `PageHeader`, then `Tabs` (Organization, Research areas, Technologies). Organization is one panel per faculty with its departments as a row list, then "Add a faculty" and academic periods. Under each academic period, its semesters are a nested row list (name, mono dates, status `Badge`, and an Edit disclosure with the dates form and Deactivate or Reactivate), then "Add a semester" offering only the terms the year doesn't have yet (RM-105). Terms are a row list with name, mono code, "Used by N works" and a status `Badge`. Every entry has the inline-form disclosure pattern for Rename and a Deactivate (`danger`) or Reactivate button; adding uses the same inline forms. |
| Faculty standards | `features/standards/StandardsPage.tsx` | For a Faculty Administrator: one solid panel per exact scope (research type and mono requirement code) listing its versions newest first, each with a standing `Badge` (Draft, Validated, Scheduled, In force, Replaced), its activation time, rationale and rules. A draft opens an inline rules editor: each rule a bordered group with a `SelectInput` for the check and severity, a title and a parameter `Field`, in reporting order, with `ErrorSummary`. A required section also has an optional "Other titles" `Field`. A range check (PDF pages, abstract words, keywords, main-text words; RM-107) has no severity: a `muted` line says what it counts and that below the minimum is an error and above the maximum a warning, then optional Minimum and Maximum `Field`s side by side. Validating asks for confirmation because it freezes the version. Activation takes a UTC time and a rationale with a character count (RM-040). |
| Outputs | `features/submissions/OutputsSection.tsx` | A ResearchWork's outputs as a list, with an inline "Add output" form for participants: a type `SelectInput` limited to the allowed types, a title and an optional description with a character count. It states that outputs are internal. |
| Next step panel | `features/research_works/NextStepPanel.tsx` | A ResearchWork's current stage, who acts next and the viewer's actions, laid out like the Decision panel: a `SegmentedControl` when there is more than one action, a comment `Field` with a character count, and `ErrorSummary`. A submission action names the exact version it will submit; until a clean version exists it says why and stays disabled. |
| Public portal | `features/public_portal/PublicPortalPages.tsx` | Anonymous pages under `/public`: a light header (`Brand` and two links) instead of the workspace shell, a search `Field` with a research-area `SelectInput`, result cards, and a record page with Summary and Full text panels beside a Details panel. Every page states that only approved research appears. Unknown, embargoed and withdrawn records show the same "isn't publicly available" state. Embargo release times are shown in UTC, because the embargo was approved in UTC. |
| Withdrawal | `features/publication/PublicationWithdrawalForm.tsx` | In the Public record panel of an approved request, for the Faculty Administrator / Dean: a rationale `Field` with a character count, `ErrorSummary`, a warning `Notice` that it takes effect at once, and a `danger` button. Afterwards the panel shows the recorded withdrawal (RM-071). |
| `PageHeader` | `ui/PageHeader.tsx` | Breadcrumb, title, description, status line and actions. |
| Checklist | `.checklist` in `ui.css` | Recorded or required items, each with a check or missing mark and a word saying which, for example the completeness check before submitting. |
| List toolbar | `.list-toolbar` and `.search-input` in `ui.css` | A filter or count on the left and a labelled search box on the right, above a row list. |
| `Disclosure` | `ui/Disclosure.tsx` | Supporting information that is open on wide screens and collapsed on phones. |
| `RoleSwitcher` | `features/identity/RoleSwitcher.tsx` | Active role, as a native select so phones get the platform picker. |
| University-email sign-in | `features/identity/EmailCodeSignIn.tsx` | RM-094. On the sign-in card, a `SegmentedControl` (University email, Password) when the API reports it on; University email is the default. One form takes the university email and the personal code, with the allowed domain in the email hint and a `ghost` "Email me a code" action that shows a success `Notice` ("Check your email"). A first sign-in turns the card into a welcome step: a department `SelectInput` grouped by faculty, an "I am a" `SelectInput` and "Create my account", with `ErrorSummary`. Password sign-in is the existing form. |
| Account administration | `features/identity/AccountForms.tsx` | RM-094. Each user row on the Users screen shows the sign-in method in words and a warning `Badge` while locked, with an Unlock button. Disclosures beside "Grant a role" use the same inline-form pattern: "Researcher profile" (department, researcher type, institutional identifier, ORCID, visibility) and, for password accounts only, "Reset password". |
| Agent consent | `features/agents/ConnectAgentPage.tsx` | RM-098, at `/connect-agent`, outside the shell like sign-in: the sign-in card with "Connect an agent", `.facts` for the agent's name, the address it returns to (mono) and when the request expires, a role `SelectInput`, a `SegmentedControl` (Read and write, Read only) when the agent asked to write, the owner's responsibility wording in a warning `Notice`, and `primary` Allow beside Deny. The request comes from the URL fragment; signing in returns to it. |
| Connected agents | `features/agents/ConnectedAgentsPage.tsx` | RM-098, from the account menu when agent access is on. `PageHeader`, the responsibility wording in an info `Notice`, then two `.section`s of row lists: "Waiting for you" (each prepared decision with its agent and role, prepared and expiry times, and a `primary` Review link) and "Connections" (agent and return address, role and access, activity times, a status `Badge`, and a `danger` Disconnect that opens the inline confirmation group pattern). Each list has its own empty state. |
| Password reset | `features/identity/PasswordResetPages.tsx` | RM-104, at `/forgot-password` and `/reset-password`, outside the shell like sign-in, on the sign-in card. "Forgot password?" on the Password form appears only when the API reports reset on; otherwise the note to ask an administrator stays. The first page has an Email `Field` and a `primary` "Email me a reset link"; afterwards a success `Notice` gives the same answer for every address. The second has New password and Confirm new password (`PasswordInput`) with `ErrorSummary`, then a success `Notice` with a Sign in button. A missing, used or expired link shows a warning `Notice` with "Ask for a new link". |
| Governance audit | `features/audit/AuditPage.tsx` | For institution administrators (RM-102). `PageHeader` whose description says which records the role sees; a search `panel` with Action, Actor role (`SelectInput`, "Any role" first) and Actor name `Field`s, `ErrorSummary`, and Search audit beside Clear; then a row list of records with action and target, actor and role (a "Via agent" `Badge` where it applies), exact time, a result `Badge` and the correlation ID. |
| Agent request | `features/agents/AgentActionPage.tsx` | RM-098, at the link an agent gives for a decision it prepared. `PageHeader` with the decision as title and a status `Badge`; a solid panel of `.facts` (agent, "You, name, as role", a link to the record it concerns where one exists, the mono request, times) and its values; a warning `Notice` ("Check it before you confirm") with `primary` Confirm beside Decline. While a confirmed decision runs, an info `Notice` says so with a Check again button. If the server stopped mid-run, a warning `Notice` explains and offers only `primary` Confirm again; when it can no longer be finished, an Interrupted `Badge` and `Notice` say to check the record. Afterwards a `Notice` states the outcome, quoting the API's reason when it didn't go through. The audit search marks records an agent caused with a "Via agent" `Badge`. |
| `Brand` | `ui/Brand.tsx` | Institution slot and product name. |
| App shell | `app/AppShell.tsx` | Two-row header on desktop: the institution slot, role switcher and account menu, then role-aware navigation. On phones: one top bar whose menu (Radix Dialog) holds the navigation and role switcher. Includes the skip link and landmarks. The account menu holds "Appearance" (System, Light, Dark) as radio items, each with a small ring that fills with the accent when chosen (RM-109). |
| Public footer | `features/public_portal/PublicFooter.tsx` | RM-116, approved on #130. On the homepage and every public page: a surface band with a top border and three columns, stacked below 900px. The columns are `Brand` with a muted line about the site; "Contact" with the address lines, a `tel:` phone link and a `mailto:` email; and "ResearchMAP" with Docs, Privacy and Terms (and Accessibility when set). Column titles are small muted uppercase labels. A hairline strip below reads "© *year* ResearchMAP" (the year from today's date) and "Run by *institution*". Contacts appear only when set. |
| Reading pages | `features/public_portal/ReadingPages.tsx` | RM-116, approved on #130, at `/docs`, `/privacy` and `/terms` inside the public layout. A 15rem sticky menu of the page's sections (links with a 2px left rule that turns accent on hover) beside a 68ch article: a `--text-3xl` title, a muted lead or "Last updated" line, then one section per menu entry with `--text-xl` headings and writing line height. Code sits in sunken blocks; key statements sit in an accent-soft callout with a 3px accent rule. Below 900px the menu sits above the text. The privacy notice and terms are the owner-approved texts. They quote the institution's name and contacts from the settings and name Cameroon's Law No. 2024/017 of 23 December 2024 on personal data protection. |
| `AppearanceMenu` | `ui/AppearanceMenu.tsx` | RM-114, approved on #127; replaces RM-109's select. The public headers' appearance button: a 40px round, bordered, icon-only button (44px on phones) showing the `appearance` icon, a ring with its left half filled. Its name says the current choice ("Appearance: System"). It opens the account menu's Appearance group: System, Light and Dark as radio items. Public pages only; signed-in users choose in the account menu. |
| Hero slideshow | `features/public_portal/HeroSlideshow.tsx` | RM-114, approved on #127. The homepage hero's photos fill its right half and fade into the band (a mask from transparent to opaque over the first fifth). The first photo fills the half; the others are framed at their own size, with a 5px surface border and a slight tilt, over a blurred, darkened copy of themselves, so small photos never blur. Photos cross-fade every 5 seconds. The slideshow pauses while the pointer is over it, and round dots (24px targets, "Photo 2 of 4") choose a photo and stop it. Only the current photo is announced. In dark mode the photos are dimmed. Below 900px it becomes a 220px banner above the heading. With reduced motion it stays on the first photo. |
| Changing research areas | `features/public_portal/ChangingAreas.tsx` | RM-114, approved on #127. Under the homepage heading, "Theses, projects and faculty research on *area*", the area in accent italics with a 2px accent underline, cycling every 2.6 seconds through the published areas of every faculty, busiest first. The words are the pause control, with no separate button: a button named "Pause the changing research areas". It stops while hovered, and a click or Enter stops it until the next one (a dashed underline shows it is stopped). Screen readers hear one fixed sentence ("… in 14 research areas"). With reduced motion, or a single area, the words are still text. |
| Figure lists | `features/public_portal/KeyFigures.tsx` | RM-114, approved on #127. A key figure that lists what it counts: the figure is a button whose list (count rows, each opening the search filtered to it, then "Browse all research") opens below it in a surface panel with an overlay shadow. It opens on hover and stays open while the pointer moves into it. A click, tap or Enter opens and pins it, and Escape or a click elsewhere closes it (WCAG 1.4.13). Hover fills the figure with the sunken tone, and the chevron turns when open. A figure that is a link (published works) shows an arrow that moves on hover. Figures count up once as they scroll into view; the value is always in the page for screen readers. |

The header leaves room for search and notifications, but they are not shown until their features exist (Discover and Notifications). Controls that do nothing are not rendered.

## States for data views

Every data view has four distinct states, each covered by a test:

- **Loading:** `Skeleton` in the shape of the content.
- **Empty:** `EmptyState`, which explains whether nothing exists yet or nothing matches the filter.
- **Error:** `ProblemNotice`, with the server's message, a retry when it can help, and the request reference.
- **Success:** the content.

The API answers 404 for records the caller may not see, and the UI shows the same "not found" state as for missing records, so it never confirms that a record exists.

## Forms

Forms use React Hook Form with Zod through `zodResolver`.

- Client rules mirror the API's rules for fast feedback. The API stays authoritative.
- Set `noValidate` on the form and `shouldFocusError: false` in `useForm`. `ErrorSummary` manages focus instead of the first invalid field.
- On an invalid submit, increment the summary's `focusKey`. Each problem appears in the summary and beside its field.
- For server validation (`validation_failed` with `field_errors`), call `applyServerErrors` from `ui/forms.ts`. It sets field errors (mapping API field names through `server`) and reports whether it found any. Show `formLevelError(error)` in a `ProblemNotice`, so validation failures are not shown twice.

## Accessibility

The target is WCAG 2.2 AA.

- **Contrast:** 4.5:1 for text and 3:1 for input borders and focus indicators. `design.test.ts` checks every pairing, including the derived accent tones.
- **Focus:** every interactive element shows a 2px accent outline on keyboard focus. Inputs show a border plus a soft ring, and menu items show an inset outline.
- **Keyboard:** everything is reachable with Tab. Radix primitives supply arrow-key movement in menus, tabs and segmented controls, and Escape closes dialogs and menus.
- **Structure:** a skip link comes first. The page has a banner, workspace navigation and main landmarks, and each page has one `h1`.
- **Names:** visible labels are part of accessible names. Hidden context goes in `.visually-hidden`, with the separating space outside the hidden span (`Revoke{" "}<span className="visually-hidden">…</span>`).
- **Motion:** skeletons pulse, and `prefers-reduced-motion` turns that off.
- **Automated checks:** `a11y.test.tsx` runs axe on every restyled screen and fails on serious or critical violations. jsdom cannot compute colours, so axe's colour-contrast rule is off there; the token tests cover it.

## Institution branding

Set these at build time. The frontend image accepts them as build arguments.

| Variable | Effect |
| --- | --- |
| `VITE_INSTITUTION_NAME` | Shown beside the product name, and used as the logo's text alternative |
| `VITE_INSTITUTION_LOGO_URL` | Logo image shown in the header slot, for example `/institution/logo.svg` placed in `frontend/public/institution/` |
| `VITE_INSTITUTION_ACCENT` | Hex accent colour. The hover and selected tones derive from it. |
| `VITE_PUBLIC_INTRODUCTION` | The public homepage's introduction (RM-097). Without it, a default line describes published research. |
| `VITE_PUBLIC_CONTACT_EMAIL` | The contact address in the homepage footer, shown only when set. |
| `VITE_PUBLIC_CONTACT_PHONE`, `VITE_PUBLIC_CONTACT_ADDRESS` | The footer's phone and address (RM-116). Address lines are separated by a vertical bar (`|`). Each is shown only when set, and the privacy notice quotes the address. |
| `VITE_PUBLIC_PRIVACY_URL`, `VITE_PUBLIC_ACCESSIBILITY_URL` | Optional. A privacy URL points the footer's Privacy link to an external notice instead of ResearchMAP's own `/privacy`. An accessibility URL adds an Accessibility link. |
| `VITE_PUBLIC_HERO_PHOTOS` | The homepage hero's photos (RM-114): a JSON list of `{"src", "alt"}`, each a path on the site or an https address with a description. The first fills the right half; the others follow it in the slideshow. Unusable entries are left out with a console warning. Without photos the hero stays plain. |
| `VITE_PUBLIC_INSIDE_PHOTO` | A photo beside "For students and staff": one JSON `{"src", "alt"}`. |

The ICT University's logo and photos ship in `frontend/public/institution/ict/`; `.env.example` has the lines that brand a build with them. Compose passes all of these settings to the frontend build.

A logo is drawn on `--color-logo-plate`: transparent in light, a light plate in dark, so a logo with a white background still looks intended in dark mode.

The accent sets `--color-accent-base`. It is applied only if, in both themes, the button text on it, and it on every surface and on its own soft tone, reach 4.5:1; the dark theme checks the accent mixed halfway to white. Otherwise the default teal stays and the console explains why. No component changes are needed.

## Dark theme

RM-109, approved on #122. People choose **System** (the default, following the device), **Light** or **Dark**: as radio items under "Appearance" in the account menu, and as the icon-only appearance button in the public headers (`ui/AppearanceMenu.tsx`, RM-114). The choice is remembered in this browser only (`localStorage`, key `researchmap.appearance`); System stores nothing.

- **Tokens:** `tokens.css` redefines the colour tokens under `:root[data-theme="dark"]` with `color-scheme: dark`: navy-charcoal neutrals, softened status colours, feedback tones that reuse the status colours, and a darker overlay and shadow. Type, space and shape are shared. Components never change and never style a theme directly.
- **Applying it:** an inline script in `index.html` sets `data-theme` to `light` or `dark` before the first paint, so there is no flash. `design/appearance.ts` (`startAppearance`, `useAppearance`) keeps it applied and follows the device while the choice is System.
- **Accent:** both themes derive from `--color-accent-base`. Light uses it as is; dark mixes it halfway to white, so an institution accent works in both.
- **Checks:** `design.test.ts` runs every text and control pairing in both themes, and fails if a literal light colour has no dark value. `a11y.test.tsx` also runs axe with the dark theme applied.

A new colour token needs a dark value, and both themes must pass the contrast checks.

## When the system has no answer

Nobody invents visual design for the workspace, whether a person or an agent. First decide whether the work is covered:

- **Covered, so build it:** combining existing components and patterns, new wording, new fields in an existing form, new rows or columns in an existing list, or a screen shaped like one of the reference screens.
- **Not covered, so stop:** a new component or layout pattern, a new interaction (for example drag and drop), a chart, graph or map, a new token or visual treatment, or any departure from the eight design rules.

When work is not covered:

1. Stop that part of the work. Parts that are covered can continue.
2. Describe the gap in the issue: what the screen needs, the closest existing pattern, and why it does not fit. Offer options where you can, such as a described layout or a sketch.
3. Ask the product owner for a design decision (`needs-human-decision`).
4. Once approved, extend this document and the shared components first, then build the screen.

Never fill a gap by copying another product's look, adding a UI library, or styling a one-off component.

## Adding a screen

Follow the `build-ui-screen` procedure in `.agents/skills/build-ui-screen/SKILL.md`. It applies this document step by step: start from the closest reference screen, use the shared components and tokens, cover every data state, test accessibility, check 1280px and 390px, and attach screenshots to the pull request.

## Dependencies

These were added in RM-026 and reviewed under `docs/development/dependency-policy.md`.

| Package | Version | License | Why |
| --- | --- | --- | --- |
| `radix-ui` | 1.6.7 | MIT | Accessible primitives (Dialog, Dropdown Menu, Tabs, Toggle Group, Slot), styled only with Ledger tokens. The umbrella package installs every primitive; only the ones used are bundled. |
| `react-hook-form` | 7.88.0 | MIT | Form state; no runtime dependencies |
| `zod` | 4.6.5 | MIT | Validation schemas; no runtime dependencies |
| `@hookform/resolvers` | 5.9.1 | MIT | Connects Zod to React Hook Form |
| `@fontsource/ibm-plex-sans`, `@fontsource/ibm-plex-mono` | 5.3.0 | OFL-1.1 (fonts) | Self-hosted IBM Plex |
| `axe-core` | 4.13.0 | MPL-2.0 | Accessibility checks in tests only; never shipped |

The production bundle is split into framework (92 kB gzipped), libraries (64 kB) and app code (19 kB) chunks.

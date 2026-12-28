# Safora --- Frontend Redesign & UX Implementation Brief

> **Purpose:** Give this document to Codex, Antigravity, or another
> coding agent working inside the existing Safora / SafeGuard
> repository. The goal is to transform the current frontend into a
> polished, trustworthy, modern safety product without breaking existing
> functionality.

------------------------------------------------------------------------

## 1. Your mission

Act as a senior product designer and frontend engineer.

Audit the existing repository, then redesign and implement a clean,
attractive, responsive frontend for **Safora**, a personal safety and
safer-navigation platform.

The result should feel like a real, production-quality product: calm,
confident, welcoming, easy to understand, and especially trustworthy. It
should not look like a generic admin dashboard, a template clone, or a
flashy AI landing page.

**Do not rebuild the application from scratch.** Preserve the existing
backend, APIs, routing logic, safety calculations, reports,
authentication, moderation, and working user flows. Improve the
interface around the existing architecture.

### Primary outcomes

1.  Make the main user experience visually polished and easy to use.
2.  Make the safety information understandable at a glance.
3.  Make the main actions obvious, especially route search, reporting an
    issue, and starting a safe journey.
4.  Add a clear, professional **Admin Portal** entry point without
    exposing admin-only functionality to ordinary users.
5.  Make the interface excellent on mobile as well as desktop.
6.  Keep accessibility, privacy, and truthful safety messaging central
    to the design.

------------------------------------------------------------------------

## 2. Start with a repository audit

Before editing files:

-   Inspect the project structure, package scripts, frontend framework,
    current routes, components, styling system, and design dependencies.
-   Read the existing frontend pages and components, especially:
    -   `frontend/src/App.jsx`
    -   `frontend/src/components/RouteCard.jsx`
    -   Existing map, report, navigation, and moderator/admin
        components.
-   Trace how the frontend currently calls the backend. Identify the
    actual API endpoints and data shapes.
-   Identify existing authentication and authorization. Do not assume
    that hiding an admin button is security.
-   Record which features currently work and which are incomplete.
-   Check the current app at desktop and mobile viewport sizes if
    browser tooling is available.

Create a short implementation plan before making broad changes. Reuse
existing components and dependencies wherever sensible.

**Important:** Do not replace working backend functionality with mock
data. Do not rename or remove API contracts just to make the redesign
easier.

------------------------------------------------------------------------

## 3. Product design direction

### Brand personality

Safora should communicate:

-   **Trust:** users should feel that the product takes their safety
    seriously.
-   **Clarity:** information should be understandable without technical
    knowledge.
-   **Calm confidence:** avoid fear-based visuals, alarming red
    everywhere, or exaggerated claims.
-   **Modern intelligence:** AI should feel useful and explainable, not
    decorative.
-   **Accessibility:** readable typography, strong contrast, large touch
    targets, and clear states.

### Visual direction

Use a refined, modern product aesthetic:

-   Light, warm-neutral or very subtle cool background.
-   Deep navy / charcoal for primary text.
-   One distinctive primary brand color (teal, emerald, or blue-green is
    a good direction).
-   Use red only for genuine danger, SOS, or destructive actions.
-   Use amber for caution and green for positive/low-risk states, while
    never relying on color alone.
-   Rounded cards and controls, but avoid excessive pill shapes.
-   Subtle borders and restrained shadows.
-   Consistent spacing and typography.
-   Simple line icons with consistent stroke weight.
-   Short, meaningful transitions; respect reduced-motion preferences.

Do not overuse gradients, glassmorphism, giant headings, animated
backgrounds, or decorative blobs. Avoid visual clutter.

### Design system

Create or standardize reusable design tokens for:

-   Brand and semantic colors.
-   Background, surface, border, and text colors.
-   Typography scale and font weights.
-   Spacing scale.
-   Border radii.
-   Shadows.
-   Focus rings.
-   Button sizes and variants.
-   Card styles.
-   Responsive breakpoints.

Use the styling approach already present in the repository unless there
is a strong reason to change it. Do not introduce a large UI library
without checking the current dependency setup.

------------------------------------------------------------------------

## 4. Main application layout

Build a consistent app shell with:

### Desktop navigation

A clean top navigation bar containing:

-   Safora logo / wordmark.
-   Home or Explore.
-   Safe Routes.
-   Community Reports.
-   About / How it works, if an equivalent page or section exists.
-   A clearly visible **Admin Portal** link or button.
-   User account / sign-in area if authentication already exists.

Keep the navigation compact and uncluttered. Use a clear active state
for the current page.

### Mobile navigation

-   Use a compact header with the Safora logo.
-   Put secondary navigation in a mobile menu or bottom navigation,
    depending on the existing app structure.
-   Keep the main safety actions reachable with one hand.
-   Ensure the map and route controls do not become cramped.
-   Do not let menus cover critical SOS or active-journey controls.

### Admin Portal button

Add a visible but visually secondary **Admin Portal** entry in the
desktop navigation. On mobile, include it in the navigation menu.

Suggested treatment:

-   Label: `Admin Portal`
-   Icon: a simple shield, lock, or layout-dashboard icon.
-   Style: outlined or subtle secondary button, not the main call to
    action.
-   Destination: use the actual existing moderator/admin route
    discovered in the repository. Do not invent a route.
-   If the project has no admin route, do not create a fake portal. Add
    a clearly marked placeholder only if the product owner explicitly
    wants one.

**Security requirements:**

-   The button is navigation only; it is not authorization.
-   Protect admin pages and admin APIs using the existing server-side
    authentication/authorization mechanism.
-   Never expose admin secrets, API keys, or `X-Admin-Key` values in
    frontend source code, local storage, or browser requests.
-   If the current moderator portal uses a separate secure access
    mechanism, preserve it and improve its UI without weakening it.
-   If a normal user opens an admin URL without permission, show a
    proper access-denied or sign-in state.
-   Do not show moderator-only controls to ordinary users.

------------------------------------------------------------------------

## 5. Home / route-planning experience

The home screen should quickly explain what Safora does and guide users
toward the main task.

### Suggested page structure

1.  **Header:** logo, navigation, Admin Portal, account action.
2.  **Hero section:**
    -   Headline such as: **"Move through your city with more
        confidence."**
    -   Supporting line explaining that Safora helps compare routes
        using contextual safety information.
    -   Primary action: `Find a Safer Route`
    -   Secondary action: `Report an Issue`
    -   Avoid claims such as "guaranteed safe" or "100% safe".
3.  **Route search panel:**
    -   Starting location.
    -   Destination.
    -   Search / compare routes button.
    -   Clear loading, validation, and error states.
4.  **Map and route results:**
    -   Give the map enough space.
    -   Make route alternatives easy to compare.
    -   Keep route details readable and usable on smaller screens.
5.  **How Safora helps:** concise explanation of the safety factors
    used.
6.  **Community contribution section:** explain how verified reports
    help improve local awareness.
7.  **Footer:** relevant links, privacy, contact/help, and product
    information that actually exists.

The hero must not push the route search too far down the page. Users
should be able to begin using the product quickly.

### Route search usability

-   Use clear labels, not placeholder-only fields.
-   Provide autocomplete only if a real supported location-search
    service already exists.
-   Make origin/destination swapping easy if supported.
-   Show a useful empty state before a route is searched.
-   Disable duplicate submissions while a request is running.
-   Display clear errors and retry actions.
-   Keep the map responsive and avoid layout shifts.

### Route result cards

Redesign the existing route cards rather than replacing their underlying
logic.

Each route card should make these details easy to scan, where the API
provides them:

-   Route name or type (fastest, safest, balanced).
-   Safety score.
-   Estimated walking time / distance.
-   Main safety observations.
-   Important weak or cautionary segments.
-   Why this route received its score.
-   Primary action such as `Choose this route` or `Start Safe Journey`,
    if that feature is implemented.

Use a clear visual hierarchy. Do not make users interpret a score
without context. Add a short explanation such as "Based on available
lighting, reports, emergency access, and infrastructure data" only if
those are the factors actually used by the backend.

Do not fabricate route ratings, incidents, lighting data, or safety
explanations.

------------------------------------------------------------------------

## 6. Safe Journey Guardian interface

If the Safe Journey Guardian feature is implemented, make it feel like a
coherent part of Safora.

### Starting a journey

Use a clean confirmation modal or page with:

-   Selected route summary.
-   Destination and estimated duration.
-   Trusted contact selection or entry, according to the implemented
    backend.
-   Clear explanation of what location data will be shared.
-   Explicit consent before tracking begins.
-   A clear `Start Safe Journey` action.

### Active journey screen

Prioritize the essentials:

-   Active journey status.
-   Map and latest location.
-   Destination and estimated arrival.
-   Current contextual risk state and explanation.
-   Check-in status and next check-in time, if implemented.
-   Trusted-contact sharing status.
-   Clear `Complete Journey` and `Stop Sharing` actions.
-   A prominent SOS control, visually distinct from ordinary actions.

Do not imply that browser GPS tracking continues reliably after the
browser is closed or suspended. Explain any real tracking limitations in
the UI.

### Risk presentation

Use calm, descriptive labels such as:

-   Lower concern
-   Use caution
-   Elevated concern

Use the exact risk levels returned by the backend if they already exist.
Explain the main contributing factors and the time of the latest
assessment. Never describe a risk estimate as a guarantee or certainty.

### SOS and alerts

-   Make SOS easy to locate but difficult to trigger accidentally.
-   Use a confirmation step where appropriate.
-   Clearly show whether an alert was actually sent, failed, or is still
    pending.
-   Never claim that police, emergency services, or a trusted contact
    were notified unless the backend confirms successful delivery.
-   A missed check-in is not proof that the user is in danger. Use
    careful, non-alarming language.

------------------------------------------------------------------------

## 7. Community reporting experience

Make reporting an issue straightforward and respectful.

### Report entry point

Use a prominent `Report an Issue` action in the main navigation or home
screen.

### Report form

Use a clean, step-by-step form where useful:

-   Incident category.
-   Location.
-   Description.
-   Time or date, if required by the existing API.
-   Optional supporting details, only where supported.
-   Submit action.

Requirements:

-   Explain what information is public and what is private.
-   Validate fields clearly.
-   Show upload progress if attachments are supported.
-   Prevent accidental duplicate submissions.
-   Show a success confirmation only after the server confirms the
    report was accepted.
-   Explain moderation / verification status accurately.

### Community report cards

Use clear status labels such as submitted, under review, verified, or
resolved only if those states exist in the backend. Include report age
and location context when available. Avoid exposing personal reporter
information.

------------------------------------------------------------------------

## 8. Admin Portal interface

Improve the existing moderator/admin portal as a separate, professional
workspace.

### Admin portal entry

-   Add the `Admin Portal` navigation button described above.
-   Use the actual route and existing access control.
-   Make it visually distinct from the public user experience without
    making the main navigation crowded.

### Admin dashboard

If the existing backend supports the data, organize the dashboard into:

-   Overview metrics.
-   Pending reports.
-   Reports requiring review.
-   Verified / resolved reports.
-   Recent moderation activity.
-   Search and filters.
-   Clear empty, loading, error, and permission-denied states.

### Moderation queue

Each report should show the information needed for a decision:

-   Category.
-   Description.
-   Location context.
-   Submission time.
-   Current status.
-   Classification suggestion and confidence, if provided.
-   Duplicate warning, if provided.
-   Available moderation actions.

Use explicit confirmation for destructive or irreversible actions. Show
a visible result after each moderation action.

### AI transparency for moderators

If the classifier or AI suggests a category:

-   Label it as an **AI suggestion**, not a final decision.
-   Show confidence only if the backend returns a meaningful confidence
    value.
-   Explain that a human moderator makes the final decision.
-   Never silently auto-approve or reject reports unless that is an
    explicitly implemented and approved product rule.

Do not invent dashboard metrics or moderation data. Use actual API
responses.

------------------------------------------------------------------------

## 9. AI experience and explainability

AI should improve the product experience, not appear as a decorative
badge.

Where AI-generated or model-assisted insights already exist:

-   Present the insight in plain language.
-   Separate observed data from model interpretation.
-   Show the factors that influenced a risk assessment when available.
-   Show timestamps / freshness for time-sensitive information.
-   Use fallback text if the AI service is unavailable.
-   Never let an LLM invent incidents, locations, emergency resources,
    or actions.
-   Never present a model output as verified ground truth.

Prefer structured backend responses and deterministic UI rendering. Do
not put API keys in the frontend.

------------------------------------------------------------------------

## 10. Interaction and component quality

Build reusable components where they improve consistency. Examples:

-   `AppHeader`
-   `MobileNavigation`
-   `PrimaryButton`
-   `SecondaryButton`
-   `SafetyScore`
-   `RiskBadge`
-   `RouteCard`
-   `ReportCard`
-   `ReportForm`
-   `EmptyState`
-   `LoadingState`
-   `ErrorState`
-   `ConfirmDialog`
-   `AdminDashboard`
-   `AdminReportRow`

Use the existing component structure when possible rather than creating
duplicate components.

### Button hierarchy

Use consistent button variants:

-   **Primary:** the most important action on a screen.
-   **Secondary:** useful alternative action.
-   **Tertiary / ghost:** low-emphasis navigation or utility action.
-   **Danger:** destructive or emergency-related action, with clear
    semantics.

Every button must have a real action. Do not add decorative controls
that do nothing.

### Feedback states

For every API-driven action, implement:

-   Loading state.
-   Disabled state while submitting.
-   Success state after confirmed success.
-   Error state with understandable wording.
-   Retry path when appropriate.

Use toast notifications sparingly. Important safety or permission
information should remain visible in the page, not disappear
immediately.

------------------------------------------------------------------------

## 11. Responsive design and accessibility

Test at minimum:

-   Small mobile: 360px wide.
-   Typical mobile: 390--430px wide.
-   Tablet: around 768px wide.
-   Laptop: 1366px wide.
-   Large desktop: 1440px and above.

Requirements:

-   No horizontal overflow.
-   Map controls remain usable.
-   Cards stack naturally on mobile.
-   Navigation works with keyboard and touch.
-   Inputs have visible labels.
-   All interactive elements have accessible names.
-   Visible keyboard focus.
-   Sufficient color contrast.
-   Do not use color as the only status indicator.
-   Use semantic HTML.
-   Respect `prefers-reduced-motion`.
-   Make touch targets comfortably large.

------------------------------------------------------------------------

## 12. Performance and engineering constraints

-   Preserve the existing React/Vite setup unless the audit shows a
    compelling reason to change it.
-   Avoid unnecessary dependencies.
-   Avoid loading large animation libraries for minor effects.
-   Keep map rendering and route updates efficient.
-   Avoid unnecessary full-page re-renders.
-   Use existing API services and state patterns where possible.
-   Handle API failures gracefully.
-   Do not put secrets in client-side environment variables.
-   Do not hardcode fake users, reports, routes, or safety scores.
-   Keep components readable and maintainable.
-   Do not remove existing tests or weaken assertions.

------------------------------------------------------------------------

## 13. Suggested implementation sequence

Work in small, reviewable stages:

### Phase 1 --- Audit and design foundation

-   Inspect the repository.
-   Identify current pages and working flows.
-   Establish design tokens, typography, spacing, colors, and shared
    components.
-   Confirm the existing admin route and its access-control mechanism.

### Phase 2 --- App shell and navigation

-   Implement responsive header and mobile navigation.
-   Add the Admin Portal entry point.
-   Preserve existing navigation and route behavior.

### Phase 3 --- Main user experience

-   Improve the home / route-planning page.
-   Improve route search and route cards.
-   Improve map layout and responsive behavior.
-   Add proper loading, empty, and error states.

### Phase 4 --- Reporting and journey experience

-   Improve community reporting UI.
-   Improve Safe Journey Guardian screens if the feature exists.
-   Preserve consent, sharing, and SOS semantics.

### Phase 5 --- Admin portal

-   Improve the existing moderator/admin dashboard and moderation queue.
-   Preserve server-side access control.
-   Add AI suggestion transparency where supported.

### Phase 6 --- QA and polish

-   Run frontend tests and build.
-   Fix console errors and broken routes.
-   Test responsive layouts.
-   Test keyboard navigation and accessibility basics.
-   Verify API integrations and permission boundaries.
-   Document changed files and any remaining limitations.

Do not try to redesign every screen in one giant change. Finish and
verify each phase before proceeding.

------------------------------------------------------------------------

## 14. Acceptance criteria

The work is complete only when:

-   [ ] Safora has a consistent, polished visual identity.
-   [ ] The home page clearly communicates the product and makes route
    search easy to find.
-   [ ] Route cards are readable and explain the available safety
    information.
-   [ ] The Admin Portal button is visible in desktop navigation and
    reachable on mobile.
-   [ ] The Admin Portal button links to the real existing
    admin/moderator route.
-   [ ] Admin access remains protected by server-side authorization.
-   [ ] Ordinary users cannot access moderator-only data or actions.
-   [ ] Community reporting remains functional.
-   [ ] Safe Journey Guardian remains functional if present.
-   [ ] All API-driven actions show honest loading, success, and error
    states.
-   [ ] No fake safety data or misleading emergency claims have been
    introduced.
-   [ ] The app works at mobile, tablet, and desktop widths.
-   [ ] No existing backend contract or working feature has been broken.
-   [ ] Frontend build and relevant tests pass.

------------------------------------------------------------------------

## 15. Final instructions to the coding agent

1.  **Audit first; do not start by replacing files.**
2.  Reuse the existing code, APIs, routes, and data models.
3.  Implement a complete, coherent frontend improvement---not just a
    landing-page mockup.
4.  The Admin Portal button must use the real existing route and
    preserve authorization.
5.  Do not create fake data to make the interface look populated.
6.  Do not claim the app guarantees safety or continuous background GPS
    tracking.
7.  Keep the design clean, attractive, responsive, accessible, and
    production-oriented.
8.  Run the project, build, and tests after changes.
9.  Fix errors introduced by your work.
10. At the end, report:
    -   What you changed.
    -   Which files you created or modified.
    -   Which existing features you preserved.
    -   How to run the frontend.
    -   Build/test results.
    -   Any missing backend support or remaining limitations.

**Design quality target:** Safora should look and feel like a credible
modern safety product that a real person would trust to use---not a
student project dashboard. Prioritize clarity and usability over visual
effects.

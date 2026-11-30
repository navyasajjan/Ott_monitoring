Act as a senior software architect, OTT streaming engineer, SDET, AI engineer, and enterprise UI/UX engineer.

We are evolving our existing OTT monitoring POC into a scalable, configuration-driven, multi-platform OTT monitoring and test automation product.

**Reference interface:** `docs/design/ott-monitor.html`

Thoroughly inspect the HTML prototype, its navigation, layouts, components, interactions, configuration workflows and data relationships. Use it as the design and functional reference for the implementation.

## 1. Understand the existing project

Before making any changes, thoroughly inspect:

- Existing codebase and architecture.
- PRD and application discovery guides.
- Python monitoring engine and Playwright implementation.
- Existing React dashboard and API endpoints.
- Existing test cases, detection logic and assertions.
- Authentication, session management and platform configurations.
- Fault injection and simulation capabilities.
- Execution results, evidence collection and reporting.
- Existing limitations, dependencies and pending implementations.

Do not rebuild the project from scratch. Preserve working functionality, existing commands and validated detection logic.

Identify what can be reused, refactored, extended or replaced.

## 2. Core product objective

The dashboard must become the primary interface for configuring and operating the monitoring system.

An operator should be able to:

- Create, edit, duplicate and publish test cases.
- Create reusable test packages.
- Run entire packages, selected tests or individual tests.
- Create end-to-end user journeys.
- Onboard compatible OTT platforms.
- Configure platform-specific interactions and authentication.
- Add content targets and monitoring collections.
- Configure automated monitoring plans.
- Investigate failures and manage incidents.

Routine configuration should not require modifying Python files, React components or YAML files.

## 3. Application navigation

Organize the dashboard into the following modules:

**Overview**
- Command Center
- Platform Health

**Test Studio**
- Test Packages
- Test Cases
- Action Library

**Journeys**
- Journey Library
- Journey Builder

**Content Monitoring**
- Catalogue
- Collections
- Coverage

**Execution Center**
- Monitoring Plans
- Active Runs
- Run History
- Recordings

**Incidents**
- All Incidents
- CP Verification
- Device Comparison
- Regression Testing

**Intelligence**
- AI Investigation
- Analytics
- Reports

**Administration**
- OTT Platforms
- Content Partners
- Test Accounts
- Devices
- Environments
- Escalation Rules
- Workers & Queues
- Fault Simulation Lab
- Audit Logs

Creation and editing workflows should open from their respective modules rather than unnecessarily expanding the sidebar.

## 4. Test Packages

Implement reusable test packages containing references to individual test cases.

Support:

- Create, edit, duplicate and archive packages.
- Add existing tests or create new tests inside packages.
- Include a test in multiple packages without duplicating its implementation.
- Run all tests in a package.
- Run selected tests.
- Run individual tests.
- Configure execution order, dependencies, timeouts and retry policies.
- View package-level and test-level execution history.
- Filter by platform, environment, device and implementation status.

Provide default packages based on existing supported capabilities, including authentication, playback, audio/video quality, content validation, live TV, advertisements, API/DRM, UI/navigation, smoke testing and regression testing.

Do not mark unimplemented tests as operational.

## 5. No-code Test Case Builder

Build a configuration-driven test builder where operators can construct tests using reusable actions and assertions.

Each test definition should support:

- Name, description, category and priority.
- Platform and device compatibility.
- Preconditions.
- Ordered execution steps.
- Action parameters.
- Expected results and assertions.
- Timeouts and retry policies.
- Conditional execution.
- Evidence collection.
- Failure handling.
- Draft, validation, publishing and version history.

Allow operators to add, remove, reorder and configure steps visually.

Support draft execution before publishing.

Persist published test definitions in the backend and execute them through the monitoring engine rather than simulating execution in the frontend.

## 6. Reusable Action Library

Refactor existing monitoring capabilities into reusable, typed and independently testable actions wherever appropriate.

Action categories should include:

- Browser navigation.
- Authentication and session management.
- UI interactions.
- Content discovery.
- Playback controls.
- Audio validation.
- Subtitle validation.
- Video quality validation.
- Network observation.
- DRM diagnostics.
- Assertions.
- Evidence collection.
- Conditional execution and retries.
- Incident handling.

Each action must define its input schema, output schema, supported platforms/devices, execution handler, timeout behavior and possible errors.

Separate action implementation from test definitions.

New combinations of supported actions should be configurable without code changes. New technical capabilities may require additional action implementations.

## 7. Configuration-driven OTT platform onboarding

Implement an OTT Platform Builder that supports onboarding compatible platforms from the dashboard.

The onboarding workflow should include:

1. Platform identity and base URL.
2. Environment configuration.
3. Authentication method.
4. Authorized test accounts.
5. Application discovery.
6. Navigation and element mappings.
7. Player controls and supported telemetry.
8. Content types and catalogue configuration.
9. Supported capabilities.
10. Compatible test packages.
11. Smoke-test validation.
12. Approval and activation.

Replace hardcoded platform-specific assumptions with reusable platform adapters and validated configuration wherever feasible.

Existing platforms must continue working during this transition.

Do not assume that every OTT platform can be onboarded without engineering changes. Unsupported authentication, player technologies or native devices should be identified explicitly.

## 8. Application Discovery Studio

Create an interface for discovering and configuring platform-specific actions.

Support:

- Authorized browser sessions.
- DOM and accessibility-tree inspection.
- Element selection and interaction recording.
- Navigation discovery.
- Selector configuration.
- Generic-to-platform-specific action mapping.
- Player control discovery.
- Mapping validation.
- Versioned platform configurations.

Where feasible, introduce AI-assisted visual and semantic discovery to suggest mappings.

Require human validation before publishing AI-generated mappings.

Do not bypass DRM, CAPTCHA, access controls or platform restrictions.

## 9. Unified Content Monitoring

Do not create unnecessary independent pages for movies, series, live TV, sports and banners.

Build a unified Content Monitoring Center with three main tabs:

**Catalogue:** All discovered and manually configured monitoring targets.

**Collections:** Reusable static or rule-based groups of content targets.

**Coverage:** Tested, untested, failed, unavailable and unsupported targets.

Support content-type filters, platform filters, search, priority, availability, last execution and health status.

Treat audio, subtitles, advertisements, DRM and playback quality as test capabilities applied to compatible content targets.

Allow content targets to be added, edited, imported and discovered through authorized mechanisms.

## 10. Monitoring Plans

A monitoring plan should combine independently reusable entities:

- OTT platform.
- Environment.
- Device.
- Test account.
- Test package, individual test or journey.
- Content collection or individual target.
- Execution schedule.
- Concurrency limit.
- Retry policy.
- Evidence policy.
- Incident and escalation policy.

Support manual execution and approved scheduled execution.

Maintain the current safe concurrency limit by default. Do not increase execution volume or production traffic without approval.

Prevent duplicate runs, uncontrolled retries and overlapping sessions where prohibited.

## 11. Journey Builder

Implement configurable end-to-end subscriber journeys using the same Action Library.

Examples include:

- Subscriber login and access.
- Watch a movie.
- Watch live TV.
- Watch live sports.
- Content discovery.
- Banner-to-playback.
- Multilingual viewing.
- Advertisement-supported viewing.
- Playback controls.
- Returning subscriber experience.

A journey should maintain shared execution context across dependent steps.

Provide step-level results, overall journey results, failure location, duration and evidence.

## 12. Execution Center

Build a unified execution interface supporting:

- Queued, running, completed, failed, cancelled and blocked executions.
- Individual, package, journey and scheduled runs.
- Live execution progress.
- Step-level results.
- Run history.
- Screenshots and recordings.
- Player events and sanitized network diagnostics.
- Cancellation and controlled retries.
- Execution configuration snapshots.

Clearly distinguish passed, failed, skipped, blocked, unsupported and not-tested states.

Never display fabricated execution metrics.

## 13. Incident verification and operational workflows

The existing monitoring team manually identifies issues, verifies them across devices and content partners, reports them, updates monitoring records and follows up until resolution.

Design the system to support this workflow:

Detection → Verification → CP Comparison → Classification → Escalation → Resolution → Regression Retest.

Implement or prepare interfaces for:

- Incident creation and deduplication.
- Cross-device comparison.
- Content partner comparison.
- Intermittent failure detection.
- Evidence attachment.
- Suspected issue attribution.
- Human-approved escalation.
- Email, Teams and WhatsApp reporting integrations where authorized.
- Resolution tracking.
- Regression testing and reopening.

CP comparison results should indicate suspected attribution rather than claiming a confirmed root cause without sufficient evidence.

## 14. AI capabilities

Introduce AI only where it provides measurable value.

Potential capabilities:

- Natural-language test generation using supported actions.
- Platform discovery assistance.
- Selector and mapping suggestions.
- Test maintenance recommendations.
- Failure investigation.
- Incident clustering.
- Suspected issue classification.
- Report generation.

Deterministic assertions and observable evidence should remain the primary basis for pass/fail decisions.

AI-generated configurations must be validated before execution.

## 15. Backend architecture

Design the architecture around independently reusable entities:

- Platform
- Platform configuration
- Platform action mapping
- Action definition
- Test definition
- Test version
- Test package
- Journey
- Content target
- Content collection
- Monitoring plan
- Execution
- Step result
- Evidence
- Incident
- Verification result
- Schedule
- Worker

Use a persistent configuration database and a reusable execution orchestrator.

Separate configuration, execution, platform adapters, detection logic, assertions, evidence collection and incident handling.

Support configuration versioning, historical execution reproducibility, schema validation, migrations and backward compatibility.

Do not introduce unnecessary microservices or infrastructure before they are justified.

## 16. UI/UX requirements

Use `ott-monitor.html` as the visual and interaction reference.

Maintain a professional enterprise monitoring interface with:

- Consistent navigation and page hierarchy.
- Compact test and package cards.
- Global platform, environment and device filters.
- Clear status indicators.
- Search, filtering and sorting.
- Execution timelines.
- Detailed diagnostic drawers.
- Loading, empty, error and unsupported states.
- Responsive layouts.
- Accessible controls.
- Reusable React components.

Avoid generic AI-generated dashboard styling, excessive gradients, decorative components and unnecessary visual clutter.

The interface must be functional, not merely a collection of static screens.

## 17. Security and operational safeguards

- Store credentials securely, never in frontend storage or plaintext configuration.
- Protect configuration and execution APIs with appropriate authorization.
- Validate all operator-defined configurations.
- Do not permit arbitrary executable code through the no-code builder.
- Sanitize logs, recordings and network traces.
- Maintain audit logs for configuration changes and execution requests.
- Respect platform permissions, approved accounts and execution limits.
- Keep fault injection isolated from production services.

## 18. Implementation approach

Before writing implementation code, provide:

1. Existing architecture assessment.
2. Current functionality and implementation status.
3. Gap analysis against the reference interface.
4. Proposed target architecture.
5. Database schema and entity relationships.
6. API endpoint design.
7. Frontend component and route structure.
8. Existing files to reuse, modify or introduce.
9. Migration strategy.
10. Implementation phases and acceptance criteria.
11. Dependencies, risks and unresolved decisions.
12. Testing and rollback strategy.

Prioritize the following implementation sequence:

**Phase 1:** Central test registry, test packages, real execution integration and run history.

**Phase 2:** Reusable Action Library, Test Builder, assertions and configuration versioning.

**Phase 3:** Platform Builder, platform mappings and discovery workflow.

**Phase 4:** Unified content monitoring, collections and monitoring plans.

**Phase 5:** Journey Builder, scheduling and execution orchestration.

**Phase 6:** Incident verification, CP comparison, reporting and regression testing.

**Phase 7:** Additional device adapters, distributed execution and advanced AI capabilities.

Do not implement everything simultaneously. Identify dependencies and propose incremental milestones that preserve a working application.

Present the implementation plan for my approval before beginning major architectural changes.

The final objective is to build a reusable OTT monitoring engine that can be configured, extended and operated through the dashboard, rather than developing separate hardcoded monitoring scripts for every test case and OTT platform.
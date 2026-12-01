# Product Direction — Automated OTT Testing Pipeline

Act as a senior software architect, OTT streaming engineer, SDET, automation engineer and enterprise UI/UX engineer.

We need to refine our existing OTT monitoring system into a project-based, configuration-driven Automated Testing Pipeline.

Inspect the existing codebase, PRD, monitoring logic, application discovery guides, dashboard, APIs and existing design references before implementing changes.

Do not rebuild working functionality unnecessarily.

## 1. Product vision

The system should allow monitoring team members to configure, create, execute, schedule and investigate automated OTT tests directly from the dashboard without requiring developer intervention for routine testing.

The objective is to build an actual automation platform, not simply a dashboard that displays predefined test results.

The platform should support:

- Multiple OTT projects.
- Reusable test cases.
- Custom test flows.
- Test packages.
- Automated execution pipelines.
- Detailed execution logs.
- Step-level failure investigation.
- Functional and non-functional testing.
- Configuration-driven onboarding of compatible OTT applications.

## 2. Project-based architecture

The first screen should be the Automated Testing Pipeline landing page, displaying all configured OTT projects.

For example:

- Aha
- ManoramaMAX
- Other OTT applications
- Add New Project

Each project should display its environment, supported devices, execution status, test count, package count, recent failures and last execution.

When the operator selects a project, all subsequent screens should operate within that project's context.

Keep the primary navigation focused:

1. Overview
2. Test Packages
3. Test Cases
4. Automated Pipeline
5. Run History
6. Issues & Logs
7. Project Settings

Avoid creating unnecessary standalone pages for every monitoring capability.

## 3. Test Packages

Test Packages and Test Cases must have separate interfaces.

A package is a reusable collection of individual test definitions.

Operators should be able to:

- Create a package.
- Add existing test cases.
- Create new test cases within a package.
- Remove or reorder tests.
- Run the entire package.
- Run selected tests.
- Run an individual test.
- Schedule package execution.
- View package execution history.
- Configure failure handling and execution dependencies.

A test case should be reusable across multiple packages without duplicating its implementation.

Example packages:

- Complete Application Health
- Smoke Testing
- Application Launch
- Authentication
- Homepage Validation
- Movies & Series
- Live TV
- Playback Validation
- Audio & Subtitles
- Streaming Quality
- API & DRM
- Functional Testing
- Non-functional Testing
- Regression Testing
- Custom Packages

## 4. Dynamic Test Flow Builder — Critical Requirement

The operator must be able to create new executable test flows directly from the dashboard.

Do not restrict the operator to developer-created, hardcoded test cases.

Provide a visual Test Flow Builder where users can:

- Define the test name and objective.
- Specify requirements and expected behavior.
- Select the application, environment and device.
- Configure preconditions.
- Add reusable actions.
- Reorder execution steps.
- Configure action parameters.
- Add assertions and expected results.
- Configure wait conditions and timeouts.
- Add conditional branches.
- Configure retry behavior.
- Specify what happens when a step fails.
- Capture screenshots, recordings and diagnostic evidence.
- Validate the test flow.
- Perform a trial execution.
- Save, publish, duplicate and reuse the test.

Support three complementary creation methods:

### A. Manual visual builder

Users select actions from an existing Action Library and construct the test flow step by step.

### B. Record and replay

Users interact with an authorized OTT application through a controlled browser session.

The system records supported interactions such as navigation, clicks, scrolling, selections and player controls.

Convert recorded interactions into editable test steps.

Prefer stable semantic selectors, accessibility roles and validated platform mappings over fragile coordinates.

Allow users to add explicit assertions because recorded interactions alone do not establish correctness.

### C. AI-assisted test generation

Allow users to describe a test in natural language.

Example:

"Open the application, verify that the homepage loads correctly, navigate to Movies, select an available movie, check that the correct detail page opens, start playback, verify playback progression and enable English subtitles."

The AI should translate this request into a structured test definition using supported actions, platform mappings and assertions.

It must not generate and execute unrestricted Python or JavaScript.

If an action or platform capability is unsupported, clearly identify it and request configuration or engineering support.

All generated tests must be validated before publishing.

## 5. Test flow execution lifecycle

Every user-created test flow must follow this lifecycle:

Create → Validate → Trial Run → Review Results → Publish → Execute → Collect Evidence → Report Results.

Before execution, validate:

- Action availability.
- Required parameters.
- Platform compatibility.
- Device compatibility.
- Authentication requirements.
- Selector and mapping availability.
- Step dependencies.
- Assertion compatibility.
- Required execution context.
- Timeout and retry policies.
- Approved execution limits.

The backend should reject invalid definitions with actionable error messages.

A successfully validated definition should be executable through the same engine used by existing monitoring tests.

Do not create separate execution engines for manually created, recorded and AI-generated tests.

## 6. Reusable Action Library

Build a typed Action Library around the existing monitoring capabilities.

Example actions:

- Launch application.
- Navigate to page.
- Wait for element.
- Verify element visibility.
- Verify page loading.
- Check loading indicators.
- Check broken images.
- Click element.
- Scroll page.
- Search content.
- Select content.
- Verify content metadata.
- Verify navigation destination.
- Authenticate.
- Start playback.
- Verify playback progression.
- Pause and resume.
- Seek playback.
- Detect buffering.
- Detect frozen video.
- Verify audio availability.
- Switch audio language.
- Enable subtitles.
- Switch subtitle language.
- Verify subtitle rendering.
- Inspect network failures.
- Inspect observable DRM errors.
- Capture screenshot.
- Capture recording.
- Evaluate assertion.
- Execute conditional branch.

Each action must define:

- Unique action identifier.
- Input and output schemas.
- Required execution context.
- Supported platforms and devices.
- Execution handler.
- Timeout behavior.
- Possible failure conditions.
- Evidence collection capabilities.

New combinations of existing actions should not require code changes.

New technical primitives may require engineering implementation.

## 7. Application-level testing coverage

The automated pipeline should validate the complete subscriber experience, not only whether a video plays.

### Application Health

- Application accessibility.
- Initial page loading.
- Blank screens.
- Stuck loading indicators.
- Critical JavaScript errors.
- Essential API failures.
- Broken images and assets.
- Missing UI components.
- Layout integrity.
- Responsiveness.
- Page loading performance.

### Homepage Validation

- Header and navigation.
- Homepage sections.
- Banners and banner images.
- Banner redirection.
- Content cards and thumbnails.
- Content titles.
- Scrolling and lazy loading.
- Search functionality.
- Expected recommendation sections.

### Movies and Series

- Catalogue loading.
- Expected content availability.
- Poster and thumbnail loading.
- Content card interactions.
- Correct navigation routes.
- Content detail page loading.
- Expected content identity and metadata.
- Season and episode navigation.
- Play button availability.
- Subscription and entitlement behavior.

### Playback

- Player initialization.
- Playback startup.
- Startup duration.
- Playback progression.
- Buffering.
- Frozen video.
- Unexpected black screens.
- Missing audio.
- Incorrect content playback.
- Pause and resume.
- Seeking.
- Fullscreen.
- Available video quality signals.
- Playback continuity.

### Audio and Subtitles

- Available audio languages.
- Audio language switching.
- Selected audio track verification.
- Actual spoken language verification where supported.
- Subtitle availability.
- Subtitle enable and disable.
- Subtitle language switching.
- Active subtitle track verification.
- Actual subtitle rendering during expected cue periods.
- Playback continuity after track switching.
- Audio-video synchronization where measurable.

### Live TV and Sports

- Channel catalogue loading.
- Channel availability.
- Live playback.
- Stream continuity.
- Channel switching.
- Expected live event availability.
- Advertisement interruptions.
- Playback recovery after advertisements.

### Technical and Non-functional Validation

- Relevant API errors.
- Manifest failures.
- Segment failures.
- Observable Widevine and PlayReady errors.
- Network latency.
- Session expiry.
- Page performance.
- Resource consumption.
- Reliability and responsiveness.

Classify tests using multiple tags rather than forcing every test into one category.

For example, application loading may have both functional and performance assertions.

Do not mark a capability as implemented unless it is genuinely supported and validated.

## 8. Automated Pipeline Builder

Provide a visual pipeline builder where operators can connect individual tests, test packages and dependent test flows.

Support:

- Sequential execution.
- Independent branches.
- Conditional execution.
- Shared authentication and execution context.
- Isolated sessions where required.
- Continue-on-failure behavior.
- Stop-on-failure behavior.
- Controlled retries.
- Scheduled execution.
- Manual execution.
- Cancellation.
- Execution progress.

For example:

Application Launch
→ Authentication
→ Homepage Validation
→ Movies / Series / Live TV
→ Content Detail Validation
→ Playback Validation
→ Audio & Subtitle Validation
→ Execution Report

The visual pipeline must correspond to a persistent, executable workflow definition.

Do not implement a purely decorative flowchart.

Validate dependencies and prevent unsupported cycles or unsafe execution configurations.

Logical branches must not automatically increase playback concurrency.

## 9. Individual Test Case Detail

When an operator opens a test case, display:

- Test objective.
- Requirements.
- Preconditions.
- Test definition and version.
- Expected behavior.
- Execution steps.
- Last execution status.
- Execution duration.
- Environment and device.
- Execution history.
- Logs.
- Screenshots and recordings.
- Network diagnostics.
- Player events.
- Failure analysis.

Each execution step should display:

- Step number.
- Action performed.
- Start and completion time.
- Expected result.
- Actual observed result.
- Assertion result.
- Duration.
- Retry attempts.
- Status.
- Evidence.
- Error details.

When a failure occurs, clearly identify the exact step and assertion that failed.

Distinguish observed failures from suspected root causes.

Do not simply display "Test Failed" without diagnostic context.

## 10. Execution observability

Provide real-time execution progress and timestamped structured logs.

Log categories should include:

- Execution
- Browser
- Authentication
- Navigation
- Assertions
- Player
- Audio
- Subtitles
- Network
- Console
- DRM
- Evidence
- Errors

Support searching, filtering and downloading sanitized logs.

Use clear execution states:

- Draft
- Queued
- Running
- Passed
- Failed
- Skipped
- Blocked
- Unsupported
- Cancelled
- Not Tested

Dependent steps that cannot execute after a failure should be marked skipped or blocked, not incorrectly reported as failed.

Preserve the original failure even if a retry succeeds.

## 11. New OTT project onboarding

Users should be able to onboard compatible OTT applications from the dashboard.

The configuration workflow should include:

1. Application details.
2. Base URL and environment.
3. Authentication configuration.
4. Authorized test accounts.
5. Application discovery.
6. Navigation mapping.
7. Element and selector mapping.
8. Player control mapping.
9. Supported features.
10. Compatible test templates and packages.
11. Smoke-test execution.
12. Configuration validation and activation.

Separate reusable test logic from platform-specific configuration.

For example, the generic action "Open Movies" should use the navigation mapping configured for the selected project.

Where existing adapters and actions support a new application, onboarding should not require code changes.

Unsupported authentication mechanisms, native applications, DRM technologies or player implementations may require additional adapters.

Do not claim universal zero-code compatibility.

## 12. Content coverage strategy

Allow operators to define which content should be tested:

- All discovered content within approved limits.
- Selected movies.
- Selected series and episodes.
- Selected live channels.
- Newly added content.
- High-priority content.
- Previously failed content.
- Random or representative samples.

Track tested, untested, passed, failed, unavailable and unsupported content.

Distinguish exhaustive catalogue validation from sampled playback validation.

Do not automatically execute playback against every catalogue item without approved execution limits.

## 13. Backend architecture

Prefer Python, FastAPI, PostgreSQL, SQLAlchemy, Alembic, Pydantic and the existing Playwright monitoring engine, subject to repository assessment and approved infrastructure.

Separate the control plane from the execution plane.

The control plane manages configurations, projects, tests, packages, pipelines, permissions and execution requests.

Independent workers execute monitoring jobs.

Build the execution engine around:

- Test definition parser.
- Schema validator.
- Action registry.
- Platform adapter.
- Workflow orchestrator.
- Execution context manager.
- Assertion engine.
- Session manager.
- Retry and timeout manager.
- Evidence collector.
- Structured logging.
- Result persistence.

Use versioned test definitions and platform configurations.

Store the exact configuration snapshot used for every execution.

Use a durable job mechanism appropriate to the deployment stage. Evaluate Celery or Temporal when justified.

Do not run long browser automation jobs directly inside FastAPI request handlers.

Maintain the current approved concurrency restrictions.

## 14. Reliability and security

User-created test flows must execute reliably and predictably.

Implement:

- Pre-execution validation.
- Stable element resolution.
- Condition-based waits.
- Bounded retries.
- Execution timeouts.
- Session isolation.
- Resource cleanup.
- Duplicate execution prevention.
- Worker failure handling.
- Configuration versioning.
- Secure credential management.
- Role-based authorization.
- Audit logs.
- Sanitized evidence and logs.

Do not bypass DRM, CAPTCHA, platform restrictions or access controls.

Do not silently modify assertions or retry indefinitely to obtain a passing result.

## 15. Acceptance criteria

The implementation is successful when:

1. An operator can select an OTT project.
2. An operator can create a new test flow using the dashboard.
3. The flow is validated against supported actions and platform capabilities.
4. The operator can perform a real trial execution.
5. The backend executes the configured steps in the correct order.
6. Actual assertions determine the result.
7. The operator can identify the exact failed step and inspect its evidence.
8. A validated test can be published and added to a package.
9. The package can be executed independently or within a pipeline.
10. Compatible tests can be reused across configured OTT projects.
11. Execution history remains available after restarting the application.
12. Routine test creation does not require source code changes.
13. Existing monitoring capabilities continue working.

## 16. Implementation instructions

First inspect the existing repository and provide:

- Current architecture assessment.
- Existing reusable capabilities.
- Gap analysis.
- Proposed UI structure.
- Test definition schema.
- Action registry design.
- Execution engine architecture.
- Platform configuration schema.
- Database design.
- API design.
- Migration strategy.
- Implementation milestones.
- Acceptance tests.
- Dependencies and limitations.

Identify which features already work, which require refactoring and which require new implementation.

Prioritize a complete working vertical slice:

Create Test → Validate → Execute → View Step Results → Inspect Logs → Save to Package → Run Package.

Once this works end to end, extend it to recording, AI-assisted generation, platform onboarding, scheduling and advanced pipelines.

Present the plan for approval before major architectural changes.

The final product must be an executable, extensible OTT automation platform operated through the dashboard, not a static monitoring dashboard or a collection of hardcoded scripts.
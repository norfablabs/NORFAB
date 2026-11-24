# Feature Specification: Ansible Service

**Feature Branch**: Not created. Feature selection is independent of the current branch.

**Created**: 2026-11-16

**Status**: Draft

**Acceptance Status**: Proposed, pending maintainer review.

**Implementation Status**: Not implemented.

**Input**: Add a NorFab Ansible service using a Python integration to run network playbooks. Consider other Ansible features, inventory, CLI shell models, documentation, worker tasks, and tests.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Run Network Playbooks (Priority: P1)

As an operator, I submit an existing network playbook to a selected worker and receive progress and host-level results through NorFab.

**Why this priority**: Reusing playbooks is the main purpose of the service.

**Independent Test**: Submit a read-only playbook through the public client against two lab devices.

**Acceptance Scenarios**:

1. **Given** a configured project and inventory, **When** I run a playbook limited to one device, **Then** only that device is targeted and results identify the worker, run, host, task outcomes, and final recap.
2. **Given** a failing task or unreachable device, **When** execution finishes, **Then** failures and unreachable hosts remain distinguishable from successful hosts and overall success is not reported incorrectly.
3. **Given** two runs with different extra variables, **When** each finishes, **Then** neither sees the other's variables or generated files.
4. **Given** invalid input or missing execution prerequisites, **When** I submit execution, **Then** I receive an actionable error before device execution begins.

### User Story 2 - Inspect Inventory And Preview Execution (Priority: P1)

As an operator, I inspect available hosts and groups and validate a playbook before running it.

**Why this priority**: Inventory errors can target unintended devices.

**Independent Test**: Inspect grouped inventory and request syntax validation through the public client without running playbook tasks.

**Acceptance Scenarios**:

1. **Given** nested groups and host variables, **When** I inspect inventory with a host limit, **Then** I see matching hosts and group membership with credentials removed.
2. **Given** conflicting group, host, and run variables, **When** execution resolves them, **Then** native Ansible precedence applies.
3. **Given** a playbook, **When** I request syntax checking, host listing, or task listing, **Then** I receive that report without running playbook tasks.
4. **Given** a limit matching no hosts, **When** I request execution, **Then** no tasks run and the service reports no matching hosts without broadening selection.
5. **Given** a check-mode request, **When** the playbook runs, **Then** predictions and skipped or unsupported operations remain visible, without claiming a guaranteed change-free preview.

### User Story 3 - Operate Through The Shell (Priority: P2)

As a shell user, I discover Ansible operations, choose a worker, supply common options, and interpret the same outcomes as programmatic clients.

**Why this priority**: Routine automation should not require custom scripts.

**Independent Test**: Submit equivalent shell and public-client requests and compare host selection and status.

**Acceptance Scenarios**:

1. **Given** shell help, **When** I inspect the service, **Then** execution, inventory, preflight, and diagnostics have discoverable options and defaults.
2. **Given** equivalent shell and client requests, **When** I select limits, tags, skipped tags, extra variables, check mode, and diff, **Then** argument meanings and outcomes agree.
3. **Given** the setup guide, **When** I follow its lab workflow, **Then** I can configure a worker, inspect inventory, validate, and execute a playbook.

### Edge Cases

- Syntax errors, missing roles/collections, unavailable connection plugins, and unsupported execution platforms produce actionable errors.
- Limits narrow ordinary playbook targeting. Delegation, local actions, and dynamically added hosts can reach other systems. Trusted-playbook limitations must be documented.
- A client waiting timeout does not prove execution stopped. A separate execution deadline terminates the run and returns known partial results.
- Orderly worker shutdown terminates owned execution resources. Interrupted runs are not reported as successful or rolled back.
- Credentials and `no_log` task values must not leak through progress, results, diagnostics, or temporary artifacts. Arbitrary device output may still contain secrets.
- Diff can expose configuration secrets and is disabled by default. Check-mode behavior depends on module support.
- Multiple-worker dispatch can repeat device operations. Execution defaults to one worker and examples select it explicitly.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: Provide an independently deployable Ansible service through existing NorFab job interfaces without changing other public service interfaces.
- **FR-002**: Execute playbooks selected by a relative path within a configured project, preserving project-relative roles, templates, files, and variable files. Reject paths escaping that project.
- **FR-003**: Support host limits, tags, skipped tags, extra variables, check mode, opt-in diff, an execution deadline, and bounded host parallelism. Publish defaults and reject unsupported options before execution.
- **FR-004**: Separate worker settings, named projects, and named native Ansible YAML inventory sources. Support hosts, nested groups, group variables, and host variables without requiring Nornir inventory conversion. Resolve configured relative paths from the worker inventory location.
- **FR-005**: Preserve native inventory and variable precedence. Select one project and inventory per run, requiring explicit selection when defaults are absent. Reject unknown names.
- **FR-006**: Provide sanitized inventory inspection, syntax checking, host listing, and task listing without running playbook tasks. Check mode remains an execution option with documented limitations.
- **FR-007**: Return structured run status, per-host recap counts, per-task host outcomes, and sanitized errors through normal NorFab results. Distinguish success, failure, unreachable hosts, skipped tasks, timeout, and interruption where observed. Engine failure remains visible even without host results.
- **FR-008**: Publish correlated run and task progress through existing job events. Apply the same secret protection to progress and final results.
- **FR-009**: Isolate run variables and generated files. Remove temporary run data on completion, failure, execution timeout, and orderly shutdown. Disable service-specific persistent artifact retention initially. Document existing NorFab job-result retention separately.
- **FR-010**: Report readiness, execution versions, configured project/inventory names, and missing prerequisites without exposing credentials or full sensitive configuration.
- **FR-011**: Expose initial operations through NFCLI with consistent defaults and help. Common options must be directly usable and structured extra variables must have a documented shell input form.
- **FR-012**: Document installation, supported platforms, worker inventory, project layout, task outputs, check/diff limitations, timeout semantics, trusted content, and troubleshooting. Include CLI and Python examples plus FastAPI and MCP examples where supported, stating interface limitations explicitly.
- **FR-013**: Verify the initial service with a few focused public-client integration tests for read-only network execution, inventory/preflight, failure, and execution timeout. Add focused shell coverage and secret-handling acceptance coverage using existing infrastructure and inline test data.
- **FR-014**: Keep execution dependencies optional for other services. Document required network collections and connection dependencies. Do not install collections or request interactive credentials during jobs.

### Key Entities

- **Worker Configuration**: Project and inventory definitions, defaults, execution bounds, and credential references.
- **Project**: Named pre-provisioned directory with playbooks and relative dependencies.
- **Device Inventory**: Named native inventory with hosts, groups, and variables.
- **Run Request**: Project, playbook, inventory, target limit, execution options, and extra variables.
- **Run Result**: Job and worker identity, final status, host recap, task outcomes, and sanitized errors.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: An operator following the guide completes inventory inspection, validation, and a read-only run against two lab devices through both shell and programmatic access without writing integration code.
- **SC-002**: A one-host limit targets exactly one lab device. A zero-match limit executes zero tasks and returns an explicit no-match outcome.
- **SC-003**: Controlled success, task failure, unreachable-device, and execution-timeout cases each produce distinguishable final outcomes and available host recap.
- **SC-004**: Two runs with different extra variables return their respective values without cross-contamination. No temporary run data remains after tested orderly termination paths.
- **SC-005**: Test credentials and protected task values appear zero times in captured service progress, returned results, and diagnostics in the secret-handling acceptance case.

## Assumptions

- Users are trusted automation operators. Playbooks, inventory plugins, roles, and collections are executable trusted content, not sandboxed submissions.
- Initial projects and YAML inventory files are pre-provisioned on workers. Remote fetching, inline playbooks, inventory editing, and automatic Netbox/Nornir conversion are deferred.
- Linux is the initial worker execution target. Clients may use other supported NorFab platforms. Native Windows execution is not promised.
- Python integration is a user constraint. The supported integration choice is a planning decision. Internal engine APIs are not assumed stable.
- Credentials are provisioned non-interactively through existing deployment practices. New secret storage, Vault management, authorization systems, and persistent fact caches are outside initial scope.
- Reuse existing scheduling and result retrieval. New scheduling, workflow engines, and public cancellation APIs are deferred. Do not depend on the proposed broker event subscription feature.
- Additional ideas and technical questions are recorded in [Research And Planning Considerations](research.md). They do not expand initial requirements.

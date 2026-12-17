# NFWeb operations implementation plan

**Status** Proposed. Read the [review and product design](spec.md) for the
operator workflows, service matrix and proposed deployment policy.

The first release should let an operator go from a partial monitoring sample
to the affected worker and its service without starting a new collection.
Ship that path before introducing file access or task execution.

## Refactoring boundaries

| Location under `norfab/clients/nfweb/` | Change | Preserve |
| --- | --- | --- |
| `frontend/src/App.tsx`, `components/ApplicationNavigation.tsx` | Move graph state, device discovery, history and inspector behavior into a Topology page. Derive sidebar, title and lazy page selection from a typed route list. | Existing hash bookmarks, browser Back, application titles, scope and replay state |
| `frontend/src/main.tsx`, `styles.css` | Keep theme and shared layout tokens global. Move graph, chart and editor rules beside their views. Extract shared page header, status, empty state and inspector only as reused. | Mantine, Tabler, branded footer configuration and reduced motion |
| `frontend/src/monitoring/MonitoringView.tsx`, `monitoringModel.ts` | Separate sample subscription and deduplication from chart rendering. Reuse derived rows for Operations, Fabric and Services. | Modular ECharts, latest-by-time merging and on-demand worker job summaries |
| `frontend/src/api.ts`, `types.ts` | Keep transport and common errors shared. Colocate new API calls and response types with each application. Validate Pydantic and TypeScript field parity. | Existing route shapes and native client interfaces |
| `runtime.py`, `application.py`, `server.py`, `config.py` | Register Jobs and Files as focused application modules with explicit configuration, routes, health, startup and shutdown. Centralize request identity and access decisions. | Tornado, native NFPClient, strict configuration and reverse shutdown order |
| `monitoring/`, `topology/` | Derive dashboards from existing snapshots. Add only missing, scoped reads. Keep collector locks and blocking calls off the event loop. | Bounded in-memory monitoring, separate topology history, empty device scope and partial failures |
| `norfab/workers/filesharing_worker/` at repository root | Add confined workspace operations and revision enforcement beside existing Git tasks. | Existing publication, Git and unrestricted native transfer interfaces for their current callers |

Keep `nfcli --web-ui` as the launcher and Python as the production runtime.
Bundle dependencies locally. Build generated `static/` assets from source.
No separate frontend service, FastAPI dependency or browser-to-broker connection
is needed.

## Proposed contracts

Start with hash routes `#operations`, `#monitoring`, `#topology`,
`#fabric/workers`, `#fabric/clients`, `#jobs`, `#services/<id>` and
`#services/filesharing/files`. Add a router dependency only if nested history
and navigation guards exceed the small route table. Keep selection in page
state when a resource identifier would disclose sensitive information.

The following are design proposals under `/api/v1`. Reuse current Monitoring
and Topology endpoints for the first release. Add a server route only when a
view needs new information or policy enforcement.

| Operation | Data and behavior |
| --- | --- |
| `GET /services` | Approved service IDs, labels, availability, supported views and actions. Merge configuration with existing sample data. Do not return worker inventory. |
| `GET /fabric/clients` | Authorized observations, source time, coverage and expiry. Indicate local-only coverage without broker support. |
| `GET /jobs` | Explicit local or selected-worker scope, bounded window, filters, returned count and truncation indicator. Disallow unbounded cross-worker scans. |
| `GET /jobs/{uuid}` | Require source and worker where applicable. Default to metadata. Authorize result and events separately, then redact and cap output. |
| `GET /files/roots`, `GET /files/entries` | Allowed worker/root pairs, opaque entry identifiers, metadata and next cursor. Bind identifiers to worker and root. |
| `GET /files/entries/{id}/preview`, `GET /files/entries/{id}/download` | Bounded plain data with revision and truncation flag, or a streamed attachment. Disable shared caching. |
| `POST /files/uploads`, `PUT /files/uploads/{id}`, `DELETE /files/uploads/{id}` | Reserve a scoped destination, stream bounded bytes and cancel staging. Recheck quota, owner and expiry. |
| `POST /files/uploads/{id}/commit` | Publish staged upload or editor content with create-only or expected revision condition. Return new revision and audit ID. |
| `POST /workflow/runs` | Later, accept an approved definition, pinned revision, validated inputs and request ID. Return a job reference. |

Use 403 for denied operations where disclosure is allowed, 404 for unavailable
resources, 409 for name collisions, 412 for stale revisions, 413 for excessive
size and 503 for unavailable dependencies. Include a safe message, correlation
ID and retry guidance. On uncertain write outcomes, look up the request ID
before retrying. Keep user-supplied arguments away from worker task selection.

For worker jobs, use bounded `job_list` and request `job_details` for completed
jobs only. Explicitly disable result and events unless requested and authorized.
Group multi-worker responses by fabric and job UUID while preserving each
worker outcome. Do not manufacture cursor pagination from a truncated list.
Separate NFWeb collection traffic from operator work where provenance is known.

## Release checklist

Each row is a proposed work item with an observable completion check. Sequence
items within a release unless their inputs are independent. Relative effort is
highest for identity, conditional publication and broker telemetry.

### 1. Shell and read-only operations

| Item | Work | Verification |
| --- | --- | --- |
| 1A | Capture the current Monitoring and Topology layouts, requests, bundle sizes and state transitions. | Record baselines at desktop, tablet and phone widths with complete, partial and empty data. |
| 1B | Extract Topology and introduce the route list behind a configuration switch. | Both old bookmarks, history, filters and replay survive page changes. An unknown hash shows recovery links. |
| 1C | Add the responsive shell, collapsible inspector and independent Events access. | Navigate by keyboard at 200% zoom. Reach collection errors with nothing selected. |
| 1D | Share Monitoring samples and add Operations. | Two tabs and repeated navigation produce no extra backend collection cycles. Late responses cannot replace newer samples. |
| 1E | Build Fabric map, Workers and local Clients views. | Simulate missing worker statistics and broker failure. Confirm distinct states and no invented links. |
| 1F | Add the ten service pages and plugin fallback from the same sample. | Check all built-ins, a plugin, an offline configured service and a failed directory load. |
| 1G | Add Network health from the current topology snapshot. | Match snapshot time and raw counts. Empty selection creates no device jobs. |

**Checkpoint** Pilot the incident walkthrough with an operator. Aim for three
selections or fewer from Operations to a worker's job summary. Keep the previous
landing page selectable during rollout.

### 2. Protected access and investigation

| Item | Work | Verification |
| --- | --- | --- |
| 2A | Amend the architecture decision and document proxy trust, identity, origin and session rules. | Demonstrate that direct access and unauthenticated WebSocket upgrades are denied in protected mode. |
| 2B | Apply resource authorization to existing and new routes, streams and shared state. | Two users with different grants cannot receive each other's restricted data after reconnect or sign-out. |
| 2C | Add audit records and redaction at the response boundary. | Inspect logs, exports and errors using synthetic secrets. Confirm failure of the audit sink blocks mutations. |
| 2D | Add local Jobs and Job activity, then selected-worker details. | Check duplicate UUIDs across workers, truncation, pending jobs, unavailable results and timeouts. |
| 2E | Add scoped read adapters for Nornir and NetBox, one per change. | Open a permitted device from each service. Confirm no hidden inventory fields or implicit collection. |
| 2F | Add FileSharing roots, paged entries and preview. | Verify worker affinity, bounded reads, forbidden entries, binary content and read-only Git behavior. |

**Checkpoint** Release read-only investigation with writes disabled. Confirm
that revoking a permission also closes access through direct links and streams.

### 3. File authoring

| Item | Work | Verification |
| --- | --- | --- |
| 3A | Implement private staging, quota and cleanup on an explicit workspace root. | Interrupt a transfer and restart. Check that no partial published file or orphan survives expiry. |
| 3B | Implement worker-side conditional commit and protected revisions. | Race two editors on Windows and Linux. Exactly one save wins and the other retains its draft. Verify recovery after a failed replace. |
| 3C | Add upload picker, progress, cancellation and conflict review. | Upload a mixed batch, cancel one item and retry only failed items without overwriting successes. |
| 3D | Add editor, validation, diff, dirty-state guard and restore. | Exercise invalid YAML, line endings, stale revision, oversized preview, session expiry and restore as a new revision. |

**Checkpoint** Pilot one non-production root. Rehearse disabling writes while
retaining authorized reads and restoring the last known good file.

### 4. Service tools and broader visibility

- Add read views from the [service matrix](spec.md#a-workspace-for-every-service)
  one service at a time. Verify each with an absent worker, an unsupported
  capability and a denied action. Keep the common overview available.
- Add broker client observations behind capability detection. Verify expiry,
  duplicate labels and local-only fallback. This can proceed after release 1
  with protected access required before deployment.
- Add multi-broker connections after identity scoping. Verify equal worker
  names on two brokers, independent failures and correct action targeting.
- Pilot a bounded diagnostic, then a pinned workflow run after release 3.
  Verify target review, duplicate submission protection, partial completion
  and linkage from file revision to job and audit record.
- Defer destructive lab operations, arbitrary dashboard building and terminal
  integration until operator feedback and separate authorization reviews.

## Verification and rollout

Before implementation follow the repository testing guide and
`tests/AGENTS.md`. Use focused Python checks for modules, permissions and
worker contracts, Vitest for state and models, and Playwright for user journeys.
Run type checking, the production build and browser checks against packaged
assets. Use the [scale environment](../../adr/adr_nfweb_scale_test_environment.md)
for large graphs. Check that opening Operations loads neither WebGL nor the
editor and that repeated switches release sockets, timers and GPU resources.

Measure time to identify a failed worker, locate a job and safely update a file.
Compare with the baseline on the same hardware and inventory. Proposed pilot
targets are a usable cached overview within two seconds, no extra periodic
worker jobs per browser tab and no lost edits in conflict scenarios. Record
sample sizes and latency percentiles before committing to service levels.

Roll out by environment and capability. Keep file reads, writes and service
execution independently switchable. On failure disable the affected capability,
drain transfers, preserve audit and revisions, and revert to the previous
packaged UI and matching Python version. Update the developer guide, user
pages and changelog as each capability ships.

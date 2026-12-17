# NFWeb operations console review and enhancement proposal

**Draft for review, 16 December 2026** · Repository revision `ee5d72ef`

Make NFWeb the place an operator starts a shift, investigates a failure and
prepares the next change. Start with an Operations dashboard, a NorFab runtime
map and a page for every service. Follow with job investigation and a FileSharing
workspace. Enable changes only after access controls and safe writes are in place.

The [implementation plan](plan.md) breaks the work into independently verifiable
releases. This review covers source, configuration, worker contracts and product
guides. It does not include a live deployment, operator interviews or measured
usability and performance results. Layouts, thresholds and priorities below are
proposals.

## What to keep and what to change

| Evidence in the current implementation | Operational consequence | Recommendation |
| --- | --- | --- |
| `frontend/src/components/ApplicationNavigation.tsx` has two links under Dashboards. `App.tsx` selects Monitoring for one hash and otherwise opens Topology. | A shift starts on a device graph that may have no selected devices. A mistyped link looks like a successful navigation. | Give new sessions a useful landing page, preserve both bookmarks and show unknown routes explicitly. |
| `App.tsx` owns device discovery, selection, history, graph controls, navigation and shell state. `styles.css` allocates 264 px to navigation plus a fixed graph/inspector split. | Each new application would touch topology code. A closed inspector could give the graph more space. | Extract the shell first. Give each page its own scrolling, actions and optional inspector. |
| `monitoring/collector.py` samples broker statistics, worker statistics and the local client. `monitoring/models.py` contains one broker and one client per sample. | We can already identify registered workers missing resource data. We cannot count every client or infer broker peers. | Derive the first runtime map and service directory from one shared sample. Label observation scope. |
| Monitoring keeps bounded in-memory history. Selecting a worker requests a separate summary of up to 1,000 recent jobs. | A client total and a worker window answer different questions. Summing them can double count jobs. | Label source, time, limit and possible truncation next to each number. Add targeted job drill-down. |
| Network Topology has shared collection, device-scoped history, provenance and collection errors. | A device selection can affect other tabs. A historical graph can be mistaken for live data. | Show shared scope before Apply, pin the timestamp in replay and keep Events available without selecting a node. |
| `server.py` mounts application routes. The current deployment allows remote access and permissive origins without built-in user authentication. | An operator's browser and the shared native client have different identities. New file and job operations would expand access substantially. | Decide the deployment and authorization model before exposing sensitive reads or changes. |
| Core worker file tasks support native paths as well as published files. `NFPClient.upload_file` can overwrite an exact worker destination. | Exposing the native arguments would give a browser too much filesystem authority. | Add a restricted FileSharing workspace with worker-enforced publication rules and conditional saves. |

Paths above are relative to `norfab/clients/nfweb/` unless referring to core.
See the [NFWeb developer guide](../../nfweb_developer_guide.md),
[architecture decision](../../adr/adr_web_ui_topology_architecture.md),
[Monitoring guide](../../../clients/clients_nfweb_monitoring.md) and
[Network Topology guide](../../../clients/clients_nfweb_topology.md).

## Navigation and layout

Use one persistent left navigation and a narrow header. Keep a single canonical
page for each resource. Dashboard links open that page with filters applied.
The following wireframe uses illustrative data.

```text
NORFAB   Production / Brisbane         Find service, worker or job     D. Operator
--------------------------------------------------------------------------------
Dashboards       | Operations                         Received 12 s ago  Refresh
  Operations     | Broker active     Workers 11/12 reporting     1 partial sample
  Monitoring     |
  Job activity   | Needs attention                              Service coverage
NorFab           | Resource    Observation          Last seen   Nornir      3/4
  Fabric map     | nornir-04   No resource sample   09:41:10    NetBox      2/2
  Workers        |                                              FileSharing 1/1
  Clients        | Selected worker > Inspect > Recent jobs      All services >
  Jobs           |
Network          | Recent jobs on this client                     View activity >
  3D topology    | Time       Service    Task         State        Job
Services         | 09:40:21   workflow   run          Failed       70b1...
  All services   |
  Pinned ...     | Saved views          Morning checks     Core switches
  FileSharing    |
```

- Show an administrator-defined environment label on every page and confirmation.
  Keep addresses, inventory and credentials out of the header. Show the user
  menu only when identity is available. Search only authorized data.
- Expand Services into a searchable list with favorites first. Keep offline
  configured services discoverable. Show a separate unavailable state for a
  service whose directory failed to load. Keep the active child visible.
- Use the existing Mantine theme, Tabler icons and restrained orange accent.
  Use neutral surfaces, thin dividers, consistent 4/8/16/24 px spacing, aligned
  numeric columns and monospace IDs with copy buttons. Reserve status colors
  for labeled states. Give the primary action a consistent top-right position.
- At 1,280 px and above, use a collapsible 240 px sidebar and resizable inspector
  with a suggested 360 px starting width. At tablet sizes use a rail and drawer.
  Below 768 px use a menu button and full-screen detail, retaining Back, filters
  and scroll position. Keep horizontal scrolling inside wide tables.
- Offer comfortable and compact tables, sticky column headings, column selection,
  keyboard sorting and visible focus. Make every graph selection reachable from
  a synchronized table. Support reduced motion, zoom, text equivalents for
  charts, keyboard dismissal and focus return. Target WCAG 2.2 AA.
- Distinguish loading, empty, access denied, unsupported, partial, stale and
  failed states. Keep stale data visibly dated. Offer Retry and explain which
  source failed. Clear protected content immediately on loss of access.
- Save non-sensitive view preferences locally per environment and user. Share
  safe filters in the URL. Exclude file bodies, prompts, credentials, results
  and sensitive paths. Opening a saved view must never run a task.

## Dashboards for daily work

| Dashboard | Question and first screen | Drill-down and data boundary |
| --- | --- | --- |
| Operations | What needs attention now? Show broker reachability, worker reporting coverage by service, collector errors and recent failures. Order exceptions by impact and age. | Select an exception to open its worker, service or job. Use the latest sample and local job summaries. Suppress misleading totals when the broker is unavailable. |
| Runtime Monitoring | Is capacity or communication changing? Retain CPU, memory, message, keepalive and database charts. Align time cursors and add a sortable outlier table. | Open a component in Fabric map. Keep short in-memory history and show gaps after restart. Never derive a negative rate across a counter reset. |
| Job activity | What failed or is still pending? Group distinct jobs by status, service and task within a labeled window. Show duration only for completed jobs with valid timestamps. | Open Jobs with matching filters. Default to this client's records. Identify worker-only queries separately. Disable comparisons for incomplete windows. |
| Network health | Which selected devices need investigation? Summarize observed unhealthy nodes, links, utilization and collection issues for the selected snapshot. | Open the same snapshot and layer in 3D Topology. Show raw link counts separately from bundled links. With no scope, offer device selection and submit no collection. |
| Service overview | Can this service handle work? Show registered workers, reporting coverage, recent failures and supported actions. | Open a worker or a service-specific tool. Use the same template for plugins with no custom view. |

Start with curated dashboards. Let operators pin favorites and set a start page
before considering a drag-and-drop builder. Derive attention rows from observed
facts. For example, show **registered, statistics missing** separately from
**broker reports dead**. Mark a sample stale after two missed configured
intervals as an initial tuning rule. Show the last successful time and current
collection state. Never convert missing observations to zero.

## NorFab fabric map and investigation

Keep runtime relationships separate from LLDP, BGP and physical network links.
Use a grouped component tree and synchronized table as the baseline. Offer an
optional 3D view using the existing visualization stack for larger fabrics.

```text
Clients                 Broker                 Services and registered workers
NFWeb (this client) --> Brisbane broker ----+-- nornir ------ nornir-01, nornir-02
                                            +-- netbox ------ netbox-01
Other clients unknown                       +-- filesharing - files-01
```

1. Start with the configured broker, the local native client and registrations
   from broker statistics. Group by service. Use distinct symbols for connection,
   registration and grouping. Explain that edges do not measure live traffic.
   If a worker replies without a matching registration, show it as unconfirmed.
2. Filter by role, service, status or name. Selecting a row highlights its path
   and opens identity, last observation, uptime, process metrics, keepalives,
   queue depth when available, collection errors and recent jobs. Retain selection
   across updates. Mark a disappeared selection as absent from the latest sample.
3. Add a bounded broker observation interface for other clients. Return an opaque
   ID, display label if permitted, first/last activity and expiry. Distinguish
   recently observed clients from explicitly live sessions. A quiet client is
   not proven disconnected. Avoid payload capture. Show unsupported on older brokers.
4. For several brokers, configure named connections explicitly, one native client
   and independent sample lifecycle per connection. Namespace component IDs by
   fabric, role and stable identity. Offer a fleet summary and single-fabric
   drill-down. Keep actions bound to one fabric. Only draw broker-to-broker links
   when a source reports them. Never infer a mesh from configuration.

**Example incident.** An operator opens a missing-statistics row, checks broker
registration and last successful resource sample, then opens that worker's recent
jobs. A failed workflow opens its redacted event timeline. Back restores the
worker filter. If the worker cannot respond, keep the broker evidence visible
and distinguish a timed-out query from an empty job list.

## A workspace for every service

Use the ten worker entry points in `pyproject.toml` as the built-in catalogue.
Merge with observed registrations and explicitly configured plugins. Installed
code alone does not prove availability. Apply permissions before returning the
directory. Every page has Overview, Workers, Jobs and relevant tools. The final
column is proposed scope requiring separate capability and permission checks.

| Service | First useful view | Later controlled action |
| --- | --- | --- |
| Nornir (`nornir`) | Search hosts by worker and group, inspect permitted host fields, open selected devices in Network Topology after Apply. | Run approved diagnostics or tests with target count, per-host outcomes and downloadable sanitized results. |
| NetBox (`netbox`) | Find devices, interfaces and connections. Show intended versus observed values with source times. | Review a supported synchronization preview and approve the selected changes. |
| NorFab State Service (`nss`) | Show worker availability and recent `sync_from` outcomes. Add a device state viewer once a scoped read contract exists. | Synchronize selected devices and surface partial ingestion failures. |
| Workflow (`workflow`) | Browse approved definitions, inspect parameters and follow run events by step where reported. | Launch a reviewed revision with validated inputs and show the resulting job. |
| FileSharing (`filesharing`) | Browse allowed roots, inspect safe remote metadata, preview files and copy published URLs. | Upload, edit, compare and restore revisions under write policy. |
| Containerlab (`containerlab`) | Inspect labs, nodes and state by worker. Link to associated inventory. | Preview deployment targets. Require separate permission for restart or destroy. |
| FakeNOS (`fakenos`) | Inspect simulated networks and related Nornir inventory. Clearly label simulations. | Start, stop or restart a named simulation with impact confirmation. |
| Agent (`agent`) | Show allowed agent definitions and job outcomes without prompt or credential disclosure. | Start a scoped chat with tool restrictions, cost limits and explicit approval for changes. |
| FastAPI (`fastapi`) | Show worker health and approved API documentation links. Distinguish process health from endpoint readiness. | Add an explicit readiness probe. Keep token administration separate. |
| FastMCP (`fastmcp`) | List allowed tools and prompts using filtered discovery metadata. Show guardrail availability when reported. | Inspect permitted schemas. Do not provide unrestricted tool execution. |

Unknown plugins receive the common page and a clear explanation when no tools
are registered. Add curated tools through reviewed adapters. Never turn task
discovery into a generic browser command runner. Apply the same rule to the
[proposed terminal](../../adr/adr_nfweb_browser_terminal_application.md), which
has a separate design and approval path.

## FileSharing workspace

Give Files a pinned navigation shortcut to the FileSharing page. The worker
and root are part of the location. Two workers may publish different content at
the same URL.

```text
Files   Production / files-01 / automation / workflows       Upload   New file
----------------------------------------------------------------------------
Folders          | Name              Size       | Preview   Edit   Changes
  automation     | backup.yaml       3.2 KB     | backup.yaml   Revision 4c12
    templates    | checks.yaml       1.1 KB     |  1  name: backup
    workflows    |                              |  2  ...
                 |                              | Copy nf:// URL    Download
----------------------------------------------------------------------------
2 entries          Last refreshed 09:42           Read only · Request edit
```

### Browse and preview

- Choose an authorized worker and published subdirectory. Load one level on
  demand, with breadcrumbs, search within folder, sorting, refresh and a
  paginated list. Show type, size, modified time and revision when supplied.
  Distinguish empty folders, missing paths and permission failures.
- Offer copy URL, download and read-only preview. Show UTF-8 text with line
  numbers and search. Add collapsible JSON and YAML trees, CSV rows and Jinja
  source. Never execute templates, render active HTML or load remote resources.
  Show metadata and an authorized download for binary or oversized files.
- Start with a 256 KiB preview and 1 MiB editing limit, configurable after
  measurement. Enforce limits before transfer and during decoding. Label
  truncated content and prohibit editing a partial buffer.
- Keep Git mounts read-only. Show remote alias and revision when known.
  Resolving a `git://` URL can synchronize a remote. Keep that operation out of
  passive browsing and expose it separately if authorized.

### Upload, edit and recover

1. Choose files with a picker or drag and drop. Show destination, size, policy
   limits and conflicts before submission. Default to create-only. Offer rename
   or a separately authorized replacement. Show progress, cancel and per-file
   success or failure. Retry only unfinished items after checking their state.
2. Open an editable text file with a lazy-loaded, locally bundled editor.
   Evaluate CodeMirror 6 against the bundle and accessibility budget. Provide
   plain-text fallback, search, indentation, syntax highlighting and line/column
   errors. Preserve supported line endings. Reject unsupported encodings.
3. Validate syntax with bounded safe parsers. Apply a versioned schema only
   where one exists. Show a side-by-side or unified diff, destination and base
   revision. Warn on navigation with unsaved edits. Keep drafts in memory.
4. Save against the opened revision. If another writer changed the file,
   retain the draft and offer compare, reload or Save as. Never silently retry
   an overwrite. Confirm the stored revision and refresh just the affected folder.
5. Keep bounded protected revisions for editable roots. Restore by creating a
   new conditional revision. Record actor, time, worker, logical path, old/new
   revision and outcome. Keep file contents out of logs. Defer delete and bulk
   moves until retention and recovery policy are proven.

**Example change.** Edit a workflow, review its diff, save, then choose
**Open in Workflow**. Show the exact worker and revision. If execution cannot
pin or verify that content, block revision-specific launch. Saving never runs
a workflow. Treat templates and automation files as potentially executable
changes even when uploaded as text.

### Backend requirements

`norfab/core/worker.py` provides `list_files` (names including hidden entries),
`file_stat`, `serve_file` and `receive_file`. `norfab/core/client.py` provides
`fetch_file` and `upload_file`. Reuse worker targeting and transfer mechanics
where appropriate. A complete listing followed by one request per entry will
not scale. Add a bounded FileSharing directory operation with entry metadata
and a cursor, plus a bounded read operation for previews.

Define a worker-owned writable root outside inventory, keys, runtime data and
Git mounts. Require explicit publication and per-root permissions. Accept only
a configured root ID and relative entry names. Enforce containment on the worker
at open and commit, including symlinks, junctions and platform path variants.
Filter disallowed entries before pagination. Reject native paths, arbitrary
URLs and hidden or internal paths by default.

Stage uploads in private, quota-limited storage. Verify size and digest, then
commit on the destination filesystem with atomic create or conditional replace.
Serialize competing commits per target and check the revision inside that
operation. For roots with external writers, require storage-level conditional
writes or keep them read-only. Clean abandoned uploads on timeout and restart.
A failed transfer must leave the prior file intact. Keep existing native task
arguments unchanged. See the [FileSharing guide](../../../workers/filesharing/services_filesharing_service.md).

## Enterprise deployment and operations

The [current security boundary](../../../clients/clients_nfweb_overview.md#security-boundary)
assumes trusted access. Record an architecture amendment for a protected
deployment profile. Start with a TLS reverse proxy and organizational sign-in,
a private backend listener and verified identity on HTTP and WebSocket requests.
Block direct access that could bypass the proxy. Restrict origins, protect
state-changing requests against CSRF and expire streams when sessions end.
Keep new sensitive routes disabled until this profile is configured.

| Example grant | Allowed scope |
| --- | --- |
| Viewer | Approved summaries and component metadata |
| Investigator | Selected job details and redacted events within assigned services |
| File reader / editor | Separate list, preview, download, create, replace and restore rights per root |
| Operator | Explicit actions within approved services, workers and target sets |
| Administrator | Manage policy and deployment settings. Grant execution separately. |

Enforce policy on the server for every object and stream, including historical
data. Apply it to existing shared topology refresh and selection too. If users
have different device visibility, isolate collectors and history by authorized
scope or restrict the deployment to one common scope. A filtered sidebar alone
cannot protect shared snapshots. Keep broker credentials server-side.

Record decisions and outcomes in an access-controlled audit sink with correlation
IDs, retention and export policy. Redact secrets before sending results, errors,
logs or exports. Require a functioning audit path for writes. Track collector
age, request latency, denied actions, transfer failures and staging usage.
Document backup, restore, upgrade rollback and who investigates failed changes.

## Decisions for maintainers

| Decision | Recommended starting point | What it affects |
| --- | --- | --- |
| Who shares one NFWeb instance? | One trusted operations group per environment until scope isolation is verified | Device selection, caches, history and job visibility |
| Which files can be edited? | A dedicated automation workspace with one authoritative writer and protected revisions | Safe saves, replication and recovery |
| How should other clients appear? | Recent activity with explicit expiry unless clients supply presence signals | Privacy, broker changes and UI labels |
| Which actions ship first? | Approved read-only Nornir diagnostics, then reviewed workflow launches | Authorization, audit and operator training |
| How much history is required? | Retain existing short-lived monitoring. Send long-term analysis to an approved external store if needed | Capacity, privacy and retention costs |

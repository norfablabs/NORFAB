---
tags:
  - development
  - clients
  - web
  - topology
  - monitoring
---

# NFWeb Developer Guide

This is the working guide for developers and coding agents changing NFWeb. Read
it before editing `norfab/clients/nfweb`. It describes the current implementation,
the boundaries that must remain true, and the shortest safe workflows for extending
the client.

NFWeb is NORFAB's generic local web client. Its built-in applications are runtime
Monitoring and 3D Topology; neither defines the final scope of NFWeb.

## Start Here

For a new development session:

1. Read `AGENTS.md` for repository-wide commands and conventions.
2. Read the
   [NFWeb architecture decision](adr/adr_web_ui_topology_architecture.md) for accepted
   product and security boundaries. When planning terminal work, also read the
   [terminal design record](adr/adr_nfweb_browser_terminal_application.md).
3. Read the user-facing [NFWeb overview](../clients/clients_nfweb_overview.md),
   [monitoring dashboard guide](../clients/clients_nfweb_monitoring.md), and
   [topology application guide](../clients/clients_nfweb_topology.md).
4. Inspect the current working tree before editing. NFWeb may be under active
   development, and uncommitted files belong to the developer.
5. Treat the current source and tests as authoritative when this guide and the
   implementation differ. Update this guide when a deliberate architecture or
   contract change makes it stale.

## Preserve These Boundaries

Every NFWeb change must preserve these rules unless a new architecture decision
explicitly replaces them:

- NFWeb is a generic client and local application host. Monitoring and Topology
  remain namespaced applications.
- `nfcli --web-ui` is the only NFWeb launcher. Do not add an `nfweb` executable or
  another dedicated command-line utility.
- NFWeb connects through the native Python `NFPClient` to an existing broker. It
  does not start a broker or workers.
- NFWeb does not depend on the FastAPI worker. Do not route browser requests
  through a FastAPI service just to reach the fabric.
- The browser API exposes focused application operations. It must not expose a
  generic `service`, `task`, and `kwargs` job-execution endpoint.
- The listener binds to `0.0.0.0` by default and accepts reachable remote clients.
  Monitoring and Topology accept all origins without authentication.
- Chat and CLI sessions require a matching browser origin and a loopback
  connection. Never forward browser input to a system command interpreter.
- Production requires Python only. Node.js is a frontend development and release
  build tool.
- Frontend dependencies are pinned and bundled. Do not add runtime CDN assets.
- Use Mantine components and Tabler icons for general-purpose controls. Do not
  create bespoke buttons, selects, dropdowns, tabs, sliders, badges, or tooltips.
  Keep custom CSS focused on NFWeb layout and domain-specific visualization.
- Use ECharts through `echarts-for-react` for Monitoring charts. Do not build a
  separate React chart wrapper or use Sigma.js/Graphology for time-series and
  gauges; those libraries solve graph-network visualization, not dashboard charts.
- The topology application uses Vasturiano 3D visualization only. Do not add a 2D
  renderer or a 2D/3D mode.
- An empty device selection performs no topology collection.
- Operational failures remain visible. Do not fabricate topology, health, or
  metrics when a worker does not return data.
- Local application history is bounded. Topology defaults to a maximum three-hour
  retention window. Monitoring has the same maximum but keeps samples only in
  process memory and loses them on restart.

## Repository Map

```text
norfab/clients/nfweb/
|-- __init__.py
|-- application.py            Shared NFWeb application-module protocol
|-- config.py                 Shared NFWeb configuration
|-- runtime.py                nfcli lifecycle, module composition, shutdown
|-- server.py                 Shared Tornado host and browser security policy
|-- topology/
|   |-- application.py        Topology module lifecycle and route composition
|   |-- config.py             Topology application configuration
|   |-- models.py             Authoritative Python browser/storage contracts
|   |-- layers.py             NORFAB calls and layer adapters
|   |-- collector.py          Scheduling, caching, merge, publication
|   |-- history.py            Compressed SQLite snapshots and derived logs
|   `-- web.py                Topology HTTP, WebSocket, and broadcaster
|-- monitoring/
|   |-- application.py        Monitoring lifecycle and route composition
|   |-- config.py             Polling and in-memory retention configuration
|   |-- models.py             Presentation-oriented monitoring contracts
|   |-- collector.py          Existing-interface polling and bounded deque
|   `-- web.py                Monitoring HTTP, WebSocket, and broadcaster
|-- frontend/
|   |-- package.json          Pinned frontend tools and runtime dependencies
|   |-- package-lock.json     Reproducible dependency lock
|   |-- vite.config.ts        Development proxy and static build destination
|   `-- src/
|       |-- main.tsx          React entry point
|       |-- App.tsx           Shared shell and hash navigation
|       |-- TopologyGraph.tsx Lazy-loaded Vasturiano/Three.js graph
|       |-- api.ts            Typed HTTP and WebSocket client
|       |-- graphModel.ts     Graph identities, styling, and curve helpers
|       |-- types.ts          Manual TypeScript mirror of Python contracts
|       |-- components/       Mantine toolbar, navigation, inspector, timeline
|       |-- monitoring/       ECharts runtime monitoring view
|       `-- styles.css        NFWeb layout and domain presentation
`-- static/                   Generated production assets served by Tornado

tests/clients/nfweb/
|-- test_config.py            Strict configuration and safety defaults
|-- test_collector.py         Worker payloads, adapters, merge, failures, events
|-- test_history.py           Retention, scope filtering, persistent logs
|-- test_monitoring.py        Status merging and in-memory retention
|-- test_server.py            Routes, request policy, static assets
`-- test_frontend_contracts.py Python/TypeScript fields and packaged assets
```

Do not edit `norfab/clients/nfweb/static` by hand. `npm run build` deletes and
regenerates that directory from `frontend/src`.

## Understand the Runtime

`norfab/utils/nfcli.py` handles `--web-ui` and calls
`norfab.clients.nfweb.runtime.serve()`.

The runtime performs this lifecycle:

```text
nfcli --web-ui
  -> load the normal NORFAB inventory
  -> validate client.nfweb with NFWebConfig
  -> create the native client named "nfweb"
  -> open __norfab__/nfweb/nfweb.sqlite
  -> compose Topology and Monitoring application modules
  -> validate and create the Tornado application
  -> listen on the configured host (0.0.0.0 by default)
  -> start Monitoring polling and scoped Topology collection
  -> optionally open the browser
  -> on first Ctrl+C: stop HTTP, modules, SQLite, and native client
  -> on second Ctrl+C: force process exit if graceful cleanup is stuck
```

The `NorFab` object is used to load inventory and create the client. NFWeb does not
call `nf.start()` and therefore does not start local topology processes.

### Configuration Ownership

`client.nfweb` contains shared runtime configuration. Each application owns a
nested configuration model:

```yaml
client:
  nfweb:
    host: 0.0.0.0
    port: 9005
    open_browser: true
    footer:
      message: "Managed by the Network Automation team"
      fastapi_url: "http://127.0.0.1:8000/docs"
      docs_url: "https://docs.norfablabs.com/"
      github_url: "https://github.com/norfablabs/NORFAB"
    monitoring:
      collection_interval: 5
      retention_minutes: 180
      request_timeout: 10
    topology:
      devices: []
      collection_interval: 30
      inventory_refresh_interval: 300
      retention_minutes: 180
      request_timeout: 60
      netbox_workers: any
      nornir_workers: all
      layers:
        topology: true
        lldp: true
        bgp: true
        interfaces: true
```

All configuration models use `extra="forbid"`. Do not silently accept unknown
settings.

`footer` is shared shell configuration. Only these display-safe fields are
returned by `/api/v1/config`; application configuration and broker details must
not be exposed to the browser. A `null` footer URL hides its pictogram link.

## Follow Topology Data Through the System

The topology data path is:

```text
NetBox and Nornir workers
  -> layer adapters produce LayerPatch values
  -> TopologyCollector merges patches into TopologySnapshot
  -> TopologyHistoryStore compresses and stores the snapshot
  -> TopologySnapshotBroadcaster publishes it over WebSocket
  -> React filters the snapshot and updates ForceGraph3D
```

### Discovery Is Separate From Collection

Device discovery calls only Nornir `get_nornir_hosts`. NetBox-only devices are not
selectable. Discovery does not collect graph data; collection begins only after
the operator applies a non-empty selection or `topology.devices` supplies a
startup scope.

Changing the selected devices validates them against discovery, sorts and
deduplicates them, clears all layer caches, and immediately performs a forced
collection. Clearing the selection clears the active view and stops later
periodic cycles from submitting work.

### Worker Calls

| Purpose | Service and task | Important kwargs |
| --- | --- | --- |
| Discover Nornir devices | `nornir.get_nornir_hosts` | none |
| Seed selected devices | `nornir.get_inventory` | `FL=[...]` |
| Intended topology | `netbox.get_topology` | `devices=[...]` for the active scope |
| Observed adjacency | `nornir.parse_ttp` | `get="lldp_neighbors"`, `FL=[...]` |
| BGP sessions | `nornir.parse_ttp` | `get="bgp_neighbors"`, `FL=[...]` |
| Resolve BGP peer IPs | `netbox.crud_read` | unresolved IP addresses only |
| Interface state | `nornir.parse_ttp` | `get="interfaces_status"`, `FL=[...]` |

Use these exact TTP getter names. In particular, interface collection uses
`interfaces_status`.

`_submit_job()` always uses the native client's asynchronous `submit_job()` API and
retains events from the returned future. Worker errors become
`TopologyCollectionError` values; usable results from other workers remain in a
partial snapshot.

### Scheduling and Caching

`TopologyCollector` submits native NORFAB jobs with `submit_job` and asynchronously
waits for their futures without blocking Tornado's event loop. An `asyncio.Lock`
prevents overlapping topology collection cycles.

Adapters run in dependency order:

1. scoped Nornir inventory;
2. scoped NetBox topology;
3. LLDP;
4. BGP;
5. interface observations.

Inventory populates the IP-to-device map before BGP resolution. Each adapter has
an independent cache timestamp. Normal periodic collection reuses a fresh cache;
the Refresh action calls `collect(force=True)` and bypasses every layer cache.

Do not add another independent browser-owned polling loop. One collector is shared
by all browser tabs. Layer collection remains ordered so inventory address mapping
is available to BGP and SSH sessions are not used by concurrent layer jobs.

`_submit_job()` drains each future's events without blocking while the job runs.
`CollectionContext.emit_event()` retains events and forwards them to the collector's
log callback. The topology WebSocket emits `log` frames containing `TopologyLogEntry`
values before the final `snapshot` frame. Layer start/completion events include
elapsed milliseconds to distinguish slow collection stages. Streamed event IDs use
the eventual snapshot ID and event index, matching history-derived entries so the
browser can merge them without duplication. Events become persistent only when
the completed snapshot is inserted.

## Keep Graph Contracts Stable

The Pydantic models in `topology/models.py` are the authoritative contracts for
storage and browser responses. `frontend/src/types.ts` is a manual mirror. A field
change is incomplete until both sides and their tests are updated.

### Node Rules

- `TopologyNode.id` is the stable merge and ForceGraph identifier.
- A node can belong to multiple layers.
- Duplicate nodes merge by ID. Health becomes the worst reported health, layers
  are unioned, and stronger device metadata replaces placeholder metadata.
- Nodes have no inferred kind. Unresolved BGP addresses use the IP as their ID.
- Every node carries a sorted union of `netbox`, `nornir`, and `live-lldp`
  origins.
- Do not use labels as IDs unless the worker contract guarantees the label is the
  canonical device identity.

### Link Rules

- `TopologyLink.id` is the merge identity.
- Physical link IDs include normalized device and interface endpoints. BGP link
  IDs use normalized session addresses.
- `_link_id()` sorts its two `device:interface` endpoints. LLDP reverse
  advertisements with exactly matching names therefore produce one link.
- `source` and `target` are required by ForceGraph but do not automatically mean a
  relationship is directional. LLDP and physical cables are undirected.
- Exact normalization matters. `Ethernet1` and `Eth1`, or a short hostname and an
  FQDN, create different endpoint IDs. Add an explicit normalization policy and
  tests before trying to collapse those variants.
- NetBox, cached Nornir connections, and live LLDP relationships with matching
  endpoints merge into one topology link and union their origins. BGP remains a
  protocol layer.
- Multiple real connections between the same devices remain distinct in the
  snapshot and inspector because interface names are part of their IDs.
- The interfaces adapter creates observations, not standalone graph links. During
  merge, an observation decorates a matching link endpoint with health,
  attributes, and metrics. The frontend therefore excludes `interfaces` from the
  graph-layer visibility controls.

For rendering, the frontend bundles links by unordered node pair and layer. All
LLDP records between two nodes become one LLDP link, all NetBox records become one
NetBox link, and all BGP records become one BGP link. Different layers receive
parallel curves and remain independently selectable. Each rendered bundle keeps
its raw member records for inspection, reports their count, uses their worst
health, and uses their highest utilization for link width. Link colour represents
the discovery layer. Node colour and the inspector carry health.

### Snapshot Rules

Snapshot status is derived after merging:

- `complete`: graph data and no errors;
- `partial`: graph data plus one or more errors;
- `failed`: errors and no graph data;
- `empty`: neither graph data nor errors.

Unknown values must remain unknown. Do not turn a missing rate, utilization, or
state into zero or healthy.

## Work With History and Logs

The generic database is:

```text
<inventory-base>/__norfab__/nfweb/nfweb.sqlite
```

Topology owns the `topology_snapshots` table. Each row stores a timestamp and a
zlib-compressed JSON representation of the complete `TopologySnapshot`.

History and logs are filtered by an exact, sorted device list. Logs are not stored
in a second table. `TopologyHistoryStore.logs()` derives terminal entries from the
events and errors embedded in retained snapshots and returns at most 300 entries.

Cleanup runs when the store opens and after every insert. The configuration model
prevents retention beyond 180 minutes.

For a future application, add application-owned tables inside the same generic
database. Do not name the database after topology, and do not reuse the topology
snapshot table for an unrelated domain model.

## Follow Monitoring Data Through the System

Monitoring is deliberately smaller than Topology and does not use the database:

```text
broker get_stats + worker get_stats + local client get_stats
  -> MonitoringCollector creates one MonitoringSnapshot
  -> bounded deque retains at most the configured three-hour window
  -> MonitoringBroadcaster publishes the sample over WebSocket
  -> ReactECharts redraws gauges, trends, and worker comparisons
```

Worker selection separately calls the existing worker `job_list` task through a
namespaced NFWeb endpoint. NFWeb aggregates its bounded result for the horizontal
worker database card; no worker implementation or worker database schema is
changed.

The collector also reads process resources, message counters, and aggregate job
statistics directly from the local NFWeb process and native client. Collection runs in `asyncio.to_thread()` so
the synchronous native calls do not block Tornado. One `asyncio.Lock` prevents
overlapping cycles. Keep the polling sequential and direct unless measurements
show a real need for more scheduling complexity.

`MonitoringComponent` and `MonitoringSnapshot` in `monitoring/models.py` are the
authoritative browser contracts. `frontend/src/types.ts` mirrors them. Missing
worker watchdog data must stay `null`; the broker registration row remains useful
and should not be discarded or filled with invented values. Add a snapshot error
that names every worker with an absent, failed, or incomplete resource response;
the frontend displays these errors in the Fabric observability toolbar.

History is a bounded `deque`, pruned both by sample count and exact timestamp. It
must remain non-persistent: do not add a monitoring table, journal, log replay, or
restart restoration. The dashboard shows message and keepalive counters available
from existing interfaces; it does not inspect or retain protocol payloads.
The browser merges HTTP history, interval reads, and WebSocket samples by
`collected_at`, deduplicates them, and never replaces the latest sample with an
older response. WebSocket URLs follow the page scheme (`ws://` for HTTP and
`wss://` for HTTPS).

## Use the Browser API Deliberately

Current routes are:

| Method | Route | Purpose |
| --- | --- | --- |
| `GET` | `/api/v1/health` | Shared runtime and application health |
| `GET` | `/api/v1/config` | Display-safe shared footer configuration |
| `GET` | `/api/v1/monitoring/snapshot` | Latest in-memory monitoring sample |
| `GET` | `/api/v1/monitoring/history` | Retained in-memory samples |
| `POST` | `/api/v1/monitoring/refresh` | Request an immediate sample |
| `GET` | `/api/v1/monitoring/workers/{name}/database` | Summarize the selected worker's recent `job_list` result |
| WebSocket | `/api/v1/monitoring/stream` | Latest and newly completed samples |
| `GET` | `/api/v1/topology/devices` | Nornir device discovery and active scope |
| `POST` | `/api/v1/topology/selection` | Apply a scope and collect when non-empty |
| `POST` | `/api/v1/topology/refresh` | Force a cache-bypassing collection |
| `GET` | `/api/v1/topology/history` | Timestamped snapshot entries for the active scope |
| `GET` | `/api/v1/topology/snapshots/{id}` | One stored snapshot |
| `GET` | `/api/v1/topology/logs` | Up to 300 retained terminal entries |
| WebSocket | `/api/v1/topology/stream` | Latest and newly completed snapshots |
| WebSocket | `/api/v1/terminal/session` | One NFCLI process per connection |
| WebSocket | `/api/v1/ai/session` | One local chat conversation per connection |

Monitoring and Topology routes do not validate the browser origin. Static
assets receive a restrictive content security policy.

Add new endpoints under an application namespace. Add the Python handler, route,
frontend method, TypeScript response type, and server test in one change.

## Worker jobs

`jobs.py` serves three loopback-only GET endpoints. `/api/v1/jobs/services`
lists distinct services from broker `show_workers`. `/api/v1/jobs` calls
`job_list(last=100)` once for all services or once per selected service.
It merges returned windows by parsed `received_timestamp` and sends at most
100 rows. `/api/v1/jobs/detail` calls `job_details` on the specified worker
with results enabled and events disabled.

The live Jobs browser test uses a disposable NFWeb server. Register two
DummyService workers named `dummy-a` and `dummy-b`, broadcast `get_version`
51 times to both and set `NFWEB_TEST_JOBS_PORT` to the local HTTP port.
Run `npm run test:e2e -- jobs.spec.ts` from the frontend directory.

## Terminal sessions

`CliView.tsx` keeps one mounted xterm.js terminal and WebSocket per tab.
Use Mantine's `display-none` mode so hidden tabs keep their connections.
Closing a tab releases its session. Leaving CLI releases every tab.

To run the live CLI test, set `NFWEB_TEST_CLI_PORT`
for a disposable local NFWeb instance with two free sessions. Run
`npm run test:e2e -- cli.spec.ts` in the frontend directory. The test is
skipped without these settings.

`terminal.py` accepts an initial JSON message with rows and columns. Subsequent text
frames carry keyboard input and binary frames carry JSON resize messages. Output
is terminal text, including ANSI controls. The fixed Python entry point
`shell.py` mounts the existing NFCLI models and plugins. Only the server supplies
the inventory, base directory and active broker endpoint. Keep process-global
NFCLI state out of Tornado. See the [CLI setup](../clients/clients_nfweb_overview.md#nfcli).

## Understand the Current Frontend

The current frontend has one shared component system:

- `main.tsx` mounts one React application in strict mode inside `MantineProvider`
  and behind a fatal error boundary.
- `api.ts` owns JSON requests and WebSocket reconnection.
- `types.ts` mirrors the Pydantic browser contracts.
- `App.tsx` owns the shared shell and hash navigation. The page list in
  `components/ApplicationNavigation.tsx` supplies navigation and titles.
- `TopologyView.tsx` owns the graph, inspector, timeline and toolbar. After the
  first visit it preserves filters and replay state while the graph unmounts.
  A graph-local error boundary keeps snapshot inspection available when the
  renderer fails. Test the actual renderer with WebGL enabled and disabled.
- `monitoring/DashboardView.tsx` shares `useMonitoring.ts` with Dashboard and Monitoring.
  `monitoring/Dashboard.tsx` renders the latest sample without additional requests.
  The lazy-loaded `MonitoringView.tsx` owns charts and the selected worker job summary.
- `TopologyGraph.tsx` isolates the imperative Vasturiano/Three.js integration and
  is loaded only when the topology view is rendered.
- `graphModel.ts` contains renderer-independent graph identities and calculations.
- Mantine supplies common controls and interaction states; `styles.css` owns the
  shell grid and domain-specific graph, inspector, and terminal presentation. Do
  not target Mantine's internal class names from this stylesheet.

### Frontend Stack

`frontend/package.json` and `frontend/package-lock.json` are the source of truth
for frontend versions. The current stack is:

| Concern | Technology | Responsibility |
| --- | --- | --- |
| UI runtime | React and React DOM `19.2.8` | Component rendering, state, and browser mounting |
| Language | TypeScript `7.0.2` | Static checking for components, graph models, and API contracts |
| Component system | Mantine Core and Hooks `9.5.2` | Standard controls, layout primitives, overlays, themes, and interaction hooks |
| Icons | Tabler Icons React `3.46.0` | Consistent application and footer pictograms |
| Topology renderer | React Force Graph 3D `1.29.1` | React integration for the interactive 3D topology |
| 3D engine | Three.js `0.185.1` | WebGL rendering and graph scene objects |
| Monitoring charts | ECharts `6.1.0` and ECharts for React `3.0.6` | Gauges, time series, data zoom, and worker comparisons |
| Build tooling | Vite `8.2.2` with the React plugin `6.1.0` | Development server, module bundling, and hashed production assets |
| Unit tests | Vitest `4.1.11` | Component, graph-model, and regression tests without a browser |
| Browser tests | Playwright `1.62.1` | Chromium end-to-end tests for the rendered application and its controls |

The browser entry point imports Mantine's base stylesheet before NFWeb's
`styles.css`. Use Mantine components and their public props for general-purpose
controls. Use Tabler icons for application actions. Reserve custom CSS and React
components for NFWeb-specific layout, topology, inspector, and terminal behavior.

Vite writes the production bundle to `norfab/clients/nfweb/static`. The Python
server serves those committed assets directly, so production does not require
Node.js or a CDN. The topology renderer and Monitoring view are lazy-loaded so
their visualization libraries remain outside the initial application bundle.

The left navigation follows Mantine UI's nested-navbar pattern for generic NFWeb
applications and remains a fixed-width shell column. The header brand links to the default dashboard.
The URL hash selects a page. Topology controls, including
the snapshot selector, return-to-live action, and trailing stream-status badge,
belong in one non-wrapping, horizontally scrollable application toolbar, not the
navigation panel. Search stays pinned at the header’s right edge next to the inspector. Link controls use compact Mantine menus. **Topology** is a union
multi-select for NetBox, Nornir connections, LLDP, and circuits. **Protocols**
contains BGP and is the extension point for later protocol layers. **Stats** is a
single-value choice between Off, Traffic, Errors, and Flaps. The remaining
desktop content width is split 80% for the topology stage and 20% for the
inspector, and the inspector spans into the top-right corner above its content.
The graph-control group includes a bloom toggle implemented with Three.js
`UnrealBloomPass`; bloom is off by default and allocates its pass only when enabled.
Search text is a draft until the user presses Enter or clicks
the magnifying-glass button. Applying a search keeps every node and link allowed
by the layer and health filters visible, then enlarges and brightens only directly
matching nodes or links. Node-name matches do not spread to adjacent links or
neighbouring nodes. Clicking the active
magnifying glass disables the highlight without discarding the typed query.
Every inspector tab uses the same Mantine searchable, sortable table composition;
add domain columns and row adapters instead of another details layout. A shared
footer owns the configured message and external resource pictograms. Only implemented
applications appear in navigation; a mobile menu button toggles the existing sidebar.

Monitoring uses Mantine for cards, alerts, selects, buttons, and badges.
It registers only the required ECharts charts/components and Canvas renderer through
`echarts/core`, then passes options directly to `echarts-for-react/esm/core`.
Avoid a local abstraction
until more than one monitoring view has concrete shared requirements. Aligned
worker CPU and memory comparisons use the same worker order. The bottom worker
selection drives separate CPU and memory time series, while the adjacent job bar
chart stacks positive `FAILED`, `STARTED`, `COMPLETED`, and `STALE` count changes
between retained native-client database samples. It must not infer exact job
transitions because the aggregate database statistics do not contain a transition
journal.
The selected worker also drives a full-width database status card below those
charts. Selecting a worker or completing a manual Refresh reloads that card and
shows its retrieval time. Requests remain independent of periodic snapshot collection
and failures remain local to the card. Monitoring scrolls vertically rather than
shrinking chart containers to fit the viewport.
Comparison charts rank workers by CPU percentage plus memory relative to the
largest current worker and show ten rows at a time. React owns one shared worker
window for both charts so vertical scrolling stays synchronized; each new sample
resets that window to the newly ranked top ten instead of retaining stale,
chart-local ECharts zoom state. The dashboard refresh selector
reads the latest shared sample every 5, 10, 30, or 60 seconds without changing the
server's configured collection interval or starting another collection. Manual
refresh requests that overlap the server collector are coalesced onto the latest
completed sample and must not return a routine `409` warning.
The fabric consumption row derives stacked broker and per-worker CPU and memory
series entirely from retained `MonitoringSnapshot` history. React owns their
shared time-axis zoom so chart-local ECharts state cannot drift; it must not issue
additional worker requests. Historical series retain workers that disappear from
the latest sample and render a gap after their final observation.

### Live and Historical State

The frontend retains the newest WebSocket snapshot separately from the frame being
displayed. In live mode, new frames update the graph. Selecting history from the
top bar's timestamp dropdown disables live display without stopping collection.
Return to live selects the newest known snapshot.

Collection logs arrive during collection, are merged by stable entry ID, and are
bounded to 300 lines in browser memory. The terminal follows new entries while
scrolled to the bottom and preserves the position when the operator scrolls up. The initial `/logs` request restores retained events after page reload.

### Vasturiano and Three.js Rules

`react-force-graph-3d` wraps an imperative Three.js graph. Follow these rules:

- Pass graph data through the React `graphData` prop.
- The React ref exposes animation, camera, force, and refresh methods, but it does
  **not** expose the underlying library's `graphData()` getter. Calling
  `graphRef.current.graphData()` causes a runtime `TypeError`.
- Vasturiano mutates node objects with `x`, `y`, `z`, velocity, and resolved link
  endpoints. Use `endpointId()` whenever a link endpoint may be either a string or
  a mutated node object.
- `renderedGraphData` retains the actual object passed to the graph so callbacks
  can read mutated coordinates safely.
- `positions` stores coordinates by stable node ID before a live snapshot is
  replaced.
- Pausing layout pins nodes through `fx`, `fy`, and `fz`. Starting layout removes
  those fields and reheats the D3 force simulation.
- Layout distance changes the link force's `distance` parameter. It is not camera
  zoom. The renderer bounds charge repulsion to three link distances and adds weak
  attraction toward the origin so disconnected components do not drift far apart.
- Configure graph forces in `TopologyGraph` after the lazy renderer mounts, rather
  than assuming its ref exists in an App snapshot effect.
- Fit the initial camera after rendered node transforms update and again when the
  layout settles. Use padding bounded by the actual viewport. Avoid fixed-delay
  fitting: a slow mount or still-running simulation can invalidate that fit.
- Stop initial fitting on OrbitControls' `start` event to respect user interaction.
  Fit state resets on a renderer mount or device-scope change, not every snapshot.
- Pausing the view stops rendering animation. It is separate from pausing the
  force layout.
- Node labels are Three.js sprites added with `nodeThreeObjectExtend`; they do not
  replace the selectable node sphere.
- Do not recreate the graph solely to update controls or a snapshot. Preserve the
  camera, selection, and saved coordinates.

LLDP and physical cabling remain undirected topology relationships. When Traffic
statistics are selected, a link with interface telemetry is rendered as two
shallow curved visual lanes around that one relationship. The overlay applies to
physical topology links, leaving BGP peerings on their own layer paths. Forward
traffic uses source output or target input telemetry; reverse traffic uses target
output or source input telemetry. Particle speed is bounded and proportional to
the reported bit rate, with utilization as a fallback. Lane color changes at
warning and critical utilization thresholds. The reverse visual lane has zero D3
link-force strength, so enabling traffic does not add another physical
relationship to the layout. Errors uses input, output, and CRC counters. Flaps is
green through 10 transitions, yellow through 100, and red above 100. Links without
the selected statistics remain visible in subdued grey; unknown values are never
invented. Node spheres are fully
opaque and use the same green, yellow, red, and gray health palette shown in the
States dropdown. Traffic retains a separate teal, amber, and pink scale.

## Maintain Frontend Presentation and Performance

Keep React, Mantine, Tabler, ECharts, and the existing 3D topology renderer. Use
neutral charcoal surfaces, readable operational text, small consistent corner
radii, and restrained orange branding based on the NORFAB logo. Theme values live
in `frontend/src/main.tsx`; coordinate CSS and chart colors with that theme.
Brand accents must remain distinct from health, severity, topology-layer, and
traffic colors. Do not communicate status through color alone.

### Layout and Interaction

- Keep Monitoring vertically scrollable and prevent chart cards from shrinking
  below a readable height. Wrap controls on narrow screens and provide explicit
  keyboard and touch access to application navigation.
- Preserve `#monitoring` and `#topology`, active-application browser titles, device
  scope, filters, history/live selection, and access to collection failures.
- Keep fabric-wide job activity clearly labelled. Selecting a worker does not
  turn client-database job activity into worker-specific activity.
- Manual Monitoring Refresh also reloads the selected worker's recent-job summary;
  retain its retrieval timestamp without adding an expensive polling loop.
- Bloom defaults to off. `TopologyGraph` allocates its postprocessing pass only
  while enabled and disposes it when disabled. Keep it optional and measure GPU
  cost before claiming a rendering improvement.

The current sidebar, Network and NorFab groups, toolbar, and topology/inspector split
remain the implemented layout. Header navigation, an independent Events panel, and regrouped Filters/Display controls are deferred
design proposals. Revisit them as deliberate changes with browser coverage;
collection events must remain accessible with no object selected.

### Bundles and Dependency Cleanup

Monitoring uses `echarts/core` and `echarts-for-react/esm/core`, registering the
needed chart types, components, and renderer explicitly. Keep this modular import
path rather than importing all of ECharts. Validate all seven charts, tooltips,
legends, worker/time zoom, resize, and repeated mount/unmount after import changes.
An earlier CommonJS core-entry experiment built successfully but failed at
runtime, so a successful build alone is insufficient verification.

Selective Mantine CSS imports remain a possible optimization, not an established
saving. Cover portals, overlays, focus states, controls, and error paths before
changing the full stylesheet import. Preserve dependencies used indirectly:
`@mantine/hooks` is a Mantine peer dependency, Three.js supports graph objects and
postprocessing, and generated static assets support Python-only deployment.
Check dynamically generated selectors and lazy imports before deleting apparently
unused CSS or modules. Rebuild generated assets rather than pruning them by hand.

Record comparable production bundle sizes before and after an optimization.
Compressed file size does not establish production HTTP transfer behavior, and
smaller bundles do not prove runtime speedups. Profile frame time, memory, and
update behavior separately; use the
[NFWeb scale-test environment](adr/adr_nfweb_scale_test_environment.md) for large
topologies.

### Deferred Lifecycle Work

Application-specific startup and subscriptions need a separate review: opening
Monitoring can still initialize topology requests and its stream through the
shared shell. Before limiting work to the active view, define cleanup and
resynchronization on return and preserve scope, selection, filters, and history.
Verify that switching views does not create duplicate subscriptions.

Monitoring combines WebSocket delivery with interval reads. Do not remove polling
without proving recovery from disconnects and silently stale streams. Measure
healthy-stream request counts and test reconnect, reconciliation, and stale-data
handling before selecting one primary update path.

## Run a Development Environment

NFWeb needs an existing broker and the workers used by the selected applications.
Start those processes separately, then run from the repository root:

```bash
uv run nfcli --inventory tests/nf_tests_inventory/inventory.yaml --web-ui
```

NFWeb binds to `0.0.0.0:9005` by default and opens the loopback URL
`http://127.0.0.1:9005` for local CLI access. Use `open_browser: false` while restarting the backend
frequently, or set `host: 127.0.0.1` for loopback-only development.

For frontend dependencies and a production-style build:

```bash
cd norfab/clients/nfweb/frontend
npm ci
npm test
npx playwright install chromium
npm run test:e2e
npm run typecheck
npm run build
```

Playwright starts an isolated Vite server on `127.0.0.1:4173`. Its checked-in
fixtures mock the browser API and application WebSockets, so browser tests do not
require a running broker or worker. Run `npm run test:e2e:headed` to observe the
same tests in a visible Chromium window.

The build output goes directly to `../static`. A backend restart is required for
Python changes. A hard browser refresh loads a newly hashed frontend bundle after a
frontend build.

Vite development mode runs on `127.0.0.1:5173` and proxies `/api` to port 9005:

```bash
cd norfab/clients/nfweb/frontend
npm run dev
```

When changing live delivery, verify both HTTP requests and the relevant application
WebSocket; do not assume that a working HTTP proxy proves WebSocket upgrades work.

## Verify Changes

Run focused checks from the repository root:

```bash
uv run pytest tests/clients/nfweb -q
```

For frontend changes:

```bash
cd norfab/clients/nfweb/frontend
npm test
npm run build
```

`npm run build` runs both TypeScript projects before Vite creates production
assets. The large WebGL renderer is emitted as a lazy chunk, keeping it out of the
initial application bundle. Set `NFWEB_SOURCEMAPS=true` to emit hidden source maps
for a diagnostic build; production builds omit them by default.

Before publishing a Python package, run the repository packaging workflow:

```bash
uv run inv package-build
```

This compiles the NFWeb frontend, removes the generated `frontend/node_modules`
directory, and then builds the wheel and source distribution. It runs `npm ci` first when dependencies are not installed.
Use the ordinary `npm run build` during frontend development because it keeps the
dependencies available for subsequent builds and tests.

For documentation changes:

```bash
uv run inv docs-build
```

Also run the smallest relevant repository check for shared code changes. For
example, changing `ClientConfig` or NFCLI launch behavior is broader than the
NFWeb-focused test suite.

### Minimum Test Matrix

| Change | Required verification |
| --- | --- |
| Config field | Config validation test and NFWeb tests |
| Adapter or worker payload | Collector fixture with success, missing data, and worker error |
| Merge or identity rule | Forward/reverse and multi-link tests with exact IDs |
| History schema or retention | Round trip, scope filtering, cleanup, and restart behavior |
| Monitoring sample or retention | Existing-interface payload merge, missing data, exact cutoff, and no persistence |
| HTTP or WebSocket contract | Server test plus matching TypeScript type |
| React calculation or formatting | Vitest, type-check, and production build |
| WebGL graph lifecycle | Production build and browser validation |
| Packaged asset behavior | Build, serve through Tornado, and hard-refresh test |
| Documentation navigation | MkDocs build |

Focused Vitest coverage exists for graph calculations and inspector formatting.
Playwright coverage lives in `frontend/e2e/topology.spec.ts` and
`frontend/e2e/monitoring.spec.ts`, including topology interactions, chart layout,
selected-worker refresh, and mobile application switching. These fixtures do not
establish live-fabric behavior or large-topology performance; also validate graph
lifecycle changes in a WebGL-capable browser.

For layout changes, check 1440 x 900, 1366 x 768, 1024 x 768, and 390 x 844. Use
more than ten workers to exercise chart windowing, long names, multiple history
samples, missing metrics, errors, and disconnected streams. Confirm that every
chart remains reachable, controls work with keyboard and touch, failures are
visible without a selection, and the page has no unintended horizontal overflow.
Exercise legends, zoom, resize, repeated mount/unmount, and application switching;
capture browser console errors. Include a run against generated production assets
when changing bundling or lazy loading, since Vite development mode can hide
production-only import failures.

## Use Focused Change Playbooks

### Add or Change a Topology Field

1. Update the appropriate model in `topology/models.py`.
2. Populate or merge it in `layers.py` or `collector.py`.
3. Update `frontend/src/types.ts`.
4. Update filtering, rendering, or inspector code only where the field is used.
5. Add a collector or server assertion for the serialized value.
6. Build the frontend and update user documentation when behavior changes.

### Add a Topology Layer

1. Add a strict configuration switch.
2. Implement `TopologyLayerAdapter` and return a `LayerPatch`.
3. Choose stable node and link identities before adding presentation code.
4. Add it to `enabled_adapters()` in dependency order.
5. Add its label and colour to the frontend.
6. Test worker failures, partial payloads, deduplication, and merge behavior.
7. Document its NORFAB source and operational meaning.

Do not make an independent scheduler or database for a layer. Those are
application responsibilities.

### Add a Browser Operation

1. Confirm the operation is narrowly scoped to one application.
2. Add a Tornado handler under `/api/v1/<application>/...`.
3. Validate the operation's input and return a presentation-oriented response.
4. Add the matching method and type in `api.ts` and `types.ts`.
5. Add success, invalid input, conflict, and cross-origin tests as applicable.

### Add or Change a Monitoring Metric

1. Add and document the value in the appropriate Pydantic model in
   `norfab/core/monitoring.py`.
2. Add the presentation field to `monitoring/models.py` and `frontend/src/types.ts`.
3. Merge it in `MonitoringCollector.collect_once()` without inventing fallbacks.
4. Add it directly to the existing ECharts options, details, or worker table.
5. Extend collector, server, and contract-parity tests.

Do not introduce broker instrumentation, payload capture, a telemetry journal, or
a database merely to add a dashboard metric. Such work requires a separate design
decision because it changes the deliberately lightweight monitoring boundary.

### AI Chat

`ai.py` restricts the session to same-origin HTTP on loopback. Chat lists all
keys in `client.agent_profiles` and rejects unknown names. Local users share
the client's privileges, including access to tools that can make changes.

`ChatView.tsx` lazy-loads assistant-ui and uses `useExternalStoreRuntime`
to display the current WebSocket conversation. Only the new prompt and profile
go to the server. Render replies with GitHub-flavored Markdown, suppress HTML
and images, and keep prompts and errors as plain text.

Chat opens a socket on first visit and replaces it for each new conversation.
Pass the server-generated thread ID to every native invocation.
The client caches agents by name, so changing the default thread would affect
other tabs. Keep agent work off Tornado's event loop and wait for active turns
before destroying the client.

### Add Another NFWeb Application

1. Create an application-owned Python package, models, configuration, and state.
2. Add namespaced routes and contracts; do not expose raw worker results.
3. Reuse the shared native client, network listener, optional database location,
   browser policy, and lifecycle.
4. Give the application its own persistence only where required; in-memory state
   is sufficient for disposable monitoring history.
5. Add a frontend view and navigation entry without forcing its domain into
   topology models.
6. Register the module in `runtime.py`; the shared server discovers its routes,
   health, startup, and shutdown behavior through `NFWebApplicationModule`.

The Python host is application-neutral. The current frontend uses a small hash-based
view selection between Monitoring and Topology. Keep it direct until additional
applications require a more general registry or router.

## Troubleshoot Efficiently

### Collection Finishes but the Graph Is Empty

Check, in order:

1. the active selected-device count;
2. snapshot status and node/link counts;
3. Collection events and layer errors;
4. active search, health, and layer filters;
5. raw worker payload shape against the adapter fixture;
6. browser console errors.

A successful job does not guarantee its payload matches the adapter's expected
shape.

### Multiple Connection Records Appear

Physical records with the same normalized endpoints merge and union their
origins. Rendered links are then bundled per device pair and layer, while the
inspector retains parallel interface records. Inspect each record's `layer`, ID,
origin, device names, and interface names. Common valid cases are:

- separate data and management links;
- two real parallel interfaces.

For reverse LLDP advertisements, canonical IDs are identical when device aliases
resolve uniquely to the selected scope and interfaces use a supported common short
or long spelling. If they are not, compare hostname qualification, ambiguous
aliases, and vendor-specific interface names. Do not deduplicate the stored data
by device pair because real parallel interfaces must remain distinct.

### The Graph Rearranges on Every Snapshot

Confirm that node IDs remain stable, coordinates are saved before replacing the
snapshot, and new `graphData` nodes receive saved coordinates. Do not call
`zoomToFit()` on every update.

### The Browser Loads an Old UI

Run `npm run build`, inspect `static/index.html` for the new hashed asset name, and
hard-refresh the browser. Static hashed assets are immutable; the HTML shell is
served with `no-cache`.

### The WebSocket Disconnects

Confirm the backend is running and inspect the browser network panel. The frontend
reconnects with exponential backoff up to ten seconds.

## Known Gaps

Keep these visible when planning work:

- View selection is intentionally a small hash-based switch rather than a routing
  dependency; revisit it only when navigation requirements become more complex.
- TypeScript contracts remain manually authored, although an automated field-level
  parity test now prevents silent drift from the authoritative Pydantic models.
- Playwright covers selected topology and Monitoring interactions, but large-graph
  GPU behavior, long-session memory, and full accessibility still need dedicated
  validation.
- The lazy WebGL chunk remains inherently large; it is excluded from the initial
  application bundle and covered by an explicit Vite warning threshold.
- LLDP canonicalization covers case, FQDN variants, whitespace, and common
  interface abbreviations. Ambiguous device aliases and vendor-specific interface
  spellings are deliberately preserved rather than guessed.

Do not solve these gaps incidentally during an unrelated change. Make the smallest
coherent change, add tests for the intended behavior, and update this list when a
gap is deliberately resolved.

## Definition of Done

Before handing NFWeb work to another developer or coding agent:

- requested behavior is implemented without weakening the boundaries above;
- Python and TypeScript contracts agree;
- focused Python tests pass;
- the frontend production build passes when frontend source changed;
- generated static assets are updated when frontend source changed;
- browser behavior is manually checked for graph lifecycle changes;
- user documentation and this guide reflect changed behavior;
- unrelated working-tree changes are preserved;
- the handoff states what changed, what was verified, and any remaining limitation.

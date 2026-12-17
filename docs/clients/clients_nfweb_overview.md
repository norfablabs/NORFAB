---
tags:
  - clients
  - web
---

# NFWeb Local Web Client

NFWeb is NORFAB's generic web client for applications that run locally on an
operator's computer. It connects directly to an existing NORFAB broker through the
native Python client and presents focused browser applications to browsers on the
operator's network.

Select the **NORFAB** logo or name in the upper left to return to the dashboard.
Open **AI** for Agents, **Network** for Topology or **NorFab** for Fabric Monitoring, Jobs and NFCLI.
On small screens, use the applications button to open the sidebar.

NFWeb uses Mantine's maintained React components and Tabler icons for its common
interface controls. Selects, buttons, filters, accordions, sliders, tabs, badges,
tooltips, and alerts therefore share one accessible component system. Custom CSS
is reserved for the application grid, charts, 3D topology stage, inspector data,
and terminal event presentation. Monitoring charts use the maintained
`echarts-for-react` integration instead of an NFWeb-specific chart wrapper.

The 3D network topology dashboard is NFWeb's first application. Runtime Monitoring
is the second built-in application. It shows the broker, NFWeb client, and workers
using NORFAB's unified in-memory monitoring interface, with live charts and a
non-persistent three-hour history.

NFWeb does not require a FastAPI worker, Node.js, an internet connection, or a
central web deployment at runtime. It listens on all IPv4 interfaces by default
and does not start a broker or any workers.

## Client and Application Model

NFWeb separates the local client runtime from the applications presented through
it:

```text
Browser
    |
    | HTTP / WebSocket over the local network
    v
NFWeb client
    |-- local web host and packaged frontend
    |-- native NFPClient connection
    |-- shared lifecycle, configuration, and browser policy
    |-- applications
        |-- monitoring (live runtime state and in-memory history)
        |-- topology (live and historical 3D network view)
        |-- CLI (optional interactive NFCLI sessions)
    |
    v
Existing NORFAB broker and service workers
```

NFWeb is the reusable client and application host. Each application owns its
domain model, narrowly scoped browser API, collection or execution behavior, and
local state. This prevents the browser from becoming a generic passthrough for
arbitrary NORFAB jobs while allowing new capabilities to use the full native
client inside the trusted local Python process.

## Built-in Applications

### AI Chat

Open **AI → Agents** on localhost over HTTP to ask a [client agent](clients_agent.md)
questions and see tool activity. Install `norfab[clientagent]` alongside NFWeb.
Chat automatically lists all profiles in `client.agent_profiles`.
Anyone with local access can use these agents and their tools. Review the
permissions of each profile and which data your model provider receives.
Do not proxy Chat to remote users.

Select a profile and press Enter to send or Shift+Enter for a new line.
Replies support Markdown tables and code blocks. Use the copy icon beside a
message to copy its original text, or copy a single code block from its header.
When reading earlier messages, use the down arrow to return to the latest reply.

One request can run per profile at a time. Switching NFWeb pages keeps the chat
open. **New chat**, changing profiles or reloading starts a separate conversation.
This does not erase native agent memory. Disconnecting does not cancel a running tool.

### Dashboard

The landing page shows broker status and resource usage, worker counts by
service, and job statistics from this NFWeb client. The 24-hour count covers
recent jobs. Status bars cover all retained jobs. A dash means the value
is unavailable. Select **Fabric Monitoring** to review trends and worker statistics.

### Jobs

Open **NorFab > Jobs** on [localhost](http://127.0.0.1:9005/#jobs).
Each worker returns up to 100 matching records. The table shows up to 100
of those records ordered by worker receipt time, newest first.

Open **Filters**, select services and statuses, enter an exact task name if
needed and select **Submit**. An empty service selection includes all services.
A **Job UUID** lookup takes precedence over task and status. **Refresh** repeats
the last submitted query.

Select a UUID to inspect that worker's complete JSON result. A job sent to
several workers has a row for each. Completed includes failed jobs in the
list. The detail page shows the stored status. Use **Copy JSON** to copy the
result without line numbers or **Back to jobs** to return to the table.

### NFCLI

**NorFab > NFCLI** opens the Python NFCLI shell against the same broker as NFWeb.
Each connection has its own client, prompt, installed commands and in-memory
history. Use Tab for completion, `?` for help and `exit` to leave the root prompt.

Local HTTP sessions use the host's loopback connection for access. Anyone
with access to that connection can use NFCLI, including installed plugins.
PICLE's host `shell` command is disabled.

Install the `nfcli` or `full` extra and start NFWeb.

```powershell
nfcli --inventory inventory.yaml --web-ui
```

On the NFWeb host, open [the local CLI](http://localhost:9005/#cli) and select
**Connect**. HTTP works with `localhost`, `127.0.0.1` or `[::1]` when NFWeb
listens on that address. Adjust the port if needed.
Try a read-only command.

```bash
nf# show norfab broker version
```

For another computer, start an SSH tunnel from the computer running the browser.

```bash
ssh -N -L 19005:127.0.0.1:9005 operator@nfweb-host
```

Open [the forwarded CLI](http://127.0.0.1:19005/#cli). Direct remote HTTP
access to the CLI is disabled. Keep NFWeb bound to loopback for tunnel
deployments.

Select **New tab** to start a separate client on the same broker. Switching tabs
preserves each prompt, history and output. **Close tab** ends only the selected
session. Leaving CLI ends all your tabs.

The server supports four simultaneous sessions across all browsers. Each session
expires after 30 minutes without input. Jobs already submitted may continue.
A new session gets a separate client database. The server retains client data
under `__norfab__/files/client/nfweb-cli-*`.

### Runtime Monitoring

The Monitoring dashboard polls the broker's `get_stats` management operation,
each worker's `get_stats` task, and the local client's `get_stats` method. It displays
component health, CPU and resident memory, uptime, worker keepalive transmit and
receive counts, and the local NFWeb client's message, reconnect, and queue
counters. ECharts provides gauges and time-series/bar charts, while a WebSocket
pushes each completed sample to every open dashboard.

Monitoring keeps at most three hours of samples in Python process memory. It does
not create a telemetry journal or database table, and all monitoring history is
lost when NFWeb restarts. See
[Runtime Monitoring Dashboard](clients_nfweb_monitoring.md) for details.

### 3D Network Topology

The first release opens directly into a live and historical 3D network topology
application. It combines intended and observed network layers into a persistent
Vasturiano scene, provides weather-map status and utilization styling, and retains
a bounded three-hour local history. Its top-bar device selector combines NetBox
devices and Nornir hosts; the default empty selection performs no topology
collection until the operator applies a scope.

See [3D Network Topology Application](clients_nfweb_topology.md) for its data
sources, configuration, storage, controls, and operational behavior.

## Configure NFWeb

Add shared NFWeb settings below `client.nfweb` in `inventory.yaml`:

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
```

The shared footer displays the optional `message` and pictogram links for the
configured FastAPI service, NORFAB documentation, and repository. Set any footer
URL to `null` to hide that link.

Application settings are grouped by application below `client.nfweb`; see each
application's documentation for its fields. Persistent applications use
`__norfab__/nfweb/nfweb.sqlite`, with application-owned tables inside that local
database. Monitoring deliberately uses memory only and never writes its samples
to this database.

## Run NFWeb

Start the broker and the service workers required by the installed NFWeb
applications separately. From the client computer, use NFCLI's web UI mode:

```bash
nfcli --inventory inventory.yaml --web-ui
```

By default, NFWeb binds to `0.0.0.0:9005`, accepts connections through every IPv4
interface, and opens `http://127.0.0.1:9005` so the local CLI works over HTTP.
Configure `host`, `port`, and `open_browser` under `client.nfweb`; set `host` to
`127.0.0.1` to restore local-only access. NFWeb has no separate executable or
command-specific configuration overrides.

Press Ctrl+C once to stop accepting connections and release application storage
and the native NORFAB client. If cleanup becomes stuck, press Ctrl+C a second time
to force the NFWeb process to exit with status 130.

Bookmark `#dashboard`, `#jobs`, `#monitoring` or `#topology` to open a dashboard directly.
The dashboard and topology share a native client. CLI sessions connect separately.

## Adding Future Applications

NFWeb applications should follow a small set of boundaries:

1. Keep application code and browser routes namespaced by application.
2. Define typed, presentation-oriented contracts instead of exposing raw worker
   replies directly to the frontend.
3. Add narrowly scoped operations; do not add a generic browser `run_job` endpoint.
4. Reuse the NFWeb process, native client, lifecycle, browser policy, and packaged
   frontend rather than starting another local service.
5. Keep collection, caching, and historical state application-owned so one
   application cannot silently change another application's behavior.
6. Require a separate authentication and authorization decision before adding
   change-capable operations or deploying on an untrusted network.

This model allows NFWeb to stay simple for operators while growing beyond the
topology use case.

## Security Boundary

NFWeb binds to every IPv4 interface by default. Chat, Jobs and NFCLI require
loopback access. Anyone with local access can view job results and use NFCLI. NFWeb has no built-in TLS or per-user authorization.
Any website reachable by an operator's browser can attempt requests to an
accessible NFWeb instance. Expose it only on a trusted administrative network and
use host firewall rules to restrict reachability where appropriate. Set
`host: 127.0.0.1` when remote access is not required. A deployment on an untrusted
network or behind a reverse proxy requires an explicit authentication,
authorization, forwarding-header, TLS, validation, and audit design.

## Develop NFWeb

All NFWeb backend, frontend, and compiled assets live below
`norfab/clients/nfweb`. The compiled frontend is included in the Python package.
Node.js is needed only by contributors changing frontend source:

```bash
cd norfab/clients/nfweb/frontend
npm ci
npm run typecheck
npm run build
```

The build writes packaged assets to `norfab/clients/nfweb/static`. Executable
frontend dependencies are bundled locally; the runtime does not load scripts from
a CDN.

The architecture decision for the NFWeb runtime and its first topology application
is documented in
[NFWeb Local Application Platform and First 3D Topology Application](../development/adr/adr_web_ui_topology_architecture.md).
Developers and coding agents should start with the
[NFWeb Developer Guide](../development/nfweb_developer_guide.md) before changing the
runtime, application contracts, or frontend.

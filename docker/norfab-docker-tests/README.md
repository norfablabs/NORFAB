# NorFab Docker Tests

This folder contains Docker runners for the repository test suite. The runners
use the canonical inventory in `tests/nf_tests_inventory`. FileSharing uses an
Invoke-refreshed copy so publication and runtime staging share one Docker mount.

Docker runners pass `GITHUB_USERNAME`, `GITHUB_TOKEN`, and `OPENROUTER_API_KEY`
from the host process environment into their containers for Git remotes and
agent tests. Set the required variables in the shell that launches Invoke; restart that shell after
changing persistent OS environment variables. These environment entries take
precedence over service `.env` files.

From the repository root, use Invoke for normal development runs:

```bash
uv run inv docker-tests-config
uv run inv docker-tests-build
uv run inv docker-tests-core
uv run inv docker-tests-nornir
uv run inv docker-tests-netbox --max-containers=2
uv run inv docker-tests-all
uv run inv docker-tests-distributed
uv run inv docker-profile-idle
```

Run `uv run inv --help docker-tests-nornir` for test selector, marker,
keyword, image build, Python-version, and container concurrency options. Direct Compose
commands below remain useful for troubleshooting.

By default, each Invoke suite task passes its conventional test directory to
pytest before applying the suite marker. This avoids importing unrelated test
modules and worker task decorators. An explicit `--selector` replaces that
default directory.

Netbox has marker-selected Invoke runners for its task groups. For example:

```bash
uv run inv docker-tests-netbox-devices
uv run inv docker-tests-netbox-bgp
uv run inv docker-tests-netbox-crud
```

These are dynamic `docker compose run` invocations, not duplicate services in
`compose.yaml`. Each gets a descriptive
`norfab-tests-netbox-<file>-<run-id>` container name plus isolated logs and
JUnit output under `netbox-service-tests/groups/<file>/`. Running
`docker-tests-netbox` or `docker-tests-all` starts every Netbox group.
Groups use task markers. The `worker` group uses `netbox_worker` for worker
and shared helper tests.

Configure runners in the `SUITES` dictionary in `tasks.py`. Each entry defines
`service`, `tests` (the collection directory), `marker` (the override fallback),
and `containers` mapping names to pytest marker expressions. `include_in_all`
defaults to true. All containers collect the service directory before filtering.

```python
"containers": {
    "base": "nornir and not (nornir_gnmi or nornir_netconf or nornir_restconf)",
    "gnmi": "nornir and nornir_gnmi",
    "netconf": "nornir and nornir_netconf",
    "restconf": "nornir and nornir_restconf",
},
```

`docker-tests-nornir` runs `base`. Use `docker-tests-nornir-gnmi`,
`docker-tests-nornir-netconf`, or `docker-tests-nornir-restconf` for a protocol.
Without `base`, the suite command runs all configured containers, as for Netbox.
`docker-tests-all` runs every configured container for each included suite.
All Invoke test runtimes and JUnit files use
`<compose-service>/groups/<group>/runs/<id>/`, including `base` runs.
Single-container reports use that invocation's exact JUnit file.
Direct Compose commands keep their existing defaults.

`--marker` overrides the selected expression. An explicit `--selector` on the
base suite command uses the service marker unless `--marker` is also supplied.
Dedicated group commands retain their group marker with a selector. Keywords
and extra pytest arguments further filter the selection.

`--max-containers=N` limits active test containers for one invocation (default
100). `docker-tests-all` shares that limit across every service. Use 1 for
sequential execution. The limit does not change the configured test selection.

Individual suite tasks print but ignore a non-zero pytest container status so
the command can remain part of an interactive workflow. `docker-tests-all`
runs the regular pytest suite containers concurrently, retains their statuses,
and fails after listing every failed suite. It does not start
`containerlab-service-tests`, `idle-norfab`, or the distributed topology; run
their dedicated Invoke tasks explicitly when needed.
Every Docker test invocation creates a timestamped Markdown summary in
`docker/norfab-docker-tests/reports/`, including runs narrowed by selectors,
markers, keywords, extra pytest arguments, dedicated NetBox file tasks, or
container concurrency. The summary includes counts, durations, failures,
missing/invalid JUnit warnings, and paths to artifacts created or updated
during that run. The all-suites command produces one consolidated report.
Below the summary, expand a service under `Failed tests by service` to see
its failed/error test names. Detailed failures and the full test-duration
table remain in their existing sections.

Each service mounts:

- repository source at `/workspace`, read-only;
- `tests/nf_tests_inventory` at `/workspace/tests/nf_tests_inventory`, writable;
- a service-local writable `__norfab__` folder over the inventory runtime path.

That keeps inventory and tests single-sourced while isolating broker, worker,
and client runtime files per Docker test service.

FileSharing instead mounts `filesharing-service-tests/__norfab__/inventory` as
the entire inventory, with no separate runtime overlay. Invoke copies the
canonical inventory there, excluding runtime data and Python caches. Its logs
and JUnit artifacts live in that copy's `__norfab__` directory; report discovery
includes them automatically. Grouped runs use the same layout within each runtime. Before running FileSharing directly with Compose, run
`uv run inv docker-tests-prepare` to refresh its inventory copy.

```text
docker/norfab-docker-tests/
  compose.yaml
  compose.distributed.yaml
  Dockerfile.norfab.test-runner
  core-tests/
    .env
    __norfab__/       # writable runtime output
  nornir-service-tests/
    .env
    __norfab__/       # writable runtime output
  netbox-service-tests/
    .env
    __norfab__/       # writable runtime output
  fakenos-service-tests/
    .env
    __norfab__/       # writable runtime output
  containerlab-service-tests/
    .env
    __norfab__/       # writable runtime output
  workflow-service-tests/
    .env
    __norfab__/       # writable runtime output
  client-agent-tests/
  agent-service-tests/
    .env
    __norfab__/       # writable runtime output
  fastmcp-service-tests/
    .env
    __norfab__/       # writable runtime output
  fastapi-service-tests/
    .env
    __norfab__/       # writable runtime output
  filesharing-service-tests/
    __norfab__/       # writable runtime output
  dummy-service-tests/
    __norfab__/       # writable runtime output
  nfcli-tests/
    __norfab__/       # writable runtime output
  distributed-basic/
    .env              # common distributed env, including broker public key
    broker/
      inventory.yaml
      __norfab__/     # broker runtime, including broker private key
    netbox-worker/
      inventory.yaml
      __norfab__/     # netbox worker runtime
    nornir-worker/
      inventory.yaml
      __norfab__/     # nornir worker runtime
    dummy-worker/
      inventory.yaml
      __norfab__/     # dummy worker runtime
    client/
      inventory.yaml
      conftest.py     # distributed client pytest fixtures
      __norfab__/     # client runtime
```

## Build

Run from this folder:

```bash
docker compose build
```

Select a Python version:

```bash
PYTHON_VERSION=3.12 docker compose build
```

## Run

Run all core-marked tests:

```bash
docker compose run --rm core-tests
```

Run all nornir-marked tests:

```bash
docker compose run --rm nornir-service-tests
```

Run all netbox-marked tests:

```bash
docker compose run --rm netbox-service-tests
```

Run other service-marked tests:

```bash
docker compose run --rm fakenos-service-tests
docker compose run --rm containerlab-service-tests
docker compose run --rm workflow-service-tests
docker compose run --rm client-agent-tests
docker compose run --rm agent-service-tests
docker compose run --rm fastmcp-service-tests
docker compose run --rm fastapi-service-tests
docker compose run --rm filesharing-service-tests
docker compose run --rm dummy-service-tests
docker compose run --rm nfcli-tests
```

Run the basic distributed setup:

```bash
docker compose -f compose.distributed.yaml up -d distributed-broker distributed-netbox-worker distributed-nornir-worker distributed-dummy-worker
docker compose -f compose.distributed.yaml run --rm --no-deps distributed-client
```

Stop the distributed services:

```bash
docker compose -f compose.distributed.yaml stop distributed-broker distributed-netbox-worker distributed-nornir-worker distributed-dummy-worker
```

The service entrypoint already contains `python -m pytest` and common pytest
flags:

```bash
python -m pytest -vv \
  -c /workspace/pyproject.toml \
  -o cache_dir=/tmp/pytest-cache \
  --junitxml=<service artifacts path>
```

Compose supplies only the marker selector:

```text
core-tests             -m core
nornir-service-tests   -m nornir
netbox-service-tests   -m netbox
fakenos-service-tests  -m fakenos
containerlab-service-tests -m containerlab
workflow-service-tests -m workflow
client-agent-tests     -m clientagent
agent-service-tests    -m agentservice
fastmcp-service-tests  -m fastmcp
fastapi-service-tests  -m fastapi
filesharing-service-tests -m filesharing
dummy-service-tests    -m dummy
nfcli-tests            -m nfcli
```

Each marker-based runner sets `NORFAB_TEST_WORKERS` so the shared fixture starts
only the workers used by that suite. Without this variable, the fixture retains
its local-development behavior and starts the complete inventory topology.

## Profile Idle NorFab Resources

The `idle-norfab` service starts a broker and one worker for every service
configured in the shared test inventory: FileSharing, NetBox, Nornir, Agent,
FastAPI, DummyService, Workflow, FastMCP, and FakeNOS. It does not run pytest or
submit jobs. The worker list is defined only in `compose.yaml`. The Invoke
profiler samples Docker CPU, memory, and block I/O for ten minutes by default,
excludes the first 30 seconds as warm-up, then reports whether the post-warm-up
measurements are stable:

```bash
uv run inv docker-profile-idle
uv run inv docker-profile-idle --duration=120 --interval=2
```

The default limits are 10% average CPU, 20% p95 CPU, 32 MiB memory growth, and
10 MiB block-write growth. All limits are configurable; use
`uv run inv --help docker-profile-idle` for the complete option list. Add
`--fail-unstable` when threshold violations should fail automation. Samples are
written to `idle-norfab/__norfab__/artifacts/idle-profile.csv`, and the profiling
container is removed after every run, including interrupted or failed runs.

To repeat `parse_ttp(get="vrrp")` against two local FakeNOS devices and record
broker, Nornir worker, and client file descriptor counts, run:

```bash
uv run inv docker-profile-fds --duration=120
```

This uses a separate `fd-profile-norfab` service so the idle measurements retain
their original worker set. Per-job counts and failures are written to
`fd-profile-norfab/__norfab__/artifacts/fd-profile.csv`.

All test-runner containers export `NORFAB_INVENTORY_DIR` pointing at the mounted
inventory directory. This allows an interactive client to be opened in a
running container without repeating the inventory path:

```bash
nfcli -c
```

The distributed services are not marker-based pytest runners. They start
separate NorFab processes with separate mounted runtime folders:

```text
distributed-broker         nfcli -i inventory.yaml -b -l INFO
distributed-netbox-worker  nfcli -i inventory.yaml -wl netbox-worker-1.1 -l INFO
distributed-nornir-worker  nfcli -i inventory.yaml -wl nornir-worker-1,nornir-worker-2 -l INFO
distributed-dummy-worker   nfcli -i inventory.yaml -wl dummy-worker-1 -l INFO
distributed-client         pytest -m core core
```

## Run Individual Tests

Pass pytest selectors or options after the service name:

```bash
docker compose run --rm core-tests tests/core/test_broker.py
docker compose run --rm core-tests tests/core/test_worker.py::TestWorkersListTasks::test_list_tasks
docker compose run --rm core-tests -m core -k test_mmi_show_broker

docker compose run --rm nornir-service-tests tests/services/nornir/test_worker.py
docker compose run --rm nornir-service-tests tests/services/nornir/test_task.py::TestNornirTask::test_task_nornir_salt_nr_test
docker compose run --rm nornir-service-tests -m "nornir and nornir_cli"

docker compose run --rm netbox-service-tests tests/services/netbox/test_worker.py
docker compose run --rm netbox-service-tests tests/services/netbox/test_worker.py::TestNetboxWorker::test_get_netbox_status
docker compose run --rm netbox-service-tests -m "netbox and netbox_get_devices"

docker compose run --rm fakenos-service-tests tests/services/fakenos/test_start.py
docker compose run --rm fakenos-service-tests -m "fakenos and fakenos_start"

docker compose run --rm containerlab-service-tests tests/services/containerlab/test_inspect.py
docker compose run --rm containerlab-service-tests -m "containerlab and containerlab_inspect"

docker compose run --rm workflow-service-tests tests/services/workflow/test_run.py
docker compose run --rm workflow-service-tests -m "workflow and workflow_run"

docker compose run --rm client-agent-tests tests/clients/agent/test_client_agent.py
docker compose run --rm agent-service-tests tests/services/agent/test_worker.py
docker compose run --rm client-agent-tests
docker compose run --rm agent-service-tests

docker compose run --rm fastmcp-service-tests tests/services/fastmcp/test_tools.py
docker compose run --rm fastmcp-service-tests -m "fastmcp and fastmcp_get_tools"

docker compose run --rm fastapi-service-tests tests/services/fastapi/test_server.py
docker compose run --rm fastapi-service-tests -m fastapi

docker compose -f compose.distributed.yaml run --rm --no-deps distributed-client core/test_client.py::TestClientApi::test_mmi_show_broker
docker compose -f compose.distributed.yaml run --rm --no-deps distributed-client -k test_list_tasks
```

Selectors can use repository-root paths like `tests/services/nornir/test_task.py`
or tests-local paths like `services/nornir/test_task.py`.
For `distributed-client`, selectors use the mounted client-local path, such as
`core/test_client.py`.

## Limit Concurrent Containers

Use `--max-containers=N` on suite commands or `docker-tests-all` to cap active
configured containers. The default is 100. This is a global limit for each
invocation, including across services in `docker-tests-all`.

```bash
uv run inv docker-tests-netbox --max-containers=2
uv run inv docker-tests-all --max-containers=4
uv run inv docker-tests-all --max-containers=1
```

A suite with only its base container still runs one container. Named group
commands run one container. Selectors and marker overrides remain supported.
The previous per-file `--parallel-runs` option has been removed.

## Runtime Output

Runtime files are written under the service-local folders:

```text
docker/norfab-docker-tests/core-tests/
  __norfab__/artifacts/core-junit.xml
  __norfab__/files/
  __norfab__/logs/

docker/norfab-docker-tests/nornir-service-tests/
  __norfab__/artifacts/nornir-service-junit.xml
  __norfab__/files/
  __norfab__/logs/

docker/norfab-docker-tests/netbox-service-tests/
  __norfab__/artifacts/netbox-service-junit.xml
  __norfab__/files/
  __norfab__/logs/

  parallel/test_vlans/__norfab__/
    artifacts/test_vlans-junit.xml
    files/
    logs/

docker/norfab-docker-tests/fakenos-service-tests/
  __norfab__/artifacts/fakenos-service-junit.xml
  __norfab__/files/
  __norfab__/logs/

docker/norfab-docker-tests/containerlab-service-tests/
  __norfab__/artifacts/containerlab-service-junit.xml
  __norfab__/files/
  __norfab__/logs/

docker/norfab-docker-tests/workflow-service-tests/
  __norfab__/artifacts/workflow-service-junit.xml
  __norfab__/files/
  __norfab__/logs/

docker/norfab-docker-tests/client-agent-tests/
  __norfab__/artifacts/client-agent-junit.xml
docker/norfab-docker-tests/agent-service-tests/
  __norfab__/artifacts/agent-service-junit.xml
  __norfab__/files/
  __norfab__/logs/

docker/norfab-docker-tests/fastmcp-service-tests/
  __norfab__/artifacts/fastmcp-service-junit.xml
  __norfab__/files/
  __norfab__/logs/

docker/norfab-docker-tests/fastapi-service-tests/
  __norfab__/artifacts/fastapi-service-junit.xml
  __norfab__/files/
  __norfab__/logs/

docker/norfab-docker-tests/distributed-basic/broker/
  __norfab__/files/broker/private_keys/broker.key_secret
  __norfab__/files/broker/public_keys/broker.key
  __norfab__/logs/

docker/norfab-docker-tests/distributed-basic/netbox-worker/
  __norfab__/files/
  __norfab__/logs/

docker/norfab-docker-tests/distributed-basic/nornir-worker/
  __norfab__/files/
  __norfab__/logs/

docker/norfab-docker-tests/distributed-basic/dummy-worker/
  __norfab__/files/
  __norfab__/logs/

docker/norfab-docker-tests/distributed-basic/client/
  __norfab__/artifacts/distributed-core-junit.xml
  __norfab__/files/
  __norfab__/logs/
```

Because each service gets its own `__norfab__` overlay, client keys, worker
keys, SQLite files, fetched files, artifacts, and logs do not collide between
test environments. Broker keys are generated or reused by NorFab inside that
writable runtime tree.

For `distributed-basic`, the broker keypair is pre-generated and kept in the
broker runtime folder. The broker public key value is also stored in
`distributed-basic/.env` as `NORFAB_BROKER_PUBLIC_KEY`; worker and client
inventories render that value into `broker.shared_key`. The broker private key
is not mounted into worker or client containers.

`uv run inv docker-tests-distributed` checks the cached public certificate
for the `distributed-core-tests` client before startup. If it differs from the
checked-in broker public certificate, rerun with `--force-certificates`. Only
the two explicitly named client-runtime public-key files are replaced; the
private key is never copied.

Clean containers and the default Compose network:

```bash
docker compose down --remove-orphans
```

Remove local runtime output:

```bash
rm -rf core-tests/__norfab__/*
rm -rf nornir-service-tests/__norfab__/*
rm -rf netbox-service-tests/__norfab__/*
rm -rf fakenos-service-tests/__norfab__/*
rm -rf containerlab-service-tests/__norfab__/*
rm -rf workflow-service-tests/__norfab__/*
rm -rf client-agent-tests/__norfab__/*
rm -rf agent-service-tests/__norfab__/*
rm -rf fastmcp-service-tests/__norfab__/*
rm -rf fastapi-service-tests/__norfab__/*
rm -rf distributed-basic/client/__norfab__/*
rm -rf distributed-basic/netbox-worker/__norfab__/*
rm -rf distributed-basic/nornir-worker/__norfab__/*
rm -rf distributed-basic/dummy-worker/__norfab__/*
```

Do not remove `distributed-basic/broker/__norfab__/files/broker/private_keys` or
`distributed-basic/broker/__norfab__/files/broker/public_keys` unless you also
regenerate `NORFAB_BROKER_PUBLIC_KEY` in `distributed-basic/.env`.

## Inventory Endpoint

The canonical `tests/nf_tests_inventory/inventory.yaml` controls the broker bind
address. On Docker Desktop, a container cannot bind a host LAN address that only
exists on the host OS, such as `192.168.x.x`. Use `127.0.0.1` in the canonical
inventory when running the all-in-one broker, workers, and client inside one
container. Remove `broker.shared_key` from the canonical inventory when you want
each Docker runtime to generate and reuse its own broker keys under its mounted
`__norfab__` folder.

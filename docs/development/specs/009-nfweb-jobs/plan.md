# NFWeb Jobs explorer

Add **NorFab > Jobs** between **Fabric Monitoring** and **NFCLI**. Use the active broker and existing worker tasks. Keep changes in NFWeb, tests and documentation. Any core or worker code change requires separate explicit approval.

## Results

Open `#jobs` on **Results** and run the default query once. Display a single table with at most 100 rows. **Refresh** repeats the submitted query.

| Job UUID | Received ? | Service | Worker | Task | Status | Client | Completed |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 7f34? | 14:31:02 | nornir | edge-1 | cli | COMPLETED | ops | 14:31:06 |

Show the full UUID as a clickable first column and include dates with times. A shared UUID appears once per responding worker. Show a partial-results warning if a worker or service fails. Distinguish an empty response from a failed query.

## Filters

Use a NetBox-style **Filters** tab next to **Results**. Keep edits local until **Submit** runs a new worker query and returns to Results.

| Field | Control | Default | Behavior |
| --- | --- | --- | --- |
| Services | Searchable Mantine MultiSelect | All services | Select one or more broker services. Clearing the selection means all services. |
| Status | Mantine MultiSelect | Pending and Completed | Select Pending, Completed or both. |
| Task | Text input | Empty | Pass an exact task name as `task` when supplied. |
| Job UUID | Text input | Empty | Pass the exact job identifier as `uuid` when supplied. |

Populate Services using the same discovery call as [NFCLI](../../../../norfab/clients/nfcli_shell/workers/workers_picle_shell.py). Call `client.mmi("mmi.service.broker", "show_workers", kwargs={"service": "all"})` on opening the form. Sort and deduplicate the nonempty service names. The [broker](../../../../norfab/core/broker.py) can return an empty placeholder when there are no workers.

Follow the [existing job_list behavior](../../../../norfab/core/worker.py). UUID takes precedence over task and status. While a UUID is entered, disable Task and Status and keep Services active. Otherwise require at least one status before enabling **Submit**. Preserve returned status labels exactly, including COMPLETED for failed jobs.

## Bounded worker queries

Use the NFWeb native client in a focused Jobs handler. Run blocking calls off the Tornado event loop with a finite timeout. The browser supplies only the four filter fields. Set `last=100` on the server for every list call.

```python
kwargs = {"last": 100}
if uuid:
    kwargs["uuid"] = uuid
else:
    kwargs.update(
        pending="Pending" in statuses,
        completed="Completed" in statuses,
    )
    if task:
        kwargs["task"] = task

for service in services or ["all"]:
    response = client.run_job(
        service=service,
        workers="all",
        task="job_list",
        kwargs=kwargs,
        timeout=request_timeout,
    )
    # Collect each responding worker's summary rows and report failures.
```

Service selects the dispatch target. The worker database applies job filters and limits each reply before transfer. The default is one all-services call. With selections, dispatch once per distinct selected service. Never fetch the entire history, poll continuously or request details per table row.

Merge only the bounded replies. Parse `received_timestamp` as worker-local `time.ctime()` values, order newest first and display the first 100 across workers. Break ties by worker and UUID. Worker SQL limits by insertion time, so the table represents the newest receipts **within the returned windows**. Show the number displayed, with no historical total, pagination or snapshot cache.

## Detail lookup

Open `#jobs/<encoded-service>/<encoded-worker>/<encoded-uuid>` from the UUID link. Use the selected row's service and `workers=[worker]` with `task="job_details"` and `kwargs={"uuid": uuid, "result": True, "events": False}`. Extract the selected worker's result. Back restores the current table and submitted filters. Keep Jobs routes on the NFCLI loopback boundary because results may include sensitive data.

## Job details

Show UUID, worker, service, task, client, timestamps and the status reported by `job_details`. A row listed as COMPLETED may legitimately show FAILED here. Preserve both tasks' existing behavior.

Render all of `result_data` as indented plain JSON in a read-only monospace pane. Use an unwrapped text block, horizontal scrolling and an aligned non-selectable line-number gutter on the left. Copy JSON copies only the JSON. Render strings as text, including HTML-like content. Preserve false, zero, null, arrays and nested objects. Keep job arguments, events and the outer lookup envelope out of the result pane.

Provide Refresh for pending jobs. Distinguish an unfinished job from a completed null result, a stored failure from a lookup failure, and a missing record from an unavailable worker. Avoid silent truncation.

## Delivery and verification

1. Add the Jobs routes and native client calls. Verify both statuses together, each status alone, multiple-service and exact UUID queries, including the fixed worker limit and no unintended requests to other services.
2. Add navigation, tabs, table and detail view. Exercise Submit in a browser, verify chronological ordering across workers and dates, and check that at most 100 rows appear. Verify partial failures and the empty state.
3. Open the same UUID on two workers and verify each link retrieves its own complete JSON. Verify Back restores the submitted view. Update NFWeb documentation and changelog and rebuild packaged assets during implementation.

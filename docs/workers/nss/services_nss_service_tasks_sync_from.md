# Sync From

Collect device configuration through the Nornir service and merge it into the NSS graph. Configure gNMI access for each device in the [Nornir inventory](../nornir/services_nornir_service_inventory.md#gnmi-connection-inventory) and provide a matching YANG model set in the [NSS inventory](services_nss_service_inventory.md).

## Output

The task accepts one device name or a list of names. The task reports `status` and `errors` for each requested device. If a device fails, the NorFab result is marked failed and lists the device in `resources_failed`. Successful devices are imported independently.

## Examples

=== "CLI"

    ```bash
    nf# network-state sync-from devices ceos-spine-1 ceos-spine-2
    ```

=== "Python"

    ```python
    result = client.run_job(
        "nss",
        "sync_from",
        workers="nss-worker-1",
        kwargs={"devices": ["ceos-spine-1", "ceos-spine-2"]},
    )
    ```

=== "FastAPI"

    ```python
    import requests

    response = requests.post(
        "http://localhost:8000/api/nss/sync_from/",
        headers={"Authorization": "Bearer <token>"},
        json={"workers": "nss-worker-1", "devices": ["ceos-spine-1", "ceos-spine-2"]},
        timeout=60,
    )
    print(response.json())
    ```

    ```bash
    curl -X POST 'http://localhost:8000/api/nss/sync_from/' \
      -H 'Authorization: Bearer <token>' \
      -H 'Content-Type: application/json' \
      -d '{"workers":"nss-worker-1","devices":["ceos-spine-1", "ceos-spine-2"]}'
    ```

=== "MCP"

    Use the NorFab NSS sync from tool to collect and merge configuration for
    ceos-spine-1 and ceos-spine-2.

## Notes

The Nornir worker must be available and the device must support gNMI Get for
configuration using JSON IETF encoding. NSS requests the configuration root
and interprets the returned data using its configured YANG model set. The response must contain root-level JSON object updates. A response with a non-root prefix or update path fails for that device.

Omitted properties and list entries are preserved. A supplied leaf-list replaces its stored values. If an update selects another YANG choice case, the old case's data is removed.

## Command Shell Reference

Inspect the available options with the dotted command path.

```bash
nf# man tree network-state.sync-from

R - required field, M - supports multiline input, D - dynamic key

root
`-- network-state:    Network state service
    `-- sync-from:    Collect device configuration into NSS
        +-- devices (R):    Nornir device names to synchronize
        +-- timeout:    Job timeout
        +-- workers:    Filter workers to target, default 'all'
        +-- verbose-result:    Control output details, default 'False'
        `-- nowait:    Do not wait for job to complete, default 'False'
```

## Python API Reference

::: norfab.workers.nss_worker.nss_worker.NssWorker.sync_from

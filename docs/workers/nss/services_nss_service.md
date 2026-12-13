# NorFab State Service

The NorFab State Service (NSS) stores YANG-modeled configuration data as a persistent graph. Use the [Sync From task](services_nss_service_tasks_sync_from.md) to collect configuration through Nornir gNMI and merge it into device roots.

Configure the worker with a YANG Library manifest and the corresponding local YANG modules. See [NSS Worker Inventory](services_nss_service_inventory.md).

Use [Ladybug Explorer](services_nss_service_backend_ladybug.md) to inspect the stored graph.

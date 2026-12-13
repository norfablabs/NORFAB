# NSS Worker Inventory

Install the NSS service dependencies from the repository root and configure an `nss` worker in your NorFab inventory.

```bash
uv sync --locked --extra nssservice
```

```yaml title="inventory.yaml"
workers:
  nss-worker-1:
    - nss/nss-worker-1.yaml

topology:
  workers:
    - nss-worker-1
```

The worker inventory points to a YANG Library manifest and local directories containing the listed modules and their dependencies.

```yaml title="nss/nss-worker-1.yaml"
service: nss
yang_library: /path/to/yang-library.json
yang_module_paths:
  - /path/to/yang/modules
```

See the [Ladybug backend](services_nss_service_backend_ladybug.md) for database settings and Explorer commands.

The manifest must describe the effective schema for the supplied configuration. A root is associated with the schema used when it is created. Keep that schema available when importing further updates for the root. Imports fail if the loaded model set changes. Migrating an existing root to a new model set is not yet supported.

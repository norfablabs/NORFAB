# Ladybug Graph Database

NSS stores each worker's graph in an embedded Ladybug database. Set `database_path` in the worker inventory to choose the file. It defaults to `nss.lbug` in the worker's runtime directory.

```yaml
database_path: /path/to/nss-graph
```

## Start And Stop Ladybug Explorer

The NSS worker launches [Ladybug Explorer](https://docs.ladybugdb.com/visualization/lbug-explorer/) on its own host. Docker mode uses the locally available `ghcr.io/ladybugdb/explorer:latest` image. npm mode runs `npm run serve-prod` from the worker's configured `explorer_dir`.

To inspect an NSS graph, set `explorer_database_path` to a snapshot on the worker host. Explorer opens the file read-only. If the setting is omitted, Explorer starts with an empty in-memory database.

```yaml
explorer_database_path: /path/to/nss-snapshot.lbug
explorer_dir: /path/to/explorer
```

Target the same worker for start and stop.

```bash
nf# network-state start-ladybug-explorer docker=true workers nss-worker-1
nf# network-state start-ladybug-explorer docker=false workers nss-worker-1
nf# network-state stop-ladybug-explorer workers nss-worker-1
```

The start task returns after launching the background process. Open `http://localhost:8000` on the worker host once Explorer is ready. The commands submit the NSS tasks `ladybug_explorer_start` and `ladybug_explorer_stop`. The worker also stops Explorer when it shuts down.

## Inspect A Device Graph

Run a query in Explorer and select the graph view.

```cypher
MATCH (parent:Node)-[edge:CONTAINS]->(child:Node)
WHERE parent.root = 'ceos-spine-1'
RETURN parent, edge, child
ORDER BY parent.path, child.path
LIMIT 50
```

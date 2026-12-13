import hashlib
import importlib.metadata
import json
import logging
import os
import signal
import subprocess
import sys
import threading
import time
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import uuid4

import ladybug
from yangson.datamodel import DataModel
from yangson.enumerations import ContentType
from yangson.schemanode import (
    CaseNode,
    ChoiceNode,
    ContainerNode,
    LeafListNode,
    LeafNode,
    ListNode,
)

from norfab.core.worker import NFPWorker, Task
from norfab.models import Result

from .nss_models import (
    LadybugExplorerResult,
    LadybugExplorerStartInput,
    LadybugExplorerStopInput,
    SyncFromInput,
    SyncFromResult,
)

log = logging.getLogger(__name__)


def serialize(value: Any) -> str:
    def json_default(item: Any) -> str:
        # Preserve YANG decimal precision when storing values as JSON.
        if isinstance(item, Decimal):
            return str(item)
        raise TypeError(f"cannot serialize {type(item).__name__}")

    # Use stable JSON encoding for graph identities and schema fingerprints.
    return json.dumps(
        value,
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
        default=json_default,
    )


class NssWorker(NFPWorker):
    """Store YANG-modeled network and systems state in a persistent graph."""

    def __init__(
        self,
        inventory: str,
        broker: str,
        worker_name: str,
        exit_event: Any = None,
        init_done_event: Any = None,
        log_level: str = None,
    ) -> None:
        super().__init__(inventory, broker, "nss", worker_name, exit_event, log_level)
        # Load the effective worker inventory from the broker.
        self.nss_inventory = self.load_inventory()
        settings = self.nss_inventory
        manifest = Path(settings["yang_library"]).read_text(encoding="utf-8")
        paths = [Path(path) for path in settings["yang_module_paths"]]
        self.model = DataModel(manifest, [str(path) for path in paths])
        # Bind roots to the effective manifest and loaded module contents.
        digest = hashlib.sha256(serialize(json.loads(manifest)).encode("utf-8"))
        for module in sorted(
            {
                Path(item.path)
                for item in self.model.schema_data.modules.values()
                if item.path
            }
        ):
            digest.update(module.name.encode("utf-8"))
            digest.update(module.read_bytes())
        self.schema_id = digest.hexdigest()
        self.schema_manifest = manifest
        self.graph_lock = threading.Lock()
        self.explorer_lock = threading.Lock()
        self.explorer_process: subprocess.Popen | None = None
        self.explorer_container: str | None = None
        self.explorer_closing = False
        # Keep graph storage separate from the base worker's job database.
        db_path = settings.get("database_path", os.path.join(self.base_dir, "nss.lbug"))
        self.graph_db = ladybug.Database(db_path)
        with ladybug.Connection(self.graph_db) as conn:
            conn.execute(
                "CREATE NODE TABLE IF NOT EXISTS Node(id STRING PRIMARY KEY, root STRING, path STRING, properties STRING)"
            )
            conn.execute(
                "CREATE NODE TABLE IF NOT EXISTS SchemaSet(id STRING PRIMARY KEY, manifest STRING)"
            )
            conn.execute("CREATE REL TABLE IF NOT EXISTS CONTAINS(FROM Node TO Node)")
            conn.execute(
                "CREATE REL TABLE IF NOT EXISTS USES_SCHEMA(FROM Node TO SchemaSet)"
            )
        if init_done_event:
            init_done_event.set()

    def worker_exit(self) -> None:
        """Stop Explorer and close the graph database."""
        try:
            with self.explorer_lock:
                self.explorer_closing = True
                self.stop_explorer()
        except (OSError, RuntimeError, subprocess.SubprocessError):
            log.exception("failed to stop ladybug explorer during worker shutdown")
        with self.graph_lock:
            if self.graph_db is not None:
                self.graph_db.close()
                self.graph_db = None

    @Task(input=LadybugExplorerStartInput, output=LadybugExplorerResult)
    def ladybug_explorer_start(self, docker: bool = True) -> Result:
        """Launch Ladybug Explorer on the worker host.

        Args:
            docker: Use the installed Docker image when true or npm when false.

        Returns:
            Result: Launch status. Explorer starts in the background.
        """
        with self.explorer_lock:
            if self.explorer_closing:
                raise RuntimeError("worker is shutting down")
            if self.explorer_process and self.explorer_process.poll() is None:
                return Result(result="Ladybug Explorer is already running.")

            database = self.nss_inventory.get("explorer_database_path")
            env = os.environ.copy()
            env.pop("LBUG_IN_MEMORY", None)
            if not database:
                env["LBUG_IN_MEMORY"] = "true"
            env["MODE"] = "READ_ONLY" if database else "READ_WRITE"
            if database:
                path = Path(database).resolve(strict=True)
                if not path.is_file():
                    raise ValueError("database must be a file")
                env["LBUG_DIR"] = str(path.parent)
                env["LBUG_FILE"] = path.name

            container = None
            cwd = None
            if docker:
                container = f"nss-ladybug-{uuid4().hex}"
                command = [
                    "docker",
                    "run",
                    "--rm",
                    "--pull=never",
                    "--name",
                    container,
                    "-p",
                    "127.0.0.1:8000:8000",
                    "-e",
                    "MODE",
                    "-e",
                    "LBUG_IN_MEMORY",
                ]
                if database:
                    command.extend(
                        [
                            "--mount",
                            f"type=bind,source={path.parent},target=/database",
                            "-e",
                            "LBUG_FILE",
                        ]
                    )
                command.append("ghcr.io/ladybugdb/explorer:latest")
            else:
                command = ["npm.cmd" if os.name == "nt" else "npm", "run", "serve-prod"]
                cwd = self.nss_inventory.get("explorer_dir")
                if not cwd:
                    raise ValueError(
                        "configure explorer_dir in the NSS worker inventory"
                    )

            self.explorer_process = subprocess.Popen(
                command,
                cwd=cwd,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=os.name != "nt",
                creationflags=(
                    subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW
                    if os.name == "nt"
                    else 0
                ),
            )
            self.explorer_container = container
            return Result(result="Ladybug Explorer launched on the NSS worker host.")

    @Task(input=LadybugExplorerStopInput, output=LadybugExplorerResult)
    def ladybug_explorer_stop(self) -> Result:
        """Stop the Explorer process owned by this worker.

        Returns:
            Result: Stop status.
        """
        with self.explorer_lock:
            return Result(result=self.stop_explorer())

    def stop_explorer(self) -> str:
        """Stop the Explorer process while holding the Explorer lock."""
        process = self.explorer_process
        if process is None or process.poll() is not None:
            self.explorer_process = None
            self.explorer_container = None
            return "Ladybug Explorer is not running."

        if self.explorer_container:
            # Docker may still be registering the container when stop is called.
            deadline = time.monotonic() + 5
            while process.poll() is None:
                stopped = subprocess.run(
                    ["docker", "stop", "--time", "3", self.explorer_container],
                    capture_output=True,
                    text=True,
                    timeout=10,
                    check=False,
                )
                if stopped.returncode == 0:
                    break
                if time.monotonic() >= deadline:
                    raise RuntimeError(
                        stopped.stderr.strip() or "could not stop Explorer"
                    )
                time.sleep(0.1)
        elif os.name == "nt":
            subprocess.run(
                ["taskkill", "/PID", str(process.pid), "/T", "/F"],
                capture_output=True,
                timeout=10,
                check=True,
            )
        else:
            os.killpg(process.pid, signal.SIGTERM)
        process.wait(timeout=10)
        self.explorer_process = None
        self.explorer_container = None
        return "Ladybug Explorer stopped."

    @Task(fastapi={"methods": ["GET"]})
    def get_inventory(self) -> Result:
        """Return the effective worker inventory.

        Returns:
            Result: The effective inventory for this worker.
        """
        return Result(task=f"{self.name}:get_inventory", result=self.nss_inventory)

    @Task(fastapi={"methods": ["GET"]})
    def get_version(self) -> Result:
        """Return versions of the worker dependencies.

        Returns:
            Result: NorFab, Python, Ladybug, and Yangson versions.
        """
        return Result(
            task=f"{self.name}:get_version",
            result={
                "norfab": importlib.metadata.version("norfab"),
                "ladybug": importlib.metadata.version("ladybug"),
                "yangson": importlib.metadata.version("yangson"),
                "python": sys.version.split()[0],
            },
        )

    @Task(input=SyncFromInput, output=SyncFromResult)
    def sync_from(self, devices: list[str] | str) -> Result:
        """Retrieve device configuration over gNMI and merge it into the graph.

        Args:
            devices: Device names in the Nornir inventory. A single name is also accepted.

        Returns:
            Result: Per-device status and errors. A device is imported atomically.
                Missing, duplicated, or failed devices are reported as failures.
                Only root-level JSON object updates are supported.

        Raises:
            ValueError: If devices contains duplicate names.
        """
        if isinstance(devices, str):
            devices = [devices]
        if len(devices) != len(set(devices)):
            raise ValueError("device names must be unique")
        # Request full configuration as YANG-modeled JSON from Nornir hosts.
        response = self.client.run_job(
            "nornir",
            "gnmi_get",
            kwargs={
                "FL": devices,
                "path": ["/"],
                "datatype": "config",
                "encoding": "json_ietf",
                "add_details": True,
            },
        )
        # Collect matches across workers so ambiguous device ownership is rejected.
        candidates = {device: [] for device in devices}
        for reply in (response or {}).values():
            if reply["failed"]:
                continue
            for device, host in reply["result"].items():
                if device in candidates:
                    candidates[device].append(host)

        outcomes = {}
        for device, matches in candidates.items():
            try:
                if len(matches) != 1:
                    raise ValueError(
                        "device not found"
                        if not matches
                        else "device matched multiple Nornir workers"
                    )
                task = matches[0].get("get")
                if not isinstance(task, dict) or task.get("failed") is not False:
                    raise ValueError(f"gNMI get failed: {task}")
                notifications = task.get("result", {}).get("notification")
                if not isinstance(notifications, list) or not notifications:
                    raise ValueError("gNMI get returned no configuration")
                # Combine root updates before making any changes for this device.
                document = {}
                for notification in notifications:
                    if notification.get("prefix") not in (None, "", "/"):
                        raise ValueError("gNMI response has a non-root prefix")
                    for update in notification.get("update", []):
                        if update.get("path") not in (None, "", "/") or not isinstance(
                            update.get("val"), dict
                        ):
                            raise ValueError(
                                "gNMI response contains a non-root or non-object update"
                            )
                        for name, value in update["val"].items():
                            if name in document:
                                raise ValueError(
                                    f"duplicate root member {name} in gNMI response"
                                )
                            document[name] = value
                if not document:
                    raise ValueError("gNMI get returned no configuration")
                self.ingest_json(device, json.dumps(document))
                outcomes[device] = {"status": "completed", "errors": []}
            except Exception as error:
                outcomes[device] = {"status": "failed", "errors": [str(error)]}
        failed = [
            name for name, result in outcomes.items() if result["status"] == "failed"
        ]
        return Result(
            task=f"{self.name}:sync_from",
            result=outcomes,
            failed=bool(failed),
            resources=devices,
            resources_failed=failed,
            errors=[f"{name}: {outcomes[name]['errors'][0]}" for name in failed],
        )

    def ingest_json(self, device: str, data: str) -> None:
        """Merge one RFC 7951 JSON document into the device graph."""

        def decode_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
            # Reject duplicate JSON members before dictionary decoding loses them.
            result = {}
            for name, value in pairs:
                if name in result:
                    raise ValueError(f"duplicate JSON member {name}")
                result[name] = value
            return result

        # Resolve incoming values against YANG before building graph records.
        raw = json.loads(data, object_pairs_hook=decode_object)
        tree = self.model.from_raw(raw)
        records = {(): {}}
        choices = {}

        def visit(instance: Any, parent_path: tuple) -> None:
            parent_schema = instance.schema_node
            for member_name in instance:
                child = instance[member_name]
                schema = child.schema_node
                if schema.content_type() == ContentType.nonconfig:
                    raise ValueError(
                        f"state data is not supported at {child.json_pointer()}"
                    )
                # Namespace-qualified names remain stable across prefix changes.
                name = f"{{{self.model.schema_data.modules_by_name[schema.ns].xml_namespace}}}{schema.name}"
                branch = schema
                # Track selected YANG cases to detect conflicts and replace old cases.
                while branch.parent is not None and branch.parent is not parent_schema:
                    if isinstance(branch, CaseNode) and isinstance(
                        branch.parent, ChoiceNode
                    ):
                        choice = branch.parent
                        choice_key = (parent_path, choice.ns, choice.name)
                        old_case = choices.setdefault(choice_key, branch)
                        if old_case is not branch:
                            raise ValueError(
                                f"multiple cases selected at {child.json_pointer()}"
                            )
                    branch = branch.parent
                if isinstance(schema, (LeafNode, LeafListNode)):
                    values = (
                        child.value
                        if isinstance(schema, LeafListNode)
                        else [child.value]
                    )
                    for value in values:
                        if value not in schema.type:
                            raise ValueError(f"invalid value at {child.json_pointer()}")
                    records[parent_path][name] = child.value
                elif isinstance(schema, ContainerNode):
                    path = parent_path + ((name,),)
                    records.setdefault(path, {})
                    visit(child, path)
                elif isinstance(schema, ListNode):
                    for entry in child:
                        # YANG list keys make entry paths stable across partial updates.
                        keys = []
                        for key in schema.keys:
                            key_schema = schema.get_data_child(*key)
                            key_name = key_schema.iname()
                            if key_name not in entry.value:
                                raise ValueError(
                                    f"missing list key {key_name} at {entry.json_pointer()}"
                                )
                            key_instance = entry[key_name]
                            keys.append(
                                (
                                    f"{{{self.model.schema_data.modules_by_name[key_schema.ns].xml_namespace}}}{key_schema.name}",
                                    str(key_instance),
                                )
                            )
                        path = parent_path + ((name, tuple(keys)),)
                        if path in records:
                            raise ValueError(
                                f"duplicate list entry at {entry.json_pointer()}"
                            )
                        records[path] = {}
                        visit(entry, path)
                else:
                    raise ValueError(
                        f"unsupported schema node at {child.json_pointer()}"
                    )

        # Build the full update before opening the per-device transaction.
        visit(tree, ())
        with self.graph_lock:
            if self.graph_db is None:
                raise RuntimeError("graph database is closed")
            with ladybug.Connection(self.graph_db) as conn:
                conn.execute("BEGIN TRANSACTION")
                try:
                    root_id = serialize([device, []])
                    binding = list(
                        conn.execute(
                            "MATCH (n:Node {id: $id})-[:USES_SCHEMA]->(s:SchemaSet) RETURN s.id",
                            {"id": root_id},
                        )
                    )
                    if binding and binding[0][0] != self.schema_id:
                        raise ValueError(
                            "configuration root uses a different YANG model set"
                        )
                    rows = list(
                        conn.execute(
                            "MATCH (n:Node {root: $root}) RETURN n.path, n.properties",
                            {"root": device},
                        )
                    )
                    # Restore tuple paths so existing and incoming records can be merged.
                    stored = {}
                    for path, props in rows:
                        segments = []
                        for segment in json.loads(path):
                            if len(segment) == 1:
                                segments.append((segment[0],))
                            else:
                                segments.append(
                                    (
                                        segment[0],
                                        tuple(tuple(key) for key in segment[1]),
                                    )
                                )
                        stored[tuple(segments)] = json.loads(props)
                    # Remove data from competing cases within the same parent instance.
                    for (parent, _, _), selected in choices.items():
                        for other in selected.parent.children:
                            if other is selected:
                                continue
                            for competing in other.data_children():
                                competing_name = f"{{{self.model.schema_data.modules_by_name[competing.ns].xml_namespace}}}{competing.name}"
                                stored.get(parent, {}).pop(competing_name, None)
                                for path in list(stored):
                                    if (
                                        len(path) > len(parent)
                                        and path[: len(parent)] == parent
                                        and path[len(parent)][0] == competing_name
                                    ):
                                        del stored[path]
                    # Preserve omitted fields and nodes when applying the partial update.
                    for path, props in records.items():
                        stored.setdefault(path, {}).update(props)
                    # Rebuild this root and its containment edges within the transaction.
                    conn.execute(
                        "MATCH (n:Node {root: $root}) DETACH DELETE n", {"root": device}
                    )
                    conn.execute(
                        "MERGE (s:SchemaSet {id: $id}) SET s.manifest = $manifest",
                        {"id": self.schema_id, "manifest": self.schema_manifest},
                    )
                    for path, props in sorted(
                        stored.items(), key=lambda item: len(item[0])
                    ):
                        node_id = serialize([device, path])
                        conn.execute(
                            "CREATE (n:Node {id: $id, root: $root, path: $path, properties: $props})",
                            {
                                "id": node_id,
                                "root": device,
                                "path": serialize(path),
                                "props": serialize(props),
                            },
                        )
                        if path:
                            conn.execute(
                                "MATCH (p:Node {id: $parent}), (n:Node {id: $id}) CREATE (p)-[:CONTAINS]->(n)",
                                {
                                    "parent": serialize([device, path[:-1]]),
                                    "id": node_id,
                                },
                            )
                    conn.execute(
                        "MATCH (n:Node {id: $root}), (s:SchemaSet {id: $schema}) CREATE (n)-[:USES_SCHEMA]->(s)",
                        {"root": root_id, "schema": self.schema_id},
                    )
                    conn.execute("COMMIT")
                except Exception:
                    conn.execute("ROLLBACK")
                    raise

# NorFab State Service JSON Ingestion

## Task

The `nss` worker exposes `sync_from(devices)` through the existing NorFab job interface. It requests configuration using the Nornir service's `gnmi_get` task for the named devices, with the root path and JSON IETF encoding. It imports each device independently and reports results by device. The internal JSON ingestion method maps configuration data encoded according to [RFC 7951](https://www.rfc-editor.org/rfc/rfc7951.html).

Each device response includes the ancestor objects and list keys needed to locate the supplied values.

```json
{
  "openconfig-interfaces:interfaces": {
    "interface": [
      {
        "name": "Ethernet2",
        "config": {
          "description": "P2P to ceos-leaf-1 Ethernet1"
        }
      }
    ]
  }
}
```

## YANG Processing

Use [Yangson](https://yangson.labs.nic.cz/datamodel.html) for YANG processing. At startup, load one `DataModel` from a configured YANG Library manifest and local module directories. The model set includes the modules and dependencies required by the input. Reuse it for successive imports into a root.

Decode JSON using the Python standard library, rejecting duplicate object members. Pass the decoded object to Yangson's `DataModel.from_raw()` to resolve schema members and decode RFC 7951 values. Use Yangson's schema information for node kinds, list key declarations, and choice and case membership. Use its type APIs for constraints on supplied values. Skip whole-datastore validation because a merge payload can omit required nodes and reference targets. [Yangson schema nodes](https://yangson.labs.nic.cz/schemanode.html) · [Yangson data types](https://yangson.labs.nic.cz/datatype.html)

NSS walks the schema-backed instance tree to build graph paths and records. It checks that each list entry has all its keys and rejects duplicate graph paths before writing. Verify the chosen Yangson release against the OpenConfig example and a composite-key partial update before integrating storage.

## Graph Mapping

| YANG Data | Graph Representation |
| --- | --- |
| Container | One node identified under its parent by its namespace-qualified schema identifier. |
| List entry | One node identified under its parent by its namespace-qualified list identifier and the typed values of all declared key leaves, in schema key order. |
| Leaf | A namespace-qualified property on its containing node, decoded using its YANG type. |
| Leaf-list | A namespace-qualified list property on its containing node, decoded using its YANG type. |

Each node is unique by root name and canonical instance path. Path segments keep identifiers and key values distinct so punctuation in a value cannot cause collisions. A directed `CONTAINS` edge connects each node to its parent from the named root down. Reference leaves are stored as properties. YANG choices and cases guide merge behavior. Their data nodes map directly under the containing graph node.

## Merge And Persistence

Resolve supplied JSON members against the configured schema and decode their values before writing. Reject malformed JSON, duplicate member names, unknown schema members, unsupported constructs, missing list keys, duplicate instance paths, and invalid encoded values. Use Yangson's effective schema to identify state nodes (`config false`). If the payload includes a state node, reject the entire import and report its path. Permit omitted configuration fields in partial updates.

Create the named root on first import. Recursively create or update nodes by canonical path. Update supplied properties and preserve omitted properties, nodes, and list entries. A supplied leaf-list replaces that property's value. Other roots are unaffected.

When supplied data selects a case in a YANG choice, remove stored properties and subtrees belonging to the other cases of that choice under the same parent instance. Keep omitted data in the selected case and data outside the choice. A payload that omits the choice leaves its stored case unchanged. Reject a payload that selects multiple cases of the same choice under the same parent instance. Resolve case membership from the effective schema, including implicit cases, and apply removals and writes in the same transaction.

Each configuration root links to a schema-set node containing the YANG Library manifest and a fingerprint of the manifest and loaded module files. Roots using the same schema set share the node. A subsequent import fails without changes if the loaded schema fingerprint differs from the root's schema. Migration to a changed schema is a future capability.

The worker owns a persistent embedded Ladybug database separate from its NorFab job database. Serialize writes and apply each import in one transaction. A failed import returns a failed job result and leaves the previous graph intact.

## Acceptance

- Import JSON for two OpenConfig interfaces through the NorFab client. Verify node paths, typed properties, and containment edges. Restart the worker and confirm the graph persists.
- Merge the example for `Ethernet2`. Verify that its existing description changes, its omitted `mtu` survives, and the other interface is unchanged.
- Merge a list entry identified by a composite key. Verify that changing the order of JSON members preserves the same node identity.
- Merge data that selects a different YANG case. Verify that the prior case's properties and child nodes are removed, and that siblings outside the choice and other parent instances are preserved. Verify that a payload selecting two cases fails without changing the graph.
- Submit a payload with a missing list key. Verify the job fails and the persisted graph is unchanged.
- Submit a payload with a valid configuration change and a state node. Verify the failure identifies the state node path and the configuration change is not applied.

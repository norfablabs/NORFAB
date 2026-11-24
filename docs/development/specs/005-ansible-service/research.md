# Ansible Service Research And Planning Considerations

**Date**: 2026-11-16

**Status**: Preliminary recommendations for [the draft specification](spec.md). No implementation plan or implementation is approved.

## Choose The Python Integration

Recommend Ansible Runner's Python interface. Ansible explicitly describes its internal Python API as unsupported for external use and recommends Runner for executing playbooks or modules. Runner provides event/status callbacks, final statistics, and cancellation callbacks. This satisfies programmatic Python integration while keeping execution in a child process.

Sources: [Ansible Python API](https://docs.ansible.com/projects/ansible/latest/dev_guide/developing_api.html), [Runner Python Interface](https://docs.ansible.com/projects/runner/en/stable/python_interface/).

Direct use of internal executor/inventory classes remains an alternative only if deliberately chosen with pinned-version maintenance and process isolation. Confirm this choice during planning before writing the worker.

## Shape The Initial Service

Proposed names below are design candidates, not existing commands or supported interfaces.

| Worker Task | Candidate Shell Path | Purpose |
| --- | --- | --- |
| `run_playbook` | `ansible run playbook` | Execute with limit, tags, skip-tags, extra-vars, check, diff, forks, and execution-timeout. |
| `get_inventory` | `ansible inventory` | Return sanitized host/group information with optional limit. |
| `validate_playbook` | `ansible validate playbook` | Syntax check without task execution. |
| `list_hosts` | `ansible list hosts` | Preview selected hosts. |
| `list_tasks` | `ansible list tasks` | Preview tasks, noting dynamic include limitations. |
| `get_status`, `get_version` | `show` integration to confirm | Report readiness and installed versions. |

Use `NFPWorker`, `Task`, existing job events, and normal `Result` handling. Keep typed input/output models in `norfab/workers/ansible_worker/ansible_models.py`. Reuse input models in PICLE shell classes, following the workflow shell's `ClientRunJobArgs` and `run_future_job` pattern. Keep client wait timeout distinct from execution timeout. Avoid arbitrary command-line passthrough.

Confirm result shapes against real Runner output before defining detailed models. Module result bodies are dynamic. Stable run status, host identity, task identity, recap, and errors can be typed separately without guessing every module schema.

## Separate Worker And Device Inventory

Candidate worker configuration, to validate during planning:

```yaml
service: ansible
projects:
  network:
    path: ./projects/network
inventories:
  lab:
    path: ./inventories/lab.yaml
default_project: network
default_inventory: lab
execution:
  forks: 5
  timeout: 600
```

These keys are proposed, not accepted model fields. Projects and inventory are independent named resources. Keep credentials out of diagnostic output. A project should contain `playbooks/`, `roles/`, templates, and any collection requirements. Dependencies are installed during provisioning, not job execution.

Native device inventory example:

```yaml
all:
  children:
    eos:
      vars:
        ansible_connection: ansible.netcommon.network_cli
        ansible_network_os: arista.eos.eos
        ansible_user: automation
      hosts:
        leaf1:
          ansible_host: 192.0.2.11
        leaf2:
          ansible_host: 192.0.2.12
```

Validate inventory precedence, project configuration discovery, symlink containment, secret provisioning, and collection resolution against the selected versions. Do not invent a second variable-merging system or automatically copy Nornir credentials.

## Evaluate Additional Capabilities

| Capability | Operator Value | Recommendation |
| --- | --- | --- |
| Check/diff and syntax/host/task previews | Review intended scope and predicted changes. | Initial scope, with module limitations. |
| Ad hoc module execution | Run one network module without a playbook. | Next candidate. Prefer fully qualified module names and structured arguments. |
| Facts gathering | Retrieve device facts in normal NorFab results. | Initially use playbooks. Consider a convenience task after demand is established. |
| Collection/module discovery and documentation | Find installed network capabilities. | Useful read-only follow-up. |
| Dynamic inventory and Netbox inventory plugin | Reuse an external source of truth. | Follow-up with explicit credentials, ownership, and plugin execution rules. |
| Vault-encrypted variable files | Reuse encrypted automation content. | Follow-up after non-interactive secret handling is specified. No encrypt/decrypt management endpoint initially. |
| Execution environments | Reproduce collection and dependency sets. | Later packaging option, with image trust and lifecycle decisions. |
| Role/collection installation | Manage dependencies remotely. | Keep in provisioning initially. Adds supply-chain and concurrent-install concerns. |
| Persistent facts and downloadable artifacts | Reuse facts and inspect previous runs. | Defer until retention, access, cleanup, and size bounds are defined. |
| Workflow scheduling and compliance checks | Chain or periodically run playbooks. | Compose with existing NorFab workflow/scheduling and playbooks. Avoid another orchestration engine. |

## Plan Small Delivery Slices

1. Confirm Runner, compatible Python/Ansible/collection versions, Linux packaging, execution isolation, project source, and native inventory behavior. Prove one network playbook and inspect actual output.
2. Add optional dependency packaging and worker registration, canonical models, inventory loading, and one read-only public-client execution test.
3. Add inventory/preflight tasks, host selection, execution bounds, cleanup, honest failure reporting, and focused acceptance coverage.
4. Add shell classes using canonical models, help/completion only where cheap, and shell dispatch coverage. Verify FastAPI and MCP exposure through existing discovery rather than adding parallel task logic.
5. Add overview, inventory page, one page per public task, API references, installation guidance, and release notes. Follow the four-interface documentation pattern and keep Python API references last.

Start with a few focused integration tests in `tests/services/`, fixtures in the existing test inventory, and shell tests in the existing client test layout. Use the Docker network lab for network execution and controlled local playbooks for deterministic failure/deadline cases where useful. Tests must run through the public client whenever possible. No Netbox manifest entry is needed unless tests actually access Netbox records.

Before implementation, the full plan must settle result-size bounds and truncation reporting, exact options/defaults, process termination and shutdown cleanup, temporary directory permissions, redaction coverage, and supported collection fixtures. Do not claim abrupt process death guarantees cleanup unless a recovery mechanism is designed and tested.

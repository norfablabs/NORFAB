---
name: published-interface-check
tools:
  retrieve_interfaces_details:
    description: Read the state of an interface on matching devices.
    input_schema:
      type: object
      properties:
        FC:
          type: string
        interface_name:
          type: string
      required: [FC, interface_name]
    norfab:
      service: nornir
      task: cli
      job_data: [interface_name]
      kwargs:
        commands: nf://agents/interface_check.j2
---

Call retrieve_interfaces_details for the requested device and interface, then report the observed state.

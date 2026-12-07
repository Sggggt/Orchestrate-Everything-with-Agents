# stdio module interface

Process execution protocol, tool proxying, suspension/resume and managed process trees.

Source: [src/oea/stdio/](../../src/oea/stdio/)

## Python interface

- `stdio/__init__.py`: `ProcessContext`
  - `async invoke_tool(self, name, arguments, idempotency_key)`
  - `async list_tools(self)`
  - `async instructions(self)`
  - `async complete(self, idempotency_key)`
  - `async execute_model_calls(self, response_id)`
  - `async progress(self, text)`
- `stdio/__init__.py`: `run_agent(program)`
- `stdio/agent.py`: `ProcessAgentTool`
  - `describe(self)`
  - `async invoke(self, request)`
- `stdio/process_tree.py`: `OwnedProcessTree`
  - `async stop(self)`
  - `close(self)`
- `stdio/protocol.py`: `ProgramResult`
  - `boundary(self)`

## Dependencies and boundaries

Dependencies: contracts, storage, tools.

Cross-module calls use explicit Python objects and injected services. The shared operation registry defines callable HTTP and MCP operations; the implementing service enforces execution authorization.

Reply requests retain control protocol 8.0: inputs.list/get/reply supervises original requests. wait_for_input explicitly selects human or agent mode; sender provenance and direct-human eligibility are enforced by the host, including program and custom-graph suspensions. See [reply semantics](../collaboration.md#reply-requests-and-tool-choice).

The host supplies accepted requester identity, task-parent identity and a reply inbox route without treating them as permission grants. A private question board may not be readable by its sender; return a directed answer to the requester's inbox when a quoted reply would not deliver. Agent replies retain source attribution and enter model context as evidence, rather than masquerading as a human instruction. Recovery may reuse an already accepted client reply without asking the same question again; a controller cannot supply a new human answer.

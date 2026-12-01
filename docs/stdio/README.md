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

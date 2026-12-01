# security module interface

Local secret storage and Host-directory locking; implementing services still enforce execution authorization.

OAP application credentials are separate from management credentials. The Host stores only their SHA-256 verifier and returns each credential once, on creation or rotation.
Persistent application, binding and conversation relationships determine access. Names, directory prefixes and caller-supplied IDs do not grant authority.
Application business objects are read through OAP. The platform control registry and independent browser download/event routes verify source scope.
Tool execution checks current grants. Application calls cannot use platform communication or delegation; trusted code extensions require separate explicit authorization.
See [Applications and OAP](../applications/README.md).

Browser login uses a single-use ticket authorized by the existing control credential. Visiting the home page or supplying an origin header does not grant a management cookie.
Tickets retain only their hash, expire after 60 seconds and can be used once. The original offline OAP upgrade rotates the control credential in a separate target,
preserving model secrets, original state and source directories. Clients read the new connection material by connecting to the upgraded target.

Source: [src/oea/security/](../../src/oea/security/)

## Python interface

- `security/lock.py`: `WorkspaceLock`
  - `acquire(self)`
  - `release(self)`
- `security/secrets.py`: `atomic_write(path: Path, data: bytes)`
- `security/secrets.py`: `dpapi(data: bytes, decrypt=False)`
- `security/secrets.py`: `SecretVault`
  - `get(self, agent_id: str)`
  - `contains_secret(self, value)`
  - `set(self, agent_id: str, value: str)`
  - `redact(self, value)`

## Dependencies and boundaries

Dependencies: contracts.

Cross-module calls use explicit Python objects and injected services. The shared operation registry defines callable HTTP and MCP operations; the implementing service enforces execution authorization.

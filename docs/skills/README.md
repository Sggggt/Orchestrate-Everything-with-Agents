# skills module interface

Skill registration, versions, discovery, on-demand loading and revocation.

Source: [src/oea/skills/](../../src/oea/skills/)

## Python interface

- `skills/service.py`: `SkillSource`
- `skills/service.py`: `Skills`
  - `async open(self)`
  - `source_path(self, directory, relative)`
  - `main_body(self, definition)`
  - `async schema(self)`
  - `metadata(body, *, required=False)`
  - `async inspect_local(self, path: Path)`
  - `async register_directory(self, directory: Path, project_id: str | None=None, *, enabled: bool=True)`
  - `async describe(self, skill_id: str, project_id: str | None=None)`
  - `async register(self, definition: SkillSource, *, expected_revision: int | None=None)`
  - `scoped(db, skill_id, project_id, *, include_removed=False)`
  - `async get(self, skill_id: str, project_id: str | None=None)`
  - `async list(self, project_id: str | None=None, *, cursor: int=0, limit: int=25)`
  - `async refresh(self, skill_id: str, project_id: str | None, expected_revision: int)`
  - `async set_enabled(self, skill_id: str, project_id: str | None, enabled: bool, expected_revision: int)`
  - `async set_scope(self, skill_id: str, project_id: str | None, expected_revision: int)`
  - `async remove(self, skill_id: str, project_id: str | None, expected_revision: int)`
  - `pin(self, db, definition, project_id)`
  - `authorize(self, binding, current_binding, project_id)`
  - `async body(self, skill_id, revision)`
  - `async read(self, skill_id: str, project_id: str | None=None, *, path: str='SKILL.md', revision: int | None=None, offset: int=0, limit: int=8192)`
  - `async files(self, skill_id: str, project_id: str | None=None, *, path: str='', after: str='', limit: int=25)`

## Visibility and dependency boundaries

- Skills default to global visibility (`project_id=None`). `skills.set_scope` can make a standalone Skill private to one project or restore global visibility.
- A Skill owned or referenced by a plugin (`plugin_bound=True`) remains global and cannot be assigned to a project.
- Dependencies: contracts, storage.

Cross-module calls use explicit Python objects and injected services. The shared operation registry defines callable HTTP and MCP operations; the implementing service enforces execution authorization.

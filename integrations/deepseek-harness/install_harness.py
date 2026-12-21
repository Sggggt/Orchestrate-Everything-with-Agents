"""Install the generated OEA Skill and MCP row in an unmodified Harness desktop profile."""

import json
import os
from pathlib import Path
import shutil
import tempfile


def install(home: Path, client: Path):
    profile = home / "profiles/desktop/cordis.patch.yml"
    skill = client / "skills/orchestrate-everything-with-agents"
    target = home / "skills" / skill.name
    command = shutil.which("oea")
    if not command or not Path(command).is_absolute():
        raise SystemExit("Install OEA and put its CLI on PATH first.")
    if not profile.is_file():
        raise SystemExit("Start DeepSeek Harness once to create its desktop profile, then quit it.")
    if profile.is_symlink() or target.is_symlink():
        raise SystemExit("Review the linked configuration before installing manually.")
    original = profile.read_bytes()
    patch = json.loads((client / "cordis.patch.yml").read_text(encoding="utf-8"))
    patch[0]["insert"][0]["config"]["command"] = command
    body = json.dumps(patch, indent=2, ensure_ascii=False)
    text = original.decode("utf-8-sig").replace("\r\n", "\n").rstrip()
    if text.endswith(body) and (target / "SKILL.md").is_file():
        return
    if target.exists():
        raise SystemExit("An OEA Skill already exists. Review it before merging manually.")
    if not text.endswith("[]") or any(line.strip() and not line.lstrip().startswith("#")
                                      for line in text[:-2].splitlines()):
        raise SystemExit("Custom desktop patch detected. Merge the OEA insert entry manually.")
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=home) as tmp:
        staged = Path(tmp) / profile.name
        staged.write_text(text[:-2] + body + "\n", encoding="utf-8")
        shutil.copytree(skill, Path(tmp) / skill.name)
        if profile.read_bytes() != original:
            raise SystemExit("The profile changed during installation.")
        (Path(tmp) / skill.name).rename(target)
        try:
            os.replace(staged, profile)
        except OSError:
            target.rename(Path(tmp) / skill.name)
            raise


if __name__ == "__main__":
    install(Path(os.environ.get("DSH_HOME", Path.home() / ".dsh")),
            Path(__file__).resolve().parent / "clients/deepseek-harness/oea")

"""Assemble optional Agent integrations from public source files only."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo


ROOT = Path(__file__).resolve().parents[1]
INTEGRATIONS = ROOT / "integrations"
SKILL = "orchestrate-everything-with-agents"
SHARED_SKILL = INTEGRATIONS / "codex" / "oea" / "skills" / SKILL
# Do not copy developer notes or other local files from a source checkout.
SKILL_FILES = (
    "SKILL.md", "assets/mark.svg",
    "references/langgraph.md", "references/local-instance.md", "references/protocol.md",
    "references/sdk.md", "references/system-prompts.md",
    "workflows/agent-architecture.md", "workflows/applications.md", "workflows/collaboration.md",
    "workflows/configure.md", "workflows/control.md", "workflows/develop.md",
    "workflows/maintenance.md", "workflows/mcp.md", "workflows/orchestration.md", "workflows/plugins.md",
)
CLIENT_FILES = {
    "deepseek-harness": ("cordis.patch.yml",),
    "hermes": ("plugin.json", "mcp.json"),
    "claude-code": (".claude-plugin/plugin.json",),
}


def build_provider(product, out):
    source = INTEGRATIONS / product / "provider"
    manifest = json.loads((source / "plugin.json").read_text(encoding="utf-8"))
    provider = manifest["extensions"]["org.oea"]["agent_provider"]
    if provider["id"] != product or manifest["name"] != "provider-" + product:
        raise ValueError(f"Mismatched provider identity for {product}")
    # These ACP event and permission adapters are also used by the bundled client.
    shared = INTEGRATIONS / "antigravity/provider/adapter"
    files = {name: source / name for name in ("plugin.json", "provider.py", "logo.png", "LOGO-LICENSE.txt")}
    if product == "deepseek-harness":
        files["workspace.mjs"] = source / "workspace.mjs"
        files["policy.mjs"] = source / "policy.mjs"
    if product == "hermes":
        files["terminal.py"] = source / "terminal.py"
        files["engine.py"] = source / "engine.py"
    files["LICENSE"] = ROOT / "LICENSE"
    for folder, names in ((shared, ("__init__.py", "activity.py", "prompts.py")),
                          (INTEGRATIONS / "acp", ("acp.py", "bridge.py", "options.py"))):
        for name in names:
            files["adapter/" + name] = folder / name
    archive = out / f"provider-{product}-{manifest['version']}.zip"
    with ZipFile(archive, "x") as package:
        for name, path in sorted(files.items()):
            package.writestr(ZipInfo(name), path.read_bytes(), compress_type=ZIP_DEFLATED)
    return provider["name"]


def build_client(product, label, out):
    client = out / "clients" / product / "oea"
    for name in CLIENT_FILES[product]:
        dest = client / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(INTEGRATIONS / product / "client" / name, dest)
    shutil.copyfile(ROOT / "LICENSE", client / "LICENSE")
    skill = client / "skills" / SKILL
    # Reuse the public workflow library without including client-specific UI metadata.
    for name in SKILL_FILES:
        dest = skill / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(SHARED_SKILL / name, dest)
    (client / "README.md").write_text(
        f"# OEA for {label}\n\nStart the local OEA host and reload the client. "
        "Use the OEA skill and its two MCP operations to inspect host status and work with projects "
        "and group chats. Create a conversation from OEA for direct wake-up and select a registration "
        "number there. This package contains no credentials.\n", encoding="utf-8", newline="\n")
    if product != "claude-code":
        with (skill / "SKILL.md").open("a", encoding="utf-8", newline="\n") as f:
            f.write(f"\n## {label}\n\n本客户端的产品名为 {label}。OEA 工作台创建的私聊无需注册号。用户选择加入群聊后，沿用当前会话的群聊身份。"
                    "优先使用该会话的 `oea_chat` 工具调用群聊操作，沿用群消息中的 `consumer_id`，不要重复注册。"
                    "一般管理操作使用 OEA 控制工具。独立客户端发起的会话可直接使用控制工具主动入群和读取收件箱。"
                    "只有带原生会话绑定的登录可由群聊主动唤醒。用户要求登出时调用 `external_agents.logout`，"
                    "不删除历史或离群。\n")


def build(output):
    dest = output.resolve()
    if dest.is_relative_to(ROOT):
        raise ValueError("Choose an output directory outside the source tree.")
    dest.mkdir(parents=True, exist_ok=False)
    packages = dest / "packages"
    packages.mkdir()
    for product in CLIENT_FILES:
        # Claude Code already ships in the Host. Never replace it with a second registration.
        label = "Claude Code" if product == "claude-code" else build_provider(product, packages)
        build_client(product, label, dest)
    shutil.copyfile(INTEGRATIONS / "deepseek-harness/install_harness.py", dest / "install_harness.py")
    sums = [f"{sha256(p.read_bytes()).hexdigest()}  {p.name}\n" for p in sorted(packages.glob("*.zip"))]
    (packages / "SHA256SUMS").write_text("".join(sums), encoding="ascii", newline="\n")


def build_archive(output):
    """Package the same allowlisted client and provider files as the local builder."""
    target = output.resolve()
    if target.is_relative_to(ROOT):
        raise ValueError("Choose an archive outside the source tree.")
    with TemporaryDirectory(dir=target.parent) as temporary:
        bundle = Path(temporary) / "bundle"
        build(bundle)
        with ZipFile(target, "x") as archive:
            for file in sorted(bundle.rglob("*")):
                if file.is_file():
                    entry = ZipInfo(file.relative_to(bundle).as_posix())
                    archive.writestr(entry, file.read_bytes(), compress_type=ZIP_DEFLATED)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path, help="New directory outside the checkout")
    args = parser.parse_args()
    build(args.output)
    print(args.output.resolve())

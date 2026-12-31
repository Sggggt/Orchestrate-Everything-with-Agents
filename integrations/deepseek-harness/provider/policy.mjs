// Use the installed CLI's own policy service, including its native session
// projection, permissions, and model context. Only the root is OS-specific.
import { realpathSync } from "node:fs";
import { createRequire } from "node:module";
import { win32 } from "node:path";
import { pathToFileURL } from "node:url";

const cli = createRequire(realpathSync(process.argv[1]));
const { SandboxPolicyService } = await import(pathToFileURL(cli.resolve("@deepseek-ai/dsh-sandbox-policy")).href);

export default class WindowsProjectPolicy extends SandboxPolicyService {
  constructor(ctx, { workspaceRoot, ...defaults }) {
    if (!win32.isAbsolute(workspaceRoot) || workspaceRoot.includes("\0")) {
      throw new Error("Invalid Windows project directory");
    }
    super(ctx, defaults);
    this.workspaceRoot = workspaceRoot;
  }

  // Harness 0.3.0-rc.4 otherwise checks a Windows drive with POSIX
  // isAbsolute(). This binding never grants another working directory.
  sessionWorkspaceRoot(session) {
    if (!session || this.ctx.get("agents")?.get(session.id)?.session !== session ||
        this.ctx.get("workingDirectory")?.get(session) !== this.workspaceRoot) {
      throw new Error("Unexpected project directory");
    }
    return this.workspaceRoot;
  }
}

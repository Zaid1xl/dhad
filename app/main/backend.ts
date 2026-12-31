import { type ChildProcess, spawn } from "node:child_process";
import { randomBytes } from "node:crypto";
import { existsSync } from "node:fs";
import { join } from "node:path";
import { createInterface } from "node:readline";
import type { Method, Reply } from "../shared";

const START_TIMEOUT_MS = 90_000; // the first start after installing waits for the virus scanner

/** Runs the Python service on a random local port. Starts it again if it ever dies. */
export class Backend {
  private readonly token = randomBytes(32).toString("hex");
  private child?: ChildProcess;
  private port?: Promise<number>;
  private stopped = false;

  /** `folder` holds python.exe and everything it needs. In development that is the .venv. */
  constructor(
    private readonly folder: string,
    private readonly dataFolder: string,
    private readonly installed: boolean,
  ) {}

  start(): Promise<number> {
    this.port ??= this.launch().catch((error) => {
      this.port = undefined;
      throw error;
    });
    return this.port;
  }

  /** Closing stdin tells the service to finish and exit. */
  stop(): void {
    this.stopped = true;
    this.child?.stdin?.end();
  }

  async request(method: Method, path: string, body?: unknown): Promise<Reply> {
    let port: number;
    try {
      port = await this.start();
    } catch (error) {
      return { status: 503, data: { detail: { code: "backend", message: String(error) } } };
    }
    try {
      const reply = await fetch(`http://127.0.0.1:${port}${path}`, {
        method,
        headers: { Authorization: `Bearer ${this.token}`, "Content-Type": "application/json" },
        body: body === undefined ? undefined : JSON.stringify(body),
      });
      const text = await reply.text();
      return { status: reply.status, data: text ? JSON.parse(text) : null };
    } catch (error) {
      return { status: 503, data: { detail: { code: "backend", message: String(error) } } };
    }
  }

  /** Reads a stream of JSON lines for as long as the app runs, reconnecting when it breaks. */
  async follow(path: string, onEvent: (event: unknown) => void, onLost: () => void): Promise<void> {
    while (!this.stopped) {
      try {
        const port = await this.start();
        const reply = await fetch(`http://127.0.0.1:${port}${path}`, {
          headers: { Authorization: `Bearer ${this.token}` },
        });
        if (!reply.ok || !reply.body) throw new Error(`status ${reply.status}`);
        let rest = "";
        for await (const text of reply.body.pipeThrough(new TextDecoderStream())) {
          const lines = (rest + text).split("\n");
          rest = lines.pop()!;
          for (const line of lines) onEvent(JSON.parse(line));
        }
      } catch (error) {
        if (!this.stopped) console.error("[backend] events:", error);
      }
      if (this.stopped) return;
      onLost();
      await new Promise((resolve) => setTimeout(resolve, 1000));
    }
  }

  private launch(): Promise<number> {
    const python = this.installed
      ? join(this.folder, "python.exe")
      : join(this.folder, ".venv", "Scripts", "python.exe");
    // -I: another Python on this PC, or its settings, must not get in the way.
    const options = this.installed ? ["-I", "-B", "-X", "utf8"] : [];
    return new Promise((resolve, reject) => {
      if (!existsSync(python)) {
        reject(new Error(this.installed ? "Files are missing. Install Dhad again." : "Python environment not found. Run: npm run setup"));
        return;
      }
      const child = spawn(python, [...options, "-m", "taarib", this.dataFolder], {
        cwd: this.folder,
        env: {
          ...process.env,
          TAARIB_TOKEN: this.token,
          TAARIB_SHELL_PID: String(process.pid),
          PYTHONUTF8: "1",
        },
        stdio: ["pipe", "pipe", "pipe"],
        windowsHide: true,
      });
      this.child = child;

      const timer = setTimeout(() => {
        child.kill();
        reject(new Error("The translation service took too long to start"));
      }, START_TIMEOUT_MS);

      let lastError = "";
      createInterface({ input: child.stderr }).on("line", (line) => {
        lastError = line;
        console.error("[backend]", line);
      });
      createInterface({ input: child.stdout }).on("line", (line) => {
        const ready = /^READY (\d+)$/.exec(line);
        if (!ready) return;
        clearTimeout(timer);
        resolve(Number(ready[1]));
      });
      child.on("error", reject);
      child.on("exit", (code) => {
        clearTimeout(timer);
        this.port = undefined;
        reject(new Error(lastError || `The translation service stopped (code ${code})`));
      });
    });
  }
}

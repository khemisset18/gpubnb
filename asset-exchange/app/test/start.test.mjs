// Starting the real programs, twice and killed. Needs what the application needs: Linux, Python, OpenSSL 3.2 or later.
import test from "node:test";
import assert from "node:assert/strict";
import { spawn, spawnSync } from "node:child_process";
import { mkdtempSync, writeFileSync } from "node:fs";
import { createServer } from "node:http";
import { tmpdir } from "node:os";
import { join } from "node:path";

test("a second start says so and leaves no program behind", async (t) => {
  const directory = mkdtempSync(join(tmpdir(), "gpubnb-start-"));
  writeFileSync(join(directory, "hub.json"), JSON.stringify({ host: "127.0.0.1", port: 9, token: "x" }));
  const free = createServer(); const port = await new Promise((r) => { free.listen(0, "127.0.0.1", () => r(free.address().port)); }); await new Promise((r) => { free.close(r); });
  const program = new URL("../agent/server.mjs", import.meta.url).pathname;
  const running = () => spawnSync("pgrep", ["-f", `(vault|wallet).py ${directory}`]).stdout.toString().split("\n").filter(Boolean).length;
  const until = async (n) => { for (let i = 0; i < 100 && running() !== n; i += 1) await new Promise((r) => { setTimeout(r, 100); }); return running(); };
  const first = spawn(process.execPath, [program, directory, String(port)], { stdio: "ignore" });
  t.after(() => first.kill("SIGKILL"));
  assert.equal(await until(2), 2);
  const second = spawnSync(process.execPath, [program, directory, String(port)], { timeout: 10_000 });
  assert.equal(second.status, 1);
  assert.match(second.stderr.toString(), /Déjà démarré/);
  assert.equal(running(), 2);
  first.kill("SIGKILL");
  assert.equal(await until(0), 0, "the vault and the wallet stop with the program that started them");
});

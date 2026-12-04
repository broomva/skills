// The CLI is the user-facing surface; it must not decode bytes as text.
import { test } from "node:test";
import assert from "node:assert/strict";
import * as nfs from "node:fs";
import * as os from "node:os";
import * as path from "node:path";
import { execFileSync } from "node:child_process";
import { fileURLToPath } from "node:url";

const CLI = path.join(path.dirname(fileURLToPath(import.meta.url)), "..", "..", "scripts", "vbash.mjs");
const ROOT = path.join(path.dirname(fileURLToPath(import.meta.url)), "..", "..");
const run = (...args) => execFileSync(process.execPath, [CLI, ...args], { cwd: ROOT });

test("REGRESSION: --seed and cat round-trip binary without corruption", () => {
  const d = nfs.mkdtempSync(path.join(os.tmpdir(), "cli-"));
  const bin = Buffer.from([0, 1, 2, 255, 254, 0x80, 0x81, 0x0a, 0x00]);
  const host = path.join(d, "in.bin"), world = path.join(d, "w.json");
  nfs.writeFileSync(host, bin);
  run("init", world, "--seed", `${host}:/work/b.dat`);
  const out = run("cat", world, "/work/b.dat");
  assert.equal(out.toString("hex"), bin.toString("hex"), "CLI corrupted binary content");
});

test("fork via the CLI isolates the branch from the trunk", () => {
  const d = nfs.mkdtempSync(path.join(os.tmpdir(), "cli-"));
  const t = path.join(d, "t.json"), b = path.join(d, "b.json");
  run("init", t);
  run("exec", t, "echo base > /work/base.txt");
  run("fork", t, b);
  run("exec", b, "echo only > /work/branch.txt");
  const info = run("info", t).toString();
  assert.match(info, /base\.txt/);
  assert.ok(!info.includes("branch.txt"), "branch file leaked into the trunk");
});

test("REGRESSION: the CLI warns when shell state was not captured", () => {
  const d = nfs.mkdtempSync(path.join(os.tmpdir(), "cli-"));
  const world = path.join(d, "w.json");
  run("init", world);
  run("exec", world, "mkdir -p /work/s");
  let stderr = "";
  try { run("exec", world, "cd /work/s; set -e; false"); }
  catch (e) { stderr = String(e.stderr ?? ""); }
  assert.match(stderr, /NOT captured/, "a discarded cd/export was not reported to the user");
});

// `drive` launches Claude Code. A stub `claude` first on PATH records its argv, so
// the containment flags are asserted without running a model.
test("REGRESSION: drive passes --strict-mcp-config and denies host tools", () => {
  const d = nfs.mkdtempSync(path.join(os.tmpdir(), "cli-drive-"));
  const bin = path.join(d, "bin"), argvOut = path.join(d, "argv.json");
  const cfgOut = path.join(d, "mcp.json"), world = path.join(d, "w.json");
  nfs.mkdirSync(bin);
  nfs.writeFileSync(path.join(bin, "claude"),
    `#!${process.execPath}\n` +
    `const fs = require("node:fs"); const a = process.argv.slice(2);\n` +
    `fs.writeFileSync(${JSON.stringify(argvOut)}, JSON.stringify(a));\n` +
    `fs.copyFileSync(a[a.indexOf("--mcp-config") + 1], ${JSON.stringify(cfgOut)});\n`,
    { mode: 0o755 });
  run("init", world);
  execFileSync(process.execPath, [CLI, "drive", world, "list", "files"], {
    cwd: ROOT, env: { ...process.env, PATH: `${bin}${path.delimiter}${process.env.PATH}` },
  });
  const argv = JSON.parse(nfs.readFileSync(argvOut, "utf8"));
  assert.ok(argv.includes("--strict-mcp-config"),
    "without --strict-mcp-config Claude also loads the user's/project's MCP servers");
  assert.equal(argv[argv.indexOf("-p") + 1], "list files");
  assert.equal(argv[argv.indexOf("--allowed-tools") + 1], "mcp__vbash__vbash");
  const denied = argv[argv.indexOf("--disallowed-tools") + 1].split(",");
  for (const t of ["Bash", "Read", "Write", "Edit", "WebFetch"]) assert.ok(denied.includes(t), `${t} not denied`);
  const cfg = JSON.parse(nfs.readFileSync(cfgOut, "utf8"));
  assert.deepEqual(Object.keys(cfg.mcpServers), ["vbash"]);
  assert.equal(cfg.mcpServers.vbash.env.JB_WORLD, path.resolve(world));
});

/**
 * `d1 login --from-cookie` takes the session token from the environment or
 * stdin, so it never has to appear on a command line (shell history, `ps`).
 */

import { describe, expect, test } from "bun:test";
import { join } from "node:path";
import { SESSION_TOKEN_ENV, cookieToken } from "../src/cli.ts";
import { UsageError } from "../src/types.ts";

const noStdin = () => Promise.reject(new Error("stdin must not be read"));

describe("cookieToken", () => {
  test("absent flag means no cookie login", async () => {
    expect(await cookieToken(undefined, {}, noStdin)).toBeUndefined();
  });

  test("a bare flag reads D1_SESSION_TOKEN when it is set", async () => {
    const got = await cookieToken(true, { [SESSION_TOKEN_ENV]: " tok-env \n" }, noStdin);
    expect(got).toEqual({ token: "tok-env", source: "env" });
  });

  test("a bare flag reads stdin when the variable is unset", async () => {
    const got = await cookieToken(true, {}, async () => "tok-stdin\n");
    expect(got).toEqual({ token: "tok-stdin", source: "stdin" });
  });

  test("`-` always reads stdin, even with the variable set", async () => {
    const got = await cookieToken("-", { [SESSION_TOKEN_ENV]: "tok-env" }, async () => "tok-pipe");
    expect(got).toEqual({ token: "tok-pipe", source: "stdin" });
  });

  test("a literal value still works, tagged argv so the CLI can warn", async () => {
    const got = await cookieToken("tok-argv", {}, noStdin);
    expect(got).toEqual({ token: "tok-argv", source: "argv" });
  });

  test("an empty token is a usage error, not a sign-in attempt", async () => {
    await expect(cookieToken(true, {}, async () => "  \n")).rejects.toBeInstanceOf(UsageError);
  });
});

describe("the CLI end to end", () => {
  const CLI = join(import.meta.dir, "..", "src", "cli.ts");
  const CONFIG = join(process.env.TMPDIR ?? "/tmp", `d1-login-${process.pid}`);
  // Any request fails at a closed port, so exit 1 proves the token reached the
  // network layer and exit 2 proves nothing was sent.
  const DEAD = {
    HTTPS_PROXY: "http://127.0.0.1:1",
    HTTP_PROXY: "http://127.0.0.1:1",
    https_proxy: "http://127.0.0.1:1",
    http_proxy: "http://127.0.0.1:1",
  };

  async function run(env: Record<string, string>, stdin: string) {
    const base: Record<string, string | undefined> = { ...process.env };
    delete base[SESSION_TOKEN_ENV];
    const p = Bun.spawn(["bun", "run", CLI, "login", "--from-cookie"], {
      env: { ...base, D1_CONFIG_DIR: CONFIG, ...DEAD, ...env },
      stdin: new TextEncoder().encode(stdin),
      stdout: "pipe",
      stderr: "pipe",
    });
    const stderr = await new Response(p.stderr).text();
    await new Response(p.stdout).text();
    return { code: await p.exited, stderr };
  }

  test("a token piped on stdin is used", async () => {
    const { code, stderr } = await run({}, "tok-stdin\n");
    expect(code).toBe(1);
    expect(stderr).not.toContain("tok-stdin");
  }, 30_000);

  test("a token in D1_SESSION_TOKEN is used", async () => {
    const { code } = await run({ [SESSION_TOKEN_ENV]: "tok-env" }, "");
    expect(code).toBe(1);
  }, 30_000);

  test("no token anywhere exits 2 without a request", async () => {
    const { code, stderr } = await run({}, "");
    expect(code).toBe(2);
    expect(stderr).toContain(SESSION_TOKEN_ENV);
  }, 30_000);
});

import assert from "node:assert/strict";
import { mkdirSync } from "node:fs";
import { createRequire } from "node:module";
import { join, resolve } from "node:path";
import { startServer as serveDawn } from "../../skills/design/liquid-dawn/scripts/serve.mjs";
import { startServer as serveMidnight } from "../../skills/design/liquid-midnight/scripts/serve.mjs";

const require = createRequire(resolve(process.env.DESIGN_PLAYWRIGHT_DIR ?? ".", "package.json"));
const { chromium } = require("playwright");
const output = resolve(process.argv[2] ?? import.meta.dirname);
const skills = resolve(import.meta.dirname, "../../skills/design");
const subjects = [
  { name: "liquid-dawn", mode: "dawn", heading: "Calm is a material.", serve: serveDawn },
  { name: "liquid-midnight", mode: "night", heading: "Glass that moves like metal.", serve: serveMidnight },
];

mkdirSync(output, { recursive: true });
const browser = await chromium.launch({
  args: ["--use-angle=swiftshader", "--enable-unsafe-swiftshader"],
});
try {
  for (const { name, mode, heading, serve } of subjects) {
    const { server, port, url } = await serve(join(skills, name, "assets"));
    const origin = url ?? `http://127.0.0.1:${port}`;
    let page;
    try {
      page = await browser.newPage({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 1 });
      const errors = [];
      page.on("pageerror", (error) => errors.push(error.message));
      const response = await page.goto(`${origin}/specimen/index.html?t=6&mode=${mode}`);
      assert.ok(response?.ok(), `Could not load ${name}'s specimen`);
      await page.waitForFunction(() => window.__ready === true);
      await page.evaluate(async () => {
        await document.fonts.ready;
        window.renderAt(6);
        await new Promise((ready) => requestAnimationFrame(() => requestAnimationFrame(ready)));
      });
      assert.equal(await page.locator("h1").first().innerText(), heading);
      assert.deepEqual(errors, [], `${name}'s specimen reported page errors`);
      await page.screenshot({ path: join(output, `${name}.jpg`), type: "jpeg", quality: 87 });
    } finally {
      try {
        await page?.close();
      } finally {
        server.close();
      }
    }
  }
} finally {
  await browser.close();
}

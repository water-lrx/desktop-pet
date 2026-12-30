const test = require("node:test");
const assert = require("node:assert/strict");
const { spawn } = require("node:child_process");
const { mkdtempSync, readFileSync, rmSync } = require("node:fs");
const { tmpdir } = require("node:os");
const { join } = require("node:path");
const { setTimeout: delay } = require("node:timers/promises");
const { chromium } = require("playwright-core");

// Requires an interactive Windows desktop. Exercise the actual WinForms/WebView2 bridge.
test("desktop drag, resize, text input and clean exit", {
  skip: process.platform !== "win32", timeout: 35000,
}, async t => {
  const cwd = mkdtempSync(join(tmpdir(), "pet-native-"));
  t.after(() => rmSync(cwd, { recursive: true, force: true, maxRetries: 8 }));
  // Bypass .env just like the Edge tests. Keep the real CLI and window event loop.
  const start = "from app import envfile; envfile.load = lambda: {}; from app.__main__ import main; main()";
  const profile = join(cwd, "webview");
  const child = spawn("python", ["-c", start, "--desktop"], {
    cwd: join(__dirname, ".."), windowsHide: true, stdio: "ignore",
    env: { ...process.env, PET_DB_PATH: join(cwd, "test.db"),
      PET_LLM_API_KEY: "", PET_LLM_BASE_URL: "", PET_LLM_MODEL: "",
      WEBVIEW2_USER_DATA_FOLDER: profile,
      WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS: "--remote-debugging-port=0" },
  });
  const exited = new Promise(resolve => child.once("exit", resolve));
  try {
    let port;
    for (let i = 0; i < 100 && !port && child.exitCode === null; i++) {
      await delay(100);
      try {
        port = Number(readFileSync(join(profile, "EBWebView", "DevToolsActivePort"), "utf8").split("\n")[0]);
      } catch (error) {
        if (error.code !== "ENOENT") throw error;
      }
    }
    assert.ok(port && port !== 8000, "WebView2 debugging port unavailable");
    const browser = await chromium.connectOverCDP("http://127.0.0.1:" + port, { timeout: 5000 });
    const context = browser.contexts()[0];
    const page = context.pages()[0] || await context.waitForEvent("page", { timeout: 5000 });
    page.setDefaultTimeout(5000);
    await page.waitForFunction(() => !!window.pywebview?.api?.resize);
    const origin = await page.evaluate(() => [screenX, screenY]);
    const box = await page.locator(".pet-img:visible").boundingBox();
    await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
    await page.mouse.down();
    await page.mouse.move(box.x + box.width / 2 + 40, box.y + box.height / 2 + 30);
    await page.mouse.up();
    await page.waitForFunction(([x, y]) => screenX > x && screenY > y, origin);
    const moved = await page.evaluate(() => [screenX, screenY]);
    for (let i = 1; i <= 3; i++) {
      await page.locator("#desktopExpand").click();
      await page.waitForFunction(() => innerWidth > 1000 && innerHeight > 750);
      await page.locator("#feedText").click();
      await page.keyboard.type("abc");
      assert.equal(await page.inputValue("#feedText"), "abc".repeat(i));
      await page.locator("#desktopExpand").click();
      await page.waitForFunction(() => innerWidth < 400 && innerHeight < 450);
      assert.deepEqual(await page.evaluate(() => [screenX, screenY]), moved);
    }
    await page.locator("#desktopExit").click();
    assert.equal(await Promise.race([exited, delay(6000, "timeout", { ref: false })]), 0);
  } finally {
    if (child.exitCode === null) child.kill();
    await exited;
  }
});

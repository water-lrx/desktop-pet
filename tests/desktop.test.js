const test = require("node:test");
const assert = require("node:assert/strict");
const { spawn, execFileSync } = require("node:child_process");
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
  // A Windows venv may run Python as a child of its redirector.
  const start = "import os,pathlib; pathlib.Path(os.environ['LOCALAPPDATA'], 'test.pid').write_text(str(os.getpid())); from app import envfile; envfile.load = lambda: {}; from app.__main__ import main; main()";
  const profile = join(cwd, "webview");
  const child = spawn("python", ["-c", start, "--desktop"], {
    cwd: join(__dirname, ".."), windowsHide: true, stdio: "ignore",
    env: { ...process.env, LOCALAPPDATA: cwd, PET_DB_PATH: join(cwd, "test.db"), PET_DESKTOP_INSTANCE: "pet-" + require("node:path").basename(cwd),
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
    const petSize = () => page.waitForFunction(() => innerWidth <= 108 && innerHeight >= 126 && innerHeight <= 130);
    await petSize();
    assert.equal(await page.isVisible("#desktopControls"), false);
    const origin = await page.evaluate(() => [screenX, screenY]);
    // CDP clicks bypass native hit testing. Drive the actual layered HWND
    // without moving the user's cursor or sending input to any other process.
    const mouse = action => execFileSync("python", ["-c", `
import ctypes as c, sys
from ctypes import wintypes as w
user = c.windll.user32
windows = []
@c.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
def collect(hwnd, _):
    pid = w.DWORD()
    user.GetWindowThreadProcessId(hwnd, c.byref(pid))
    if pid.value != int(sys.argv[1]) or not user.IsWindowVisible(hwnd):
        return True
    if sys.argv[2] == "position" or user.GetWindowLongW(hwnd, -20) & 0x80000:
        windows.append(hwnd)
    return True
user.EnumWindows(collect, 0)
hwnd, = windows
if sys.argv[2] == "position":
    rect = w.RECT()
    assert user.GetWindowRect(hwnd, c.byref(rect))
    print([rect.left, rect.top])
    sys.exit()
center = (64 << 16) + 53
user.SendMessageW(hwnd, 0x201, 1, center)
if sys.argv[2] == "drag":
    user.SendMessageW(hwnd, 0x200, 1, center + (30 << 16) + 40)
user.SendMessageW(hwnd, 0x202, 0, center)
`, readFileSync(join(cwd, "test.pid"), "ascii"), action], { windowsHide: true, timeout: 4000 });
    const position = () => JSON.parse(mouse("position").toString());
    mouse("drag");
    await page.waitForFunction(([x, y]) => screenX > x && screenY > y, origin);
    const moved = await page.evaluate(() => [screenX, screenY]);
    for (let i = 1; i <= 3; i++) {
      mouse("click");
      await page.waitForFunction(() => innerWidth > 340 && innerWidth < 400 && innerHeight < 450);
      assert.equal(await page.isVisible(".right"), false);
      await page.locator("#feedText").click();
      await page.keyboard.type("abc");
      if (i === 1) await page.click("#clockToggle");
      if (i < 3) {
        await page.click("#desktopFull");
        await page.waitForFunction(() => innerWidth > 400 && innerWidth <= screen.availWidth && innerHeight <= screen.availHeight);
        assert.equal(await page.isVisible("#viewSwitch"), true);
        assert.notEqual(await page.evaluate(() => getComputedStyle(document.body).userSelect), "none");
        assert.equal(await page.isVisible("#desktopExit"), true);
        await page.click("#skinOpen");
        const skin = i === 1 ? "mist" : "orange";
        await page.click('[data-skin="' + skin + '"] button');
        await page.waitForSelector('[data-skin="' + skin + '"].current');
        await page.keyboard.press("Escape");
        assert.equal(await page.isVisible("#skinShop"), false);
        assert.equal(await page.isVisible("#viewSwitch"), true);
        assert.notEqual(await page.evaluate(() => getComputedStyle(document.body).userSelect), "none");
        // Drag the title, then the empty space on the second visit.
        const bar = await page.locator("#desktopTitle").boundingBox();
        const x = bar.x + bar.width * (i === 1 ? 0.5 : 0.25);
        const y = bar.y + bar.height / 2;
        const before = position();
        await page.mouse.move(x, y);
        await page.mouse.down();
        await page.mouse.move(x + 48, y + 24);
        await page.mouse.up();
        await delay(180);
        const after = position();
        await page.mouse.move(x + 90, y + 40);
        await delay(150);
        const released = position();
        t.diagnostic(JSON.stringify({ before, after, released }));
        assert.deepEqual(released, after);
        assert.ok(after[0] > before[0] && after[1] > before[1], "full window did not move");
        const input = await page.locator("#feedText").boundingBox();
        await page.mouse.move(input.x + 11, input.y + 20);
        await page.mouse.down();
        await page.mouse.move(input.x + 100, input.y + 20);
        await page.mouse.up();
        assert.ok(await page.$eval("#feedText", el => el.selectionEnd > el.selectionStart));
        await page.click('[data-view="calendar"]');
        assert.deepEqual(position(), released);
      }
      assert.equal(await page.inputValue("#feedText"), "abc".repeat(i));
      assert.match(await page.textContent("#clockToggle"), /暂停/);
      if (i === 2) await page.keyboard.press("Escape");
      else await page.click("#desktopExpand");
      await petSize();
      assert.deepEqual(await page.evaluate(() => [screenX, screenY]), moved);
    }
    await page.click("#petWrap");
    await page.click("#desktopFull");
    await page.locator("#desktopExit").click();
    await page.locator("#discardExit").click();
    assert.equal(await Promise.race([exited, delay(6000, "timeout", { ref: false })]), 0);
  } finally {
    if (child.exitCode === null) child.kill();
    await exited;
  }
});

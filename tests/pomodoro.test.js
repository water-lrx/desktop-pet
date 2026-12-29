// Optional integration test: install playwright-core, then node --test tests/pomodoro.test.js
const test = require("node:test");
const assert = require("node:assert/strict");
const { spawn } = require("node:child_process");
const { mkdtempSync, rmSync } = require("node:fs");
const { tmpdir } = require("node:os");
const { join } = require("node:path");
const { chromium } = require("playwright-core");

test("番茄钟跨视图、刷新、到点和追问", async (t) => {
  // Use a private database, bypass the .env loader and disable model access.
  const folder = mkdtempSync(join(tmpdir(), "pet-clock-"));
  const env = { ...process.env, PET_DB_PATH: join(folder, "test.db"),
    PET_LLM_API_KEY: "", PET_LLM_BASE_URL: "", PET_LLM_MODEL: "" };
  const server = spawn("python", ["-m", "uvicorn", "app.main:app", "--port", "0"],
    { env, windowsHide: true });
  const stopped = new Promise(resolve => server.once("close", resolve));
  t.after(async () => {
    server.kill();
    await stopped;
    rmSync(folder, { recursive: true, force: true });
  });
  const url = await new Promise((resolve, reject) => {
    server.stderr.on("data", chunk => {
      const match = chunk.toString().match(/http:\/\/127\.0\.0\.1:\d+/);
      if (match) resolve(match[0]);
    });
    server.on("error", reject);
    stopped.then(() => reject(new Error("Test server exited")));
  });
  const browser = await chromium.launch({ channel: process.env.BROWSER_CHANNEL || "msedge" });
  t.after(() => browser.close());
  const page = await browser.newPage();
  const errors = [];
  page.on("pageerror", error => errors.push(error));
  const time = () => page.textContent("#countdown");
  const toggle = () => page.click("#clockToggle");
  const pet = () => page.getAttribute("#petWrap", "data-state");
  const advance = ms => page.clock.fastForward(ms);
  await page.clock.install({ time: new Date("2026-01-01T00:00:00Z") });
  await page.clock.pauseAt(new Date("2026-01-01T00:01:00Z"));
  await page.goto(url);
  assert.equal(await time(), "25:00");
  await toggle();
  await advance(60000);
  assert.equal(await page.locator("#clockFill").evaluate(el => parseFloat(el.style.width)), 4);
  await page.click('[data-view="calendar"]');
  assert.equal(await time(), "24:00");
  await toggle();
  await page.reload();
  await advance(120000);
  assert.equal(await time(), "24:00");
  await toggle();
  await advance(30000);
  await page.reload();
  assert.equal(await time(), "23:30");
  await page.click("#clockReset");
  assert.equal(await time(), "25:00");
  await page.fill("#feedText", "嗯嗯");
  await page.press("#feedText", "Enter");
  const answer = page.locator("#questionsList input");
  await answer.fill("今天必须去缴费");
  await toggle();
  await advance(1500000);
  assert.equal(await time(), "00:00");
  assert.equal(await pet(), "question");
  assert.match(await page.textContent("#clockMessage"), /专注完成/);
  assert.equal(await answer.inputValue(), "今天必须去缴费");
  await answer.press("Enter");
  await page.waitForSelector("#questionsPanel", { state: "hidden" });
  assert.equal(await pet(), "remind");
  await page.click('[data-view="calendar"]');
  await page.click(".cal-cell.today .cal-chip");
  await page.click("#detailClose");
  await advance(600000);
  assert.equal(await time(), "00:00");
  await toggle();
  assert.equal(await time(), "05:00");
  assert.match(await page.textContent("#bubble"), /Q1/);
  await advance(299000);
  assert.equal(await time(), "00:01");
  await advance(1000);
  assert.match(await page.textContent("#clockMessage"), /休息结束/);
  await page.reload();
  assert.equal(await time(), "00:00");
  await toggle();
  assert.equal(await time(), "25:00");
  await page.goto("about:blank");
  await advance(1600000);
  await page.goto(url);
  assert.equal(await time(), "00:00");
  await page.addInitScript(() => {
    window.writes = 0;
    const save = Storage.prototype.setItem;
    Storage.prototype.setItem = function (...args) {
      window.writes++;
      return save.apply(this, args);
    };
  });
  await page.reload();
  assert.equal(await page.textContent("#clockToggle"), "开始休息");
  assert.equal(await page.evaluate(() => window.writes), 0);
  for (const width of [1280, 375, 320]) {
    await page.setViewportSize({ width, height: 760 });
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    const box = await page.locator("#pomodoro").boundingBox();
    assert.ok(box.height < 120 && box.x + box.width <= width);
    await page.click('[data-view="calendar"]');
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    await page.click('[data-view="board"]');
  }
  assert.deepEqual(errors, []);
});

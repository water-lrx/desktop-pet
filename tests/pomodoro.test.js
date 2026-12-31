// Optional integration test: install playwright-core, then node --test tests/pomodoro.test.js
const test = require("node:test");
const assert = require("node:assert/strict");
const openPet = require("./browser-helper");

test("番茄钟跨视图、刷新、到点和追问", async (t) => {
  const { page, url, errors } = await openPet(t);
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

test("桌面专注与休息分别只在到点时通知一次", async t => {
  const {page, url, errors} = await openPet(t);
  await page.clock.install({ time: new Date("2027-01-01T00:00:00Z") });
  await page.clock.pauseAt(new Date("2027-01-01T00:01:00Z"));
  await page.goto(url + "/?desktop=1");
  await page.evaluate(() => {
    window.reminders = [];
    window.pywebview = {api: {resize() {}, notify(text) { reminders.push(text); }}};
    dispatchEvent(new Event("pet-open"));
  });
  for (const [index, minutes] of [25, 5].entries()) {
    await page.click("#clockToggle");
    await page.clock.fastForward(minutes * 60000 - 1000);
    assert.equal(await page.textContent("#countdown"), "00:01");
    assert.equal(await page.evaluate(() => reminders.length), index);
    await page.clock.fastForward(850);
    await page.click("#clockToggle");
    await page.click("#clockToggle");
    await page.clock.fastForward(150);
    assert.equal(await page.textContent("#countdown"), "00:00");
    await page.clock.runFor(4000);
    assert.equal(await page.evaluate(() => reminders.length), index + 1);
    await page.evaluate(async () => {
      await window.flushClock();
      await window.loadClock(true);
    });
    assert.equal(await page.evaluate(() => reminders.length), index + 1);
  }
  assert.deepEqual(errors, []);
});

const test = require("node:test");
const assert = require("node:assert/strict");
const openPet = require("./browser-helper");

// Keep both real endpoints and persistence. Only the test server reads the browser's clock.
const clockServer = `
from contextvars import ContextVar
from datetime import datetime
import uvicorn
from app.main import app, rules, engine

stamp = ContextVar("stamp", default=None)
class Clock(datetime):
    @classmethod
    def now(cls, tz=None):
        return cls.fromtimestamp(float(stamp.get()) / 1000, tz) if stamp.get() else super().now(tz)

@app.middleware("http")
async def clock(request, call_next):
    stamp.set(request.headers.get("x-test-time"))
    return await call_next(request)

engine.datetime = rules.datetime = Clock
uvicorn.run(app, port=0)
`;

test("跨午夜修正预览，恢复焦点后按发送时刻仅保存一次", async t => {
  const {page, url, errors} = await openPet(t, ["-c", clockServer]);
  page.setDefaultTimeout(5000);
  await page.clock.install({time:new Date(2027, 0, 1, 23, 59, 50)});
  await page.clock.pauseAt(new Date(2027, 0, 1, 23, 59, 58));
  await page.addInitScript(() => {
    const send = window.fetch;
    window.fetch = (url, options = {}) => {
      const headers = new Headers(options.headers);
      headers.set("x-test-time", Date.now());
      return send(url, {...options, headers});
    };
  });
  let previews = 0, saves = 0;
  page.on("request", req => {
    if (req.url().endsWith("/preview-time")) previews++;
    if (req.url() === url + "/api/entries" && req.method() === "POST") saves++;
  });
  await page.goto(url);
  const text = "明天早上8点交周报";
  const field = page.locator("#feedText"), hint = page.locator(".when-hint");
  await field.fill(text);
  await page.clock.runFor(400);
  await hint.filter({hasText:"2027-01-02 08:00"}).waitFor();
  await page.clock.runFor(3600);
  await hint.filter({hasText:"2027-01-03 08:00"}).waitFor();
  assert.equal(await field.inputValue(), text);
  assert.equal(previews, 2);
  const response = page.waitForResponse(r => r.url() === url + "/api/entries" && r.request().method() === "POST");
  await field.press("Enter");
  const saved = await (await response).json();
  assert.equal(saved.due_at, "2027-01-03T08:00:00");
  assert.equal(saved.raw_text, text);
  await page.locator("#feedInfo").filter({hasText:"2027-01-03 08:00"}).waitFor();
  await page.waitForSelector("#feedSubmit:enabled");
  assert.equal(saves, 1);
  assert.equal(await field.inputValue(), "");
  await page.clock.fastForward(120000);
  assert.equal(previews, 2);

  await field.fill(text);
  await page.clock.runFor(400);
  await hint.filter({hasText:"2027-01-03 08:00"}).waitFor();
  await page.focus("#feedSubmit");
  await page.clock.setSystemTime(new Date(2027, 0, 3, 10));
  await page.evaluate(() => window.dispatchEvent(new Event("focus")));
  assert.ok(await hint.isHidden());
  await field.focus();
  await page.clock.runFor(400);
  await hint.filter({hasText:"2027-01-04 08:00"}).waitFor();
  assert.equal(previews, 4);
  assert.equal(await field.inputValue(), text);

  await page.click("[data-view=entries]");
  await page.locator("#entryList [data-entry]").first().click();
  await page.click(".when-trigger");
  const tomorrow = page.locator(".when-choices button").nth(1);
  await tomorrow.click();
  await page.clock.setSystemTime(new Date(2027, 0, 4, 1));
  await page.click(".when-actions .primary");
  assert.match(await page.innerText(".when-status"), /日期已更新/);
  assert.equal(await tomorrow.getAttribute("data-day"), "2027-01-05");
  const {items} = await (await page.request.get(url + "/api/entries")).json();
  assert.equal(items.length, 1);
  assert.equal(items[0].due_at, saved.due_at);
  assert.deepEqual(errors, []);
});

test("本地提示不干扰组词、链接、长文本，忽略迟到响应和失败", async t => {
  const {page, url, errors} = await openPet(t);
  page.setDefaultTimeout(4500);
  const seen = [];
  let release;
  const hold = new Promise(resolve => { release = resolve; });
  await page.route("**/preview-time", async route => {
    const req = route.request();
    seen.push([req.method(), req.url(), req.postDataJSON().text]);
    if (seen.length === 1) await hold;
    if (seen.length === 3) return route.abort();
    return route.fulfill({json:{due_at: req.postDataJSON().text.includes("周一") ?
      "2028-01-03T12:15:00" : "2028-01-04T17:15:00"}});
  });
  await page.goto(url);
  const field = page.locator("#feedText"), hint = page.locator(".when-hint");
  for (const value of ["编号123456", "https://example.org/明天", "明天开会".repeat(80)]) {
    await field.fill(value);
    await page.waitForTimeout(350);
  }
  await field.dispatchEvent("compositionstart");
  await field.fill("周一开会");
  await page.waitForTimeout(400);
  assert.equal(seen.length, 0);
  const first = page.waitForRequest("**/preview-time");
  await field.dispatchEvent("compositionend");
  await first;
  await field.fill("周二开会");
  await hint.filter({hasText:"2028-01-04 17:15"}).waitFor();
  const late = page.waitForResponse(r => r.url().endsWith("/preview-time") && r.request().postDataJSON().text === "周一开会");
  release();
  await late;
  await page.waitForTimeout(100);
  assert.match(await hint.innerText(), /17:15/);
  assert.equal(await field.inputValue(), "周二开会");
  assert.deepEqual(seen, ["周一开会", "周二开会"].map(text =>
    ["POST", url + "/api/entries/preview-time", text]));
  await field.fill("明天上午开会");
  await page.waitForTimeout(450);
  assert.equal(seen.length, 3);
  assert.ok(await hint.isHidden());
  await field.press("Enter");
  await page.waitForFunction(() => !document.querySelector("#feedText").value);
  assert.deepEqual(errors, []);
});

test("快捷窗的预览与保存一致，从日历改到明天后原日期移除", async t => {
  const {page, url, errors} = await openPet(t);
  page.setDefaultTimeout(5000);
  await page.setViewportSize({width:372, height:428});
  await page.goto(url + "/?desktop=1");
  await page.evaluate(() => dispatchEvent(new Event("pet-open")));
  const text = "今天下午三点半开会";
  await page.fill("#feedText", text);
  await page.waitForSelector(".when-hint");
  assert.ok(await page.evaluate(() => document.body.scrollHeight <= innerHeight));
  const hint = await page.innerText(".when-hint");
  const response = page.waitForResponse(r => r.url() === url + "/api/entries" && r.request().method() === "POST");
  await page.press("#feedText", "Enter");
  const item = await (await response).json();
  assert.equal(item.raw_text, text);
  assert.ok(hint.includes(item.due_at.slice(0,16).replace("T", " ")));
  await page.setViewportSize({width:1120,height:820});
  await page.goto(url);
  await page.click("[data-view=calendar]");
  await page.click(".cal-chip");
  await page.click(".when-trigger");
  const tomorrow = page.locator(".when-choices button").nth(1);
  const target = await tomorrow.getAttribute("data-day");
  await tomorrow.click();
  await page.click(".when-actions .primary");
  await page.locator("#actionMessage").filter({hasText:target}).waitFor();
  assert.equal(await page.locator('[data-date="' + item.due_at.slice(0,10) + '"] .cal-chip').count(), 0);
  if (target.slice(0,7) !== item.due_at.slice(0,7)) await page.click("#calNext");
  await page.waitForSelector('[data-date="' + target + '"] .cal-chip');
  assert.deepEqual(errors, []);
});

test("改期跨年保留时分，防止误选和冲突覆盖，清除需确认", async t => {
  const {page, url, errors} = await openPet(t);
  page.setDefaultTimeout(4500);
  await page.clock.setFixedTime(new Date(2027, 11, 31, 16));
  const api = url + "/api/entries";
  const item = await (await page.request.post(api, {data:{text:"2027-12-30 15:30 开会"}})).json();
  const latest = async () => (await (await page.request.get(api)).json()).items[0];
  await page.goto(url);
  await page.click("[data-view=entries]");
  const open = async () => {
    await page.locator("#entryList [data-entry]").first().click();
    await page.click(".when-trigger");
  };
  await open();
  const choices = page.locator(".when-choices button");
  assert.ok(await choices.first().isDisabled());
  await choices.nth(1).press("Enter");
  assert.match(await page.innerText(".when-status"), /2028-01-01 15:30/);
  await page.keyboard.press("Escape");
  assert.ok(await page.isHidden(".when-panel"));
  assert.equal((await latest()).due_at, item.due_at);
  await page.click(".when-trigger");
  await choices.last().click();
  await page.setViewportSize({width:320,height:600});
  assert.ok(await page.locator(".modal-box").evaluate(el => el.scrollWidth <= el.clientWidth));
  const save = page.locator(".when-actions .primary");
  await page.route("**/api/entries/" + item.id, route => route.abort(), {times:1});
  await save.click();
  await page.locator(".when-status").filter({hasText:"未保存"}).waitFor();
  await save.click();
  await page.locator("#actionMessage").filter({hasText:"2028-01-03 15:30"}).waitFor();
  const updated = await latest();
  assert.equal(updated.title, item.title);
  assert.equal(updated.due_at, "2028-01-03T15:30:00");
  assert.match(updated.reason, /修改前/);
  await open();
  await page.click(".when-clear");
  assert.equal((await latest()).due_at, updated.due_at);
  await page.request.patch(api + "/" + item.id, {data:{quadrant:"Q4"}});
  await save.click();
  await page.locator("#actionMessage").filter({hasText:"保留最新状态"}).waitFor();
  assert.equal((await latest()).due_at, updated.due_at);
  await open();
  await page.click(".when-clear");
  await save.click();
  await page.locator("#actionMessage").filter({hasText:"已清除时间"}).waitFor();
  assert.equal((await latest()).quadrant, "Q4");
  await open();
  await choices.nth(1).click();
  assert.equal(await page.inputValue(".when-custom [type=time]"), "");
  assert.ok(await save.isDisabled());
  await page.fill(".when-custom [type=time]", "12:34");
  await save.click();
  await page.locator("#actionMessage").filter({hasText:"2028-01-01 12:34"}).waitFor();
  assert.deepEqual(errors, []);
});

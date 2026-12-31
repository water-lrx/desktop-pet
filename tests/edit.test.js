const test = require("node:test");
const assert = require("node:assert/strict");
const openPet = require("./browser-helper");

test("详情改期同步日历与搜索，取消、键盘撤销和冲突保护", async t => {
  const {page, url, errors} = await openPet(t);
  page.setDefaultTimeout(5000);
  const api = url + "/api/entries";
  const item = await (await page.request.post(api, {data: {text: "今天必须提交重要报告" + "合成原文".repeat(500)}})).json();
  await page.goto(url);
  await page.click("#board .task-title");
  assert.ok(await page.isHidden(".entry-history p"));
  await page.click(".edit-entry");
  await page.fill("#editTitle", "取消修改");
  await page.keyboard.press("Escape");
  assert.doesNotMatch(await page.innerText("#detailBody"), /取消修改/);
  await page.click(".edit-entry");
  await page.setViewportSize({width:320, height:600});
  assert.ok(await page.locator(".modal-box").evaluate(el => el.scrollWidth <= el.clientWidth));
  await page.fill("#editTitle", "合成跨日复核");
  const day = item.due_at.slice(0, 10);
  const next = day.slice(0, 8) + (day.endsWith("01") ? "02" : "01");
  await page.fill("#editDue", next + "T12:30");
  await page.click(".entry-editor [type=submit]");
  await page.getByText("修改已保存", {exact:false}).first().waitFor();
  await page.setViewportSize({width:1120, height:820});
  await page.click("[data-view=calendar]");
  assert.equal(await page.locator('[data-date="' + day + '"] .cal-chip').count(), 0);
  await page.click('[data-date="' + next + '"] .cal-chip');
  await page.click(".edit-entry");
  await page.check("#editClear");
  await page.click(".entry-editor [type=submit]");
  await page.waitForSelector(".cal-chip", {state:"detached"});
  await page.click("[data-view=entries]");
  await page.fill("#entrySearch", "合成跨日");
  await page.click("#entryList [data-act=done]");
  const undo = page.getByRole("button", {name:"撤销", exact:true});
  await undo.waitFor();
  await undo.press("Enter");
  await page.click("#entryList [data-act=archived]");
  await undo.waitFor();
  await page.request.patch(api + "/" + item.id, {data:{quadrant:"Q4"}});
  await undo.click();
  await page.locator("#actionMessage").filter({hasText:"保留最新状态"}).waitFor();
  const latest = (await (await page.request.get(api)).json()).items[0];
  assert.equal(latest.status, "archived");
  assert.equal(latest.quadrant, "Q4");
  assert.equal(latest.due_at, null);
  assert.deepEqual(errors, []);
});

test("五千条合成记录全量搜索，逐批显示并保留键盘焦点", async t => {
  const {page, url, errors} = await openPet(t);
  await page.goto(url);
  await page.waitForSelector("#board .quad");
  await page.click("[data-view=entries]");
  const elapsed = await page.evaluate(() => {
    entries = Array.from({length:5000}, (_, index) => ({
      id:index+1, title:"合成记录" + index, raw_text:"测试内容", status:"active", quadrant:"Q2"
    }));
    $("entrySearch").value = "合";
    const start = performance.now();
    renderEntries();
    document.querySelector("#entryList").getBoundingClientRect();
    return performance.now() - start;
  });
  t.diagnostic("5000 matches, first render including layout: " + elapsed.toFixed(1) + "ms");
  assert.match(await page.innerText("#matchCount"), /匹配 5000/);
  assert.equal(await page.locator("#entryList .result").count(), 60);
  await page.press("#moreEntries", "Enter");
  assert.equal(await page.locator("#entryList .result").count(), 120);
  assert.equal(await page.evaluate(() => document.activeElement.textContent), "合成记录60");
  await page.fill("#entrySearch", "记录4999");
  assert.equal(await page.locator("#entryList .result").count(), 1);
  assert.ok(await page.isHidden("#moreEntries"));
  assert.deepEqual(errors, []);
});

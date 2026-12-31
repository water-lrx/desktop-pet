const test = require("node:test");
const assert = require("node:assert/strict");
const openPet = require("./browser-helper");

const trigger = '#detailBody [data-act="delete"]';

async function detail(t, text) {
  const {page, url, errors} = await openPet(t);
  page.setDefaultTimeout(5000);
  await page.setViewportSize({width:1120, height:820});
  const deletes = [];
  page.on("request", r => { if (r.method() === "DELETE") deletes.push(r.url()); });
  await page.goto(url + "/?desktop=1");
  await page.evaluate(() => dispatchEvent(new Event("pet-open")));
  await page.click("#desktopFull");
  await page.fill("#feedText", text);
  await page.press("#feedText", "Enter");
  await page.waitForSelector("#feedInfo.saved");
  await page.click("[data-view=entries]");
  await page.click("#entryList .task-title");
  t.after(() => assert.deepEqual(errors, []));
  return {page, deletes, api:url + "/api/entries"};
}

test("删除须明确确认，双击、回车和 Esc 不会误删或清空补答", async t => {
  const {page, deletes} = await detail(t, "嗯嗯");
  const answer = page.locator("#detailBody [data-answer-for]");
  await answer.fill("明天联系印刷厂");
  await page.dblclick(trigger);
  assert.ok(await page.isVisible("#deleteCancel"));
  assert.deepEqual(deletes, []);
  await page.keyboard.press("Escape");
  await page.click(trigger);
  assert.ok(await page.locator("#deleteCancel").evaluate(el => el === document.activeElement));
  await page.keyboard.press("Escape");
  assert.ok(await page.isVisible(trigger));
  assert.equal(await answer.inputValue(), "明天联系印刷厂");
  await page.keyboard.press("Enter");
  await page.keyboard.press("Enter");
  assert.equal(await page.isVisible("#deleteConfirm"), false);
  await page.setViewportSize({width:320, height:520});
  await page.click(trigger);
  assert.ok(await page.locator(".modal-box").evaluate(node => node.scrollWidth <= node.clientWidth));
  await page.click("#deleteCancel");
  assert.equal(await answer.inputValue(), "明天联系印刷厂");
  assert.deepEqual(deletes, []);
});

test("删除失败可重试，成功后只清除对应记录的保存提示", async t => {
  const {page, deletes, api} = await detail(t, "明天下午三点必须提交重要报告");
  await page.click(trigger);
  await page.route(api + "/*", r => r.fulfill({status:500, json:{detail:"模拟失败"}}), {times:1});
  await page.click("#deleteConfirm");
  await page.locator("#actionMessage").filter({hasText:"模拟失败"}).waitFor();
  assert.ok(await page.isVisible("#feedInfo.saved"));
  assert.ok(await page.isVisible("#deleteConfirm"));
  await page.click("#deleteConfirm");
  await page.locator("#actionMessage").filter({hasText:"已删除"}).waitFor();
  assert.equal(deletes.length, 2);
  assert.doesNotMatch(await page.innerText("#feedInfo"), /已保存/);
  assert.equal((await (await page.request.get(api)).json()).count, 0);
});

test("确认期间远端改动或刷新会使旧的删除确认失效", async t => {
  const {page, api, deletes} = await detail(t, "今天必须完成重要校对");
  const entry = (await (await page.request.get(api)).json()).items[0];
  await page.click(trigger);
  await page.evaluate(() => refresh());
  assert.equal(await page.isVisible("#deleteConfirm"), false);
  await page.click(trigger);
  await page.request.patch(api + "/" + entry.id, {data:{status:"archived"}});
  const conflict = page.waitForResponse(r => r.request().method() === "DELETE");
  await page.click("#deleteConfirm");
  await page.locator("#actionMessage").filter({hasText:"已取消删除"}).waitFor();
  const result = await conflict;
  assert.equal(result.status(), 409);
  assert.deepEqual(result.request().postDataJSON(), {expected_status:entry.status, expected_updated_at:entry.updated_at});
  assert.deepEqual(deletes, [api + "/" + entry.id]);
  assert.equal((await (await page.request.get(api)).json()).items[0].status, "archived");
});

test("确认后提交前另一窗口只改时间，也不会删除新版本", async t => {
  const {page, api} = await detail(t, "今天上午九点去开会");
  const entry = (await (await page.request.get(api)).json()).items[0];
  await page.click(trigger);
  const url = api + "/" + entry.id;
  await page.route(url, async route => {
    const changed = await page.request.patch(url, {data:{
      expected_status:entry.status, expected_updated_at:entry.updated_at, due_at:"2032-08-17T16:25"
    }});
    assert.ok(changed.ok());
    await route.continue();
  }, {times:1});
  await page.click("#deleteConfirm");
  await page.locator("#actionMessage").filter({hasText:"已取消删除"}).waitFor();
  assert.equal((await (await page.request.get(api)).json()).items[0].due_at, "2032-08-17T16:25:00");
});

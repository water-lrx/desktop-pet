const test = require("node:test");
const assert = require("node:assert/strict");
const openPet = require("./browser-helper");

async function desktop(t) {
  const {page, url, errors} = await openPet(t);
  page.setDefaultTimeout(5000);
  await page.setViewportSize({width: 372, height: 428});
  await page.goto(url + "/?desktop=1");
  await page.evaluate(() => dispatchEvent(new Event("pet-open")));
  return {page, url, errors};
}

test("快捷喂食保留草稿，输入法与丢失响应后的重试", async t => {
  const {page, url, errors} = await desktop(t);
  const input = page.locator("#feedText");
  assert.equal(await page.evaluate(() => document.activeElement.id), "feedText");
  assert.ok(await page.evaluate(() => document.body.scrollHeight <= innerHeight));
  await input.fill("今天必须提交重要报告");
  await input.dispatchEvent("keydown", {key: "Enter", isComposing: true, bubbles: true});
  await input.press("Shift+Enter");
  assert.match(await input.inputValue(), /报告\n$/);
  await page.evaluate(() => {
    const dataTransfer = new DataTransfer();
    dataTransfer.setData("text/plain", "附件核对");
    document.querySelector("#feedForm").dispatchEvent(new DragEvent("drop", {dataTransfer}));
  });
  const draft = await input.inputValue();
  assert.match(draft, /报告\n附件核对$/);
  const sent = [];
  await page.route("**/api/entries", async route => {
    if (route.request().method() !== "POST") return route.continue();
    sent.push(route.request().postDataJSON());
    if (sent.length === 1) {
      await route.fetch();
      return route.abort();
    }
    return route.continue();
  });
  await input.press("Enter");
  await page.locator("#feedSubmit").filter({hasText:"重试"}).waitFor();
  assert.equal(await input.inputValue(), draft);
  await page.click("#feedSubmit");
  await page.waitForSelector("#feedSubmit:enabled");
  assert.deepEqual(sent[0], sent[1]);
  assert.equal(await input.inputValue(), "");
  assert.equal((await (await page.request.get(url + "/api/entries")).json()).count, 1);
  assert.deepEqual(errors, []);
});

test("看板、搜索、详情和日历同步，窄屏保持可用", async t => {
  const {page, url, errors} = await desktop(t);
  await page.setViewportSize({width:1120, height:820});
  await page.click("#desktopFull");
  await page.click("#agenda .row-action");
  assert.match(await page.inputValue("#feedText"), /重要报告/);
  for (let i = 0; i < 7; i++) {
    const entry = await (await page.request.post(url + "/api/entries", {
      data: {text: "今天必须提交重要报告" + i, source_type: "file", source_ref: "预算<em>材料</em>" + i},
    })).json();
    await page.request.patch(url + "/api/entries/" + entry.id, {data:{quadrant:"Q1"}});
  }
  await page.evaluate(() => refresh());
  assert.equal(await page.locator("#board .task-title").count(), 3);
  assert.equal(await page.locator("#agenda .task-title").count(), 4);
  assert.match(await page.innerText("#moreDates"), /今天还有 3 项/);
  await page.click("#moreDates");
  assert.equal(await page.locator("#agenda .task-title").count(), 7);
  await page.click(".quad-count:enabled");
  assert.equal(await page.inputValue("#filterQuad"), "Q1");
  assert.equal(await page.locator("#entryList .result").count(), 7);
  await page.fill("#entrySearch", "材料</em>5");
  assert.equal(await page.locator("#entryList .result").count(), 1);
  assert.match(await page.innerText(".snippet"), /来源.*预算<em>/);
  assert.equal(await page.locator(".snippet em").count(), 0);
  await page.click("#entryList [data-act=done]");
  await page.locator("#actionMessage").filter({hasText:"已完成"}).waitFor();
  assert.match(await page.innerText("#matchCount"), /匹配 0/);
  await page.click("#actionMessage [data-entry]");
  await page.keyboard.press("Escape");
  assert.ok(await page.isVisible("#entriesView"));
  await page.click("#filters [data-status=done]");
  await page.click("#entryList [data-act=active]");
  await page.locator("#actionMessage").filter({hasText:"已放回"}).waitFor();
  await page.click("#filters [data-status=active]");
  await page.click("#entryList [data-act=archived]");
  await page.locator("#actionMessage").filter({hasText:"已归档"}).waitFor();
  await page.click("#filters [data-status=archived]");
  await page.click("#entryList .task-title");
  await page.keyboard.press("Escape");
  assert.equal(await page.evaluate(() => document.activeElement.className), "task-title");
  await page.click("#clearSearch");
  assert.equal(await page.locator("#entryList .result").count(), 7);
  await page.click("[data-view=calendar]");
  await page.click(".today .more-day");
  assert.equal(await page.locator(".cal-row.settled").count(), 1);
  for (const width of [1120, 960, 760, 420, 320]) {
    await page.setViewportSize({width, height:700});
    for (const view of ["board", "entries", "calendar"]) {
      await page.click("[data-view=" + view + "]");
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), width + view);
      if (width <= 420 && view === "board") {
        assert.ok(await page.locator("#agenda .task-title, #board .task-title").evaluateAll(
          nodes => nodes.length > 0 && nodes.every(node => node.scrollWidth <= node.clientWidth + 1)));
      }
    }
  }
  assert.deepEqual(errors, []);
});

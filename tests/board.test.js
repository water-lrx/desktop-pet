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

test("窗景按本地六点和十八点切换，后台唤回不影响输入", async t => {
  const {page, url, errors} = await openPet(t);
  await page.clock.install({time:new Date("2027-01-01T05:59:00")});
  await page.clock.pauseAt(new Date("2027-01-01T05:59:59"));
  await page.setViewportSize({width:372, height:428});
  await page.goto(url + "/?desktop=1");
  await page.evaluate(() => dispatchEvent(new Event("pet-open")));
  await page.waitForSelector("#board .quad", {state:"attached"});
  await page.fill("#feedText", "周六买牛奶");
  await page.evaluate(() => {
    window.draftNode = document.activeElement;
    draftNode.setSelectionRange(2, 3);
  });
  async function check(evening) {
    const scene = await page.locator(".feed-heading").evaluate(node => getComputedStyle(node).backgroundImage);
    assert.ok(scene.endsWith((evening ? "/window-evening.png" : "/window.png") + '")'), scene);
    assert.deepEqual(await page.evaluate(() => [
      draftNode === document.activeElement, draftNode.value, draftNode.selectionStart, draftNode.selectionEnd,
    ]), [true, "周六买牛奶", 2, 3]);
  }
  await check(true);
  await page.clock.fastForward(1000);
  await check(false);
  await page.clock.fastForward(12 * 3600000 - 1);
  await check(false);
  await page.clock.fastForward(1);
  await check(true);
  await page.clock.setSystemTime(new Date("2027-01-02T07:15:00"));
  await page.evaluate(() => document.dispatchEvent(new Event("visibilitychange")));
  await check(false);
  assert.deepEqual(errors, []);
});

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
  const list = await (await page.request.get(url + "/api/entries")).json();
  assert.equal(list.count, 1);
  assert.equal(await page.getAttribute("#feedInfo", "data-saved-id"), String(list.items[0].id));
  assert.equal(await page.getAttribute("#feedInfo", "data-saved-at"), list.items[0].updated_at);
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
  assert.match(await page.innerText("#moreDates"), /查看全部 7 项/);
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

test("快捷提问直达补答，未发送的内容与补答都保留", async t => {
  const {page, errors} = await desktop(t);
  await page.fill("#feedText", "嗯嗯");
  await page.press("#feedText", "Enter");
  await page.waitForSelector("#petAsk");
  assert.ok(await page.isVisible(".feed-heading img[data-state=question]"));
  assert.match(await page.innerText("#feedInfo.saved"), /已保存/);
  await page.fill("#feedText", "还没写完的草稿");
  await page.click("#petAsk");
  await page.setViewportSize({width:1120, height:820});
  const answer = page.locator("#questionsList input");
  assert.ok(await answer.evaluate(el => el === document.activeElement));
  await answer.fill("晚点向设计组确认");
  await page.click("#desktopExpand");
  await page.setViewportSize({width:248, height:285});
  await page.evaluate(() => dispatchEvent(new Event("pet-open")));
  assert.equal(await page.inputValue("#feedText"), "还没写完的草稿");
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  await page.click("#petAsk");
  assert.equal(await answer.inputValue(), "晚点向设计组确认");
  assert.deepEqual(errors, []);
});

test("首屏显示四组预览，时间已过的任务不占下一项", async t => {
  const {page, errors} = await desktop(t);
  await page.clock.install({time:new Date("2027-01-01T11:59:00")});
  await page.clock.pauseAt(new Date("2027-01-01T12:00:00"));
  const tasks = Array.from({length:16}, (_, i) => ({
    id:i + 1, status:"active", title:i === 2 ? "长标题".repeat(50) : "合成记录" + i,
    quadrant:"Q" + (1 + Math.floor(i / 4)),
    due_at: i < 6 ? "2027-01-01T" + (10+i) + ":30:00" : null,
  }));
  const question = {id:17, title:"嗯嗯", question:"需要补充哪些信息？", status:"needs_info"};
  const quadrants = Object.fromEntries(["Q1","Q2","Q3","Q4"].map(q => [q, tasks.filter(x => x.quadrant === q)]));
  await page.route("**/api/board", r => r.fulfill({json:{
    questions:[question], quadrants, counts:{Q1:4,Q2:4,Q3:4,Q4:4}
  }}));
  await page.route("**/api/entries", r => r.fulfill({json:{items:[question, ...tasks]}}));
  await page.route("**/api/calendar", async route => {
    const data = await (await route.fetch()).json();
    data.today = "2027-01-01";
    await route.fulfill({json:data});
  });
  await page.setViewportSize({width:1120, height:820});
  await page.click("#desktopFull");
  await page.evaluate(() => refresh());
  assert.equal(await page.innerText(".next-up time"), "12:30");
  assert.match(await page.innerText("#agenda button.late"), /逾期 2 项/);
  assert.equal(await page.locator("#board .task-title").count(), 12);
  assert.equal(await page.locator('[data-q="Q2"] .task-title').first().innerText(), "合成记录6");
  assert.ok(await page.evaluate(() => document.querySelector("#board").getBoundingClientRect().bottom <= innerHeight));
  await page.fill("#questionsList input", "正在输入");
  await page.clock.fastForward(31 * 60000);
  assert.equal(await page.innerText(".next-up time"), "13:30");
  assert.equal(await page.inputValue("#questionsList input"), "正在输入");
  assert.equal(await page.evaluate(() => document.activeElement.matches("#questionsList input")), true);
  await page.click("#agenda button.late");
  assert.equal(await page.innerText("#agenda time.late >> nth=0"), "10:30");
  await page.click("#allPending");
  assert.equal(await page.locator("#entryList .result").count(), 17);
  assert.deepEqual(errors, []);
});

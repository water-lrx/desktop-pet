const test = require("node:test");
const assert = require("node:assert/strict");
const openPet = require("./browser-helper");

test("无日期、逾期和跨日安排只突出最近的待办，焦点不阻挡到期刷新", async t => {
  const {page, url, errors} = await openPet(t);
  await page.clock.install({time:new Date(2027,0,1,11,59)});
  await page.clock.pauseAt(new Date(2027,0,1,12));
  await page.goto(url);
  await page.waitForSelector("#board .quad");
  const render = dates => page.evaluate(dates => {
    calData.today = "2027-01-01";
    entries = dates.map((due_at, i) => ({id:i+1, status:"active", quadrant:"Q1", title:"任务"+i, due_at}));
    renderAgenda();
  }, dates);
  await render([null]);
  assert.match(await page.innerText("#agenda"), /未定时间/);
  assert.equal(await page.locator(".next-up").count(), 0);
  const past = "2026-12-31T10:00:00";
  await render([past]);
  assert.equal(await page.locator(".next-up").count(), 0);
  assert.match(await page.innerText("#agenda"), /逾期 1 项/);
  await render([null, past, "2027-01-01T12:01:00", "2027-01-02T08:00:00", "2027-01-03T15:00:00"]);
  assert.equal(await page.innerText("#agenda .summary"), "今天 1 项");
  assert.match(await page.innerText("#moreDates"), /查看全部 5 项/);
  await page.focus(".next-up .task-title");
  await page.clock.fastForward(121000);
  assert.equal(await page.innerText(".next-up .task-title"), "任务3");
  assert.equal(await page.evaluate(()=>document.activeElement.dataset.entry), "3");
  assert.deepEqual(errors, []);
});

test("只精简有明确时间的规则标题，改期不改变原文，手改标题始终完整", async t => {
  const {page,url,errors} = await openPet(t);
  const api = url + "/api/entries";
  const text = "今天上午九点必须提交重要报告";
  const item = await (await page.request.post(api,{data:{text}})).json();
  const patch = async (item, fields) => (await page.request.patch(api+"/"+item.id, {data:{
    expected_status:item.status, expected_updated_at:item.updated_at, ...fields
  }})).json();
  const moved = await patch(item,{due_at:"2030-01-04T09:00"});
  await page.goto(url);
  await page.waitForSelector("#agenda .task-title");
  const title = page.locator("#agenda .task-title");
  assert.equal(await title.innerText(),"必须提交重要报告");
  assert.equal(await title.getAttribute("title"),text);
  assert.equal(await title.evaluate(node => {
    const selection = getSelection();
    selection.selectAllChildren(node);
    const data = new DataTransfer();
    node.dispatchEvent(new ClipboardEvent("copy",{bubbles:true,cancelable:true,clipboardData:data}));
    selection.removeAllRanges();
    return data.getData("text/plain");
  }),text);
  await page.evaluate(async()=>{calMonth="2030-01";await refresh()});
  await page.click("[data-view=calendar]");
  assert.equal(await page.innerText('[data-date="2030-01-04"] .chip-title'),"必须提交重要报告");
  await page.click(".cal-chip");
  assert.equal(await page.innerText(".card-title"),text);
  await page.click(".edit-entry");
  assert.equal(await page.inputValue("#editTitle"),text);
  await page.click("#detailClose");
  await page.click("[data-view=entries]");
  await page.fill("#entrySearch","今天上午");
  assert.equal(await page.innerText("#entryList .task-title"),text);
  for (const sample of ["今天上午九点提交报告吗","今天下午三点五公斤水果","明天上午九点去 https://example.org","今天上午九点去明天下午三点的展览","今天上午九点至十点开会","今天上午九点半价机票"]) {
    assert.equal(await page.evaluate(([row,title])=>scheduledTitle({...row,title,raw_text:title}),[moved,sample]),sample);
  }
  await patch(moved,{title:text});
  await page.evaluate(()=>refresh());
  assert.equal(await title.textContent(),text);
  assert.deepEqual(errors,[]);
});

test("两种快捷尺寸的预览不移动发送键，附件队列与拒绝重定向不影响键盘输入", async t => {
  const {page,url,errors} = await openPet(t);
  page.setDefaultTimeout(5000);
  await page.goto(url+"/?desktop=1");
  await page.evaluate(()=>dispatchEvent(new Event("pet-open")));
  for(const [width,height] of [[372,428],[248,285]]) {
    await page.setViewportSize({width,height});
    await page.fill("#feedText","准备");
    const y=(await page.locator("#feedSubmit").boundingBox()).y;
    await page.fill("#feedText","明天下午三点开会");
    await page.waitForSelector(".when-hint");
    assert.equal((await page.locator("#feedSubmit").boundingBox()).y,y);
    assert.ok(await page.evaluate(()=>document.activeElement.id==="feedText" &&
      document.documentElement.scrollHeight<=innerHeight && document.querySelector("#pomodoro").getBoundingClientRect().bottom<=innerHeight));
  }
  await page.setInputFiles("#fileInput",{name:"demo.txt",mimeType:"text/plain",buffer:Buffer.from("demo")});
  await page.waitForSelector("#fileList li[data-state=ready]");
  assert.ok(await page.isHidden(".when-hint"));
  await page.getByText("移除",{exact:true}).click();
  await page.waitForSelector(".when-hint");
  let redirected=false;
  await page.route("**/never",r=>{redirected=true;return r.abort()});
  await page.route("**/preview-time", r=>r.fulfill({status:307,headers:{Location:url+"/never"}}));
  const preview=page.waitForEvent("requestfailed",req=>req.url().endsWith("/preview-time"));
  await page.fill("#feedText","后天下午四点开会");
  await preview;
  await page.waitForTimeout(120);
  assert.equal(redirected,false);
  await page.press("#feedText","Enter");
  await page.waitForSelector("#feedInfo.saved");
  assert.deepEqual(errors,[]);
});

test("快捷保存回执只随对应版本失效，改期提示超时后重开不再显示旧日期", async t => {
  const {page, url, errors} = await openPet(t);
  page.setDefaultTimeout(5500);
  await page.setViewportSize({width:372, height:428});
  await page.goto(url + "/?desktop=1");
  const quick = () => page.evaluate(() => dispatchEvent(new Event("pet-open")));
  await quick();
  const send = async text => {
    await page.fill("#feedText", text);
    await page.press("#feedText", "Enter");
    await page.waitForSelector("#feedInfo.saved");
    await page.waitForSelector("#feedSubmit:enabled");
    return page.getAttribute("#feedInfo", "data-saved-id");
  };
  const cleared = async () => {
    await page.waitForSelector("#feedInfo.shortcut");
    assert.equal(await page.getAttribute("#feedInfo","data-saved-id"), null);
    assert.match(await page.innerText("#feedInfo"), /Enter 发送/);
  };
  const first = await send("今天下午三点提交合成周报");
  assert.match(await page.innerText("#feedInfo"), /15:00/);
  await page.click("#desktopFull");
  await page.setViewportSize({width:1120,height:820});
  await page.click("#agenda .task-title");
  await page.click(".when-trigger");
  await page.locator(".when-choices button").last().click();
  await page.click(".when-actions .primary");
  await page.locator("#actionMessage").filter({hasText:"已改到"}).waitFor();
  await page.waitForFunction(() => !document.querySelector("#actionMessage").textContent, null, {timeout:9000});
  await page.click("#desktopExpand");
  await page.setViewportSize({width:372,height:428});
  await quick();
  await cleared();
  const second = await send("明天上午十点开会");
  assert.notEqual(first, second);
  const patch = async (id, quadrant) => {
    const r = await page.request.patch(url + "/api/entries/" + id, {data:{quadrant}});
    assert.ok(r.ok());
    await page.evaluate(() => refresh());
  };
  await patch(first, "Q4");
  assert.equal(await page.getAttribute("#feedInfo","data-saved-id"), second);
  assert.match(await page.innerText("#feedInfo"), /10:00/);
  await patch(second, "Q2");
  await cleared();
  await send("嗯嗯");
  await page.click("#petAsk");
  await page.setViewportSize({width:1120, height:820});
  await page.fill("#questionsList input", "明天九点开会");
  await page.click("#questionsList [data-act=answer]");
  await cleared();
  const third = await send("明天下午三点整理文档");
  await page.click("#agenda .task-title[data-entry='" + third + "']");
  await page.click(".when-trigger");
  await page.click(".when-clear");
  await page.click(".when-actions .primary");
  await cleared();
  assert.deepEqual(errors, []);
});

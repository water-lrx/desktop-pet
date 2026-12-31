const test = require("node:test");
const assert = require("node:assert/strict");
const openPet = require("./browser-helper");

test("快捷面板、搜索和弹窗的键盘焦点", async t => {
  const {page, url, errors} = await openPet(t);
  page.setDefaultTimeout(5000);
  await page.route("**/api/update", route => route.fulfill({json: {status: "latest", current: "test"}}));
  await page.goto(url + "/?desktop=1");
  await page.evaluate(() => {
    window.pywebview = {api: {
      resize() {},
      model_control: action => action === "status" ? {enabled: false, source: "本地规则", base: "", model: ""} : "",
    }};
    dispatchEvent(new Event("pywebviewready"));
    dispatchEvent(new Event("pet-open"));
  });
  const press = key => page.keyboard.press(key);
  const focused = selector => page.evaluate(s => document.activeElement.matches(s), selector);
  for (const [width, height] of [[372, 428], [298, 342], [248, 285]]) {
    await page.setViewportSize({width, height});
    const rect = id => page.locator(id).boundingBox();
    const heading = await rect(".feed-heading") || await rect("#feedText");
    assert.ok((await rect("#desktopControls")).height <= heading.y);
    const info = await rect("#feedInfo");
    assert.ok(info.y + info.height <= height);
  }
  await page.fill("#feedText", "今天必须交报告");
  await page.dispatchEvent("#feedText", "keydown", {key: "Enter", isComposing: true, bubbles: true});
  assert.ok(await page.isEnabled("#feedSubmit"));
  await press("Enter");
  await page.waitForSelector("#feedSubmit:enabled");
  await page.click("#desktopFull");
  await page.setViewportSize({width: 747, height: 547});
  assert.ok(await focused("[data-view=board]"));
  await page.focus("#feedText");
  await press("Control+f");
  assert.ok(await focused("#feedText"));
  await page.focus("[data-view=board]");
  await press("Control+f");
  assert.ok(await focused("#entrySearch"));
  await page.fill("#entrySearch", "报告");
  await page.click("#entryList .task-title");
  await press("Control+f");
  assert.ok(await focused("#detailClose"));
  await press("Shift+Tab");
  assert.ok(await focused("#detailModal *"));
  await press("Tab");
  assert.ok(await focused("#detailClose"));
  await press("Escape");
  assert.ok(await focused("#entryList .task-title"));
  await page.focus("#entrySearch");
  await press("Escape");
  assert.equal(await page.inputValue("#entrySearch"), "");
  for (const [trigger, dialog] of [["modelGuide", "modelDialog"], ["skinOpen", "skinShop"], ["updateOpen", "updateDialog"]]) {
    await page.click("#" + trigger);
    await page.waitForSelector("#" + dialog + "[open]");
    await press("Control+f");
    assert.ok(await focused("#" + dialog + " *"));
    if (trigger === "modelGuide") {
      assert.equal(await page.innerText("#modelState"), "本地规则");
      await page.selectOption("#modelList", "deepseek-flash");
      await page.selectOption("#modelList", "");
      await page.focus("#modelList");
      await press("Tab");
      assert.ok(await focused("#modelBase"));
    }
    await press("Escape");
    assert.ok(await focused("#" + trigger));
  }
  assert.deepEqual(errors, []);
});

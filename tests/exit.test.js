const test = require("node:test");
const assert = require("node:assert/strict");
const openPet = require("./browser-helper");

async function quick(t) {
  const {page, url, errors} = await openPet(t);
  page.setDefaultTimeout(5000);
  await page.setViewportSize({width:372, height:428});
  await page.goto(url + "/?desktop=1");
  await page.evaluate(() => {
    window.calls = [];
    window.pywebview = {api:{
      resize() {}, pose() {}, hide() { calls.push("hide"); }, exit() { calls.push("exit"); },
    }};
    dispatchEvent(new Event("pet-open"));
  });
  await page.waitForSelector("#board .quad", {state:"attached"});
  t.after(() => assert.deepEqual(errors, []));
  return page;
}

async function confirmShown(page) {
  await page.click("#desktopExit");
  assert.equal(await page.evaluate(() => document.activeElement.id), "keepEditing");
  assert.ok(await page.evaluate(() => {
    const dialog = document.getElementById("exitDialog");
    return dialog.open && dialog.scrollWidth <= dialog.clientWidth && dialog.scrollHeight <= dialog.clientHeight;
  }));
}

test("快捷窗退出默认继续编辑，Esc 与回车保留选区，隐藏和收起不询问", async t => {
  const page = await quick(t);
  await page.fill("#feedText", "还没写完的草稿");
  await page.locator("#feedText").evaluate(el => el.setSelectionRange(1, 4));
  for (const [width, height, key] of [[372,428,"Escape"], [248,285,"Enter"]]) {
    await page.setViewportSize({width, height});
    await confirmShown(page);
    await page.keyboard.press(key);
    assert.deepEqual(await page.evaluate(() => {
      const el = document.activeElement;
      return [document.body.dataset.desktop, el.id, el.value, el.selectionStart, el.selectionEnd, calls];
    }), ["quick", "feedText", "还没写完的草稿", 1, 4, []]);
  }
  await page.click("#desktopExpand");
  assert.equal(await page.getAttribute("body", "data-desktop"), "pet");
  await page.evaluate(() => dispatchEvent(new Event("pet-open")));
  await page.click("#desktopHide");
  assert.deepEqual(await page.evaluate(() => calls), ["hide"]);
  await page.evaluate(() => dispatchEvent(new Event("pet-open")));
  await page.focus("#desktopExit");
  await page.keyboard.press("Enter");
  await page.keyboard.press("Tab");
  await page.keyboard.press("Enter");
  assert.deepEqual(await page.evaluate(() => calls), ["hide", "exit"]);
});

test("已选与发送中的文件需确认，已保存文件、空白和计时不拦截", async t => {
  const page = await quick(t);
  await page.click("#clockToggle");
  await page.fill("#feedText", "   ");
  await page.click("#desktopExit");
  assert.deepEqual(await page.evaluate(() => calls), ["exit"]);
  await page.evaluate(() => {
    const read = File.prototype.text;
    File.prototype.text = async function () {
      File.prototype.text = read;
      await new Promise(resolve => { window.finishReading = resolve; });
      return read.call(this);
    };
  });
  await page.setInputFiles("#fileInput", {
    name:"清单.txt", mimeType:"text/plain", buffer:Buffer.from("明天提交重要报告"),
  });
  await confirmShown(page);
  await page.click("#keepEditing");
  assert.match(await page.innerText("#fileList"), /清单.txt/);
  await page.evaluate(() => finishReading());
  await page.waitForSelector('#fileList [data-state="ready"]');
  await confirmShown(page);
  await page.keyboard.press("Escape");
  let hold;
  const pending = new Promise(resolve => { hold = resolve; });
  await page.route("**/api/entries", hold, {times:1});
  await page.click("#feedSubmit");
  const route = await pending;
  await confirmShown(page);
  await page.keyboard.press("Escape");
  await route.continue();
  await page.waitForSelector('#fileList [data-state="saved"]');
  await page.click("#desktopExit");
  assert.deepEqual(await page.evaluate(() => calls), ["exit", "exit"]);
});

test("完整页补答与切换视图后仍有退出保护，提交成功后不再询问", async t => {
  const page = await quick(t);
  await page.fill("#feedText", "嗯嗯");
  await page.press("#feedText", "Enter");
  await page.waitForSelector("#petAsk");
  await page.click("#desktopExit");
  assert.deepEqual(await page.evaluate(() => calls), ["exit"]);
  await page.setViewportSize({width:1120, height:820});
  await page.click("#desktopFull");
  const answer = page.locator("#questionsList input");
  await answer.fill("明天提交重要报告");
  await answer.dispatchEvent("keydown", {key:"Enter", isComposing:true, bubbles:true});
  await confirmShown(page);
  await page.keyboard.press("Escape");
  assert.ok(await answer.evaluate(el => el === document.activeElement));
  await page.click("[data-view=calendar]");
  await confirmShown(page);
  await page.click("#keepEditing");
  await page.click("[data-view=board]");
  assert.equal(await answer.inputValue(), "明天提交重要报告");
  await answer.press("Enter");
  await page.waitForSelector("#questionsPanel", {state:"hidden"});
  await page.click("#desktopExit");
  assert.deepEqual(await page.evaluate(() => calls), ["exit", "exit"]);
});

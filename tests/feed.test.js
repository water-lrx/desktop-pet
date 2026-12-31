const test = require("node:test");
const assert = require("node:assert/strict");
const openPet = require("./browser-helper");

test("多选、追加、移除、追问和单项重试", { timeout: 35000 }, async t => {
  const { page, url, errors } = await openPet(t);
  page.setDefaultTimeout(5000);
  await page.setViewportSize({ width: 360, height: 760 });
  await page.goto(url);
  const select = files => page.setInputFiles("#fileInput", files);
  const file = (name, text) => ({ name, mimeType: "text/plain", buffer: Buffer.from(text) });
  const rows = page.locator("#fileList li");
  const saved = page.locator('#fileList [data-state="saved"]');
  const entries = async () => (await (await page.request.get(url + "/api/entries")).json()).items.reverse();
  const fits = () => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth);
  await page.fill("#feedText", "保留的草稿");
  // Hold the first read until its same-name neighbour has already finished.
  await page.evaluate(() => {
    const read = File.prototype.text;
    File.prototype.text = async function () {
      File.prototype.text = read;
      await new Promise(resolve => { window.finishFirstRead = resolve; });
      return read.call(this);
    };
  });
  const chooser = page.waitForEvent("filechooser");
  await page.click("label:has(#fileInput)");
  assert.ok((await chooser).isMultiple());
  await (await chooser).setFiles([file("同名.txt", "甲"), file("同名.txt", "乙")]);
  await page.waitForSelector('#fileList li:nth-child(2)[data-state="ready"]');
  assert.ok(await page.isDisabled("#feedSubmit"));
  assert.equal(await rows.nth(1).locator("textarea").inputValue(), "乙");
  await page.evaluate(() => window.finishFirstRead());
  await select([file("移除.txt", "不要发送"), file("失败.txt", "丙")]);
  await rows.nth(2).getByText("移除", { exact: true }).click();
  await page.evaluate(() => {
    const dataTransfer = new DataTransfer();
    for (const [name, text] of [["声音.wav", "sound"], ["响应丢失.txt", "丁"], ["附件.bin", "binary"]]) {
      dataTransfer.items.add(new File([text], name));
    }
    document.querySelector("#feedForm").dispatchEvent(new DragEvent("drop", { dataTransfer }));
  });
  await select([file("超限.txt", "x".repeat(5242881))]);
  assert.equal(await rows.count(), 7);
  assert.match(await rows.last().innerText(), /超过 5 MB/);
  await rows.last().getByText("移除", { exact: true }).click();
  assert.match(await page.textContent("#queueCount"), /待喂 6/);
  await rows.first().locator("summary").click();
  assert.equal(await rows.first().locator("textarea").inputValue(), "甲");
  await rows.first().locator("textarea").fill("甲已编辑");
  assert.ok(await fits());
  const sent = [];
  await page.route("**/api/entries", async route => {
    if (route.request().method() !== "POST") return route.continue();
    const body = route.request().postDataJSON();
    sent.push(body);
    if (sent.length === 3) return route.fulfill({ status: 503, json: { detail: "暂时不可用" } });
    if (sent.length === 5) {
      await route.fetch();
      return route.abort();
    }
    return route.continue();
  });
  await page.evaluate(() => {
    const form = document.querySelector("#feedForm");
    form.requestSubmit();
    form.requestSubmit();
    if (!document.querySelector("#feedInfo").textContent.includes("1 / 6")) throw Error("缺少进度");
  });
  await page.waitForSelector("#clearSaved:enabled");
  assert.equal(await saved.count(), 4);
  assert.match(await rows.nth(2).innerText(), /暂时不可用/);
  assert.match(await rows.nth(3).innerText(), /待确认/);
  assert.equal((await entries()).length, 5);
  assert.equal(await page.inputValue("#feedText"), "保留的草稿");
  for (const index of [2, 4]) {
    await rows.nth(index).getByText("重试").click();
    await page.waitForSelector("#clearSaved:enabled");
  }
  assert.equal(await saved.count(), 6);
  assert.equal(sent.length, 8);
  assert.deepEqual(sent.slice(6), [sent[2], sent[4]]);
  assert.equal(new Set(sent.map(x => x.request_id)).size, 6);
  await page.reload();
  await page.click('[data-view="entries"]');
  await page.waitForSelector("#entryList .card");
  assert.equal(await page.locator("#entryList .card").count(), 6);
  assert.equal(await page.evaluate(() => Number(questionsCount.textContent) + [...document.querySelectorAll(".quad-count")].reduce((n, el) => n + parseInt(el.textContent), 0)), 6);
  assert.deepEqual((await entries()).map(x => [x.source_ref, x.raw_text, x.source_type]), [
    ["同名.txt", "甲已编辑", "file"], ["同名.txt", "乙", "file"], ["声音.wav", "", "voice"],
    ["响应丢失.txt", "丁", "file"], ["附件.bin", "", "file"], ["失败.txt", "丙", "file"],
  ]);
  assert.ok(await fits());
  await select([file("单项.txt", "单独")]);
  await page.click("#feedSubmit");
  await page.click("#clearSaved");
  await page.fill("#feedText", "https://example.org/");
  await page.press("#feedText", "Enter");
  await page.waitForSelector("#feedSubmit:enabled");
  assert.deepEqual((await entries()).slice(6).map(x => x.source_type), ["file", "link"]);
  assert.deepEqual(errors, []);
});

const test = require("node:test");
const assert = require("node:assert/strict");
const openPet = require("./browser-helper");

test("检查更新展示可点击的 Windows 下载及发布页", async t => {
  const {page, url} = await openPet(t);
  await page.route("**/api/update", route => route.fulfill({json: {
    current: "0.1.1", latest: "v0.2.0", status: "available", body: "新版",
    url: "https://example.test/release",
    assets: [{name: "DesktopPet-0.2.0-windows-x64.zip", url: "https://example.test/pet.zip"}]
  }}));
  await page.goto(url);
  await page.click("#updateOpen");
  const links = page.locator("#updateDetails a");
  await links.first().waitFor();
  assert.deepEqual(await links.evaluateAll(nodes => nodes.map(a => a.href)),
    ["https://example.test/pet.zip", "https://example.test/release"]);
  await page.evaluate(() => { window.pywebview = {api: {open_url: url => window.opened = url}}; });
  await links.first().click();
  assert.equal(await page.evaluate(() => window.opened), "https://example.test/pet.zip");
});

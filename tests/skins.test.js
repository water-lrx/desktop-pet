const test = require("node:test");
const assert = require("node:assert/strict");
const openPet = require("./browser-helper");

test("形象商城下载失败后重试、切换和刷新保持", async t => {
  const {page, url, errors} = await openPet(t);
  await page.goto(url);
  await page.click("#skinOpen");
  await page.waitForSelector('[data-skin="orange"].current');
  assert.equal(await page.locator(".skin-card").count(), 5);
  const button = page.locator('[data-skin="mint"] button');
  assert.equal(await button.textContent(), "下载并使用");
  await page.route("**/mint/download", async route => {
    await route.fulfill({status: 502, json: {detail: "校验失败"}});
  }, {times: 1});
  await button.click();
  await page.waitForSelector("#skinMessage:has-text('下载失败')");
  assert.equal(await button.textContent(), "重试");
  await button.click();
  await page.waitForSelector('[data-skin="mint"].current');
  await page.reload();
  await page.waitForSelector('img[src="/api/skins/mint/idle.png"]');
  await page.click("#skinOpen");
  await page.click('[data-skin="orange"] button');
  await page.waitForSelector('[data-skin="orange"].current');
  assert.equal(await button.textContent(), "使用");
  await button.click();
  await page.waitForSelector('[data-skin="mint"].current');
  await page.keyboard.press("Escape");
  await page.click("#skinOpen");
  await page.click('[data-skin="shinchan"] button');
  await page.waitForSelector('[data-skin="shinchan"].current');
  await page.reload();
  await page.waitForSelector('img[src="/api/skins/shinchan/idle.png"]');
  await page.click("#skinOpen");
  await page.click('[data-skin="orange"] button');
  await page.waitForSelector('[data-skin="orange"].current');
  assert.deepEqual(errors, []);
});

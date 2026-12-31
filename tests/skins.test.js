const test = require("node:test");
const assert = require("node:assert/strict");
const openPet = require("./browser-helper");

test("形象商城下载失败后重试、切换和刷新保持", async t => {
  const {page, url, errors} = await openPet(t);
  await page.goto(url);
  await page.click("#skinOpen");
  await page.waitForSelector('[data-skin="orange"].current');
  assert.equal(await page.locator(".skin-card").count(), 10);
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

test("新品首排、窄屏滚动和键盘切换", async t => {
  const {page, url, errors} = await openPet(t);
  const arrivals = ["capybara", "opossum", "gull", "shiba", "penguin"];
  await page.goto(url);
  await page.click("#skinOpen");
  await page.waitForSelector(".skin-new");
  await page.waitForFunction(() => !document.querySelector("#skinMessage").textContent);
  assert.deepEqual(await page.locator(".skin-new").evaluateAll(nodes =>
    nodes.map(node => node.parentElement.dataset.skin)), arrivals);
  for (const [width, height] of [[1366, 768], [1120, 820], [768, 600], [390, 700], [320, 480]]) {
    await page.setViewportSize({width, height});
    const layout = await page.evaluate(() => {
      const list = document.querySelector("#skinList");
      const rect = list.getBoundingClientRect();
      const cards = [...list.children];
      return {
        overflow: list.scrollWidth > list.clientWidth || rect.left < 0 || rect.right > innerWidth,
        top: cards[0].offsetTop === cards[4].offsetTop,
        last: cards.at(-1).getBoundingClientRect().bottom <= rect.bottom,
        scroll: list.scrollHeight > list.clientHeight,
      };
    });
    assert.equal(layout.overflow, false);
    if (width >= 768) assert.equal(layout.top, true);
    if (width >= 768) assert.equal(layout.last, true);
    if (width <= 390) assert.equal(layout.scroll, true);
    if (process.env.SKIN_EVIDENCE) {
      await page.evaluate(() => Promise.all([...document.querySelectorAll(".skin-card img")].map(i => i.decode())));
      await page.screenshot({path: process.env.SKIN_EVIDENCE + "/shop-" + width + ".png"});
    }
  }
  await page.focus("#skinClose");
  await page.keyboard.press("Tab");
  for (const id of arrivals) {
    await page.keyboard.press("Tab");
    assert.equal(await page.locator(":focus").evaluate(node => node.parentElement.dataset.skin), id);
    await page.keyboard.press("Enter");
    await page.waitForSelector('[data-skin="' + id + '"].current:focus');
    assert.ok(await page.evaluate(key => [...document.querySelectorAll(".pet-img")].every(img =>
      img.getAttribute("src") === "/api/skins/" + key + "/" + img.dataset.state + ".png"), id));
  }
  await page.locator('[data-skin="shinchan"] button').focus();
  await page.waitForFunction(() => {
    const list = document.querySelector("#skinList");
    const button = document.activeElement.getBoundingClientRect();
    return list.scrollTop > 0 && button.bottom <= list.getBoundingClientRect().bottom &&
      document.querySelector("#skinClose").getBoundingClientRect().top >= 0;
  });
  await page.keyboard.press("Escape");
  await page.reload();
  await page.waitForSelector('.feed-heading img[src="/api/skins/penguin/idle.png"]', {state: "attached"});
  assert.deepEqual(errors, []);
});

test("预览三态不安装、不改当前姿势，失败回退到待机", async t => {
  const {page, url, errors} = await openPet(t);
  await page.setViewportSize({width: 768, height: 600});
  const requests = [];
  page.on("request", req => {
    if (req.url().includes("/skins/")) requests.push(req);
  });
  await page.goto(url);
  await page.click("#skinOpen");
  await page.waitForSelector(".skin-card.current");
  const snapshot = () => page.evaluate(async () => ({
    catalog: await (await fetch("/api/skins")).json(),
    state: document.querySelector("#petWrap").dataset.state,
    frames: [...document.querySelectorAll(".pet-img")].map(i => i.src),
  }));
  const before = await snapshot();
  assert.ok(!requests.some(req => /-(question|remind)\.png/.test(req.url())));
  await page.focus('#skinPoses [value="idle"]');
  for (const pose of ["question", "remind"]) {
    await page.keyboard.press("ArrowRight");
    await page.waitForFunction(state => [...document.querySelectorAll(".skin-card img")].every(img =>
      img.complete && img.naturalWidth && img.src.endsWith("-" + state + ".png")), pose);
    assert.deepEqual(await snapshot(), before);
    if (process.env.SKIN_EVIDENCE) await page.screenshot({path: process.env.SKIN_EVIDENCE + "/shop-" + pose + ".png"});
  }
  assert.ok(requests.every(req => req.method() === "GET" && !req.url().endsWith(".zip")));
  await page.click('[data-skin="shiba"] button');
  await page.waitForSelector('[data-skin="shiba"].current img[src$="-remind.png"]');
  assert.equal((await snapshot()).state, before.state);
  await page.keyboard.press("Escape");
  let resume;
  const hold = new Promise(resolve => { resume = resolve; });
  await page.route("**/api/skins", async route => {
    await hold;
    await route.continue();
  }, {times: 1});
  await page.click("#skinOpen");
  assert.ok(await page.isDisabled('[data-skin="orange"] button'));
  resume();
  await page.waitForSelector('[data-skin="orange"] button:enabled');
  await page.waitForSelector('[data-skin="shiba"].current img[src="/skins/shiba.png"]');
  await page.route("**/gull-question.png", route => route.abort());
  await page.click('#skinPoses label:has-text("思考")');
  await page.waitForSelector('[data-skin="shiba"] img[src$="-question.png"]');
  await page.waitForSelector('[data-skin="gull"] img[src="/skins/gull.png"]');
  assert.deepEqual(errors, []);
});

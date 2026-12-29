const test = require("node:test");
const assert = require("node:assert/strict");
const openPet = require("./browser-helper");

test("大陆假期与调休、跨年概览、同日任务和窄屏", { timeout: 45000 }, async t => {
  const { page, url, errors } = await openPet(t);
  page.setDefaultTimeout(5000);
  await page.setViewportSize({ width: 360, height: 760 });
  const entries = url + "/api/entries";
  const task = await (await page.request.post(entries, {
    data: { text: "2027年2月5日提交重要报告", source_type: "text" },
  })).json();
  assert.match(task.due_at, /^2027-02-05/);
  // 固定测试日期，保留隔离服务返回的实际任务。
  await page.route("**/*", async route => {
    const request = new URL(route.request().url());
    if (request.origin !== url) return route.abort();
    if (request.pathname !== "/api/calendar") return route.continue();
    if (!request.search) request.search = "?month=2026-12";
    const response = await route.fetch({ url: request.href });
    const data = await response.json();
    data.today = "2026-12-31";
    data.overview.today = { date: data.today, count: 0, text: "没有安排" };
    data.overview.tomorrow = { date: "2027-01-01", count: 0, text: "没有安排" };
    await route.fulfill({ response, json: data });
  });
  await page.goto(url);
  await page.click('[data-view="calendar"]');
  await page.waitForSelector('[data-date="2026-12-31"].today');
  assert.match(await page.innerText("#calOverview"), /明天：\s*元旦假期/);
  await page.click("#calNext");
  await page.click('[data-date="2027-01-31"] .holiday-mark.work');
  assert.match(await page.innerText(".holiday-info"), /春节调休上班\s*2月5日至13日放假，1月31日、2月14日调休上班/);
  assert.match(await page.innerText("#calDayTitle"), /（0）/);
  await page.click('[data-date="2027-01-30"].weekend');
  assert.equal(await page.locator(".holiday-info").count(), 0);
  await page.click("#calNext");
  await page.waitForSelector('[data-date="2027-02-05"]');
  await page.evaluate(() => {
    calData.today = "2027-02-06";
    calData.overview.today.date = calData.today;
    renderCalendar(calData);
  });
  assert.match(await page.innerText("#calOverview"), /今天：\s*春节假期/);
  const cell = '[data-date="2027-02-05"]';
  await page.click(cell + ".overdue .holiday-name");
  assert.match(await page.innerText("#calDayTitle"), /（1）/);
  assert.match(await page.innerText(".holiday-info"), /春节假期/);
  assert.equal(await page.locator(".today .holiday-mark.rest, .selected .cal-chip.overdue").count(), 2);
  await page.click(".cal-row.overdue");
  assert.match(await page.innerText("#detailBody"), /提交重要报告/);
  await page.evaluate(() => closeDetail());
  await page.setViewportSize({ width: 320, height: 720 });

  const expected = {};
  function check(name, ranges, work) {
    for (const [start, last] of ranges) {
      for (let day = start; day <= last; day++) expected[day] = name + "休";
    }
    for (const day of work) expected[day] = name + "班";
  }
  check("元旦", [[20260101, 20260103], [20270101, 20270103]], [20260104]);
  check("春节", [[20260215, 20260223], [20270205, 20270213]], [20260214, 20260228, 20270131, 20270214]);
  check("清明节", [[20260404, 20260406], [20270403, 20270405]], []);
  check("劳动节", [[20260501, 20260505], [20270501, 20270505]], [20260509, 20270508]);
  check("端午节", [[20260619, 20260621], [20270609, 20270609]], []);
  check("中秋节", [[20260925, 20260927], [20270915, 20270915]], []);
  check("国庆节", [[20261001, 20261007], [20271001, 20271007]], [20260920, 20261010, 20270926, 20271009]);
  const actual = await page.evaluate(() => {
    const result = {};
    for (const year of [2025, 2026, 2027, 2028]) {
      for (let m = 1; m <= 12; m++) {
        const month = year + "-" + String(m).padStart(2, "0");
        renderCalendar({ ...calData, month });
        if (document.documentElement.scrollWidth > innerWidth) throw Error(month + " 页面溢出");
        for (const cell of document.querySelectorAll(".cal-cell[data-date]")) {
          const mark = cell.querySelector(".holiday-mark");
          if (!mark) continue;
          if (cell.classList.contains("weekend") || cell.scrollWidth > cell.clientWidth) throw Error(cell.dataset.date);
          result[cell.dataset.date.replaceAll("-", "")] = cell.querySelector(".holiday-name").textContent + mark.textContent;
        }
      }
    }
    return result;
  });
  assert.deepEqual(actual, expected);
  await page.click('[data-date="2028-12-25"]');
  assert.equal(await page.locator(".holiday-info").count(), 0);
  assert.equal((await (await page.request.get(entries)).json()).count, 1);
  assert.deepEqual(errors, []);
});

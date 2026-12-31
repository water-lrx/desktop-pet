// Run after building the Windows ZIP. Never reuse a profile, mutex or data directory.
const { chromium } = require("playwright-core");
const { spawn, execFileSync } = require("node:child_process");
const fs = require("node:fs");
const { join, resolve } = require("node:path");
const { tmpdir } = require("node:os");
const { setTimeout: delay } = require("node:timers/promises");
const assert = require("node:assert/strict");

const key = require("node:crypto").randomBytes(24).toString("hex");
const calls = [];
let lists = 0;
const mock = require("node:http").createServer((req, res) => {
  let raw = "";
  req.on("data", chunk => raw += chunk);
  req.on("end", () => {
    assert.ok(req.headers.authorization === "Bearer " + key);
    if (req.method === "GET") {
      if (req.url === "/empty/models") return res.end(JSON.stringify({data: []}));
      if (req.url === "/auth/models") return res.writeHead(401).end(key);
      if (req.url === "/models") return res.writeHead(404).end();
      assert.equal(req.url, "/v1/models");
      lists++;
      return res.end(JSON.stringify({data: ["fail", "tts-1", "deepseek-flash", "deepseek-flash", "mock-chat"].map(id => ({id}))}));
    }
    assert.equal(req.url, "/v1/chat/completions");
    const { model, messages } = JSON.parse(raw);
    calls.push(messages);
    if (model === "fail") return res.writeHead(401).end(key);
    const content = messages.length === 1 ? "OK" : JSON.stringify({
      kind: "任务", title: "模拟分类成功", importance: "high", urgency: "low", reason: "模拟服务判定"
    });
    res.end(JSON.stringify({ choices: [{ message: { content } }] }));
  });
});

async function checkModel(page, iteration) {
  const file = join(root, "DesktopPet", "model.dpapi");
  const shot = name => page.screenshot({path: join(output, name + ".png")});
  const message = text => page.locator("#modelMessage").filter({hasText: text}).waitFor();
  if (!iteration) {
    await page.waitForSelector("#modelGuide");
    await shot("first-use");
    await page.click("#modelGuide");
    await page.waitForSelector("#modelKey");
    await shot("model-settings");
    assert.equal(await page.getAttribute("#modelKey", "type"), "password");
    assert.equal(calls.length, 0);
    assert.equal(await page.inputValue("#modelList"), "deepseek-flash");
    await page.click("#modelList");
    await delay(300);
    await shot("model-expanded");
    await page.keyboard.press("Escape");
    for (const [base, ids] of [
      ["https://api.deepseek.com", ["deepseek-flash", "deepseek-v4-pro"]],
      ["https://dashscope.aliyuncs.com/compatible-mode/v1", ["qwen-plus", "qwen-flash"]],
      ["https://api.openai.com/v1", ["gpt-5.4-mini", "gpt-5.4"]],
      ["https://open.bigmodel.cn/api/paas/v4", ["glm-4.7"]],
    ]) {
      for (const id of ids) {
        await page.selectOption("#modelList", id);
        assert.equal(await page.inputValue("#modelBase"), base);
        assert.equal(await page.inputValue("#modelName"), id);
        assert.ok(await page.isHidden("#modelBase"));
        assert.equal(await page.textContent("#modelTarget"), "发送至 " + base + " · " + id);
        assert.equal(await page.inputValue("#modelKey"), "");
      }
      await page.fill("#modelKey", key);
    }
    assert.ok(!fs.existsSync(file));
    await page.selectOption("#modelList", "");
    const origin = "http://127.0.0.1:" + mock.address().port;
    for (const [path, hint] of [["/empty", "没有可用"], ["/auth", "密钥无效"]]) {
      await page.fill("#modelBase", origin + path);
      await page.fill("#modelKey", key);
      await page.click("#modelDiscover");
      await message(hint);
      assert.equal(calls.length, 0);
      assert.ok(!(await page.textContent("#modelMessage")).includes(key));
      await shot("model" + path.slice(1));
    }
    await page.fill("#modelBase", origin + "/v1");
    assert.equal(await page.inputValue("#modelKey"), "");
    await page.fill("#modelKey", key);
    assert.equal(lists, 0);
    await page.click("#modelDiscover");
    await message("对话测试成功");
    assert.equal(lists, 1);
    assert.equal(await page.inputValue("#modelList"), "import:deepseek-flash");
    assert.equal(await page.locator("#modelImported option").count(), 3);
    await shot("model-import");
    assert.equal(await page.inputValue("#modelBase"), origin + "/v1");
    await page.selectOption("#modelList", "import:mock-chat");
    assert.equal(await page.textContent("#modelMessage"), "");
    await page.selectOption("#modelList", "import:deepseek-flash");
    assert.deepEqual(calls, [[{role:"user", content:"Reply OK"}]]);
    assert.ok(!fs.existsSync(file));
    await page.click("#modelSave");
    await message("已保存");
    assert.ok(!fs.readFileSync(file).includes(key));
    assert.ok(!(await page.inputValue("#modelKey")));
    await shot("model-saved");
    await page.click("#modelClose");
    await page.fill("#feedText", "模拟任务");
    await page.press("#feedText", "Enter");
    await page.click('[data-view="entries"]');
    await page.click("#entryList .task-title");
    await page.locator("#detailModal").getByText("LLM 判定").waitFor();
    assert.equal(calls.length, 2);
    assert.ok(calls[1][1].content.includes("模拟任务"));
    await shot("model-result");
    await page.click("#detailClose");
  } else {
    await page.click("#modelOpen");
    await page.locator("#modelState").filter({hasText:"已配置"}).waitFor();
    assert.ok(!(await page.inputValue("#modelKey")));
    await page.click("#modelTest");
    await message("连接成功");
    await shot("model-restart");
    assert.equal(await page.inputValue("#modelName"), "deepseek-flash");
    assert.equal(lists, 1);
    await page.fill("#modelName", "fail");
    const before = calls.length;
    await page.click("#modelDiscover");
    await message("对话测试失败");
    await shot("model-chat-failed");
    assert.equal(calls.length, before + 1);
    await page.selectOption("#modelList", "gpt-5.4-mini");
    assert.equal(await page.locator("#modelImported option").count(), 0);
    assert.equal(await page.inputValue("#modelKey"), "");
    await page.click("#modelClose");
    await page.click("#modelOpen");
    await page.waitForSelector("#modelDialog[open]");
    await page.fill("#modelName", "fail");
    await page.fill("#modelKey", "temporary-change");
    assert.equal(await page.locator("#modelImported option").count(), 0);
    assert.equal(await page.inputValue("#modelName"), "fail");
    await page.fill("#modelKey", "");
    await page.fill("#modelName", "fail");
    await page.click("#modelSave");
    await message("已保存");
    await page.click("#modelTest");
    await message("密钥无效");
    await shot("model-failed");
    const saved = fs.readFileSync(file);
    await page.selectOption("#modelList", "qwen-plus");
    assert.equal(await page.textContent("#modelMessage"), "");
    await page.click("#modelClose");
    assert.deepEqual(fs.readFileSync(file), saved);
    await page.click("#modelOpen");
    await page.waitForSelector("#modelDialog[open]");
    assert.equal(await page.inputValue("#modelName"), "fail");
    await page.fill("#modelBase", "http://127.0.0.1:1");
    await page.click("#modelTest");
    await message("重新输入");
    await page.click("#modelClose");
    await page.fill("#feedText", "测试失败回退");
    await page.press("#feedText", "Enter");
    await page.locator("#feedInfo").filter({hasText:"本地规则"}).waitFor();
    await shot("model-fallback");
    await page.click("#modelOpen");
    page.once("dialog", d => d.accept());
    await page.click("#modelClear");
    await message("已清除");
    assert.ok(!fs.existsSync(file));
    await shot("model-cleared");
    await page.click("#modelClose");
    await page.waitForSelector("#modelGuide");
    assert.equal(calls.length, 7);
  }
}

const root = fs.mkdtempSync(join(tmpdir(), "pet019-"));
const name = "DesktopPet-0.1.9-windows-x64";
const output = resolve("dist", "evidence019");
fs.mkdirSync(output, { recursive: true });
execFileSync("python", ["-m", "zipfile", "-e", resolve("dist/releases", name + ".zip"), root]);
const folder = join(root, "DesktopPet", "Backups");
async function launch(iteration) {
  const profile = join(root, "webview" + iteration);
  const child = spawn(join(root, name, "DesktopPet.exe"), [], {
    cwd: join(root, name), windowsHide: true, stdio: "ignore",
    env: { ...process.env, PET_DB_PATH: "", PET_DESKTOP_INSTANCE: "pet-" + root.split("\\").pop(),
      PET_LLM_API_KEY: "", PET_LLM_BASE_URL: "", PET_LLM_MODEL: "", UPDATE_GITHUB_REPO: "",
      LOCALAPPDATA: root, WEBVIEW2_USER_DATA_FOLDER: profile, WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS: "--remote-debugging-port=0" },
  });
  const exited = new Promise(resolve => child.once("exit", resolve));
  let page;
  try {
    let port;
    for (let i = 0; i < 180 && !port && child.exitCode === null; i++) {
      await delay(120);
      try { port = Number(fs.readFileSync(join(profile, "EBWebView", "DevToolsActivePort"), "utf8").split("\n")[0]); }
      catch (e) { if (e.code !== "ENOENT") throw e; }
    }
    assert.ok(port && port !== 8000, "WebView2 unavailable " + root);
    const browser = await chromium.connectOverCDP("http://127.0.0.1:" + port, { timeout: 5000 });
    const context = browser.contexts()[0];
    page = context.pages()[0] || await context.waitForEvent("page", { timeout: 5000 });
    page.setDefaultTimeout(8000);
    page.on("pageerror", err => console.error(err.message));
    await page.waitForFunction(() => !!window.pywebview?.api?.resize && innerWidth <= 108);
    await page.click("#petWrap");
    await page.click("#desktopFull");
    await page.waitForFunction(() => innerWidth > 500);
    await checkModel(page, iteration);
    if (!iteration) {
      await page.fill("#feedText", "明天下午三点必须提交季度规划");
      await page.press("#feedText", "Enter");
      await page.waitForSelector("#entryList .card:nth-child(2)");
      await page.click("#clockToggle");
      await page.click("#clockToggle");
    }
    await page.click("#dataOpen");
    await page.waitForFunction(() => document.querySelector("#dataPath").textContent.length > 0);
    assert.equal(await page.textContent("#dataPath"), folder);
    assert.ok(await page.isVisible("#dataChoose"));
    await page.click("#dataPolicy summary");
    if (!iteration) {
      await page.fill("#dataTime", "19:45");
      await page.fill("#dataKeep", "7");
      await page.click("#dataSave");
      await page.getByText("备份设置已保存").waitFor();
      await page.click("#dataManual");
      await page.getByText(/备份成功/).waitFor();
      await page.screenshot({path: join(output, "backup.png")});
      const manual = await page.inputValue("#dataList");
      await page.click("#dataExport");
      await page.getByText(/已导出至/).waitFor();
      const file = join(folder, await page.inputValue("#dataList"));
      await page.setInputFiles("#dataFile", file);
      await page.getByText(/重复 2/).waitFor();
      await page.screenshot({path: join(output, "import.png")});
      await page.click("#dataApply");
      await page.getByText(/已合并 0/).waitFor();
      await page.waitForFunction(() => document.querySelectorAll("#dataList option").length >= 3);
      await page.selectOption("#dataList", manual);
      await page.click("#dataRestore");
      await page.getByText("确认替换并恢复").waitFor();
      await page.screenshot({path: join(output, "restore.png")});
      await page.click("#dataApply");
      await page.getByText(/已恢复 2/).waitFor();
    } else {
      assert.equal(await page.inputValue("#dataKeep"), "7");
      assert.equal(await page.inputValue("#dataTime"), "19:45");
      assert.equal(await page.textContent("#clockToggle"), "继续");
      assert.ok(await page.locator("#dataList option").count() >= 4);
      await page.screenshot({path: join(output, "restart.png")});
    }
    console.log("OK", iteration, root);
  } finally {
    if (page) {
      console.log(await page.locator("#dataMessage").textContent().catch(() => ""));
      await page.evaluate(() => { window.pywebview.api.exit(); }).catch(() => {});
      await Promise.race([exited, delay(7000, null, { ref: false })]);
    }
    if (child.exitCode === null) execFileSync("taskkill", ["/PID", String(child.pid), "/T", "/F"], {windowsHide:true});
  }
}
mock.listen(0, "127.0.0.1", () => launch(0).then(() => launch(1)).then(() => {
  for (const name of fs.readdirSync(folder)) assert.ok(!fs.readFileSync(join(folder, name)).includes(key));
  assert.ok(!fs.readFileSync(join(root, name, "_internal/data/pet.db")).includes(key));
}).catch(err => {console.error(err); process.exitCode = 1;}).finally(() => mock.close()));

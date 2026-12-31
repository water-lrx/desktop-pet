// Run after building the Windows ZIP. Never reuse a profile, mutex or data directory.
const { chromium } = require("playwright-core");
const { spawn, execFileSync } = require("node:child_process");
const fs = require("node:fs");
const { join, resolve } = require("node:path");
const { tmpdir } = require("node:os");
const { setTimeout: delay } = require("node:timers/promises");
const assert = require("node:assert/strict");

const root = fs.mkdtempSync(join(tmpdir(), "pet013-"));
const name = "DesktopPet-0.1.3-windows-x64";
const output = resolve("dist", "evidence");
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
    if (!iteration) {
      await page.fill("#feedText", "明天下午三点必须提交季度规划");
      await page.press("#feedText", "Enter");
      await page.waitForSelector("#entryList .card");
      await page.click("#clockToggle");
      await page.click("#clockToggle");
    }
    await page.click("#dataOpen");
    await page.waitForFunction(() => document.querySelector("#dataPath").textContent.length > 0);
    assert.equal(await page.textContent("#dataPath"), folder);
    assert.ok(await page.isVisible("#dataChoose"));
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
      await page.getByText(/重复 1/).waitFor();
      await page.screenshot({path: join(output, "import.png")});
      await page.click("#dataApply");
      await page.getByText(/已合并 0/).waitFor();
      await page.waitForFunction(() => document.querySelectorAll("#dataList option").length >= 3);
      await page.selectOption("#dataList", manual);
      await page.click("#dataRestore");
      await page.getByText("确认替换并恢复").waitFor();
      await page.screenshot({path: join(output, "restore.png")});
      await page.click("#dataApply");
      await page.getByText(/已恢复 1/).waitFor();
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
launch(0).then(() => launch(1)).catch(err => {console.error(err); process.exitCode = 1;});

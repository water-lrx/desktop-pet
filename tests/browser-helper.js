const { spawn } = require("node:child_process");
const { mkdtempSync, rmSync } = require("node:fs");
const { tmpdir } = require("node:os");
const { join } = require("node:path");
const { chromium } = require("playwright-core");

module.exports = async function openPet(t, serverArgs = ["-m", "uvicorn", "app.main:app", "--port", "0"]) {
  // Use a private database, bypass the .env loader and disable model access.
  const folder = mkdtempSync(join(tmpdir(), "pet-test-"));
  const env = { ...process.env, PET_DB_PATH: join(folder, "test.db"),
    PET_LLM_API_KEY: "", PET_LLM_BASE_URL: "", PET_LLM_MODEL: "" };
  const server = spawn("python", serverArgs,
    { env, windowsHide: true });
  const stopped = new Promise(resolve => server.once("close", resolve));
  t.after(async () => {
    server.kill();
    await stopped;
    rmSync(folder, { recursive: true, force: true });
  });
  const url = await new Promise((resolve, reject) => {
    server.stderr.on("data", chunk => {
      const match = chunk.toString().match(/http:\/\/127\.0\.0\.1:\d+/);
      if (match) resolve(match[0]);
    });
    server.on("error", reject);
    stopped.then(() => reject(new Error("Test server exited")));
  });
  const browser = await chromium.launch({ channel: process.env.BROWSER_CHANNEL || "msedge" });
  t.after(() => browser.close());
  const page = await browser.newPage();
  const errors = [];
  page.on("pageerror", error => errors.push(error));
  return { page, url, errors };
};

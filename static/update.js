(() => {
  const byId = id => document.getElementById(id);
  const dialog = byId("updateDialog"), status = byId("updateStatus");
  const details = byId("updateDetails"), close = byId("updateClose");
  const install = byId("updateNow"), progress = byId("updateProgress");
  let native, pending, collapse, clicked, busy;
  window.consumeUpdateClick = () => {
    const valid = clicked && dialog.open;
    clicked = false;
    return valid;
  };
  close.onclick = () => dialog.close();
  dialog.oncancel = event => { if (busy) event.preventDefault(); };
  dialog.onclose = () => {
    if (collapse) window.dispatchEvent(new Event("update-hide"));
    collapse = false;
  };
  function link(url, label) {
    if (!url?.startsWith("https://")) return;
    const a = document.createElement("a");
    a.href = url;
    a.target = "_blank";
    a.rel = "noreferrer";
    a.textContent = label;
    a.onclick = event => {
      if (window.pywebview?.api?.open_url) {
        event.preventDefault();
        window.pywebview.api.open_url(url);
      }
    };
    details.append(a, "  ");
  }
  async function check(auto) {
    if (!auto) {
      dialog.showModal();
      status.textContent = "正在检查更新…";
      details.textContent = "";
      install.hidden = progress.hidden = true;
      close.textContent = "关闭";
    }
    try {
      pending ??= (native ? native.check_release(auto) : request("GET", "/api/update"))
        .finally(() => { pending = null; });
      const data = await pending;
      if (auto) {
        if (dialog.open || (!data.bytes && data.status !== "rollback")) return;
        collapse = document.body.dataset.desktop === "pet";
        if (collapse) window.dispatchEvent(new Event("update-open"));
        dialog.showModal();
      }
      if (!["available", "latest"].includes(data.status)) {
        status.textContent = data.message || "请重新检查更新";
        return;
      }
      status.textContent = data.status === "latest" ? `当前已是最新版本 ${data.current}` :
        `发现新版本 ${data.latest}（当前 ${data.current}）`;
      if (native && data.bytes) {
        status.textContent += ` · ${(data.bytes / 1048576).toFixed(1)} MB`;
        close.textContent = "稍后更新";
        install.textContent = "立即更新";
        install.hidden = false;
      } else {
        const zip = data.assets?.find(asset => /windows-x64[.]zip$/i.test(asset.name));
        if (data.status === "available" && zip && !native) link(zip.url, "下载 Windows x64 便携包");
        if (native && data.status === "available") details.append("缺少可信更新包，无法自动安装。\n");
        link(data.url, "打开发布页");
      }
      details.append("\n" + data.body);
    } catch {
      if (!auto) status.textContent = "检查更新失败，请重试。";
    }
  }
  install.onclick = async event => {
    if (!event.isTrusted || busy || !native) return;
    busy = clicked = close.disabled = install.disabled = true;
    progress.hidden = false;
    progress.value = 0;
    try {
      if (!await native.install_release()) throw Error("无法启动更新");
      while (true) {
        const {percent, error} = await native.update_progress();
        if (error) throw Error(error);
        progress.value = percent;
        status.textContent = percent < 100 ? `正在下载 ${percent}%` : "正在校验，完成后将自动重启…";
        await new Promise(resolve => setTimeout(resolve, 180));
      }
    } catch (error) {
      status.textContent = error.message;
      progress.hidden = true;
      install.textContent = "重试";
      busy = clicked = close.disabled = install.disabled = false;
    }
  };
  window.startUpdates = () => {
    native = window.pywebview.api;
    check(true);
  };
  byId("updateOpen").onclick = () => check(false);
})();

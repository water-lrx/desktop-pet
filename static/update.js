(() => {
  const dialog = document.getElementById("updateDialog");
  const status = document.getElementById("updateStatus");
  const details = document.getElementById("updateDetails");
  const open = document.getElementById("updateOpen");
  if (!dialog || !open) return;
  document.getElementById("updateClose").onclick = () => dialog.close();
  open.onclick = async () => {
    dialog.showModal(); status.textContent = "正在检查更新…"; details.textContent = "";
    try {
      const data = await request("GET", "/api/update");
      if (data.status === "unconfigured" || data.status === "error") { status.textContent = data.message; return; }
      status.textContent = data.status === "latest" ? `当前已是最新版本 ${data.current}` : `发现新版本 ${data.latest}（当前 ${data.current}）`;
      function addLink(url, label) {
        const link = document.createElement("a");
        link.href = url;
        link.target = "_blank";
        link.rel = "noreferrer";
        link.textContent = label;
        link.onclick = event => {
          if (window.pywebview?.api?.open_url) {
            event.preventDefault();
            window.pywebview.api.open_url(url);
          }
        };
        details.append(link, "  ");
      }
      const zip = data.assets?.find(asset => /windows-x64[.]zip$/i.test(asset.name));
      if (data.status === "available" && zip) addLink(zip.url, "下载 Windows x64 便携包");
      addLink(data.url, "打开发布页");
      details.append("\n" + data.body);
    } catch (error) { status.textContent = "检查更新失败，请重试。" + error.message; }
  };
})();

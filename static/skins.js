(() => {
  const shop = $("skinShop");
  const list = $("skinList");
  const message = $("skinMessage");
  let busy = false;

  function render({ current, items }) {
    list.replaceChildren();
    for (const item of items) {
      const selected = current === item.id;
      const card = el("article", "skin-card");
      card.dataset.skin = item.id;
      const preview = el("img");
      preview.src = item.preview;
      preview.alt = item.name;
      const status = selected ? "使用中" : item.installed ? "已下载" : "未下载";
      card.append(preview, el("strong", "", item.name), el("small", "", status));
      if (selected) {
        card.classList.add("current");
        card.append(el("span", "skin-check", "✓ 当前形象"));
      } else {
        const button = el("button", "btn", item.installed ? "使用" : "下载并使用");
        button.onclick = () => change(item, button);
        card.append(button);
      }
      list.append(card);
    }
  }

  function showFrames(key) {
    const base = key === "orange" ? "/pet" : "/api/skins/" + key;
    for (const img of document.querySelectorAll(".pet-img")) {
      img.src = base + "/" + img.dataset.state + ".png";
    }
  }

  async function change(item, button) {
    if (busy) return;
    busy = true;
    list.querySelectorAll("button").forEach(node => node.disabled = true);
    button.textContent = item.installed ? "切换中…" : "下载中…";
    message.textContent = "";
    try {
      const action = item.installed ? "/use" : "/download";
      const data = await request("POST", "/api/skins/" + item.id + action);
      await window.pywebview?.api?.refresh_skin();
      showFrames(data.current);
      render(data);
      if (shop.open) $("skinClose").focus();
      message.textContent = "已换成" + item.name;
    } catch (error) {
      button.textContent = "重试";
      message.textContent = (item.installed ? "切换失败" : "下载失败") + "，请重试。" + error.message;
    } finally {
      list.querySelectorAll("button").forEach(node => node.disabled = false);
      busy = false;
    }
  }

  async function load() {
    if (busy) return;
    busy = true;
    message.textContent = "正在读取形象…";
    try {
      const data = await request("GET", "/api/skins");
      render(data);
      showFrames(data.current);
      message.textContent = "";
    } catch {
      message.textContent = "无法读取形象 ";
      const retry = el("button", "btn", "重试");
      retry.onclick = load;
      message.append(retry);
    } finally {
      busy = false;
    }
  }

  window.reloadSkins = load;
  $("skinOpen").onclick = () => {
    shop.showModal();
    load();
  };
  $("skinClose").onclick = () => shop.close();
  shop.addEventListener("keydown", event => {
    if (event.key === "Escape") event.stopPropagation();
  });
  load();
})();

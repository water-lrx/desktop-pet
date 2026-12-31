(() => {
  const shop = $("skinShop");
  const list = $("skinList");
  const message = $("skinMessage");
  let busy = false;
  const arrivals = {
    capybara: "稳住，橘面可控",
    opossum: "背着手，心里有数",
    gull: "去码头整点薯条",
    shiba: "工牌就位，开工",
    penguin: "喝口茶，再继续",
  };
  const captions = {
    ...arrivals,
    orange: "老搭档，随叫随到",
    mist: "冷静，先理一理",
    peach: "今天也要加点甜",
    mint: "伸个懒腰再出发",
    shinchan: "动感十足的一天",
  };

  const poses = $("skinPoses");
  const names = new Map();
  window.skinName = id => names.get(id) || id || "默认";

  function updatePreviews() {
    const pose = poses.querySelector(":checked").value;
    for (const card of list.children) {
      const img = card.querySelector("img");
      img.src = pose === "idle" ? img.dataset.idle : "/skins/" + card.dataset.skin + "-" + pose + ".png";
    }
  }
  poses.onchange = updatePreviews;

  function render({ current, items }) {
    for (const item of items) names.set(item.id, item.name);
    $("skinCurrent").textContent = "正在使用 · " + names.get(current);
    items.sort((a, b) => Number(b.id in arrivals) - Number(a.id in arrivals));
    list.replaceChildren();
    for (const item of items) {
      const selected = current === item.id;
      const card = el("article", "skin-card");
      card.dataset.skin = item.id;
      const preview = el("img");
      preview.dataset.idle = item.preview;
      preview.onerror = () => {
        if (preview.getAttribute("src") !== item.preview) preview.src = item.preview;
      };
      preview.alt = "";
      if (item.id in arrivals) card.append(el("span", "skin-new", "新品"));
      card.append(preview, el("strong", "", item.name), el("small", "", captions[item.id]));
      if (selected) {
        card.classList.add("current");
        card.tabIndex = -1;
        card.setAttribute("aria-current", "true");
        card.append(el("span", "skin-check", "✓ 当前形象"));
      } else {
        const button = el("button", "btn", item.installed ? "使用" : "下载并使用");
        button.setAttribute("aria-label", button.textContent + item.name);
        button.onclick = () => change(item, button);
        card.append(button);
      }
      list.append(card);
    }
    updatePreviews();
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
      if (shop.open) list.querySelector(".current").focus({ preventScroll: true });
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
    // A reopened dialog can still contain the previous catalog during the GET.
    list.querySelectorAll("button").forEach(node => node.disabled = true);
    message.textContent = "正在读取形象…";
    try {
      const data = await request("GET", "/api/skins");
      render(data);
      showFrames(data.current);
      message.textContent = "";
    } catch {
      list.replaceChildren();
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
    poses.querySelector('[value="idle"]').checked = true;
    updatePreviews();
    shop.showModal();
    list.scrollTop = 0;
    load();
  };
  $("skinClose").onclick = () => shop.close();
  shop.addEventListener("keydown", event => {
    if (event.key === "Escape") event.stopPropagation();
  });
  load();
})();

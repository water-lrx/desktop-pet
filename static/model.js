(() => {
  const get = id => document.getElementById("model" + id);
  const dialog = get("Dialog"), key = get("Key"), base = get("Base"), model = get("Name");
  const call = (action, draft = {}) => window.pywebview.api.model_control(action, draft);
  const list = get("List"), imported = get("Imported");
  let busy = false, state, revision = 0;

  function resetList() {
    revision++;
    imported.replaceChildren();
    imported.hidden = true;
    message();
  }
  function renderTarget() {
    get("Custom").hidden = !!list.value;
    const address = base.value.trim().replace(/\/+$/, "");
    const target = address === "https://api.openai.com" ? address + "/v1" : address;
    get("Target").textContent = "发送至 " + (target || "待填写") + " · " + (model.value.trim() || "待选模型");
    key.placeholder = state.enabled && address === state.base
      ? "已配置 · 留空沿用此地址的密钥" : "粘贴该服务的 API 密钥";
  }
  function matchSelection() {
    const option = Array.from(list.options).find(item =>
      item.parentElement.dataset.base === base.value && (item.dataset.id || item.value) === model.value);
    list.value = option?.value || "";
    renderTarget();
  }
  list.onchange = () => {
    const option = list.selectedOptions[0];
    if (option.value) {
      const address = option.parentElement.dataset.base;
      if (address !== base.value) {
        key.value = "";
        resetList();
      }
      base.value = address;
      model.value = option.dataset.id || option.value;
    }
    revision++;
    message();
    renderTarget();
  };

  function message(text = "", warn = false) {
    get("Message").textContent = text;
    get("Message").classList.toggle("warn", warn);
  }
  function controls() {
    list.disabled = key.disabled = base.disabled = model.disabled = get("Save").disabled = busy || state.readonly;
    get("Test").disabled = get("Clear").disabled = get("Close").disabled = busy;
    get("Discover").hidden = state.readonly;
    get("Discover").disabled = busy;
    get("Clear").hidden = !state.saved;
    get("Save").hidden = state.readonly;
  }
  async function refresh() {
    state = await call("status");
    if (!state) return;
    get("Open").hidden = false;
    get("Guide").hidden = state.enabled;
    const mode = state.enabled ? "已配置" : "本地规则";
    get("State").textContent = state.source && state.source !== mode ? mode + " · " + state.source : mode;
    resetList();
    base.value = state.base;
    model.value = state.model;
    key.value = "";
    matchSelection();
    get("Hint").textContent = state.readonly ? "外部配置优先，请在原来源修改后重启。清除仅移除 Windows 保存的配置。"
      : "仅用当前 Windows 账户加密保存。原地址可留空沿用密钥，换地址需重填。";
    controls();
  }
  base.oninput = () => { key.value = model.value = ""; resetList(); renderTarget(); };
  key.oninput = () => {
    const fromImport = list.selectedOptions[0]?.parentElement === imported;
    resetList();
    if (fromImport) matchSelection();
  };
  model.oninput = () => { revision++; message(); renderTarget(); };
  dialog.onclose = () => { key.value = ""; resetList(); };
  dialog.onkeydown = event => { if (event.key === "Escape") event.stopPropagation(); };
  dialog.oncancel = event => { if (busy) event.preventDefault(); };
  get("Close").onclick = () => dialog.close();
  get("Open").onclick = get("Guide").onclick = async () => {
    await refresh();
    dialog.showModal();
  };
  let clicked;
  window.consumeModelClick = action => {
    const valid = dialog.open && clicked === action;
    clicked = null;
    return valid;
  };
  async function run(event, action) {
    if (!event.isTrusted || busy || !dialog.open) return;
    if (action === "clear" && !confirm("确定删除本机加密保存的模型配置？不会修改环境变量或 .env。")) return;
    const version = revision;
    clicked = action;
    busy = true;
    controls();
    message(action === "discover" ? "正在获取列表并测试一个对话模型…" : action === "test" ? "正在测试连接…" : "正在处理…");
    try {
      const result = await call(action, action === "clear" ? {} :
        { base: base.value, model: model.value, key: key.value });
      if (revision !== version || !dialog.open) return;
      if (action === "discover") {
        resetList();
        if (result.models) {
          imported.dataset.base = result.base;
          for (const id of result.models) {
            const item = new Option(id, "import:" + id);
            item.dataset.id = id;
            imported.append(item);
          }
          imported.hidden = false;
          base.value = result.base;
          model.value = result.selected;
        }
        matchSelection();
      } else if (!result.error && action !== "test") await refresh();
      message(result.error || result.message, !!result.error);
    } catch {
      if (revision === version) message("无法连接桌宠，请重新打开设置。", true);
    } finally {
      clicked = null;
      busy = false;
      controls();
    }
  }
  get("Discover").onclick = event => run(event, "discover");
  get("Test").onclick = event => run(event, "test");
  get("Save").onclick = event => run(event, "save");
  get("Clear").onclick = event => run(event, "clear");
  if (window.pywebview?.api?.model_control) refresh();
  else window.addEventListener("pywebviewready", refresh, { once: true });
})();

(() => {
  const dialog = $("dataDialog"), message = $("dataMessage"), review = $("dataReview");
  const list = $("dataList"), input = $("dataFile");
  const types = {auto: "定时", manual: "手动", protect: "保护", export: "导出"};
  const date = value => value ? value.replace("T", " ") : "暂无";
  let pending, working = false;

  function render(cfg) {
    $("dataPath").textContent = cfg.directory;
    $("dataEnabled").checked = cfg.enabled;
    $("dataTime").value = cfg.time;
    $("dataKeep").value = cfg.keep;
    $("dataSchedule").textContent = "上次定时成功 " + date(cfg.last) + "　·　下次 " + (cfg.enabled ? date(cfg.next) : "已停用");
    $("dataError").textContent = cfg.error;
    $("dataOpen").textContent = cfg.error ? "数据管理 ⚠" : "数据管理";
    list.replaceChildren();
    for (const name of cfg.files) {
      const [kind, day, h] = name.split("-");
      list.add(new Option(types[kind] + " · " + day.slice(0,4) + "-" + day.slice(4,6) + "-" + day.slice(6) +
        " " + h.slice(0,2) + ":" + h.slice(2,4) + ":" + h.slice(4) + " · " + name.slice(-12,-8), name));
    }
    if (!list.length) list.add(new Option("还没有备份", ""));
    $("dataRestore").disabled = working || !list.value;
    $("dataFolder").hidden = $("dataChoose").hidden = !window.pywebview?.api?.backup_folder;
  }

  function run(handler) {
    return async () => {
      if (working) return;
      working = true;
      dialog.setAttribute("aria-busy", "true");
      dialog.querySelectorAll("button, select, input").forEach(node => node.disabled = true);
      message.textContent = "";
      try {
        await window.flushClock();
        await handler();
      } catch (error) {
        message.textContent = error.message || "操作失败，请检查文件和目录权限";
      } finally {
        dialog.removeAttribute("aria-busy");
        dialog.querySelectorAll("button, select, input").forEach(node => node.disabled = false);
        $("dataRestore").disabled = !list.value;
        working = false;
      }
    };
  }

  function bind(id, handler) { $(id).onclick = run(handler); }
  const reload = async () => render(await dataCall("status"));
  const cancel = () => { pending = null; review.hidden = true; };
  bind("dataOpen", async () => { cancel(); dialog.showModal(); await reload(); });
  dialog.oncancel = event => { if (working) event.preventDefault(); };
  $("dataClose").onclick = () => dialog.close();
  dialog.onkeydown = event => { if (event.key === "Escape") event.stopPropagation(); };
  for (const [id, action] of [["dataManual", "manual"], ["dataExport", "export"]]) {
    bind(id, async () => {
      cancel();
      const result = await dataCall(action);
      await reload();
      list.value = result.name;
      message.textContent = (action === "manual" ? "备份成功 " : "已导出至下方目录 ") + result.name;
    });
  }
  bind("dataSave", async () => {
    render(await dataCall("settings", JSON.stringify({
      enabled: $("dataEnabled").checked, time: $("dataTime").value, keep: Number($("dataKeep").value),
    })));
    message.textContent = "备份设置已保存";
  });
  for (const id of ["dataChoose", "dataFolder"]) bind(id, async () => {
    if (await window.pywebview.api.backup_folder(id === "dataChoose")) {
      cancel();
      await reload();
    }
  });

  async function preview(file, name) {
    cancel();
    if (file && file.size > 32 * 1024 * 1024) throw Error("文件超过 32 MiB");
    const query = "?name=" + encodeURIComponent(name);
    const p = await dataCall("preview" + query, file);
    pending = {file, query, token: p.token};
    $("reviewTitle").textContent = (name ? "恢复预览 · " : "导入预览 · ") + (name || file.name);
    $("reviewText").textContent = "共 " + p.total + " 条，含历史 " + p.history + "、日程 " + p.calendar +
      "、附件 " + p.attachments + "。形象 " + (p.skin || "默认") + "（已下载 " + p.packages + "），番茄钟" +
      (p.clock ? "有记录" : "无记录") + "。重复 " + p.duplicates + "，冲突 " + p.conflicts + "（含设置）。" +
      (name ? "将替换本地 " + p.current + " 条记录及形象选择、番茄状态。" :
        "仅新增 " + p.added + " 条，跳过重复和冲突，保留本地设置。") + "操作前会自动备份。";
    $("dataApply").textContent = name ? "确认替换并恢复" : "确认安全合并";
    review.hidden = false;
    review.scrollIntoView({block: "nearest"});
  }
  $("dataCancel").onclick = cancel;
  list.onchange = cancel;
  $("dataImport").onclick = () => { input.value = ""; input.click(); };
  input.onchange = run(async () => {
    if (input.files.length) await preview(input.files[0], "");
  });
  bind("dataRestore", () => preview(null, list.value));
  bind("dataApply", async () => {
    const {file, query, token} = pending;
    cancel();
    const result = await dataCall("apply" + query + "&token=" + token, file);
    const updated = await Promise.allSettled([reload(), refresh(), window.loadClock(true), window.reloadSkins(), window.pywebview?.api?.refresh_skin()]);
    message.textContent = (file ? "已合并 " + result.added + " 条" : "已恢复 " + result.total + " 条") +
      "。可从保护备份回退 " + result.protection;
    if (updated.some(r => r.status === "rejected")) message.textContent += "。刷新失败，请重启应用";
  });
  const check = async () => {
    if (!dialog.open) $("dataOpen").textContent = (await dataCall("status")).error ? "数据管理 ⚠" : "数据管理";
  };
  check().catch(() => {});
  setInterval(() => check().catch(() => {}), 60000);
})();

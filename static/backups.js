(() => {
  const dialog = $("dataDialog"), message = $("dataMessage"), review = $("dataReview");
  const list = $("dataList"), input = $("dataFile");
  const types = {auto: "定时", manual: "手动", protect: "保护", export: "导出"};
  const date = value => value ? value.replace("T", " ") : "暂无";
  let pending, working = false, fileWarning = false;

  function label(name, code = true) {
    const [kind, day, h] = name.split("-");
    return types[kind] + " · " + day.slice(0,4) + "-" + day.slice(4,6) + "-" + day.slice(6) +
      " " + h.slice(0,2) + ":" + h.slice(2,4) + ":" + h.slice(4) + (code ? " · " + name.slice(-12,-8) : "");
  }

  function render(cfg) {
    $("dataPath").textContent = cfg.directory;
    $("dataEnabled").checked = cfg.enabled;
    $("dataTime").value = cfg.time;
    $("dataKeep").value = cfg.keep;
    $("dataNext").textContent = cfg.enabled ? "下次 " + date(cfg.next) : "已停用";
    $("dataSchedule").textContent = "上次定时成功 " + date(cfg.last);
    const latest = cfg.latest;
    $("dataHealth").textContent = latest ? (latest.count ? "最近可用备份" : "最近备份没有任务记录") : "暂无可用备份";
    $("dataVerified").textContent = latest ?
      "已通过校验 · " + label(latest.name, false) + " · " + latest.count + " 条记录" +
      (!latest.count && cfg.populated ? "\n上次含记录 · " + label(cfg.populated.name, false) + " · " + cfg.populated.count + " 条" : "") :
      "点「立即备份」保存当前数据，或检查下方备份位置。";
    $("dataError").textContent = cfg.error;
    fileWarning = !!cfg.file_error;
    $("dataOpen").textContent = cfg.error ? "数据管理 ⚠" : "数据管理";
    list.replaceChildren();
    for (const name of cfg.files) list.add(new Option(label(name), name));
    if (!list.length) list.add(new Option("还没有备份", ""));
    if (latest) list.value = (cfg.populated || latest).name;
    else if (cfg.files.length) list.add(new Option("暂无通过校验的备份", "", true, true), 0);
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
      message.classList.remove("failed");
      try {
        await window.flushClock();
        await handler();
      } catch (error) {
        message.classList.add("failed");
        message.textContent = error.message || "操作失败，请检查文件和目录权限";
        message.scrollIntoView({block: "nearest"});
      } finally {
        dialog.removeAttribute("aria-busy");
        dialog.querySelectorAll("button, select, input").forEach(node => node.disabled = false);
        $("dataRestore").disabled = !list.value;
        working = false;
        updateConfirmation();
      }
    };
  }

  function bind(id, handler) { $(id).onclick = run(handler); }
  const reload = async () => render(await dataCall("status"));
  const cancel = () => { pending = null; review.hidden = true; };
  function updateConfirmation() {
    $("dataApply").disabled = working || !pending || (pending.confirm && !$("dataConfirm").checked);
  }
  $("dataConfirm").onchange = updateConfirmation;
  bind("dataOpen", async () => {
    cancel();
    dialog.showModal();
    dialog.scrollTop = 0;
    $("dataHealth").textContent = "正在检查备份…";
    $("dataVerified").textContent = $("dataError").textContent = "";
    list.replaceChildren();
    try {
      await reload();
    } catch (error) {
      $("dataHealth").textContent = "暂时无法检查备份";
      throw error;
    }
  });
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
    cancel();
    const keep = $("dataKeep").valueAsNumber;
    if (!$("dataTime").value || !Number.isInteger(keep) || keep < 1 || keep > 365)
      throw Error("请选择每日备份时间，并填写 1 到 365 之间的整数份数。");
    render(await dataCall("settings", JSON.stringify({
      enabled: $("dataEnabled").checked, time: $("dataTime").value, keep,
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
    const empty = !!name && !p.total && p.current > 0;
    pending = {file, query, token: p.token, empty, confirm: empty || p.legacy};
    $("dataWarning").hidden = !pending.confirm;
    $("dataConfirm").checked = false;
    $("dataRisk").textContent = empty ?
      "此备份为空。我确认清空本地全部 " + p.current + " 条记录，并替换形象选择和番茄状态。" :
      "我已退出旧版应用，确认这是完整的数据库副本。正在使用的数据库可能缺少尚在 WAL 日志中的记录。";
    $("reviewTitle").textContent = (name ? "恢复预览 · " + label(name) : "导入预览 · " + file.name);
    const effect = name ? "将用备份中的 " + p.total + " 条记录替换本地 " + p.current + " 条记录，并恢复形象和番茄状态。" :
      "仅新增 " + p.added + " 条，保留本地设置。跳过重复 " + p.duplicates + " 条、冲突 " + p.conflicts + " 项（含设置）。";
    $("reviewText").textContent = effect + "\n共 " + p.total + " 条，其中已完成和已归档共 " + p.history + " 条、日程 " + p.calendar +
      "、附件 " + p.attachments + "。形象 " + window.skinName(p.skin) + "（已下载 " + p.packages + "），番茄钟" +
      (p.clock ? "有记录" : "无记录") + "。操作前会自动备份。";
    $("dataApply").textContent = empty ? "清空 " + p.current + " 条并恢复" : name ? "确认替换并恢复" : "确认安全合并";
    review.hidden = false;
    review.scrollIntoView({block: "nearest"});
  }
  $("dataCancel").onclick = cancel;
  list.onchange = () => {
    cancel();
    $("dataRestore").disabled = !list.value;
  };
  $("dataImport").onclick = () => { input.value = ""; input.click(); };
  input.onchange = run(async () => {
    if (input.files.length) await preview(input.files[0], "");
  });
  bind("dataRestore", () => preview(null, list.value));
  bind("dataApply", async () => {
    const {file, query, token, empty} = pending;
    const savedId = feedInfo.dataset.savedId;
    cancel();
    let result;
    try {
      result = await dataCall("apply" + query + "&token=" + token + (empty ? "&confirm_empty=true" : ""), file);
    } catch (error) {
      // Even an interrupted restore may have completed a protection snapshot.
      await reload().catch(() => {});
      throw error;
    }
    if (!file) clearSavedInfo(savedId);
    const updated = await Promise.allSettled([reload(), refresh(), window.loadClock(true), window.reloadSkins(), window.pywebview?.api?.refresh_skin()]);
    if (updated[0].status === "fulfilled") list.value = result.protection;
    message.textContent = (file ? "已合并 " + result.added + " 条" : "已恢复 " + result.total + " 条") +
      "。如需回退，请预览保护备份 " + label(result.protection);
    message.scrollIntoView({block: "nearest"});
    if (updated.some(r => r.status === "rejected")) message.textContent += "。刷新失败，请重启应用";
  });
  const check = async () => {
    if (!dialog.open) $("dataOpen").textContent = fileWarning || (await dataCall("health")).error ? "数据管理 ⚠" : "数据管理";
  };
  check().catch(() => {});
  setInterval(() => check().catch(() => {}), 60000);
})();

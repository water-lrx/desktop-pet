"use strict";

const PetWhen = (() => {
  const field = document.getElementById("feedText");
  const hint = document.createElement("div");
  hint.className = "when-hint";
  hint.setAttribute("role", "status");
  field.after(hint);
  let composing = false, timer, revision = 0, expires = 0;
  field.addEventListener("compositionstart", () => { composing = true; preview(); });
  field.addEventListener("compositionend", () => { composing = false; preview(); });
  field.addEventListener("focus", () => { if (!hint.textContent || Date.now() >= expires) preview(); });
  // A sleeping WebView can resume before its overdue timeout fires.
  function checkTime() {
    if (!expires) return;
    if (Date.now() < expires) {
      clearTimeout(timer);
      timer = setTimeout(checkTime, expires - Date.now());
      return;
    }
    hint.textContent = "";
    if (!document.hidden && document.hasFocus() && document.activeElement === field) preview(0);
  }
  for (const event of ["focus", "pageshow", "pet-open"]) window.addEventListener(event, checkTime);
  for (const event of ["visibilitychange", "resume"]) document.addEventListener(event, checkTime);

  function preview(delay = 280) {
    const current = ++revision;
    clearTimeout(timer);
    expires = 0;
    hint.textContent = "";
    if (composing || busy || queue.length || field.value.length > 300 ||
        !["127.0.0.1", "localhost", "[::1]"].includes(location.hostname)) return;
    const text = field.value.trim();
    // A cheap prefilter only. All interpretation stays in app.rules.
    if (URL_RE.test(text) || !/[今明昨天周星拜月日分时点:：]|\d\s*[-/号]/.test(text)) return;
    timer = setTimeout(async () => {
      try {
        // Match the displayed minute, including the local date change at midnight.
        const boundary = (Math.floor(Date.now() / 60000) + 1) * 60000;
        const result = await request("POST", "/api/entries/preview-time", {text},
          {redirect: "error", mode: "same-origin", cache: "no-store"});
        if (current !== revision || text !== field.value.trim()) return;
        if (Date.now() >= boundary) return preview();
        if (!result.due_at) return;
        hint.textContent = "预计时间  " + fmtDue(result.due_at);
        expires = boundary;
        timer = setTimeout(checkTime, expires - Date.now());
      } catch { /* An unavailable preview must never affect sending. */ }
    }, delay);
  }

  function button(label, cls = "") {
    const node = el("button", cls, label);
    node.type = "button";
    return node;
  }

  function row(item) {
    const root = el("div", "when-row");
    const original = dueDate(item);
    const trigger = button(original || "设置时间", "when-trigger");
    if (original) trigger.append(el("span", "", "改期"));
    trigger.setAttribute("aria-expanded", "false");
    const panel = el("div", "when-panel");
    panel.dataset.updated = item.updated_at;
    panel.hidden = true;
    root.append(trigger, panel);
    function toggle() {
      panel.hidden = !panel.hidden;
      trigger.setAttribute("aria-expanded", String(!panel.hidden));
      if (panel.hidden) {
        panel.replaceChildren();
        trigger.focus();
      } else {
        populate(panel, item, original, toggle);
        panel.querySelector("button:enabled").focus();
      }
    }
    trigger.onclick = toggle;
    root.onkeydown = event => {
      if (!panel.hidden && event.key === "Escape" && !event.isComposing) {
        event.preventDefault();
        toggle();
      }
    };
    return root;
  }

  function populate(panel, item, original, cancel) {
    const now = new Date();
    const day = el("input"), clock = el("input");
    day.type = "date";
    day.max = "9999-12-31";
    clock.type = "time";
    day.setAttribute("aria-label", "自定义日期");
    clock.setAttribute("aria-label", "本地时间");
    day.value = original.slice(0, 10);
    clock.value = original.slice(11);
    const choices = el("div", "when-choices");
    const custom = el("div", "when-custom");
    custom.append(day, clock);
    const status = el("div", "when-status");
    status.setAttribute("role", "status");
    const actions = el("div", "when-actions");
    const save = button("确认改期", "btn primary");
    const back = button("取消", "btn");
    back.onclick = cancel;
    const clear = button("清除时间", "when-clear");
    if (item.due_at) actions.append(clear);
    actions.append(back, save);
    panel.append(choices, custom, status, actions);
    // Never apply yesterday's relative labels after a long-open dialog resumes.
    function staleDay() {
      if (now.toDateString() === new Date().toDateString()) return false;
      panel.replaceChildren();
      populate(panel, item, original, cancel);
      panel.querySelector(".when-status").textContent = "日期已更新，请重新选择";
      panel.querySelector("button:enabled").focus();
      return true;
    }
    let clearing = false;
    function validate() {
      const value = day.value + "T" + clock.value;
      const label = value.replace("T", " ");
      const incomplete = !day.value || !clock.value || !day.validity.valid || !clock.validity.valid;
      const past = new Date(value) <= new Date();
      const issue = incomplete ? "请选择日期和时间" : past ? "时间已过，请重新选择" :
        dueDate({due_at: value}) !== label ? "请选择有效的本地时间" :
        label === original ? "已是当前时间" : "";
      save.disabled = !clearing && !!issue;
      save.textContent = clearing ? "确认清除" : "确认改期";
      status.textContent = clearing ? "清除后时间待定" : issue || "改到 " + label;
      for (const choice of choices.children) {
        choice.setAttribute("aria-pressed", String(!clearing && day.value === choice.dataset.day));
        const target = choice.dataset.day + "T" + clock.value;
        choice.disabled = !!clock.value && new Date(target) <= new Date();
        choice.lastChild.textContent = choice.dataset.day.slice(5) +
          (choice.disabled ? " 已过" : clock.value ? " " + clock.value : "");
      }
      return clearing ? null : value;
    }
    day.oninput = clock.oninput = () => { clearing = false; validate(); };
    clear.onclick = () => { clearing = true; validate(); };
    for (const [name, offset] of [["今天", 0], ["明天", 1], ["下周一", 8 - (now.getDay() || 7)]]) {
      const date = new Date(now);
      date.setDate(now.getDate() + offset);
      const choice = button(name);
      choice.dataset.day = dueDate({due_at: date.toISOString()}).slice(0, 10);
      if (!offset) day.min = choice.dataset.day;
      choice.append(el("span"));
      choice.onclick = () => {
        if (staleDay()) return;
        day.value = choice.dataset.day;
        day.oninput();
        if (!clock.value) clock.focus();
      };
      choices.append(choice);
    }
    validate();
    save.onclick = async () => {
      if (!clearing && staleDay()) return;
      const due_at = validate();
      if (save.disabled || saving.has(item.id)) return;
      saving.add(item.id);
      panel.inert = true;
      try {
        const result = await request("PATCH", "/api/entries/" + item.id, {
          due_at, expected_status: item.status, expected_updated_at: item.updated_at,
        });
        if (panel.isConnected) closeDetail();
        try {
          await refresh();
          notifyAction(result.due_at ? "已改到 " + fmtDue(result.due_at) : "已清除时间", false, item.id);
        } catch {
          notifyAction("已保存，刷新失败，请重新加载。", true);
        }
      } catch (err) {
        if (err.status === 409 || err.status === 404) {
          if (panel.isConnected) closeDetail();
          await refresh().catch(() => {});
          notifyAction(err.message, true, err.status === 409 ? item.id : null);
        } else {
          status.textContent = "未保存，请重试";
          panel.inert = false;
          save.focus();
        }
      } finally {
        saving.delete(item.id);
      }
    };
  }

  return {preview, row};
})();

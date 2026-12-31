"use strict";

const MAX_ATTACHMENT = 5 * 1024 * 1024;
const TEXT_EXT = /\.(txt|md|markdown|json|csv|tsv|log|py|js|ts|java|c|cpp|h|go|rs|html|htm|xml|yaml|yml|ini|conf|sh|sql|tex)$/i;
const AUDIO_EXT = /\.(mp3|wav|m4a|ogg|oga|webm|aac|flac|amr)$/i;
const URL_RE = /^https?:\/\/\S+$/i;

const STATUS_TEXT = {
  inbox: "收件箱",
  needs_info: "待确认",
  active: "进行中",
  done: "已完成",
  archived: "已归档",
};

const QUADRANTS = ["Q1", "Q2", "Q3", "Q4"];
const LABELS = { Q1: "重要且紧急", Q2: "重要不紧急", Q3: "紧急不重要", Q4: "不重要不紧急" };
const ACTIONS = { Q1: "立即做", Q2: "排进日程、定时间", Q3: "尽量委托或压缩", Q4: "归档或放弃" };
const PENDING_STATUS = ["inbox", "needs_info", "active"];

const $ = (id) => document.getElementById(id);
const feedForm = $("feedForm");
const feedText = $("feedText");
const feedInfo = $("feedInfo");
const fileInput = $("fileInput");
const voiceBtn = $("voiceBtn");

let queue = [];
let busy = false;
const submitButton = $("feedSubmit");
let filterStatus = "";
let entries = [];
let refreshVersion = 0;
let retryBody = null;
let messageTimer;

function notifyAction(message, warn = false, id = null, undo = null) {
  const box = $("actionMessage");
  box.textContent = message;
  if (id && detailId === null) {
    const link = el("button", "", "查看");
    link.dataset.entry = id;
    box.append(link);
    if (undo) {
      const button = el("button", "", "撤销");
      const deadline = Date.now() + 8000;
      button.dataset.id = id;
      button.onclick = () => {
        if (Date.now() >= deadline) return notifyAction("撤销已过期，请从详情手动调整。", true, id);
        changeEntry(button, undo);
      };
      box.append(button);
      button.focus({ preventScroll: true });
    }
  }
  box.classList.toggle("warn", warn);
  clearTimeout(messageTimer);
  messageTimer = setTimeout(() => {
    if (undo && box.contains(document.activeElement)) {
      document.querySelector("#viewSwitch .active").focus({ preventScroll: true });
    }
    box.textContent = "";
  }, undo ? 8000 : warn || id ? 6000 : 3200);
}
let calMonth = null;
let calData = null;
let selectedDay = null;
let detailId = null;

function el(tag, cls, text) {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (text !== undefined && text !== null) node.textContent = text;
  return node;
}

function setInfo(text, warn) {
  delete feedInfo.dataset.savedId;
  delete feedInfo.dataset.savedAt;
  feedInfo.textContent = text;
  feedInfo.classList.toggle("shortcut", text.startsWith("Enter "));
  feedInfo.classList.toggle("saved", !warn && text.startsWith("已保存"));
  feedInfo.classList.toggle("warn", !!warn);
}

function clearSavedInfo(id) {
  if (id != null && feedInfo.dataset.savedId === String(id)) {
    setInfo("Enter 发送 · Shift+Enter 换行 · 支持拖入");
  }
}

function fmtSize(bytes) {
  if (bytes < 1024) return bytes + " B";
  if (bytes < 1024 * 1024) return (bytes / 1024).toFixed(1) + " KB";
  return (bytes / 1024 / 1024).toFixed(2) + " MB";
}

function fmtDue(value) {
  if (!value) return "";
  return dueDate({ due_at: value }) || value;
}

function isPending(item) {
  return PENDING_STATUS.indexOf(item.status) !== -1;
}

async function request(method, url, body, fetchOptions = {}) {
  const options = { ...fetchOptions, method, headers: { "Content-Type": "application/json" } };
  if (window.pywebview?.api?.model_control && url.startsWith("/api/entries") && method !== "GET") {
    options.headers["X-Pet-Session"] = await window.pywebview.api.model_control("session", {});
  }
  if (body) options.body = JSON.stringify(body);
  const resp = await fetch(url, options);
  if (!resp.ok) {
    let detail = resp.statusText;
    try {
      const data = await resp.json();
      detail = data.detail || detail;
    } catch (err) {
      /* 保留状态文本 */
    }
    throw Object.assign(new Error(detail), {status: resp.status});
  }
  const result = await resp.json();
  // Invalidate the receipt even if the subsequent board refresh fails.
  if (method === "PATCH") clearSavedInfo(result.id);
  if (method === "DELETE") clearSavedInfo(result.deleted);
  return result;
}

/* ---------- 喂食 ---------- */

function updateQueue() {
  PetWhen.preview();
  const count = state => queue.filter(row => row.state === state).length;
  const waiting = count("ready") + count("reading");
  $("fileQueue").hidden = !queue.length;
  $("clearSaved").hidden = !count("saved");
  $("clearSaved").disabled = fileInput.disabled = busy;
  $("queueCount").textContent = "待喂 " + waiting + " · 已保存 " + count("saved") + " · 失败 " + count("failed");
  submitButton.disabled = busy || !!count("reading") || (!!queue.length && !waiting);
  submitButton.textContent = busy ? "喂食中…" : waiting ? "喂文件 (" + waiting + ")" : retryBody?.text === feedText.value.trim() ? "重试" : "喂给它";
  for (const row of queue) {
    row.remove.disabled = row.retry.disabled = busy;
    row.editor.readOnly = busy || !!row.body;
  }
}

function fileStatus(row, state, message) {
  row.state = row.node.dataset.state = state;
  row.status.textContent = message;
  row.retry.hidden = state !== "failed" || row.file.size > MAX_ATTACHMENT;
  row.remove.hidden = state === "saved";
}

function removeFiles(matches) {
  queue = queue.filter(row => {
    if (!matches(row)) return true;
    row.node.remove();
    return false;
  });
  if (!queue.length) setInfo("可以继续喂文字、链接或文件。");
  updateQueue();
}

$("clearSaved").onclick = () => removeFiles(row => row.state === "saved");

async function readFile(row) {
  if (row.file.size > MAX_ATTACHMENT) {
    fileStatus(row, "failed", "超过 5 MB，请缩小后重新选择");
    return;
  }
  if (row.isText) {
    fileStatus(row, "reading", "读取中…");
    try {
      row.editor.value = await row.file.text();
    } catch (err) {
      fileStatus(row, "failed", "读取失败：" + err.message);
      return;
    }
  }
  row.details.hidden = false;
  fileStatus(row, "ready", row.isText ? "待喂" : row.audio ? "音频 · 不转写" : "二进制 · 仅登记文件名和大小");
}

function addFiles(files) {
  if (!files.length) return;
  if (busy) return setInfo("正在喂食，请完成后再拖入。", true);
  setInfo("只提交待喂文件，上方草稿会保留。");
  for (const file of files) {
    const audio = file.type.startsWith("audio/") || AUDIO_EXT.test(file.name);
    const isText = !audio && (file.type.startsWith("text/") || file.type === "application/json" || TEXT_EXT.test(file.name));
    const row = {
      file, audio, isText, info: file.name + "（" + fmtSize(file.size) + "）",
      node: el("li"), status: el("span"), details: el("details"), editor: el("textarea"),
      retry: el("button", "btn", "重试"), remove: el("button", "btn", "移除"),
    };
    row.retry.type = row.remove.type = "button";
    row.remove.onclick = () => removeFiles(item => item === row);
    row.retry.onclick = () => sendFiles([row]);
    row.editor.rows = 3;
    row.editor.setAttribute("aria-label", file.name + " 内容");
    row.details.hidden = true;
    row.details.append(el("summary", "", isText ? "查看或编辑正文" : "添加说明"), row.editor);
    const actions = el("div", "file-actions");
    actions.append(row.status, row.retry, row.remove);
    row.node.append(el("strong", "", row.info), actions, row.details);
    $("fileList").append(row.node);
    queue.push(row);
    readFile(row).then(updateQueue);
  }
  updateQueue();
}

async function refreshAfterFeed() {
  try {
    await refresh();
  } catch (err) {
    setInfo("看板刷新失败，请刷新页面查看已保存条目：" + err.message, true);
  }
}

async function sendFiles(rows) {
  if (busy || !rows.length) return;
  busy = true;
  updateQueue();
  try {
    for (const [index, row] of rows.entries()) {
      setInfo("正在喂第 " + (index + 1) + " / " + rows.length + " 个：" + row.file.name);
      if (row.state === "failed" && !row.body) {
        await readFile(row);
        if (row.state === "failed") continue;
      }
      fileStatus(row, "sending", "正在喂…");
      try {
        // Retry the same payload and ID even when the server's response was lost.
        row.body = row.body || {
          request_id: Array.from(crypto.getRandomValues(new Uint8Array(16)),
            byte => byte.toString(16).padStart(2, "0")).join(""),
          text: row.editor.value.trim(),
          source_type: row.audio ? "voice" : "file",
          source_ref: row.file.name,
          attachment: row.info + (row.audio || row.isText ? "" : "，二进制，只登记文件名"),
        };
        const item = await request("POST", "/api/entries", row.body);
        fileStatus(row, "saved", item.status === "needs_info" ? "已保存 · 待确认" : "已保存 · " + item.quadrant);
        row.details.hidden = true;
        row.editor.value = "";
        row.body = null;
      } catch (err) {
        fileStatus(row, "failed", "提交失败：" + err.message);
      }
      updateQueue();
    }
    const failed = queue.some(row => row.state === "failed");
    const hint = failed ? "请检查失败项，重试或移除。" : "清空列表后可喂草稿。";
    setInfo("本次处理完成 " + rows.length + " / " + rows.length + "。" + hint, failed);
    await refreshAfterFeed();
  } finally {
    busy = false;
    updateQueue();
  }
}

async function submitFeed(event) {
  event.preventDefault();
  if (busy) return;
  if (queue.length) {
    if (queue.some(row => row.state === "reading")) return;
    return sendFiles(queue.filter(row => row.state === "ready"));
  }
  const text = feedText.value.trim();
  if (!text) return setInfo("先写点什么，或者选个文件。", true);
  const link = URL_RE.test(text);
  const body = retryBody?.text === text ? retryBody : {
    request_id: crypto.randomUUID(), text, source_type: link ? "link" : "text",
    ...(link ? { source_ref: text } : {}),
  };
  retryBody = body;
  setInfo("正在整理，等我一下…");
  if (document.activeElement === submitButton) feedText.focus();
  busy = true;
  updateQueue();
  try {
    const item = await request("POST", "/api/entries", body);
    retryBody = null;
    if (feedText.value.trim() === text) feedText.value = "";
    if (item.engine === "rules" && item.reason?.includes("已回退规则引擎")) {
      setInfo("模型调用失败，已用本地规则保存。可在模型设置中测试连接。", true);
    } else {
      setInfo(item.status === "needs_info" ? "已保存 · 还需补充信息" :
        "已保存 · " + (item.quadrant || "") + " " + (LABELS[item.quadrant] || item.title || ""));
    }
    if (item.due_at && !feedInfo.classList.contains("warn")) {
      setInfo("已保存 · " + fmtDue(item.due_at) + (item.quadrant ? " · " + item.quadrant : ""));
    }
    feedInfo.dataset.savedId = item.id;
    feedInfo.dataset.savedAt = item.updated_at;
    await refreshAfterFeed();
  } catch (err) {
    setInfo("发送失败，草稿已保留 · " + err.message, true);
  } finally {
    busy = false;
    updateQueue();
  }
}

/* ---------- 渲染 ---------- */

function line(label, value) {
  const p = el("p", "card-line");
  p.appendChild(el("b", null, label + "："));
  p.appendChild(document.createTextNode(value));
  return p;
}

function renderActions(item) {
  const box = el("div", "card-actions");
  const select = el("select");
  select.setAttribute("aria-label", "调整象限");
  select.dataset.act = "quadrant";
  select.dataset.id = item.id;
  const blank = el("option", null, item.quadrant ? "改象限…" : "手动定象限…");
  blank.value = "";
  select.appendChild(blank);
  QUADRANTS.forEach((q) => {
    const opt = el("option", null, q + " " + LABELS[q]);
    opt.value = q;
    if (item.quadrant === q) opt.selected = true;
    select.appendChild(opt);
  });
  box.appendChild(select);

  const button = (label, act, cls) => {
    const b = el("button", cls || null, label);
    b.type = "button";
    b.dataset.act = act;
    b.dataset.id = item.id;
    return b;
  };
  if (item.status === "done" || item.status === "archived") {
    box.appendChild(button("放回进行中", "active"));
  } else if (item.status !== "needs_info") {
    box.appendChild(button("完成", "done"));
    box.appendChild(button("归档", "archived"));
  }
  box.appendChild(button("删除", "delete", "danger"));
  return box;
}

function renderCard(item, questionOnly = false) {
  const card = el("article", "card");
  if (questionOnly) card.appendChild(titleButton(item));
  else {
    const tags = el("div", "tags");
    if (item.quadrant) tags.appendChild(el("span", "tag " + item.quadrant, item.quadrant + " " + LABELS[item.quadrant]));
    if (item.kind) tags.appendChild(el("span", "tag", item.kind));
    tags.appendChild(el("span", "tag status-" + item.status, STATUS_TEXT[item.status] || item.status));
    tags.appendChild(el("span", item.manual_override ? "tag manual" : "tag", item.manual_override ? "人工调整" : item.engine === "llm" ? "LLM 判定" : "规则判定"));
    card.appendChild(tags);

    card.appendChild(el("h3", "card-title", item.title));
    const edit = el("button", "btn edit-entry", "编辑标题和时间");
    edit.onclick = () => editDetail(item);
    card.append(PetWhen.row(item), edit);
  }
  if (item.status === "needs_info" && item.question) {
    const question = el("div", "card-question", item.question);
    question.title = item.question;
    card.appendChild(question);
    const row = el("div", "answer-row");
    const input = el("input");
    input.type = "text";
    input.setAttribute("aria-label", item.question);
    input.placeholder = "在这里补充一句";
    input.dataset.answerFor = item.id;
    input.value = answerDrafts.get(item.id) || "";
    input.oninput = () => {
      answerDrafts.set(item.id, input.value);
      for (const other of document.querySelectorAll('input[data-answer-for="' + item.id + '"]')) {
        if (other !== input) other.value = input.value;
      }
    };
    const send = el("button", "btn primary", "回答");
    send.type = "button";
    send.dataset.act = "answer";
    send.dataset.id = item.id;
    row.appendChild(input);
    row.appendChild(send);
    card.appendChild(row);
  }

  if (!questionOnly) {
    card.append(renderActions(item));
    if (item.next_action) card.append(line("下一步", item.next_action));
    const [reason, ...history] = (item.reason || "").split(/\n(?=修改前：)/);
    if (reason) card.append(line("理由", reason));
    const more = el("details", "entry-history");
    more.append(el("summary", "", "原文与历史"), line("原文", item.raw_text));
    if (item.source_ref || item.attachment) more.append(line("来源", [item.source_ref, item.attachment].filter(Boolean).join(" · ")));
    if (item.answer) more.append(line("你的回答", item.answer));
    if (history.length) more.append(line("历史", history.join("\n")));
    card.append(more);
  }
  return card;
}

// Shorten only an untouched, single-line rules title next to its own schedule.
function scheduledTitle(item) {
  const title = item.title || "（未命名）";
  if (item.manual_title !== false || item.engine !== "rules" || item.source_type !== "text" ||
      item.answer || !dueDate(item) || title.length > 40 || title !== item.raw_text?.trim()) return title;
  const action = title.replace(/^(?:今天|明天|后天)(?:上午|中午|下午|晚上|早上)?(?:[一二两三四五六七八九十]|十[一二]|[01]?\d|2[0-3])(?:点半?|[:：][0-5]\d)[ ，,]*/, "");
  if (!/^(?:必须|记得|请|要)?(?:提交|开会|整理|讨论|参加|买|去|交付|完成|发送|回复|领取|更新|预约|联系|检查|准备|复习|散步|跑步)/.test(action) ||
      /[?？]|吗|么|是否|https?:|www\.|今天|明天|后天|昨天|周[一二三四五六日天]|[点时]|[:：]/i.test(action)) return title;
  return action;
}

function titleButton(item, compact = false) {
  const title = el("button", "task-title", compact ? scheduledTitle(item) : item.title || "（未命名）");
  title.dataset.entry = item.id;
  title.title = item.title || title.textContent;
  return title;
}

// Copying a whole shortened label should yield the original title. Leave
// partial selections, form fields and multi-row selections to the browser.
document.addEventListener("copy", event => {
  if (!event.clipboardData || event.target.closest("input, textarea, [contenteditable]")) return;
  const selection = getSelection();
  if (!selection.rangeCount || selection.isCollapsed) return;
  const root = selection.getRangeAt(0).commonAncestorContainer;
  const label = (root.nodeType === Node.TEXT_NODE ? root.parentElement : root)
    .closest?.(".task-title, .chip-title, .cal-row-title");
  if (!label || selection.toString() !== label.textContent) return;
  const item = findItem(Number(label.closest("[data-entry]").dataset.entry));
  if (item?.title && item.title !== label.textContent && scheduledTitle(item) === label.textContent) {
    event.clipboardData.setData("text/plain", item.title);
    event.preventDefault();
  }
});

function actionButton(item, act, text) {
  const button = el("button", "row-action", text);
  button.dataset.act = act;
  button.dataset.id = item.id;
  button.setAttribute("aria-label", text + " " + item.title);
  return button;
}

function dueDate(item) {
  if (!item.due_at) return "";
  const date = new Date(item.due_at.length === 10 ? item.due_at + "T00:00" : item.due_at);
  if (isNaN(date)) return "";
  const pad = n => String(n).padStart(2, "0");
  return date.getFullYear() + "-" + pad(date.getMonth() + 1) + "-" + pad(date.getDate()) +
    (item.due_at.length > 10 ? " " + pad(date.getHours()) + ":" + pad(date.getMinutes()) : "");
}

function isLate(item) {
  const due = dueDate(item);
  if (!due || !isPending(item)) return false;
  const day = due.slice(0, 10);
  return day < calData.today || (day === calData.today && due.length > 10 &&
    due.slice(11) < new Date().toTimeString().slice(0, 5));
}

function dueLabel(item, withTime) {
  const due = dueDate(item);
  const day = due.slice(0, 10);
  const today = calData.today;
  const late = isLate(item);
  const label = day === today ? "今天" : day === calData.overview.tomorrow.date ? "明天" :
    day.slice(day.slice(0, 4) === today.slice(0, 4) ? 5 : 0).replaceAll("-", "/");
  const time = el("time", late ? "late" : "", label + (withTime ? due.slice(10) : ""));
  time.title = (late ? "已逾期 · " : "") + due;
  return time;
}

function matchSnippet(item, query) {
  if (!query || item.title?.toLowerCase().includes(query)) return null;
  for (const [key, label] of [["source_ref", "来源"], ["answer", "回答"], ["question", "问题"], ["next_action", "下一步"], ["raw_text", "原文"]]) {
    const text = item[key];
    if (!text) continue;
    const at = text.toLowerCase().indexOf(query);
    if (at < 0) continue;
    const start = Math.max(0, at - 12);
    const end = at + query.length + 24;
    return label + " · " + (start ? "…" : "") + text.slice(start, end) + (end < text.length ? "…" : "");
  }
  return null;
}

function taskRow(item, mode, snippet) {
  const row = el("article", "task-row " + mode);
  if (mode !== "agenda-row") row.classList.add("card");
  const title = titleButton(item, mode !== "result" || !$("entrySearch").value.trim());
  if (mode === "result") {
    const info = el("div", "result-info");
    const tags = el("div", "tags");
    if (item.quadrant) tags.append(el("span", "tag " + item.quadrant, item.quadrant));
    tags.append(el("span", "tag status-" + item.status, STATUS_TEXT[item.status]));
    if (dueDate(item)) tags.append(dueLabel(item, true));
    info.append(title);
    if (snippet) info.append(el("div", "snippet", snippet));
    info.append(tags);
    row.append(info);
  } else {
    if (mode === "agenda-row") {
      row.append(dueDate(item) ? dueLabel(item, true) : el("span", "tag Q1", "未定时间"));
    }
    row.append(title);
    if (mode === "board-row" && dueDate(item)) row.append(dueLabel(item, title.textContent !== item.title));
  }
  if (!isPending(item)) row.append(actionButton(item, "active", "放回进行中"));
  else if (item.status === "needs_info") {
    const answer = el("button", "row-action", "回答");
    answer.dataset.entry = item.id;
    row.append(answer);
  } else {
    const done = actionButton(item, "done", "完成");
    if (mode !== "result") {
      done.textContent = "";
      done.title = "标记完成";
      done.classList.add("check");
      row.prepend(done);
    } else row.append(done, actionButton(item, "archived", "归档"));
  }
  return row;
}

const RESULT_BATCH = 60;
let resultKey, resultLimit;

function renderEntries() {
  const query = $("entrySearch").value.trim().toLowerCase();
  const q = $("filterQuad").value;
  const key = JSON.stringify([query, q, filterStatus]);
  if (key !== resultKey) {
    resultKey = key;
    resultLimit = RESULT_BATCH;
  }
  const result = [];
  for (const item of entries) {
    if (q && item.quadrant !== q) continue;
    if (filterStatus === "pending" ? !isPending(item) : filterStatus && item.status !== filterStatus) continue;
    const snippet = matchSnippet(item, query);
    if (query && !snippet && !item.title?.toLowerCase().includes(query)) continue;
    result.push({item, snippet});
  }
  const filtered = !!(filterStatus || query || q);
  $("clearSearch").disabled = !filtered && !$("entrySearch").value;
  $("matchCount").textContent = filtered ? "匹配 " + result.length + " / " + entries.length + " 条" : "共 " + entries.length + " 条";
  if (result.length) $("matchCount").append(" · 最新记录在前");
  for (const chip of $("filters").children) {
    const active = chip.dataset.status === filterStatus;
    chip.classList.toggle("active", active);
    chip.setAttribute("aria-pressed", active);
  }
  const list = $("entryList"), more = $("moreEntries");
  list.replaceChildren();
  function append(start) {
    const rows = result.slice(start, resultLimit).map(({item, snippet}) => taskRow(item, "result", snippet));
    list.append(...rows);
    more.hidden = result.length <= resultLimit;
    more.textContent = "查看更多（还剩 " + Math.max(0, result.length - resultLimit) + " 条）";
    if (start) rows[0]?.querySelector(".task-title").focus();
  }
  more.onclick = () => {
    const start = resultLimit;
    resultLimit += RESULT_BATCH;
    append(start);
  };
  append(0);
  if (!result.length) $("entryList").append(el("div", "empty", filtered ? "没有匹配的条目，试试其他关键词或清除筛选。" : "还没有条目，喂我一点东西试试。"));
}

let showAllDates = false;
let agendaTimer;
let agendaWake = null;

// Share one timeout with the agenda. A change of light only touches the scene.
function syncWindowScene() {
  const now = new Date();
  const hour = now.getHours();
  document.querySelector(".feed-heading").classList.toggle("evening", hour < 6 || hour >= 18);
  const boundary = new Date(now).setHours(hour < 6 ? 6 : hour < 18 ? 18 : 30, 0, 0, 0);
  clearTimeout(agendaTimer);
  const wake = agendaWake;
  if (wake && wake.at <= boundary) {
    agendaTimer = setTimeout(() => {
      agendaWake = null;
      syncWindowScene();
      wake.update();
    }, Math.max(0, wake.at - now));
  } else {
    agendaTimer = setTimeout(syncWindowScene, boundary - now);
  }
}

function scheduleWake(at, update) {
  agendaWake = { at, update };
  syncWindowScene();
}

syncWindowScene();
window.addEventListener("pet-open", syncWindowScene);
window.addEventListener("pageshow", syncWindowScene);
window.addEventListener("focus", syncWindowScene);
document.addEventListener("visibilitychange", () => {
  if (!document.hidden) syncWindowScene();
});

// A long-lived desktop window can stay open past a deadline. Leave a focused
// control and any in-progress answer intact until the user moves away.
function scheduleAgenda(upcoming) {
  const now = new Date();
  const midnight = new Date(now).setHours(24, 0, 0, 0);
  const next = upcoming.find(item => dueDate(item).startsWith(calData.today + " "));
  const deadline = next ? new Date(dueDate(next).replace(" ", "T")).getTime() + 60000 : midnight;
  function update() {
    const focused = document.activeElement;
    if (Date.now() >= midnight &&
        (detailId !== null || focused.closest("#questionsList, #entryList, #calGrid, dialog"))) {
      $("agenda").querySelector(".next-up")?.classList.remove("next-up");
      $("agenda").querySelector(".next-label")?.remove();
      scheduleWake(Date.now() + 15000, update);
    } else if (Date.now() >= midnight) {
      refresh().catch(() => scheduleWake(Date.now() + 60000, update));
    } else {
      renderAgenda();
    }
  }
  scheduleWake(Math.max(now.getTime() + 1000, Math.min(midnight, deadline)), update);
}

$("allPending").onclick = () => showResults("pending", "");

function renderAgenda() {
  const agenda = $("agenda");
  const focused = agenda.contains(document.activeElement) ? document.activeElement : null;
  const entry = focused?.dataset.entry || focused?.dataset.id;
  const pending = entries.filter(isPending);
  const dated = pending.filter(dueDate).sort(byDeadline);
  const date = new Date(calData.today + "T00:00");
  const today = new Set(dated.filter(item => dueDate(item).startsWith(calData.today)));
  const late = [], upcoming = [];
  for (const item of dated) (isLate(item) ? late : upcoming).push(item);
  scheduleAgenda(upcoming);
  const urgent = pending.filter(item => item.quadrant === "Q1" && !dueDate(item));
  const summary = [...upcoming, ...urgent, ...late.slice().reverse()].slice(0, 4);
  const all = [...late, ...upcoming, ...urgent];
  const canExpand = all.length > summary.length;
  if (entry && !summary.some(item => item.id === Number(entry))) showAllDates = true;
  if (!canExpand) showAllDates = false;
  const head = el("h2", "", date.toLocaleDateString("zh-CN", {month:"long", day:"numeric"}));
  head.append(el("span", "weekday", date.toLocaleDateString("zh-CN", {weekday:"long"})),
    el("span", "summary", "今天 " + today.size + " 项"));
  if (canExpand) {
    const toggle = el("button", "row-action", showAllDates ? "收起安排" :
      "查看全部 " + all.length + " 项 ›");
    toggle.id = "moreDates";
    toggle.setAttribute("aria-expanded", showAllDates);
    toggle.onclick = () => {
      showAllDates = !showAllDates;
      renderAgenda();
      $("moreDates").focus({ preventScroll: true });
    };
    head.append(toggle);
  }
  if (late.length) {
    const overdue = el("button", "row-action late", "逾期 " + late.length + " 项 ›");
    overdue.onclick = () => {
      showAllDates = true;
      renderAgenda();
      agenda.querySelector("time.late").parentElement.querySelector(".task-title").focus();
    };
    head.append(overdue);
  }
  agenda.replaceChildren(head);
  const tasks = showAllDates ? all : summary;
  tasks.forEach(item => {
    const row = taskRow(item, "agenda-row");
    const time = row.querySelector("time");
    if (time && today.has(item)) time.textContent = dueDate(item).slice(11) || "今天";
    if (item === upcoming[0]) {
      row.classList.add("next-up");
      row.append(el("span", "next-label", "下一项"));
    }
    agenda.append(row);
  });
  if (!tasks.length) {
    if (entries.length) agenda.append(el("div", "empty", "暂无截止安排，可以从看板选一件事开始。"));
    else {
      const example = el("button", "row-action", "试试「明天下午三点提交重要报告」");
      example.onclick = () => {
        if (feedText.value) feedText.value += "\n";
        feedText.value += "明天下午三点提交重要报告";
        feedText.dispatchEvent(new Event("input"));
        feedText.focus();
      };
      agenda.append(el("span", "empty", "今天还没有安排。"), example);
    }
  }
  if (focused) {
    const selector = entry ? (focused.dataset.id ? '[data-id="' + entry + '"]' : '[data-entry="' + entry + '"]') :
      focused.id === "moreDates" ? "#moreDates" : "button.late";
    agenda.querySelector(selector)?.focus({preventScroll:true});
  }
  return new Set(summary.map(item => item.id));
}

function byDeadline(a, b) {
  return (dueDate(a) || "9999").localeCompare(dueDate(b) || "9999");
}

let petQuestions = 0;
let petQ1 = 0;
let clockReminder = "";

function updatePet(board) {
  if (board) {
    petQuestions = board.questions.length;
    petQ1 = board.counts.Q1;
  }
  const wrap = $("petWrap");
  if (petQuestions > 0) {
    wrap.dataset.state = "question";
    $("bubble").textContent = "有 " + petQuestions + " 件事我还没搞懂，回我一下？";
    $("petStatus").textContent = "状态：有待答问题";
  } else if (clockReminder) {
    wrap.dataset.state = "remind";
    $("bubble").textContent = clockReminder;
    $("petStatus").textContent = "状态：番茄钟到点";
  } else if (petQ1 > 0) {
    wrap.dataset.state = "remind";
    $("bubble").textContent = "Q1 有 " + petQ1 + " 件事，等你现在就做。";
    $("petStatus").textContent = "状态：Q1 有积压";
  } else {
    wrap.dataset.state = "idle";
    $("bubble").textContent = "有事就喂我～";
    $("petStatus").textContent = "状态：空闲";
  }
  document.querySelector(".feed-heading").dataset.state = wrap.dataset.state;
  $("petNote").hidden = petQuestions > 0;
  $("petNote").textContent = clockReminder ? "计时结束啦" : petQ1 ? "先做重要的事吧" : "我在这儿陪你。";
  $("petAsk").hidden = !petQuestions;
  $("petAsk").textContent = petQuestions + " 条待确认 · 去回答 ›";
}

/* ---------- 番茄钟 ---------- */

function initPomodoro() {
  const key = "pet.pomodoro.v1";
  const durations = { focus: 25 * 60000, rest: 5 * 60000 };
  const toggle = $("clockToggle");
  let timeout;

  function ready(phase) {
    return { phase, status: "ready", remaining: durations[phase] };
  }

  function restore() {
    try {
      const saved = JSON.parse(localStorage.getItem(key));
      if (saved && ["focus", "rest"].includes(saved.phase)) {
        if (saved.status === "running" && Number.isSafeInteger(saved.end)) return saved;
        if (saved.status === "paused" && Number.isSafeInteger(saved.remaining)
            && saved.remaining > 0 && saved.remaining <= durations[saved.phase]) return saved;
        if (saved.status === "finished" && saved.remaining === 0) return saved;
        if (saved.status === "ready") return ready(saved.phase);
      }
    } catch (err) { /* 存储不可用时仍可在本页计时 */ }
    return ready("focus");
  }

  let state = restore();
  let writes = Promise.resolve();
  const sync = value => {
    writes = writes.then(() => dataCall("clock", JSON.stringify(value))).catch(() => {
      $("clockMessage").textContent = "番茄钟同步失败，请检查本地存储";
    });
  };
  window.flushClock = () => writes;
  window.loadClock = async (afterRestore = false) => {
    const before = state;
    const { clock } = await dataCall("clock");
    if (before !== state) return;
    if (clock || afterRestore) {
      state = clock || ready("focus");
      try {
        if (afterRestore) localStorage.setItem(key, JSON.stringify(state));
      } catch {}
      render();
    } else if (state.status !== "ready") sync(state);
  };

  function change(next) {
    state = next;
    sync(next);
    try {
      localStorage.setItem(key, JSON.stringify(state));
    } catch (err) { /* 仅在内存中保留 */ }
    render();
  }

  function tick() {
    const total = durations[state.phase];
    const running = state.status === "running";
    const ms = running ? Math.min(total, state.end - Date.now()) : state.remaining;
    if (ms <= 0 && running) {
      change({ phase: state.phase, status: "finished", remaining: 0 });
      window.dispatchEvent(new Event("pet-clock-finished"));
      return;
    }
    const seconds = Math.ceil(ms / 1000);
    const pad = (n) => String(n).padStart(2, "0");
    $("countdown").textContent = pad(Math.floor(seconds / 60)) + ":" + pad(seconds % 60);
    $("clockFill").style.width = (1 - ms / total) * 100 + "%";
    window.syncPetClock?.(state.phase, state.status, seconds, ms / total);
    if (running) timeout = setTimeout(tick, ms % 1000 || 1000);
  }

  function render() {
    clearTimeout(timeout);
    const focus = state.phase === "focus";
    const finished = state.status === "finished";
    $("pomodoro").dataset.phase = state.phase;
    $("phase").textContent = (focus ? "专注" : "休息") + (state.status === "paused" ? " · 暂停" : "");
    toggle.textContent = {
      ready: "开始", running: "暂停", paused: "继续", finished: focus ? "开始休息" : "开始专注",
    }[state.status];
    clockReminder = finished ? (focus ? "专注完成，伸个懒腰休息 5 分钟吧～" : "休息结束，准备好再专注吧～") : "";
    $("clockMessage").textContent = finished ? (focus ? "专注完成 · 接下来休息 5 分钟" : "休息结束 · 接下来专注 25 分钟") : "";
    updatePet();
    tick();
  }

  toggle.addEventListener("click", () => {
    const now = Date.now();
    if (state.status === "running") {
      if (now >= state.end) return render();
      const remaining = Math.min(durations[state.phase], state.end - now);
      change({ phase: state.phase, status: "paused", remaining });
      return;
    }
    const next = state.status === "finished" ? ready(state.phase === "focus" ? "rest" : "focus") : state;
    change({ phase: next.phase, status: "running", end: now + next.remaining });
  });
  $("clockReset").addEventListener("click", () => change(ready(state.phase)));
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden && state.status === "running") {
      clearTimeout(timeout);
      tick();
    }
  });
  // 恢复已显示过的完成状态时不再触发读屏播报。
  if (state.status === "finished") $("clockMessage").setAttribute("aria-live", "off");
  render();
  $("clockMessage").setAttribute("aria-live", "polite");
}

/* ---------- 日历 ---------- */

function calendarItems() {
  if (!calData) return [];
  return Object.keys(calData.days).reduce((all, key) => all.concat(calData.days[key]), []);
}

function findItem(id) {
  return entries.find(item => item.id === id) || calendarItems().find((item) => item.id === id) || null;
}

function holidayLabel(holiday) {
  return holiday.name + (holiday.mark === "休" ? "假期" : "调休上班");
}

function renderOverview(data) {
  const box = $("calOverview");
  box.textContent = "";
  [
    ["今天", data.overview.today],
    ["明天", data.overview.tomorrow],
    ["本周", data.overview.week],
  ].forEach((pair) => {
    const label = pair[0];
    const section = pair[1];
    const row = el("details", "ov-row");
    const summary = el("summary");
    summary.appendChild(el("b", null, label + "："));
    const holiday = holidays.get(section.date);
    const text = holiday ? holidayLabel(holiday) + " · " + (section.count ? section.text : "无个人安排") : section.text;
    summary.append(el("span", "", (holiday ? holidayLabel(holiday) + " · " : "") + section.count + " 项"));
    row.append(summary, el("div", "ov-text", text));
    box.appendChild(row);
  });
}

function renderChip(item, overdue) {
  const chip = el("button", "cal-chip " + (item.quadrant || "none"));
  chip.type = "button";
  chip.dataset.entry = item.id;
  chip.title = (item.kind || "未定") + " · " + item.title;
  if (!isPending(item)) chip.classList.add("settled");
  if (overdue) chip.classList.add("overdue");
  chip.appendChild(el("span", "chip-kind", item.kind || "未定"));
  chip.appendChild(el("span", "chip-title", scheduledTitle(item)));
  return chip;
}

function renderCalendar(data) {
  calData = data;
  $("calTitle").textContent = data.month.replace("-", " 年 ") + " 月";
  renderOverview(data);

  const parts = data.month.split("-").map(Number);
  const year = parts[0];
  const month = parts[1];
  const lead = (new Date(year, month - 1, 1).getDay() + 6) % 7;
  const total = new Date(year, month, 0).getDate();

  const grid = $("calGrid");
  grid.textContent = "";
  for (let i = 0; i < lead; i++) grid.appendChild(el("div", "cal-cell blank"));

  for (let day = 1; day <= total; day++) {
    const key = data.month + "-" + String(day).padStart(2, "0");
    const items = data.days[key] || [];
    const cell = el("div", "cal-cell");
    cell.dataset.date = key;
    if (key === data.today) cell.classList.add("today");
    if (key === selectedDay) cell.classList.add("selected");
    const overdue = items.some(isLate);
    if (overdue) cell.classList.add("overdue");
    const num = el("button", "cal-num", String(day));
    num.setAttribute("aria-label", key + "，" + items.length + " 项");
    cell.appendChild(num);
    const holiday = holidays.get(key);
    if (holiday) {
      const kind = holiday.mark === "休" ? "rest" : "work";
      num.appendChild(el("span", "holiday-mark " + kind, holiday.mark));
      const name = el("div", "holiday-name " + kind, holiday.name);
      name.title = holidayLabel(holiday) + " · " + holiday.details;
      cell.appendChild(name);
    } else if ((lead + day - 1) % 7 >= 5) {
      cell.classList.add("weekend");
    }
    const chips = el("div", "cal-chips");
    items.slice(0, 2).forEach(item => chips.appendChild(renderChip(item, isLate(item))));
    if (items.length > 2) chips.append(el("button", "more-day", "+" + (items.length - 2)));
    cell.appendChild(chips);
    grid.appendChild(cell);
  }

  const tail = (7 - ((lead + total) % 7)) % 7;
  for (let i = 0; i < tail; i++) grid.appendChild(el("div", "cal-cell blank"));

  renderDayPanel();
}

function renderDayPanel() {
  const panel = $("calDayPanel");
  if (!selectedDay || !calData) {
    panel.hidden = true;
    return;
  }
  const items = calData.days[selectedDay] || [];
  panel.hidden = false;
  $("calDayTitle").textContent = selectedDay + " 的条目（" + items.length + "）";

  const list = $("calDayList");
  list.textContent = "";
  const holiday = holidays.get(selectedDay);
  if (holiday) {
    const info = el("div", "holiday-info");
    info.appendChild(el("strong", null, holidayLabel(holiday)));
    info.appendChild(el("div", null, holiday.details));
    list.appendChild(info);
  }
  if (!items.length) {
    list.appendChild(el("div", "empty", holiday ? "这天没有个人安排。" : "这天没有安排。"));
    return;
  }
  items.forEach((item) => {
    const row = el("button", "cal-row " + (item.quadrant || "none"));
    row.type = "button";
    row.dataset.entry = item.id;
    if (!isPending(item)) row.classList.add("settled");
    if (isLate(item)) row.classList.add("overdue");

    const tags = el("div", "tags");
    if (item.quadrant) tags.appendChild(el("span", "tag " + item.quadrant, item.quadrant));
    if (item.kind) tags.appendChild(el("span", "tag", item.kind));
    tags.appendChild(el("span", "tag status-" + item.status, STATUS_TEXT[item.status] || item.status));
    row.appendChild(tags);
    row.title = item.title;
    row.appendChild(el("div", "cal-row-title", scheduledTitle(item)));
    row.appendChild(el("div", "cal-row-due", fmtDue(item.due_at)));
    list.appendChild(row);
  });
}

let detailTrigger;
const answerDrafts = new Map();

function hasUnsubmittedContent() {
  return !!feedText.value.trim() || (busy && !!retryBody) ||
    queue.some(row => row.state !== "saved") ||
    [...answerDrafts.values()].some(answer => answer.trim());
}

function editDetail(item) {
  const body = $("detailBody");
  body.replaceChildren($("editTemplate").content.cloneNode(true));
  const form = body.querySelector("form");
  const title = $("editTitle"), due = $("editDue"), clear = $("editClear");
  const error = form.querySelector(".edit-error");
  title.value = item.title || "";
  // Count Unicode code points like Python len(). Native maxlength truncates
  // pasted astral characters before the input event reaches us.
  function validateTitle() {
    const value = title.value.trim();
    const length = Array.from(value).length;
    error.textContent = !value ? "标题不能为空" :
      length > 200 && title.value !== item.title ? "标题最多 200 个字符，当前 " + length + " 个，请缩短后保存。" : "";
    title.setAttribute("aria-invalid", String(!!error.textContent));
    return !error.textContent;
  }
  title.oninput = event => { if (!event.isComposing) validateTitle(); };
  title.oncompositionend = validateTitle;
  due.value = fmtDue(item.due_at).replace(" ", "T");
  const initialDue = due.value;
  clear.closest("label").hidden = !item.due_at;
  clear.onchange = () => { due.disabled = clear.checked; };
  due.required = !!initialDue;
  due.oninput = () => due.setCustomValidity("");
  due.oninvalid = () => {
    if (initialDue && !due.value) due.setCustomValidity("请选择完整时间，或勾选清除时间");
  };
  $("editCancel").onclick = () => openDetail(item.id);
  form.onsubmit = async event => {
    event.preventDefault();
    if (saving.has(item.id)) return;
    const patch = {expected_status: item.status, expected_updated_at: item.updated_at};
    if (!validateTitle()) return title.focus();
    if (title.value !== item.title && title.value.trim() !== item.title) patch.title = title.value.trim();
    if (clear.checked) patch.due_at = null;
    else if (due.value !== initialDue) patch.due_at = due.value;
    if (!("title" in patch || "due_at" in patch)) return openDetail(item.id);
    saving.add(item.id);
    const save = form.querySelector("[type=submit]");
    save.disabled = true;
    try {
      await request("PATCH", "/api/entries/" + item.id, patch);
      if (form.isConnected) closeDetail();
      try {
        await refresh();
        notifyAction("修改已保存", false, item.id);
      } catch {
        notifyAction("已保存，刷新失败，请重新加载。", true);
      }
    } catch (err) {
      if (err.status === 409 || err.status === 404) {
        if (form.isConnected) closeDetail();
        await refresh().catch(() => {});
        notifyAction(err.message, true, err.status === 409 ? item.id : null);
      } else error.textContent = "未保存：" + err.message;
    } finally {
      save.disabled = false;
      saving.delete(item.id);
    }
  };
  body.parentElement.scrollTop = 0;
  title.focus({preventScroll: true});
  title.select();
}

function openDetail(id) {
  const item = findItem(id);
  if (!item) return;
  if (detailId === null) detailTrigger = document.activeElement;
  detailId = id;
  $("actionMessage").replaceChildren();
  document.querySelector(".app").inert = true;
  const body = $("detailBody");
  body.textContent = "";
  body.appendChild(renderCard(item));
  $("detailModal").hidden = false;
  body.parentElement.scrollTop = 0;
  $("detailClose").focus({preventScroll: true});
}

function closeDetail() {
  detailId = null;
  $("detailModal").hidden = true;
  $("detailBody").replaceChildren();
  document.querySelector(".app").inert = false;
  if (detailTrigger?.isConnected) detailTrigger.focus({ preventScroll: true });
  else document.querySelector("#viewSwitch .active").focus({ preventScroll: true });
}

function shiftMonth(delta) {
  const base = calData ? calData.month : null;
  const now = new Date();
  const parts = base ? base.split("-").map(Number) : [now.getFullYear(), now.getMonth() + 1];
  const target = new Date(parts[0], parts[1] - 1 + delta, 1);
  calMonth = target.getFullYear() + "-" + String(target.getMonth() + 1).padStart(2, "0");
  selectedDay = null;
  refresh();
}

/* ---------- 刷新 ---------- */

async function refresh() {
  const version = ++refreshVersion;
  const calQuery = calMonth ? "?month=" + encodeURIComponent(calMonth) : "";
  const [board, list, cal] = await Promise.all([
    request("GET", "/api/board"),
    request("GET", "/api/entries"),
    request("GET", "/api/calendar" + calQuery),
  ]);
  if (version !== refreshVersion) return;
  entries = list.items;
  const {savedId, savedAt} = feedInfo.dataset;
  if (savedId && !entries.some(row => String(row.id) === savedId && row.updated_at === savedAt)) {
    clearSavedInfo(savedId);
  }
  renderCalendar(cal);
  const preview = renderAgenda();
  updatePet(board);

  const boardEl = $("board");
  boardEl.textContent = "";
  QUADRANTS.forEach((q) => {
    const box = el("div", "quad");
    box.dataset.q = q;
    const head = el("div", "quad-head");
    head.appendChild(el("span", "quad-name", q + " " + LABELS[q]));
    head.title = ACTIONS[q];
    const count = el("button", "quad-count", board.counts[q] ? board.counts[q] + " 条 ›" : "0 条");
    count.disabled = !board.counts[q];
    count.setAttribute("aria-label", "查看 " + q + " 全部 " + board.counts[q] + " 条待办");
    count.onclick = () => showResults("pending", q);
    head.append(count);
    box.appendChild(head);
    const cards = el("div", "cards");
    // Keep deadline order within each group, showing tasks omitted from the agenda first.
    const items = board.quadrants[q].sort((a, b) =>
      Number(preview.has(a.id)) - Number(preview.has(b.id)) || byDeadline(a, b));
    items.slice(0, 3).forEach(item => cards.append(taskRow(item, "board-row")));
    if (!items.length) cards.append(el("div", "empty", "暂无待办"));
    box.appendChild(cards);
    boardEl.appendChild(box);
  });

  $("questionsPanel").hidden = board.questions.length === 0;
  $("questionsCount").textContent = board.questions.length;
  const questions = $("questionsList");
  for (const id of answerDrafts.keys()) {
    if (!board.questions.some(item => item.id === id)) answerDrafts.delete(id);
  }
  const first = board.questions[0];
  questions.replaceChildren();
  if (first) questions.append(renderCard(first, true));
  renderEntries();
  if (detailId !== null) {
    const picker = document.querySelector(".when-panel:not([hidden])");
    if ($("editTitle") || (picker && picker.dataset.updated === findItem(detailId)?.updated_at)) return;
    if (findItem(detailId)) openDetail(detailId);
    else closeDetail();
  }
}

/* ---------- 交互 ---------- */

document.addEventListener("click", async (event) => {
  const target = event.target;
  if (!(target instanceof HTMLElement)) return;

  const entryTrigger = target.closest("[data-entry]");
  if (entryTrigger) {
    openDetail(Number(entryTrigger.dataset.entry));
    return;
  }

  const cell = target.closest(".cal-cell[data-date]");
  if (cell) {
    selectedDay = cell.dataset.date;
    renderCalendar(calData);
    $("calDayPanel").scrollIntoView({ block: "nearest" });
    $("calDayTitle").focus({ preventScroll: true });
    return;
  }

  if (target === $("detailModal")) {
    closeDetail();
    return;
  }

  const act = target.dataset.act;
  if (act === "answer") {
    const input = target.closest(".card").querySelector("input[data-answer-for]");
    if (!input.value.trim()) {
      input.focus();
      return notifyAction("请先补充一句，再提交回答。", true);
    }
    await changeEntry(target, { answer: input.value.trim() });
  } else if (["done", "archived", "active"].includes(act)) {
    await changeEntry(target, { status: act });
  } else if (act === "delete") {
    askDelete(target);
  }
});

const saving = new Set();

function askDelete(trigger) {
  const id = Number(trigger.dataset.id);
  const item = findItem(id);
  if (!item || detailId !== id || saving.has(id)) return;
  const panel = el("section", "delete-check");
  panel.setAttribute("aria-labelledby", "deleteHeading");
  const heading = el("strong", "", "删除这条记录？");
  heading.id = "deleteHeading";
  const title = Array.from(item.title || "未命名");
  const shortTitle = title.slice(0, 25).join("") + (title.length > 25 ? "…" : "");
  const note = el("p", "", "「" + shortTitle + "」删除后无法撤销。");
  note.id = "deleteNote";
  const cancel = el("button", "btn", "取消");
  cancel.id = "deleteCancel";
  cancel.setAttribute("aria-describedby", "deleteHeading deleteNote");
  const confirm = el("button", "btn", "确认删除");
  confirm.id = "deleteConfirm";
  confirm.setAttribute("aria-describedby", "deleteNote");
  confirm.dataset.id = id;
  cancel.onclick = () => {
    panel.remove();
    trigger.disabled = false;
    trigger.focus();
  };
  confirm.onclick = event => {
    if (event.detail <= 1) changeEntry(confirm, null, item);
  };
  trigger.disabled = true;
  panel.append(heading, note, cancel, confirm);
  trigger.closest(".card-actions").after(panel);
  cancel.focus({preventScroll: true});
  panel.scrollIntoView({block: "nearest"});
}

async function changeEntry(target, changes, confirmed = null) {
  const id = Number(target.dataset.id);
  if (saving.has(id)) return;
  saving.add(id);
  const item = confirmed || findItem(id);
  const input = target.closest(".card")?.querySelector("input[data-answer-for]");
  if (input) input.readOnly = true;
  target.disabled = true;
  try {
    if (!changes) {
      if (!confirmed || !target.isConnected || detailId !== id) return;
      $("deleteCancel").disabled = true;
      target.textContent = "删除中…";
    }
    const settling = ["done", "archived"].includes(changes?.status);
    const guarded = settling || confirmed ? { ...changes, expected_status: item.status, expected_updated_at: item.updated_at } : changes;
    const updated = await request(changes ? "PATCH" : "DELETE", "/api/entries/" + id, guarded);
    if (!changes && updated.deleted !== id) throw new Error("无法确认删除结果，请刷新核对。");
    if (!changes || changes.answer) answerDrafts.delete(id);
    if (detailId === id && !changes?.quadrant) closeDetail();
    const label = changes?.expected_status ? "已撤销" : !changes ? "已删除" : changes.quadrant ? "已移至 " + changes.quadrant :
      changes.answer ? (updated.status === "needs_info" ? "已回答，仍需补充" : "已确认 · " + updated.quadrant) :
      changes.status === "active" ? "已放回进行中" : STATUS_TEXT[updated.status];
    try {
      await refresh();
      notifyAction(label + " · " + (item?.title || "条目").slice(0, 28), false, changes && id,
        settling ? {status: item.status, expected_status: updated.status, expected_updated_at: updated.updated_at} : null);
      if (document.activeElement === document.body) {
        const next = [...document.querySelectorAll('.right [data-entry="' + id + '"]')].find(node => node.getClientRects().length);
        (next || document.querySelector("#viewSwitch .active")).focus({ preventScroll: true });
      }
    } catch {
      notifyAction((changes ? "已保存" : "已删除") + "，页面刷新失败，请重新加载。", true);
    }
  } catch (err) {
    if (err.status === 409 || err.status === 404) {
      if (confirmed && detailId === id) closeDetail();
      await refresh().catch(() => {});
      if (confirmed) return notifyAction("记录已变更或不存在，已取消删除。", true);
      return notifyAction(err.message, true, err.status === 409 ? id : null);
    }
    if (changes?.quadrant) target.value = item?.quadrant || "";
    notifyAction("操作失败：" + err.message, true);
  } finally {
    if (!changes && target.isConnected) {
      target.textContent = "确认删除";
      $("deleteCancel").disabled = false;
      $("deleteCancel").focus();
    }
    if (input) input.readOnly = false;
    target.disabled = false;
    saving.delete(id);
  }
}

document.addEventListener("change", event => {
  const target = event.target;
  if (target.dataset.act === "quadrant" && target.value) changeEntry(target, { quadrant: target.value });
});

document.addEventListener("keydown", (event) => {
  if (event.defaultPrevented || event.isComposing || event.keyCode === 229 || document.querySelector("dialog[open]")) return;
  if (event.key === "Tab" && detailId !== null) {
    // The desktop title bar is outside the inert app. Keep both Tab directions in the dialog.
    const controls = [...$("detailModal").querySelectorAll("button, input, select, textarea, summary, a[href], [tabindex]")]
      .filter(node => node.tabIndex >= 0 && !node.matches(":disabled") && node.getClientRects().length);
    const first = controls[0], last = controls[controls.length - 1];
    if (!controls.includes(event.target) || event.target === (event.shiftKey ? first : last)) {
      event.preventDefault();
      (event.shiftKey ? last : first)?.focus();
    }
    return;
  }
  if (event.ctrlKey && !event.altKey && !event.metaKey && !event.shiftKey && event.key.toLowerCase() === "f" &&
      detailId === null && $("viewSwitch").getClientRects().length &&
      !event.target.isContentEditable && !event.target.closest("input, textarea, select")) {
    event.preventDefault();
    switchView("entries");
    $("entrySearch").select();
    $("entrySearch").scrollIntoView({ block: "nearest" });
    return;
  }
  if (event.key === "Escape" && detailId !== null) {
    event.preventDefault();
    if ($("deleteCancel")) $("deleteCancel").click();
    else if ($("editCancel") && !$("detailModal").hidden) openDetail(detailId);
    else closeDetail();
    return;
  }
  if (event.key === "Escape" && event.target === $("entrySearch") && !$("clearSearch").disabled) {
    event.preventDefault();
    showResults("", "");
    return;
  }
  if (!(event.target instanceof HTMLInputElement)) return;
  if (event.key === "Enter" && event.target.dataset.answerFor) {
    event.preventDefault();
    const card = event.target.closest(".card");
    const button = card ? card.querySelector('button[data-act="answer"]') : null;
    if (button) button.click();
  }
});

feedForm.addEventListener("submit", submitFeed);

feedText.addEventListener("keydown", (event) => {
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing && event.keyCode !== 229) {
    event.preventDefault();
    feedForm.requestSubmit();
  }
});

feedText.addEventListener("input", () => {
  if (queue.length || busy) return;
  updateQueue();
  if (URL_RE.test(feedText.value.trim())) setInfo("已识别为链接，发送后会保留来源。");
  else setInfo("Enter 发送 · Shift+Enter 换行 · 支持拖入");
});

fileInput.addEventListener("change", () => {
  addFiles(fileInput.files);
  fileInput.value = "";
});

["dragenter", "dragover"].forEach((name) => {
  feedForm.addEventListener(name, (event) => {
    event.preventDefault();
    feedForm.classList.add("dragover");
  });
});
["dragleave", "drop"].forEach((name) => {
  feedForm.addEventListener(name, (event) => {
    event.preventDefault();
    feedForm.classList.remove("dragover");
  });
});
feedForm.addEventListener("drop", (event) => {
  const transfer = event.dataTransfer;
  if (!transfer) return;
  if (transfer.files.length) return addFiles(transfer.files);
  const text = transfer.getData("text/plain") || transfer.getData("text/uri-list");
  if (!text) return;
  feedText.focus();
  feedText.setRangeText(text, feedText.selectionStart, feedText.selectionEnd, "end");
  feedText.dispatchEvent(new Event("input"));
});

$("filters").addEventListener("click", (event) => {
  const target = event.target;
  if (!(target instanceof HTMLElement) || target.dataset.status === undefined) return;
  filterStatus = target.dataset.status;
  renderEntries();
});

function switchView(view) {
  for (const chip of document.querySelectorAll("#viewSwitch .chip")) {
    const active = chip.dataset.view === view;
    chip.classList.toggle("active", active);
    chip.setAttribute("aria-pressed", active);
    $(chip.dataset.view + "View").hidden = !active;
  }
  if (view === "entries") $("entrySearch").focus({ preventScroll: true });
  if ($("viewSwitch").getBoundingClientRect().top < 0) $("viewSwitch").scrollIntoView({ block: "start" });
}

function showResults(status, q) {
  filterStatus = status;
  $("filterQuad").value = q;
  $("entrySearch").value = "";
  renderEntries();
  switchView("entries");
}

$("petAsk").onclick = () => {
  if (document.body.dataset.desktop === "quick") $("desktopFull").click();
  switchView("board");
  const answer = $("questionsList").querySelector("input");
  answer?.focus({preventScroll: true});
  answer?.scrollIntoView({block: "nearest"});
};

$("showQuestions").onclick = () => showResults("needs_info", "");
$("entrySearch").oninput = renderEntries;
$("filterQuad").onchange = renderEntries;
$("clearSearch").onclick = () => showResults("", "");
$("viewSwitch").addEventListener("click", event => {
  if (event.target.dataset.view) switchView(event.target.dataset.view);
});

$("calPrev").addEventListener("click", () => shiftMonth(-1));
$("calNext").addEventListener("click", () => shiftMonth(1));
$("calToday").addEventListener("click", () => {
  calMonth = null;
  selectedDay = null;
  refresh();
});
$("detailClose").addEventListener("click", closeDetail);

/* ---------- 语音输入 ---------- */

const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
if (SpeechRecognition) {
  const recognition = new SpeechRecognition();
  recognition.lang = "zh-CN";
  recognition.interimResults = false;
  recognition.continuous = false;
  let listening = false;

  recognition.onresult = (event) => {
    const last = event.results[event.results.length - 1];
    const spoken = last && last[0] ? last[0].transcript : "";
    if (spoken) {
      feedText.value = (feedText.value ? feedText.value + " " : "") + spoken;
      PetWhen.preview();
    }
  };
  recognition.onerror = (event) => setInfo("语音输入出错：" + event.error, true);
  recognition.onend = () => {
    listening = false;
    voiceBtn.classList.remove("recording");
    voiceBtn.textContent = "语音输入";
  };

  voiceBtn.hidden = false;
  voiceBtn.addEventListener("click", () => {
    if (listening) {
      recognition.stop();
      return;
    }
    try {
      recognition.start();
      listening = true;
      voiceBtn.classList.add("recording");
      voiceBtn.textContent = "正在听…点我停止";
    } catch (err) {
      setInfo("语音输入启动失败：" + err.message, true);
    }
  });
}

async function dataCall(action, body) {
  const response = await fetch("/api/data/" + action, {
    method: "POST", headers: {"X-Pet-Data": "1"}, body, keepalive: action === "clock",
  });
  const result = await response.json();
  if (!response.ok) throw Error(result.detail);
  return result;
}

initPomodoro();
window.loadClock().catch(() => {});
refresh();

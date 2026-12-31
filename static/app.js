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
  feedInfo.textContent = text;
  feedInfo.classList.toggle("warn", !!warn);
}

function fmtSize(bytes) {
  if (bytes < 1024) return bytes + " B";
  if (bytes < 1024 * 1024) return (bytes / 1024).toFixed(1) + " KB";
  return (bytes / 1024 / 1024).toFixed(2) + " MB";
}

function fmtDue(value) {
  if (!value) return "";
  return value.replace("T", " ").slice(0, 16);
}

function isPending(item) {
  return PENDING_STATUS.indexOf(item.status) !== -1;
}

async function request(method, url, body) {
  const options = { method, headers: { "Content-Type": "application/json" } };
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
    throw new Error(detail);
  }
  return resp.json();
}

/* ---------- 喂食 ---------- */

function updateQueue() {
  const count = state => queue.filter(row => row.state === state).length;
  const waiting = count("ready") + count("reading");
  $("fileQueue").hidden = !queue.length;
  $("clearSaved").hidden = !count("saved");
  $("clearSaved").disabled = fileInput.disabled = busy;
  $("queueCount").textContent = "待喂 " + waiting + " · 已保存 " + count("saved") + " · 失败 " + count("failed");
  submitButton.disabled = busy || !!count("reading") || (!!queue.length && !waiting);
  submitButton.textContent = busy ? "喂食中…" : waiting ? "喂文件 (" + waiting + ")" : "喂给它";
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
  const body = URL_RE.test(text) ? { text, source_type: "link", source_ref: text } : { text, source_type: "text" };
  busy = true;
  updateQueue();
  try {
    const item = await request("POST", "/api/entries", body);
    if (feedText.value.trim() === text) feedText.value = "";
    if (item.engine === "rules" && item.reason?.includes("已回退规则引擎")) {
      setInfo("模型调用失败，已用本地规则保存。可在模型设置中测试连接。", true);
    } else setInfo(item.status === "needs_info" ? "我有件事没搞懂，右侧等你回答。" : "吃到了：" + (item.quadrant || "") + " " + (item.title || ""));
    await refreshAfterFeed();
  } catch (err) {
    setInfo("喂不进去：" + err.message, true);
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

function renderCard(item) {
  const card = el("article", "card");
  const tags = el("div", "tags");
  if (item.quadrant) tags.appendChild(el("span", "tag " + item.quadrant, item.quadrant + " " + LABELS[item.quadrant]));
  if (item.kind) tags.appendChild(el("span", "tag", item.kind));
  tags.appendChild(el("span", "tag status-" + item.status, STATUS_TEXT[item.status] || item.status));
  tags.appendChild(el("span", item.manual_override ? "tag manual" : "tag", item.manual_override ? "人工调整" : item.engine === "llm" ? "LLM 判定" : "规则判定"));
  card.appendChild(tags);

  card.appendChild(el("h3", "card-title", item.title));
  if (item.reason) card.appendChild(line("理由", item.reason));
  if (item.next_action) card.appendChild(line("下一步", item.next_action));
  if (item.due_at) card.appendChild(line("时间点", fmtDue(item.due_at)));
  if (item.source_ref) card.appendChild(line("来源", item.source_ref + (item.attachment ? " · " + item.attachment : "")));
  if (item.answer) card.appendChild(line("你的回答", item.answer));

  if (item.status === "needs_info" && item.question) {
    card.appendChild(el("div", "card-question", "我想问：" + item.question));
    const row = el("div", "answer-row");
    const input = el("input");
    input.type = "text";
    input.placeholder = "回答我一句，我就重新判断";
    input.dataset.answerFor = item.id;
    const send = el("button", "btn primary", "回答");
    send.type = "button";
    send.dataset.act = "answer";
    send.dataset.id = item.id;
    row.appendChild(input);
    row.appendChild(send);
    card.appendChild(row);
  }

  card.appendChild(renderActions(item));
  return card;
}

function fill(container, items, emptyText) {
  container.textContent = "";
  if (!items.length) {
    container.appendChild(el("div", "empty", emptyText));
    return;
  }
  items.forEach((item) => container.appendChild(renderCard(item)));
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
      return;
    }
    const seconds = Math.ceil(ms / 1000);
    const pad = (n) => String(n).padStart(2, "0");
    $("countdown").textContent = pad(Math.floor(seconds / 60)) + ":" + pad(seconds % 60);
    $("clockFill").style.width = (1 - ms / total) * 100 + "%";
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
  return calendarItems().find((item) => item.id === id) || null;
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
    const row = el("div", "ov-row");
    row.appendChild(el("b", null, label + "："));
    const holiday = holidays.get(section.date);
    const text = holiday ? holidayLabel(holiday) + " · " + (section.count ? section.text : "无个人安排") : section.text;
    row.appendChild(el("span", section.count || holiday ? "ov-text" : "ov-text none", text));
    box.appendChild(row);
  });
}

function renderChip(item, overdue) {
  const chip = el("button", "cal-chip " + (item.quadrant || "none"));
  chip.type = "button";
  chip.dataset.entry = item.id;
  if (!isPending(item)) chip.classList.add("settled");
  if (overdue) chip.classList.add("overdue");
  chip.appendChild(el("span", "chip-kind", item.kind || "未定"));
  chip.appendChild(el("span", "chip-title", item.title || "（未命名）"));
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
    const overdue = key < data.today && items.some(isPending);
    if (overdue) cell.classList.add("overdue");
    const num = el("div", "cal-num", String(day));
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
    items.forEach((item) => chips.appendChild(renderChip(item, overdue && isPending(item))));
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
  const overdue = selectedDay < calData.today;
  items.forEach((item) => {
    const row = el("button", "cal-row " + (item.quadrant || "none"));
    row.type = "button";
    row.dataset.entry = item.id;
    if (!isPending(item)) row.classList.add("settled");
    if (overdue && isPending(item)) row.classList.add("overdue");

    const tags = el("div", "tags");
    if (item.quadrant) tags.appendChild(el("span", "tag " + item.quadrant, item.quadrant));
    if (item.kind) tags.appendChild(el("span", "tag", item.kind));
    tags.appendChild(el("span", "tag status-" + item.status, STATUS_TEXT[item.status] || item.status));
    row.appendChild(tags);
    row.appendChild(el("div", "cal-row-title", item.title || "（未命名）"));
    row.appendChild(el("div", "cal-row-due", fmtDue(item.due_at)));
    list.appendChild(row);
  });
}

function openDetail(id) {
  const item = findItem(id);
  if (!item) return;
  detailId = id;
  const body = $("detailBody");
  body.textContent = "";
  body.appendChild(renderCard(item));
  $("detailModal").hidden = false;
}

function closeDetail() {
  detailId = null;
  $("detailModal").hidden = true;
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
  const query = filterStatus ? "?status=" + encodeURIComponent(filterStatus) : "";
  const calQuery = calMonth ? "?month=" + encodeURIComponent(calMonth) : "";
  const [board, list, cal] = await Promise.all([
    request("GET", "/api/board"),
    request("GET", "/api/entries" + query),
    request("GET", "/api/calendar" + calQuery),
  ]);
  updatePet(board);

  const boardEl = $("board");
  boardEl.textContent = "";
  QUADRANTS.forEach((q) => {
    const box = el("div", "quad");
    box.dataset.q = q;
    const head = el("div", "quad-head");
    head.appendChild(el("span", "quad-name", q + " " + LABELS[q]));
    head.appendChild(el("span", "quad-action", ACTIONS[q]));
    head.appendChild(el("span", "quad-count", board.counts[q] + " 条"));
    box.appendChild(head);
    const cards = el("div", "cards");
    fill(cards, board.quadrants[q], "这里空着。");
    box.appendChild(cards);
    boardEl.appendChild(box);
  });

  $("questionsPanel").hidden = board.questions.length === 0;
  $("questionsCount").textContent = board.questions.length;
  fill($("questionsList"), board.questions, "");
  fill($("entryList"), list.items, "还没有条目，喂我一点东西试试。");

  renderCalendar(cal);
  if (detailId !== null) {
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
    return;
  }

  if (target === $("detailModal")) {
    closeDetail();
    return;
  }

  const act = target.dataset.act;
  if (!act) return;
  const id = target.dataset.id;

  try {
    if (act === "answer") {
      const card = target.closest(".card");
      const input = card ? card.querySelector("input[data-answer-for]") : null;
      const answer = input ? input.value.trim() : "";
      if (!answer) return;
      await request("PATCH", "/api/entries/" + id, { answer: answer });
    } else if (act === "done" || act === "archived" || act === "active") {
      await request("PATCH", "/api/entries/" + id, { status: act });
    } else if (act === "delete") {
      await request("DELETE", "/api/entries/" + id);
    } else {
      return;
    }
    await refresh();
  } catch (err) {
    setInfo("操作失败：" + err.message, true);
  }
});

document.addEventListener("change", async (event) => {
  const target = event.target;
  if (!(target instanceof HTMLSelectElement)) return;
  if (target.dataset.act !== "quadrant" || !target.value) return;
  try {
    await request("PATCH", "/api/entries/" + target.dataset.id, { quadrant: target.value });
    await refresh();
  } catch (err) {
    setInfo("改象限失败：" + err.message, true);
  }
});

document.addEventListener("keydown", (event) => {
  if (event.key === "Escape" && detailId !== null) {
    closeDetail();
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
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
    event.preventDefault();
    feedForm.requestSubmit();
  }
});

feedText.addEventListener("input", () => {
  if (queue.length || busy) return;
  if (URL_RE.test(feedText.value.trim())) setInfo("看着是个链接，喂进去会按链接处理。");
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
  const files = event.dataTransfer ? event.dataTransfer.files : null;
  if (files) addFiles(files);
});

$("filters").addEventListener("click", (event) => {
  const target = event.target;
  if (!(target instanceof HTMLElement) || target.dataset.status === undefined) return;
  filterStatus = target.dataset.status;
  document.querySelectorAll("#filters .chip").forEach((chip) => chip.classList.toggle("active", chip === target));
  refresh();
});

$("viewSwitch").addEventListener("click", (event) => {
  const target = event.target;
  if (!(target instanceof HTMLElement) || target.dataset.view === undefined) return;
  document.querySelectorAll("#viewSwitch .chip").forEach((chip) => chip.classList.toggle("active", chip === target));
  $("boardView").hidden = target.dataset.view !== "board";
  $("calendarView").hidden = target.dataset.view !== "calendar";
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
    if (spoken) feedText.value = (feedText.value ? feedText.value + " " : "") + spoken;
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

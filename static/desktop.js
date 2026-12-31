(function () {
  if (new URLSearchParams(location.search).get("desktop") !== "1") return;
  document.body.classList.add("desktop-mode");
  const controls = document.getElementById("desktopControls");
  const pet = document.getElementById("petWrap");
  const back = document.getElementById("desktopExpand");
  const full = document.getElementById("desktopFull");
  // pywebview delegates mousedown to the body without filtering buttons.
  const title = document.getElementById("desktopTitle");
  title.addEventListener("mousedown", event => {
    if (event.button !== 0) event.stopPropagation();
  });
  title.addEventListener("pointerdown", event => {
    if (event.button === 0) title.setPointerCapture(event.pointerId);
  });

  const sizes = { pet: [106, 128], quick: [372, 428], full: [1120, 820] };
  let mode = "pet";
  let pending = Promise.resolve();

  function display(next) {
    if (next === "pet" && !document.getElementById("detailModal").hidden) {
      document.getElementById("detailClose").click();
    }
    mode = next;
    document.body.dataset.desktop = mode;
    controls.hidden = mode === "pet";
    full.hidden = mode === "full";
    back.textContent = mode === "full" ? "返回桌宠" : "收起";
    window.scrollTo(0, 0);
    if (mode === "quick") document.getElementById("feedText").focus({ preventScroll: true });
    if (mode === "full") document.querySelector("#viewSwitch .active").focus({ preventScroll: true });
    const size = sizes[next];
    pending = pending.catch(console.error).then(() => window.pywebview?.api.resize(...size));
    return pending;
  }

  document.body.dataset.desktop = mode;
  back.onclick = () => display("pet");
  full.onclick = () => display("full");
  document.getElementById("desktopHide").onclick = async () => {
    await display("pet");
    await window.pywebview?.api.hide();
  };
  document.getElementById("desktopExit").onclick = () => window.pywebview?.api.exit();
  window.addEventListener("keydown", event => {
    if (event.defaultPrevented || event.isComposing || event.keyCode === 229) return;
    if (event.key === "Escape" && mode !== "pet" && !document.querySelector("dialog[open]")) display("pet");
  });

  window.addEventListener("pet-open", () => display("quick"));
  window.addEventListener("update-open", () => display("full"));
  window.addEventListener("update-hide", () => display("pet"));
  function syncPose() {
    window.pywebview?.api?.pose?.(pet.dataset.state);
  }
  window.addEventListener("pywebviewready", syncPose);
  new MutationObserver(syncPose).observe(pet, { attributes: true, attributeFilter: ["data-state"] });

  pet.title = "单击打开喂食和番茄钟，拖动移动";
  pet.classList.add("pywebview-drag-region");
  pet.addEventListener("dragstart", event => event.preventDefault());
  let start;
  pet.onpointerdown = event => {
    start = [event.screenX, event.screenY];
    pet.setPointerCapture(event.pointerId);
  };
  pet.onpointermove = event => {
    if (start && Math.hypot(event.screenX - start[0], event.screenY - start[1]) > 4) start = null;
  };
  pet.onpointercancel = () => { start = null; };
  pet.onpointerup = () => {
    if (start) display("quick");
    else display("pet"); // Clamp the final drag position to this monitor's work area.
    start = null;
  };
  pet.oncontextmenu = event => event.preventDefault();
  let lastCountdown = "";
  setInterval(() => {
    const value = document.getElementById("countdown");
    if (lastCountdown && value && value.textContent === "00:00") {
      try { if (window.pywebview && pywebview.api && pywebview.api.notify) pywebview.api.notify("番茄钟到点"); } catch (_) {}
      try { new AudioContext().resume(); } catch (_) {}
    }
    if (value) lastCountdown = value.textContent;
  }, 1000);
})();

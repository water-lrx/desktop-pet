(function () {
  if (new URLSearchParams(location.search).get("desktop") !== "1") return;
  document.body.classList.add("desktop-mode");
  const controls = document.getElementById("desktopControls");
  controls.hidden = false;
  const expand = document.getElementById("desktopExpand");
  expand.onclick = () => {
    const expanded = !document.body.classList.contains("expanded");
    document.body.classList.toggle("expanded", expanded);
    expand.textContent = expanded ? "收起" : "展开";
    if (window.pywebview && pywebview.api && pywebview.api.resize) {
      pywebview.api.resize(expanded ? 1120 : 300, expanded ? 840 : 360);
    }
  };
  document.getElementById("desktopFull").onclick = () => {
    if (window.pywebview && pywebview.api && pywebview.api.open_full) pywebview.api.open_full();
    else window.open("/", "_blank");
  };
  document.getElementById("desktopHide").onclick = () => {
    if (window.pywebview && pywebview.api && pywebview.api.hide) pywebview.api.hide();
    else document.body.style.visibility = "hidden";
  };
  document.getElementById("desktopExit").onclick = () => {
    if (window.pywebview && pywebview.api && pywebview.api.exit) pywebview.api.exit();
    else window.close();
  };
  // Use one native drag handler, confined to the pet so inputs stay selectable.
  const pet = document.getElementById("petWrap");
  pet.classList.add("pywebview-drag-region");
  pet.addEventListener("dragstart", event => event.preventDefault());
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

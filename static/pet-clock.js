(() => {
  if (new URLSearchParams(location.search).get("desktop") !== "1") return;

  // The page clock owns timekeeping. Keep just the latest tick if the UI
  // thread is busy or the restored clock renders before pywebview is ready.
  let latest, sent, busy = false;
  async function flush() {
    const api = window.pywebview?.api;
    if (!api?.pet_clock || busy || latest === sent) return;
    busy = true;
    try {
      while (latest !== sent) {
        const tick = latest;
        await api.pet_clock(...tick);
        sent = tick;
      }
    } catch (error) {
      console.warn(error);
    } finally {
      busy = false;
    }
  }
  window.syncPetClock = (phase, status, seconds, fraction) => {
    if (!latest && status !== "running" && status !== "paused") return;
    latest = [phase, status, seconds, fraction];
    flush();
  };
  window.addEventListener("pywebviewready", flush);
})();

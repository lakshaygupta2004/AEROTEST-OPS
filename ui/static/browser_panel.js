(() => {
  const panel = document.querySelector("#live-browser-panel");
  if (!panel) return;

  const runMatch = window.location.pathname.match(/^\/run\/([^/]+)\/execution/);
  if (!runMatch) return;

  const runId = runMatch[1];
  const statusElement = document.querySelector("#browser-status");
  const stepElement = document.querySelector("#browser-step");
  const urlElement = document.querySelector("#browser-url");
  const updatedElement = document.querySelector("#browser-updated");
  const terminalElement = document.querySelector("#browser-terminal code");
  const screenshotElement = document.querySelector("#browser-screenshot");
  let lastScreenshotKey = "";

  async function refresh() {
    try {
      const response = await fetch(`/run/${encodeURIComponent(runId)}/browser/status`, {
        headers: { "Accept": "application/json" },
        cache: "no-store",
      });
      if (!response.ok) throw new Error(`Status unavailable (${response.status})`);
      const data = await response.json();
      statusElement.textContent = data.execution_status;
      stepElement.textContent = data.step;
      urlElement.textContent = data.current_url || "Not recorded";
      updatedElement.textContent = data.updated_at || "Not recorded";
      terminalElement.textContent = data.terminal || "Waiting for execution metadata.";

      if (data.screenshot_key && data.screenshot_key !== lastScreenshotKey) {
        lastScreenshotKey = data.screenshot_key;
        screenshotElement.hidden = false;
        screenshotElement.src = `/run/${encodeURIComponent(runId)}/browser/screenshot?${Date.now()}`;
      }
    } catch (error) {
      statusElement.textContent = "STATUS_UNAVAILABLE";
      stepElement.textContent = error instanceof Error ? error.message : "Status unavailable";
    }
  }

  refresh();
  window.setInterval(refresh, 2000);
})();

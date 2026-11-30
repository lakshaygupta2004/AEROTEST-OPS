(() => {
  const indicator = document.getElementById("model-status");
  if (!indicator) return;

  const refresh = async () => {
    try {
      const response = await fetch("/api/model-status", {
        headers: { Accept: "application/json" },
      });
      if (!response.ok) throw new Error("Status request failed.");
      const result = await response.json();
      const status = ["reachable", "configured", "unavailable", "not_configured"].includes(
        result.status,
      )
        ? result.status
        : "error";
      indicator.className = `model-status model-status-${status}`;
      indicator.textContent = result.message || "AI status is unavailable.";
      indicator.title = result.message || "AI status is unavailable.";
    } catch {
      indicator.className = "model-status model-status-error";
      indicator.textContent = "AI status unavailable";
      indicator.title = "Could not check the AI endpoint status.";
    }
  };

  refresh();
  window.setInterval(refresh, 30000);
})();

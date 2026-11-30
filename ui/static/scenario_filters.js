(() => {
  const table = document.getElementById("scenario-table");
  if (!table) return;

  const rows = [...table.querySelectorAll("tbody tr")];
  const buttons = [...document.querySelectorAll(".scenario-filter")];
  for (const button of buttons) {
    button.addEventListener("click", () => {
      const selectedKind = button.dataset.kind;
      for (const row of rows) {
        row.hidden = selectedKind !== "all" && row.dataset.scenarioKind !== selectedKind;
      }
      for (const item of buttons) {
        item.classList.toggle("is-active", item === button);
        item.setAttribute("aria-pressed", item === button ? "true" : "false");
      }
    });
  }
})();

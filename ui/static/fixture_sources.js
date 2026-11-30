(() => {
  const sourceSelect = document.querySelector('select[name="upstream_fixture_run_id"]');
  const sourceHelp = document.getElementById("fixture-source-help");
  if (!sourceSelect || !sourceHelp) return;

  const selectedRun = sourceSelect.dataset.selectedRun || sourceSelect.value;

  fetch("/api/runs/agent3-sources", { headers: { Accept: "application/json" } })
    .then(async (response) => {
      const payload = await response.json();
      if (!response.ok) {
        throw new Error(payload.error || "Validated source-run lookup is unavailable.");
      }
      if (!Array.isArray(payload.sources)) {
        throw new Error("The server returned an invalid source-run list.");
      }
      const placeholder = sourceSelect.options[0];
      sourceSelect.replaceChildren(placeholder);
      for (const source of payload.sources) {
        if (
          !source ||
          typeof source.run_id !== "string" ||
          typeof source.story_id !== "string"
        ) {
          continue;
        }
        const option = document.createElement("option");
        option.value = source.run_id;
        option.textContent = `${source.run_id} · ${source.story_id} · ${source.case_count} case(s), ${source.eligible_count} Agent 4 candidate(s)`;
        sourceSelect.append(option);
      }
      sourceSelect.value = selectedRun;
      sourceHelp.textContent =
        "Only persisted Agent 1–3 bundles that pass integrity checks are listed.";
    })
    .catch((error) => {
      sourceHelp.textContent = `Validated source runs unavailable: ${error.message}`;
    });
})();

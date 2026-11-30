(() => {
  const projectSelect = document.querySelector('select[name="project_key"]');
  const sourceModeSelect = document.querySelector('select[name="source_mode"]');
  const projectHelp = document.getElementById("jira-project-help");
  const syncProjectRequirement = () => {
    if (projectSelect && sourceModeSelect) {
      projectSelect.required = sourceModeSelect.value === "jira";
    }
  };
  if (sourceModeSelect) {
    sourceModeSelect.addEventListener("change", syncProjectRequirement);
    syncProjectRequirement();
  }
  if (!projectSelect || !projectHelp) return;

  const selectedKey = projectSelect.dataset.selectedKey || projectSelect.value;

  fetch("/api/jira/projects", { headers: { Accept: "application/json" } })
    .then(async (response) => {
      const payload = await response.json();
      if (!response.ok) {
        throw new Error(payload.error || "Jira project lookup is unavailable.");
      }
      if (!Array.isArray(payload.projects)) {
        throw new Error("Jira returned an invalid project list.");
      }
      const placeholder = projectSelect.options[0];
      projectSelect.replaceChildren(placeholder);
      for (const project of payload.projects) {
        if (
          !project ||
          typeof project.key !== "string" ||
          typeof project.name !== "string"
        ) {
          continue;
        }
        const option = document.createElement("option");
        option.value = project.key;
        option.textContent = `${project.name} (${project.key})`;
        projectSelect.append(option);
      }
      if (selectedKey && !payload.projects.some((project) => project?.key === selectedKey)) {
        const option = document.createElement("option");
        option.value = selectedKey;
        option.textContent = selectedKey;
        projectSelect.append(option);
      }
      projectSelect.value = selectedKey;
      projectHelp.textContent = "Projects loaded from Jira using your read-only account.";
    })
    .catch((error) => {
      projectHelp.textContent = `Jira project list unavailable: ${error.message}`;
    });
})();

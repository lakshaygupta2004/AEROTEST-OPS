(() => {
  const messages = {
    fetch_jira: "Fetching Jira issue details in read-only mode…",
    preview_fixture: "Validating saved artifacts and preparing the dependency plan…",
    run_fixture: "Preparing downstream agents and the selected test suite…",
    run: "Starting the analysis run. This page will update when processing finishes…",
  };

  document.addEventListener("submit", (event) => {
    const form = event.target;
    if (!(form instanceof HTMLFormElement) || form.method.toLowerCase() !== "post") return;

    if (form.dataset.busy === "true") {
      event.preventDefault();
      return;
    }

    form.dataset.busy = "true";
    form.setAttribute("aria-busy", "true");

    const submitter = event.submitter;
    const action = submitter instanceof HTMLButtonElement
      ? submitter.value
      : "";
    const message = document.createElement("p");
    message.className = "form-progress";
    message.setAttribute("role", "status");
    message.setAttribute("aria-live", "polite");
    message.textContent = messages[action] || "Working on this request…";

    const actionRow = submitter?.closest(".form-actions");
    if (actionRow) {
      actionRow.after(message);
    } else {
      form.append(message);
    }
  });
})();

"use strict";

const runFilter = document.querySelector("#run-filter");
if (runFilter) {
  runFilter.addEventListener("input", () => {
    const query = runFilter.value.trim().toLowerCase();
    document.querySelectorAll("#runs-table tbody tr").forEach((row) => {
      row.hidden = !row.textContent.toLowerCase().includes(query);
    });
  });
}

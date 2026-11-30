(() => {
  const filter = document.getElementById("run-filter");
  const rows = document.querySelectorAll("#runs-table tbody tr");

  if (!filter || !rows.length) return;

  filter.addEventListener("input", () => {
    const query = filter.value.trim().toLocaleLowerCase();
    rows.forEach((row) => {
      row.hidden = !row.textContent.toLocaleLowerCase().includes(query);
    });
  });
})();

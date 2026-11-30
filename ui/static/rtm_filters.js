(() => {
  const form = document.querySelector(".filter-bar");
  if (!form) return;

  form.addEventListener("change", (event) => {
    if (event.target instanceof HTMLSelectElement) {
      form.requestSubmit();
    }
  });
})();

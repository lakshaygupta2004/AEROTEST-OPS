(() => {
  const skipLink = document.querySelector(".skip-link");
  const mainContent = document.getElementById("main-content");
  const sidebar = document.getElementById("workspace-sidebar");
  const toggle = document.querySelector(".menu-toggle");
  const backdrop = document.querySelector(".sidebar-backdrop");

  if (skipLink && mainContent) {
    skipLink.addEventListener("click", () => {
      window.setTimeout(() => mainContent.focus(), 0);
    });
  }

  if (!sidebar || !toggle || !backdrop) return;

  const setOpen = (open) => {
    sidebar.classList.toggle("is-open", open);
    backdrop.classList.toggle("is-visible", open);
    document.body.classList.toggle("navigation-open", open);
    toggle.setAttribute("aria-expanded", String(open));
    toggle.querySelector(".sr-only").textContent = open
      ? "Close navigation"
      : "Open navigation";
  };

  toggle.addEventListener("click", () => {
    setOpen(toggle.getAttribute("aria-expanded") !== "true");
  });
  backdrop.addEventListener("click", () => setOpen(false));
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && toggle.getAttribute("aria-expanded") === "true") {
      setOpen(false);
      toggle.focus();
    }
  });
  sidebar.querySelectorAll("a").forEach((link) => {
    link.addEventListener("click", () => setOpen(false));
  });
})();

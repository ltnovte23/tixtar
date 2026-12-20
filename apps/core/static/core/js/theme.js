(() => {
  const buttons = document.querySelectorAll("[data-theme-toggle]");
  if (!buttons.length) return;
  const apply = (dark) => {
    if (dark) document.documentElement.dataset.theme = "dark";
    else delete document.documentElement.dataset.theme;
    buttons.forEach((btn) => {
      btn.setAttribute("aria-pressed", String(dark));
      btn.setAttribute("aria-label", dark ? "切換淺色模式" : "切換深色模式");
      btn.textContent = dark ? "☀️" : "🌙";
    });
  };
  apply(document.documentElement.dataset.theme === "dark");
  buttons.forEach((btn) => {
    btn.addEventListener("click", () => {
      const next = document.documentElement.dataset.theme !== "dark";
      apply(next);
      try {
        localStorage.setItem("tixtar-theme", next ? "dark" : "light");
      } catch {}
    });
  });
})();

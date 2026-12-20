(() => {
  const box = document.querySelector("#picked");
  const panel = document.querySelector('[data-panel="list-options"]');
  const selected = new Map([...box.children].map(chip => [chip.dataset.picked, chip]));
  function sync() {
    document.querySelector("#picked-count").textContent = "（" + selected.size + " 場）";
    for (const card of panel.querySelectorAll("[data-option]")) {
      const active = selected.has(card.dataset.option);
      card.setAttribute("aria-pressed", String(active));
      card.querySelector("b").textContent = active ? "✓ 已選取 · 移除" : "＋ 加入";
    }
  }
  function remove(id) {
    selected.get(id).remove();
    selected.delete(id);
    sync();
  }
  box.addEventListener("click", event => {
    const chip = event.target.closest("[data-picked]");
    if (!chip) return;
    const next = chip.nextElementSibling || chip.previousElementSibling;
    remove(chip.dataset.picked);
    (next || document.querySelector("#list-options-search input")).focus();
  });
  panel.addEventListener("click", event => {
    const card = event.target.closest("[data-option]");
    if (!card) return;
    const id = card.dataset.option;
    if (selected.has(id)) return remove(id);
    const chip = document.createElement("button");
    chip.type = "button";
    chip.dataset.picked = id;
    chip.textContent = card.querySelector("strong").textContent + " · " + card.querySelector("[data-date]").textContent + " ×";
    const input = document.createElement("input");
    input.type = "hidden";
    input.name = "events";
    input.value = id;
    chip.append(input);
    box.append(chip);
    selected.set(id, chip);
    sync();
  });
  new MutationObserver(sync).observe(panel.querySelector("[data-results]"), {childList:true});
  sync();
  const query = document.querySelector("#list-options-search input");
  let timer;
  const addShow = document.querySelector("[data-add-show]");
  addShow.addEventListener("click", () => {
    window.addEventListener("focus", () => panel.dispatchEvent(new Event("refreshSearch")), {once:true});
  });
  query.addEventListener("input", () => {
    clearTimeout(timer);
    timer = setTimeout(() => panel.dispatchEvent(new Event("refreshSearch")), 300);
  });
  query.form.addEventListener("submit", () => clearTimeout(timer));
  const photo = document.querySelector("#id_cover");
  const preview = document.querySelector("#cover-preview");
  const original = preview.getAttribute("src");
  const removeCover = document.querySelector("#id_remove_cover");
  let url;
  function redraw() {
    if (url) URL.revokeObjectURL(url);
    url = photo.files.length ? URL.createObjectURL(photo.files[0]) : null;
    preview.hidden = !!removeCover?.checked || !(url || original);
    if (!preview.hidden) preview.src = url || original;
  }
  photo.addEventListener("change", () => {
    if (removeCover) removeCover.checked = false;
    redraw();
  });
  removeCover?.addEventListener("change", () => {
    if (removeCover.checked) photo.value = "";
    redraw();
  });
})();

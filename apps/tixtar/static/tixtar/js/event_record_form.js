(() => {
  const picker = document.querySelector("#record-picker");
  const form = document.querySelector("#record-form");
  const query = picker.querySelector("#record-query");
  const panel = picker.querySelector("[data-panel]");
  const results = picker.querySelector("#record-results");
  const chosen = picker.querySelector("#chosen-event");
  const field = picker.querySelector("[name=event]");
  let timer, restoring = false;
  query.value = field.dataset.title;

  function search() {
    clearTimeout(timer);
    panel.dispatchEvent(new Event("refreshSearch"));
  }
  function open() {
    if (restoring || !results.hidden) return;
    results.hidden = false;
    query.setAttribute("aria-expanded", "true");
    query.value = "";
    search();
  }
  function close(focus = false) {
    clearTimeout(timer);
    panel.dispatchEvent(new Event("cancelSearch"));
    results.hidden = true;
    query.setAttribute("aria-expanded", "false");
    query.value = field.dataset.title;
    if (focus) {
      restoring = true;
      query.focus({preventScroll:true});
      restoring = false;
    }
  }
  query.addEventListener("focus", open);
  query.addEventListener("click", open);
  query.addEventListener("input", event => {
    clearTimeout(timer);
    if (results.hidden) {
      results.hidden = false;
      query.setAttribute("aria-expanded", "true");
    }
    panel.dispatchEvent(new Event("cancelSearch"));
    panel.querySelector("[data-results]").hidden = true;
    panel.querySelector("nav").hidden = true;
    if (!event.isComposing) timer = setTimeout(search, 240);
  });
  query.form.addEventListener("submit", event => {
    event.preventDefault();
    clearTimeout(timer);
  });
  picker.addEventListener("keydown", event => {
    if (event.isComposing) return;
    if (event.key === "Escape" && !results.hidden) {
      event.preventDefault();
      close(true);
    } else if (event.key === "ArrowDown" && event.target === query) {
      event.preventDefault();
      if (results.hidden) open();
      else panel.querySelector("[data-option]")?.focus();
    }
  });
  for (const type of ["pointerdown", "focusin"]) {
    document.addEventListener(type, event => {
      if (!results.hidden && !picker.contains(event.target)) close();
    });
  }
  picker.querySelector("[data-close]").onclick = () => close(true);
  panel.addEventListener("click", event => {
    const card = event.target.closest("[data-option]");
    if (!card) return;
    field.value = card.dataset.option;
    field.dataset.title = card.querySelector("strong").textContent;
    form.elements.venue.value = card.dataset.venue;
    const date = document.getElementById("id_date");
    if (date._flatpickr) date._flatpickr.setDate(card.dataset.day || null, true, "Y-m-d");
    else date.value = card.dataset.day;
    chosen.textContent = "已選擇 " + field.dataset.title;
    close(true);
  });
  form.addEventListener("submit", event => {
    if (field.value || !field.hasAttribute("data-required")) return;
    event.preventDefault();
    chosen.textContent = "請先選擇活動，找不到時請按「＋ 新增演出活動」。";
    query.focus();
    open();
  });
})();

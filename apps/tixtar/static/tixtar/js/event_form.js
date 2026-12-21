for (const box of document.querySelectorAll("[data-picker]")) {
  const find = selector => box.querySelector(selector);
  const input = find("input"), status = find("[data-panel-body] [role=status]"), options = find("[data-options]");
  const retry = find("[data-retry]"), login = find("a"), nav = find("nav");
  const [prev, next] = nav.querySelectorAll("button");
  const panel = find("[data-panel-body]");
  const notice = find("[data-notice]"), add = find("[data-new]");
  const feedback = find("[data-feedback]");
  const more = find("[data-more]");
  const addLabel = add?.textContent;
  input.autocomplete = "off";
  let returning = false;
  function close() {
    reset();
    panel.hidden = true;
    input.setAttribute("aria-expanded", "false");
  }
  function choose(name) {
    const values = input.value.split("、").slice(0,-1).map(v=>v.trim()).filter(Boolean);
    const selected = more ? [...new Set([...values,name])].join("、") : name;
    if (selected.length > input.maxLength) {
      status.textContent = "超出欄位字數限制，請減少名稱。";
      return;
    }
    input.value = selected;
    returnFocus();
    if (!add) feedback.textContent = "已選用「" + selected + "」。";
  }
  let current, delay;
  function reset() {
    clearTimeout(delay);
    current?.abort();
    current = null;
    if (add) {
      notice.hidden = add.hidden = add.disabled = true;
      add.textContent = addLabel;
    }
    retry.hidden = login.hidden = nav.hidden = true;
    options.replaceChildren();
    status.textContent = "";
  }
  async function load(page) {
    reset();
    const query = (more ? input.value.split("、").pop() : input.value).trim();
    const url = new URL(box.dataset.picker, location.origin);
    url.searchParams.set("q", query);
    url.searchParams.set("page", page);
    const controller = current = new AbortController();
    const timer = setTimeout(() => controller.abort(), 9000);
    status.textContent = "搜尋中…";
    try {
      const response = await fetch(url, {signal: controller.signal});
      if (controller !== current) return;
      if (response.status === 401) {
        status.textContent = "登入已失效。";
        login.hidden = false;
        return;
      }
      if (!response.ok) throw new Error();
      const data = await response.json();
      if (controller !== current) return;
      const empty = query ? "找不到符合的名稱。" : "目前沒有可選的資料。";
      const guidance = add ? " 可輸入名稱後按＋新增。" : " 可直接填寫。";
      status.textContent = data.names.length ? "共 " + data.total + " 筆 · 第 " + data.page + " / " + data.pages + " 頁，點選名稱帶入" : empty + guidance;
      if (add && query && !data.exact) {
        notice.hidden = add.hidden = add.disabled = false;
        add.textContent = "＋ 新增「" + query + "」";
        add.onclick = () => register(query);
      }
      for (const name of data.names) {
        const button = document.createElement("button");
        button.type = "button";
        button.textContent = name;
        if (box.dataset.picker.includes("/artist/")) {
          const avatar = document.createElement("span");
          avatar.className = "artist-avatar";
          avatar.setAttribute("aria-hidden", "true");
          avatar.textContent = Array.from(name)[0] || "";
          if (data.portraits && Object.hasOwn(data.portraits, name)) {
            const image = new Image();
            image.alt = "";
            image.referrerPolicy = "no-referrer";
            image.src = data.portraits[name];
            avatar.append(image);
          }
          button.prepend(avatar);
        }
        button.onclick = () => choose(name);
        options.append(button);
      }
      nav.hidden = data.pages <= 1;
      prev.disabled = data.page === 1;
      next.disabled = data.page === data.pages;
      prev.onclick = () => load(data.page - 1);
      next.onclick = () => load(data.page + 1);
    } catch {
      if (controller !== current) return;
      status.textContent = controller.signal.aborted ? "搜尋逾時。" : "無法搜尋，仍可直接輸入。";
      retry.hidden = false;
      retry.onclick = () => load(page);
    } finally { clearTimeout(timer); }
  }
  async function register(name) {
    reset();
    const controller = current = new AbortController();
    const timer = setTimeout(() => controller.abort(), 12000);
    status.textContent = "正在加入共用資料庫…";
    try {
      const response = await fetch(box.dataset.picker, {
        method: "POST",
        body: new URLSearchParams({name, csrfmiddlewaretoken: input.form.elements.csrfmiddlewaretoken.value}),
        signal: controller.signal
      });
      if (current !== controller) return;
      if (response.status === 401 || response.status === 403) {
        login.hidden = false;
        status.textContent = "登入或表單已失效，請重新登入。";
        return;
      }
      const data = await response.json();
      if (current !== controller) return;
      if (response.status === 400) {
        status.textContent = data.error;
        return;
      }
      if (!response.ok || !data.name) throw new Error();
      choose(data.name);
      feedback.textContent = response.status === 201 ? "已新增至共用資料庫並選用。" : "名稱已存在，已自動選用。";
    } catch {
      if (current !== controller) return;
      status.textContent = "無法確認新增結果，請重新搜尋後再試。";
      retry.hidden = false;
      retry.onclick = () => load(1);
    } finally { clearTimeout(timer); }
  }
  function returnFocus() {
    returning = true;
    input.focus({preventScroll: true});
    returning = false;
    close();
  }
  function expand() {
    panel.hidden = false;
    input.setAttribute("aria-expanded", "true");
    feedback.textContent = "";
  }
  function browse() {
    if (returning || !panel.hidden) return;
    expand();
    load(1);
  }
  if (more) more.onclick = () => {
    if (input.value.trim() && !input.value.endsWith("、")) input.value += "、";
    close();
    input.focus();
    browse();
  };
  input.addEventListener("focus", browse);
  input.addEventListener("click", browse);
  find("[data-close]").onclick = returnFocus;
  input.oninput = event => {
    expand();
    reset();
    if (!event.isComposing) delay = setTimeout(() => load(1), 220);
  };
  input.oncompositionend = () => {
    clearTimeout(delay);
    delay = setTimeout(() => load(1), 220);
  };
  box.onkeydown = event => {
    if (event.isComposing) return;
    if (event.key === "Escape" && !panel.hidden) {
      event.preventDefault();
      returnFocus();
    }
    if (event.target !== input) return;
    if (event.key === "Enter" || event.key === "ArrowDown") {
      event.preventDefault();
      if (panel.hidden) browse();
      else if (event.key === "Enter") load(1);
      else (options.querySelector("button") || (add && !add.hidden && add))?.focus();
    }
  };
  document.addEventListener("focusin", event => {
    if (!box.contains(event.target)) close();
  });
  document.addEventListener("pointerdown", event => { if (!box.contains(event.target)) close(); });
}

const upload = document.querySelector("#id_poster");
const preview = document.querySelector("#preview"), clearPoster = document.querySelector("#clear-poster");
if (upload && preview && clearPoster) {
  let source;
  upload.onchange = () => {
    if (source) URL.revokeObjectURL(source);
    const file = upload.files[0];
    const invalid = file && file.size > 5242880;
    upload.setCustomValidity(invalid ? "海報不可超過 5 MB" : "");
    preview.hidden = !file || invalid;
    clearPoster.hidden = !file;
    if (!preview.hidden) preview.src = source = URL.createObjectURL(file);
    else preview.removeAttribute("src");
    const posterStatus = document.querySelector("#poster-status");
    if (posterStatus) posterStatus.textContent = invalid ? "檔案超過 5 MB，請重新選擇。" : "JPG、PNG 或 WebP，最多 5 MB、1600 萬像素。";
  };
  clearPoster.onclick = () => { upload.value = ""; upload.onchange(); upload.focus(); };
}
const seatingUpload = document.querySelector("#id_seating");
if (seatingUpload) {
  seatingUpload.addEventListener("change", () => {
    const file = seatingUpload.files[0];
    const invalid = file && file.size > 5242880;
    seatingUpload.setCustomValidity(invalid ? "座位圖不可超過 5 MB" : "");
  });
}

(() => {
  const modal = document.querySelector("#group-editor");
  if (!modal) return;
  const form = modal.querySelector("form");
  const feedback = form.querySelector("[role=alert]");
  const submit = form.querySelector("[type=submit]");
  document.querySelector("#new-group").onclick = () => modal.showModal();
  form.querySelector("button[type=button]").onclick = () => modal.close();
  form.onsubmit = async event => {
    event.preventDefault();
    if (submit.disabled) return;
    submit.disabled = true;
    feedback.textContent = "正在新增…";
    try {
      const response = await fetch(form.action, { method:"POST", body:new FormData(form), signal:AbortSignal.timeout(15000) });
      if (response.redirected || [401,403].includes(response.status)) {
        feedback.textContent = "登入已失效，請重新登入。";
        return;
      }
      const data = await response.json();
      if (!response.ok) {
        feedback.textContent = data.error || "無法新增，請重試。";
        return;
      }
      document.querySelector("#id_support_group").add(new Option(data.name, data.id, false, true));
      document.querySelector("#group-status").textContent = "已新增並選用「" + data.name + "」。";
      feedback.textContent = "";
      form.reset();
      modal.close();
    } catch {
      feedback.textContent = "無法確認新增結果，請檢查連線。";
    } finally {
      submit.disabled = false;
    }
  };
})();

(() => {
  const chooser = document.querySelector("#list-chooser");
  if (!chooser) return;
  const panel = chooser.querySelector("[data-panel]");
  const query = chooser.querySelector("input");
  const field = document.querySelector("#target-list");
  const clear = document.querySelector("#clear-list");
  const label = document.querySelector("#target-name");
  const links = document.querySelector("#target-links");
  const selected = new Map([...field.querySelectorAll("input")].map(input => [input.value, input]));
  function syncChecks() {
    for (const option of panel.querySelectorAll("[data-list-id]")) {
      option.checked = selected.has(option.value);
    }
  }
  function renderSelection() {
    field.replaceChildren(...selected.values());
    label.textContent = selected.size ? "已選擇 " + selected.size + " 份清單" : "不加入清單";
    clear.hidden = !selected.size;
    links.replaceChildren();
    for (const input of selected.values()) {
      const link = document.createElement("a");
      link.href = input.dataset.link;
      link.target = "_blank";
      link.rel = "noopener";
      link.textContent = input.dataset.name + " ↗";
      links.append(link);
    }
    syncChecks();
  }
  renderSelection();
  panel.addEventListener("listsLoaded", syncChecks);
  let timer;
  const refresh = () => panel.dispatchEvent(new Event("refreshSearch"));
  chooser.addEventListener("toggle", () => {
    clearTimeout(timer);
    if (!chooser.open) {
      panel.dispatchEvent(new Event("cancelSearch"));
      return;
    }
    query.value = "";
    refresh();
    query.focus({preventScroll:true});
  });
  clear.onclick = () => {
    selected.clear();
    renderSelection();
    document.querySelector("#choose-list").focus();
  };
  query.oninput = event => {
    clearTimeout(timer);
    panel.dispatchEvent(new Event("cancelSearch"));
    panel.querySelector("[data-results]").hidden = true;
    panel.querySelector("nav").hidden = true;
    if (!event.isComposing) timer = setTimeout(refresh, 250);
  };
  query.form.addEventListener("submit", () => clearTimeout(timer));
  panel.addEventListener("change", event => {
    const card = event.target.closest("[data-list-id]");
    if (!card) return;
    if (card.checked) {
      const input = document.createElement("input");
      input.type = "hidden";
      input.name = "target_list";
      input.value = card.value;
      input.dataset.name = card.closest("label").querySelector("strong").textContent;
      input.dataset.link = card.dataset.link;
      selected.set(card.value, input);
    } else {
      selected.delete(card.value);
    }
    renderSelection();
  });
  document.querySelector("#finish-lists").addEventListener("click", () => {
    chooser.open = false;
    document.querySelector("#choose-list").focus();
  });
})();

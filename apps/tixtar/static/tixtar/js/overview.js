

function setupPanel(panel) {
  const { panel: key, label, url } = panel.dataset;
  const search = key === "lists" ? document.querySelector("#list-search") :
    ["events", "choices", "upcoming", "past", "undated"].includes(key) ? document.querySelector("#explore-search") : document.getElementById(key + "-search");
  const picker = key === "record-options" || key === "list-targets";
  if (key === "calendar") {
    panel.addEventListener("click", async event => {
      const button = event.target.closest("[data-remove-calendar]");
      if (!button || !confirm("確定移除此場活動的個人行程？票夾、行事曆、倒數和提醒會一起移除，參加狀態會回到預設。參加紀錄與照片會保留。")) return;
      const feedback = document.querySelector("#calendar-feedback");
      button.disabled = true;
      feedback.textContent = "移除中…";
      try {
        const response = await fetch(button.dataset.removeCalendar, {
          method:"POST", signal:AbortSignal.timeout(15000),
          headers:{"X-CSRFToken":document.querySelector("#member-token input").value}
        });
        if ([401,403].includes(response.status)) {
          feedback.textContent = "登入已失效，請重新登入。";
          return;
        }
        if (!response.ok || !(await response.json()).removed) throw Error();
        feedback.textContent = "已從我的行事曆與票夾移除。";
        panel.dispatchEvent(new Event("refresh"));
        document.querySelector('[data-panel="wallet"]')?.dispatchEvent(new Event("refresh"));
      } catch {
        feedback.textContent = "移除失敗，請再按一次移除重試。";
      } finally {
        button.disabled = false;
      }
    });
  }
  const period = search?.elements.period;
  const queryKey = key === "lists" ? "q" : search?.id === "explore-search" ? "explore" : key + "_q";
  const prefix = search?.id === "explore-search" ? "filter_" : key + "_";
  const controls = search ? [...search.elements].filter(c => c.name && !["q","period","selection"].includes(c.name)) : [];
  const initial = new URLSearchParams(location.search);
  for (const control of controls) {
    if (initial.has(prefix + control.name)) control.value = initial.get(prefix + control.name);
  }
  if (!picker && search?.elements.q && initial.has(queryKey)) search.elements.q.value = initial.get(queryKey);
  let filters = {};
  function readFilters() {
    filters = Object.fromEntries(controls.map(c => [c.name,c.value]));
  }
  readFilters();
  const pageKey = key + "_page";
  const find = selector => panel.querySelector(selector);
  const status = find('[role="status"]');
  const results = find("[data-results]");
  const loading = find("[data-loading]");
  const error = find("[data-error]");
  const retry = find("[data-retry]");
  const login = find("[data-error] a");
  const nav = find("nav");
  const prev = find("[data-prev]");
  const next = find("[data-next]");
  let controller, viewport;

  results.addEventListener("error", event => {
    const image = event.target;
    if (!(image instanceof HTMLImageElement) || !image.dataset.posterFallback) return;
    const fallback = image.dataset.posterFallback;
    delete image.dataset.posterFallback;
    image.src = fallback;
  }, true);

  async function load(page, keyword, focus = false) {
    viewport?.disconnect();
    panel.hidden = false;
    controller?.abort();
    const current = new AbortController();
    controller = current;
    const timer = setTimeout(() => current.abort(), 15000);
    const endpoint = new URL(url, location.origin);
    endpoint.searchParams.set("page", page);
    if (keyword) endpoint.searchParams.set("q", keyword);
    for (const [name,value] of Object.entries(filters)) if (value) endpoint.searchParams.set(name,value);
    if (period) endpoint.searchParams.set("period", period.value);
    error.hidden = nav.hidden = results.hidden = true;
    loading.hidden = false;
    results.setAttribute("aria-busy", "true");
    status.textContent = "正在載入" + label + "…";
    if (focus) status.focus();
    let expired = false;
    try {
      const response = await fetch(endpoint, { signal: current.signal });
      expired = response.status === 401;
      if (!response.ok) throw new Error("HTTP " + response.status);
      const data = await response.json();
      if (controller !== current) return;
      if (typeof data.html !== "string" || !Number.isInteger(data.page) ||
          !Number.isInteger(data.pages) || !Number.isInteger(data.total)) {
        throw new Error("Invalid page");
      }
      // Only insert the same-origin, autoescaped Django partial.
      results.innerHTML = data.html;
      const stats = key === "calendar" && document.querySelector("[data-personal-stats]");
      if (stats && typeof data.stats === "string") stats.innerHTML = data.stats;
      if (key === "list-targets") panel.dispatchEvent(new Event("listsLoaded"));
      results.hidden = false;
      status.textContent = data.total === 0
        ? label + "共 0 筆"
        : label + "共 " + data.total + " 筆，第 " + data.page + " / " + data.pages + " 頁";
      nav.hidden = data.pages <= 1;
      find("nav span").textContent = data.page + " / " + data.pages;
      prev.disabled = data.page <= 1;
      next.disabled = data.page >= data.pages;
      prev.onclick = () => load(data.page - 1, keyword, true);
      next.onclick = () => load(data.page + 1, keyword, true);

      if (picker) return;
      const address = new URL(location.href);
      const params = address.searchParams;
      if (data.page === 1) params.delete(pageKey);
      else params.set(pageKey, data.page);
      if (search) {
        if (keyword) params.set(queryKey, keyword);
        else params.delete(queryKey);
      }
      if (period) params.set("period", period.value);
      for (const [name,value] of Object.entries(filters)) {
        if (value) params.set(prefix + name,value);
        else params.delete(prefix + name);
      }
      history.replaceState(null, "", address);
    } catch {
      if (controller !== current) return;
      status.textContent = "";
      error.hidden = false;
      retry.hidden = expired;
      login.hidden = !expired;
      if (expired && login.href) {
        const loginUrl = new URL(login.href);
        loginUrl.searchParams.set("next", location.pathname + location.search);
        login.href = loginUrl;
      }
      find('[role="alert"]').textContent = expired
        ? "登入已失效，請重新登入。"
        : label + (current.signal.aborted ? "載入逾時，請再試一次。" : "載入失敗，請檢查連線後重試。");
      retry.onclick = () => load(page, keyword, true);
    } finally {
      clearTimeout(timer);
      if (controller === current) {
        loading.hidden = true;
        results.setAttribute("aria-busy", "false");
        if (!panel.hasAttribute("data-overview-ready")) {
          panel.setAttribute("data-overview-ready", "");
          panel.dispatchEvent(new Event("overviewReady"));
        }
      }
    }
  }

  let lastPage = 1, lastKeyword = "";
  const origLoad = load;
  load = function (page = 1, keyword = "", move = false) {
    lastPage = page;
    lastKeyword = keyword;
    return origLoad(page, keyword, move);
  };
  panel.addEventListener("refresh", () => {
    readFilters();
    load(lastPage, lastKeyword);
  });
  document.querySelectorAll("[data-refresh-panel]").forEach(button => {
    if (button.dataset.refreshPanel === key) {
      button.addEventListener("click", () => load(1, lastKeyword, true));
    }
  });
  if (key === "list-options" || picker) {
    panel.addEventListener("refreshSearch", () => load(1, search.elements.q.value.trim()));
  }
  if (key === "wallet") {
    search.elements.mode.addEventListener("change", () => {
      search.elements.namedItem("id").value = "";
      readFilters();
      load(1, search.elements.q.value.trim());
    });
  }
  if (search) {
    search.addEventListener("reset", () => setTimeout(() => {
      if (search.elements.q) search.elements.q.value = "";
      if (period) period.selectedIndex = 0;
      readFilters();
      load(1,"");
    },0));
    search.addEventListener("submit", event => {
      event.preventDefault();
      readFilters();
      load(1, (search.elements.q?.value || "").trim(), !["past", "undated"].includes(key));
    });
  }
  const params = new URLSearchParams(location.search);
  if (period) {
    const selected = params.get("period");
    if ([...period].some(item => item.value === selected)) period.value = selected;
    search.addEventListener("change", event => {
      if (event.target.name === "period") load(1, (search.elements.q?.value || "").trim(), true);
    });
  }
  if (picker) {
    panel.addEventListener("cancelSearch", () => {
      controller?.abort();
      controller = null;
    });
    return;
  }
  if (search?.dataset.lazy && !params.has(queryKey)) return;
  const initialLoad = () => load(params.get(pageKey) || 1, search ? params.get(queryKey) || "" : "");
  if (panel.hasAttribute("data-defer-in-view") && "IntersectionObserver" in window &&
      !params.has(queryKey) && !params.has(pageKey)) {
    viewport = new IntersectionObserver(entries => {
      if (!controller && entries.some(entry => entry.isIntersecting)) initialLoad();
    }, {rootMargin: "240px"});
    const first = document.querySelector('#explore [data-panel="upcoming"]');
    if (first && !first.hasAttribute("data-overview-ready")) {
      first.addEventListener("overviewReady", () => {
        if (!controller) viewport.observe(panel);
      }, {once:true});
    } else {
      viewport.observe(panel);
    }
  } else {
    initialLoad();
  }
}

const exploreLink = document.querySelector("[data-explore-url]");
const oldExploreSections = ["#explore", "#upcoming", "#past", "#undated", "#public-calendar", "#popular", "#sales", "#directory"];
if (exploreLink && (oldExploreSections.includes(location.hash) || new URLSearchParams(location.search).has("explore"))) {
  location.replace(exploreLink.href + location.search + location.hash);
} else {
  document.querySelectorAll("[data-panel]").forEach(setupPanel);
}

document.querySelectorAll("[data-calendar-form]").forEach(cal => {
  const day = cal.elements.day;
  const year = cal.querySelector("[data-year]");
  const month = cal.querySelector("[data-month]");
  const firstYear = 1900;
  const lastYear = 9998;
  const today = cal.dataset.today;
  const recentYear = Math.min(lastYear, Number(today.slice(0, 4)) + 10);
  const years = document.createDocumentFragment();
  for (let value = recentYear; value >= firstYear; value--) {
    years.append(new Option(`${value} 年`, String(value)));
  }
  year.replaceChildren(years);
  function syncPeriod() {
    const date = new Date(day.value + "T00:00:00Z");
    if (!/^\d{4}-\d{2}-\d{2}$/.test(day.value) || !Number.isFinite(date.getTime()) ||
        date.getUTCFullYear() < firstYear || date.getUTCFullYear() > lastYear) {
      day.value = today;
    }
    const [selectedYear, selectedMonth] = day.value.split("-");
    if (Number(selectedYear) > recentYear && !Array.from(year.options).some(option => option.value === selectedYear)) {
      const after = Array.from(year.options).find(option => Number(option.value) < Number(selectedYear));
      year.add(new Option(`${selectedYear} 年`, selectedYear), after || null);
    }
    year.value = selectedYear;
    month.value = selectedMonth;
  }
  syncPeriod();
  cal.addEventListener("submit", () => {
    const period = `${year.value}-${month.value}`;
    if (!day.value.startsWith(period + "-")) day.value = period + "-01";
  }, {capture: true});
  cal.elements.view.addEventListener("change", () => cal.requestSubmit());
  cal.querySelectorAll("[data-shift]").forEach(btn=>btn.onclick=()=>{
    const d = new Date(day.value + "T00:00:00Z"), shift=Number(btn.dataset.shift);
    if (!Number.isFinite(d.getTime())) return;
    if(cal.elements.view.value==="week") d.setUTCDate(d.getUTCDate()+7*shift);
    else d.setUTCMonth(d.getUTCMonth()+shift,1);
    if (d.getUTCFullYear() < firstYear || d.getUTCFullYear() > lastYear) return;
    day.value = d.toISOString().slice(0, 10);
    syncPeriod();
    cal.requestSubmit();
  });
});

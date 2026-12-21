(() => {
  function renderStub(stub) {
    const canvas = document.createElement("canvas");
    canvas.width = 1800;
    canvas.height = 864;
    const ctx = canvas.getContext("2d");
    const data = stub.dataset;
    const split = 576;
    const fill = (text, left, baseline, size, color, max = 1080) => {
      ctx.fillStyle = color;
      ctx.font = "bold " + size + "px sans-serif";
      ctx.fillText(text, left, baseline, max);
    };
    const background = ctx.createLinearGradient(0, 0, canvas.width, canvas.height);
    background.addColorStop(0, "#171e38");
    background.addColorStop(1, "#293365");
    ctx.fillStyle = background;
    ctx.beginPath();
    ctx.roundRect(0, 0, canvas.width, canvas.height, 68);
    ctx.clip();
    ctx.fillRect(0, 0, canvas.width, canvas.height);
    const art = stub.querySelector(".wallet-art img");
    if (art?.naturalWidth) {
      const frame = art.parentElement.dataset;
      const scale = Math.max(split / art.naturalWidth, canvas.height / art.naturalHeight) * Number(frame.zoom || 100) / 100;
      const w = split / scale, h = canvas.height / scale;
      const x = (art.naturalWidth - w) * Number(frame.x || 50) / 100;
      const y = (art.naturalHeight - h) * Number(frame.y || 50) / 100;
      ctx.drawImage(art, x, y, w, h, 0, 0, split, canvas.height);
    } else {
      const gradient = ctx.createLinearGradient(0, 0, split, canvas.height);
      gradient.addColorStop(0, "#0d9488");
      gradient.addColorStop(1, "#312e81");
      ctx.fillStyle = gradient;
      ctx.fillRect(0, 0, split, canvas.height);
      ctx.textAlign = "center";
      fill("♫", split/2, 490, 244, "#ccfbf1");
      ctx.textAlign = "left";
    }
    ctx.strokeStyle = "#cbd5e199";
    ctx.lineWidth = 4;
    ctx.setLineDash([14, 16]);
    ctx.beginPath();
    ctx.moveTo(split, 0);
    ctx.lineTo(split, canvas.height);
    ctx.stroke();
    ctx.globalCompositeOperation = "destination-out";
    for (const y of [0, canvas.height]) {
      ctx.beginPath();
      ctx.arc(split, y, 32, 0, Math.PI * 2);
      ctx.fill();
    }
    ctx.globalCompositeOperation = "source-over";
    const left = split + 66;
    fill("TIXTAR   /   " + data.category + "   ·   " + data.sale, left, 104, 43, "#adffe0");
    const title = data.title || "";
    ctx.font = "bold 90px sans-serif";
    let first = "", rest = "";
    for (const char of title) {
      if (rest || ctx.measureText(first + char).width > 1060) rest += char;
      else first += char;
    }
    fill(first, left, rest ? 241 : 292, 90, "#ffffff");
    if (rest) fill(rest, left, 344, 90, "#ffffff");
    fill(data.artist || "", left, 440, 54, "#93c5fd");
    fill(data.date || "", left, 543, 53, "#ffffff");
    fill(data.venue || "", left, 618, 46, "#cbd5e1");
    ctx.fillStyle = "#ffffff0d";
    ctx.fillRect(split, 676, canvas.width - split, 188);
    const code = data.code || "TX-00000";
    ctx.fillStyle = "#cbd5e1";
    for (let x = left, i = 0; x < 1270; i++) {
      const w = 4 + ((code.charCodeAt(i % code.length) + i) % 4) * 3;
      ctx.fillRect(x, 723, w, 90);
      x += w + 7;
    }
    ctx.textAlign = "right";
    fill(code, 1732, data.platform ? 763 : 788, 54, "#ffffff", 394);
    if (data.platform) fill(data.platform, 1732, 814, 34, "#cbd5e1", 394);
    return new Promise(resolve => canvas.toBlob(resolve, "image/png"));
  }

  const downloadBlob = (blob, name) => {
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = name;
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 3000);
  };

  document.addEventListener("click", async event => {
    const button = event.target.closest("[data-stub-png], [data-stub-share]");
    if (!button) return;
    const card = button.closest("[data-ticket]");
    const stub = card.querySelector(".ticket-stub");
    const status = card.querySelector("[data-stub-status]");
    const share = button.hasAttribute("data-stub-share");
    const fileName = "tixtar-ticket-" + stub.dataset.code + ".png";
    status.textContent = "正在產生數位票根…";
    button.disabled = true;
    try {
      const image = stub.querySelector(".wallet-art img");
      if (image) {
        image.loading = "eager";
        await image.decode();
      }
      const blob = await renderStub(stub);
      if (!blob) throw new Error("PNG");
      if (share && navigator.share && navigator.canShare) {
        const file = new File([blob], fileName, {type:"image/png"});
        if (navigator.canShare({files:[file]})) {
          await navigator.share({files:[file],title:stub.dataset.title});
          status.textContent = "已分享票根。";
          return;
        }
      }
      downloadBlob(blob, fileName);
      status.textContent = share ? "瀏覽器不支援直接分享，已改為下載 PNG。" : "已下載數位票根 PNG。";
    } catch (error) {
      status.textContent = error.name === "AbortError" ? "" : "操作失敗，請重新下載票根。";
    } finally {
      button.disabled = false;
    }
  });
})();

(() => {
  const dialog = document.querySelector("#poster-editor");
  if (!dialog) return;
  const form = dialog.querySelector("form");
  const input = form.elements.poster;
  const preview = dialog.querySelector("img");
  const status = dialog.querySelector("[role=alert]");
  const save = dialog.querySelector('[value="save"]');
  const tools = dialog.querySelector("#crop-tools");
  const frame = tools.querySelector(".crop-frame");
  const {x, y, zoom} = form.elements;
  function position(node, horizontal, vertical, scale) {
    node.style.setProperty("--frame-pos", horizontal + "% " + vertical + "%");
    node.style.setProperty("--frame-zoom", scale / 100);
  }
  function update() { position(frame, x.value, y.value, zoom.value); }
  function restore(data = {}) {
    x.value = data.x || 50;
    y.value = data.y || 50;
    zoom.value = data.zoom || 100;
    update();
  }
  const panel = document.querySelector('[data-panel="wallet"], [data-panel="stubs"]');
  if (!panel) return;
  const results = panel.querySelector("[data-results]");
  const sync = window.BroadcastChannel ? new BroadcastChannel("tixtar-poster") : null;
  const refresh = () => panel.dispatchEvent(new Event("refresh"));
  if (sync) sync.onmessage = refresh;
  window.addEventListener("pageshow", event => { if (event.persisted) refresh(); });
  function applyFrames() {
    for (const art of results.querySelectorAll(".wallet-art")) {
      position(art, art.dataset.x || 50, art.dataset.y || 50, art.dataset.zoom || 100);
    }
  }
  if (results) {
    new MutationObserver(applyFrames).observe(results, {childList:true});
    applyFrames();
  }
  tools.oninput = update;
  tools.querySelector("[data-center]").onclick = () => restore();
  let drag;
  frame.onpointerdown = e => {
    if (!preview.naturalWidth) return;
    frame.setPointerCapture(e.pointerId);
    const scale = Math.max(frame.clientWidth / preview.naturalWidth, frame.clientHeight / preview.naturalHeight) * zoom.value / 100;
    drag = {x:e.clientX, y:e.clientY, left:+x.value, top:+y.value,
      dx:preview.naturalWidth * scale - frame.clientWidth, dy:preview.naturalHeight * scale - frame.clientHeight};
  };
  frame.onpointermove = e => {
    if (!drag || !frame.hasPointerCapture(e.pointerId)) return;
    if (drag.dx > 1) x.value = drag.left - (e.clientX - drag.x) * 100 / drag.dx;
    if (drag.dy > 1) y.value = drag.top - (e.clientY - drag.y) * 100 / drag.dy;
    update();
  };
  frame.onlostpointercapture = () => { drag = null; };
  let localUrl;
  let previous;
  let busy = false;

  function showPreview(url) {
    tools.hidden = !url;
    preview.hidden = !url;
    if (url) preview.src = url;
    else preview.removeAttribute("src");
  }
  document.addEventListener("error", event => {
    const image = event.target;
    if (image.matches?.(".wallet-art img")) image.remove();
  }, true);
  document.addEventListener("click", event => {
    const button = event.target.closest("[data-wallet-poster]");
    if (!button) return;
    const card = button.closest("[data-ticket]");
    dialog.querySelector("[data-poster-title]").textContent = card.querySelector("h3").textContent;
    form.action = button.dataset.walletPoster;
    previous = card.querySelector(".wallet-art img")?.src;
    restore(card.querySelector(".wallet-art").dataset);
    showPreview(previous);
    dialog.querySelector('[value="reset"]').hidden = !button.hasAttribute("data-custom");
    status.textContent = "";
    save.disabled = !previous;
    dialog.showModal();
  });
  input.addEventListener("change", () => {
    if (localUrl) URL.revokeObjectURL(localUrl);
    const file = input.files[0];
    const tooLarge = file?.size > 5 * 1024 * 1024;
    save.disabled = (!file && !previous) || tooLarge;
    status.textContent = tooLarge ? "請選擇 5 MB 以內的圖片。" : "";
    localUrl = file && !tooLarge ? URL.createObjectURL(file) : null;
    if (localUrl) restore();
    showPreview(localUrl || previous);
  });
  dialog.querySelector('[value="cancel"]').onclick = () => dialog.close();
  dialog.oncancel = event => { if (busy) event.preventDefault(); };
  dialog.onclose = () => {
    form.reset();
    showPreview(null);
    if (localUrl) URL.revokeObjectURL(localUrl);
    localUrl = null;
  };
  form.onsubmit = async event => {
    event.preventDefault();
    const reset = event.submitter?.value === "reset";
    if (busy || (!reset && save.disabled)) return;
    const body = new FormData(form);
    if (!reset && !input.files.length) body.set("action", "crop");
    if (reset) {
      body.delete("poster");
      body.set("action", "reset");
    }
    busy = true;
    for (const control of form.elements) control.disabled = true;
    status.textContent = "正在更新海報…";
    try {
      const response = await fetch(form.action, {method:"POST", body, signal:AbortSignal.timeout(30000)});
      if ([401,403].includes(response.status)) {
        status.textContent = "登入已失效，請重新登入。";
        return;
      }
      const data = await response.json();
      if (!response.ok || !data.ok) {
        status.textContent = data.error || "更新失敗，請重試。";
        return;
      }
      dialog.close();
      refresh();
      sync?.postMessage("changed");
    } catch {
      status.textContent = "無法確認更新結果，請檢查網路後重試。";
    } finally {
      busy = false;
      for (const control of form.elements) control.disabled = false;
      save.disabled = (!previous && !input.files.length) || input.files[0]?.size > 5 * 1024 * 1024;
    }
  };
})();

(() => {
  const panel = document.querySelector('[data-panel="wallet"]');
  if (!panel) return;
  const feedback = document.querySelector("#wallet-feedback");
  panel.addEventListener("click", async event => {
    const button = event.target.closest("[data-visibility]");
    if (!button || button.disabled) return;
    if (button.value === "remove" && !confirm("確定移除此場活動的個人行程？票夾、行事曆、倒數和提醒會一起移除，參加狀態會回到預設。參加紀錄與照片會保留。")) return;
    const title = button.closest("[data-ticket]").querySelector("h3").textContent;
    button.disabled = true;
    feedback.textContent = "正在更新票夾…";
    try {
      const response = await fetch(button.dataset.visibility, {
        method: "POST",
        headers: {"X-CSRFToken": document.querySelector("#member-token input").value},
        body: new URLSearchParams({action:button.value}),
        signal: AbortSignal.timeout(15000)
      });
      if ([401,403].includes(response.status)) {
        feedback.textContent = "登入已失效，請重新登入。";
        return;
      }
      if (!response.ok || !(await response.json()).ok) throw new Error();
      feedback.textContent = button.value === "remove"
        ? "已從票夾與我的行事曆移除「" + title + "」，可在「已移除」還原。"
        : "已在票夾與我的行事曆還原「" + title + "」。";
      panel.dispatchEvent(new Event("refresh"));
      document.querySelector('[data-panel="calendar"]')?.dispatchEvent(new Event("refresh"));
    } catch {
      feedback.textContent = "無法確認變更，請再試一次。";
    } finally {
      button.disabled = false;
    }
  });
})();

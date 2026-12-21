(() => {
  const token = document.querySelector("#member-token input")?.value;
  const pending = new Set();
  async function update(control) {
    const box = control.closest("[data-plan]");
    const url = box.dataset.plan;
    if (pending.has(url)) return;
    const copies = [...document.querySelectorAll("[data-plan]")].filter(b => b.dataset.plan === url);
    const status = box.querySelector("[role=status]");
    const star = control.hasAttribute("data-star");
    const values = star ? {favorite:control.getAttribute("aria-pressed")==="true" ? "0":"1"} : {status:control.value};
    pending.add(url);
    copies.forEach(b => b.querySelectorAll("button,select").forEach(c=>c.disabled=true));
    status.textContent = "儲存中…";
    try {
      const r = await fetch(url,{method:"POST",signal:AbortSignal.timeout(12000),headers:{"X-CSRFToken":token},body:new URLSearchParams(values)});
      if ([401,403].includes(r.status)) {
        status.textContent = "";
        const msg = document.createTextNode("登入已失效，請");
        const link = document.createElement("a");
        link.href = "/accounts/login/?next=" + encodeURIComponent(location.pathname + location.search);
        link.textContent = "重新登入";
        link.className = "underline font-bold";
        status.append(msg, link, "。");
        return;
      }
      if (!r.ok) throw Error("儲存失敗，請重試。");
      const data = await r.json();
      for (const panel of copies) {
        const button = panel.querySelector("[data-star]");
        button.setAttribute("aria-pressed",String(data.favorite));
        button.textContent = data.favorite?"♥":"♡";
        for(const option of panel.querySelector("select").options) option.defaultSelected = option.selected = option.value === data.status;
        panel.querySelector("select").value=data.status;
      }
      document.querySelectorAll("[data-count]").forEach(c=>c.textContent=data.count);
      document.querySelector('[data-panel="wallet"]')?.dispatchEvent(new Event("refresh"));
      document.querySelector('[data-panel="calendar"]')?.dispatchEvent(new Event("refresh"));
      if (star) document.querySelector('[data-panel="saved"]')?.dispatchEvent(new Event("refresh"));
      status.textContent=data.added_to_schedule ? "已加入票夾與我的行事曆。" : "已儲存";
    } catch(e) {
      if (!star) control.value = [...control.options].find(o=>o.defaultSelected)?.value || "";
      status.textContent = e.message.includes("請") ? e.message : "無法連線，請重試。";
    } finally {
      pending.delete(url);
      copies.forEach(b => b.querySelectorAll("button,select").forEach(c=>c.disabled=false));
    }
  }
  document.addEventListener("click",e=>{if(e.target.matches("[data-star]"))update(e.target);});
  document.addEventListener("change",e=>{if(e.target.matches("[data-state]") && e.target.closest("[data-plan]"))update(e.target);});
  function tick(){
    const nodes = document.querySelectorAll("[data-until]");
    if (!nodes.length) return false;
    nodes.forEach(el=>{
      const sec=Math.floor((Date.parse(el.dataset.until)-Date.now())/1000);
      el.textContent=sec>0?"還有 "+Math.floor(sec/86400)+" 天 "+[Math.floor(sec/3600)%24,Math.floor(sec/60)%60,sec%60].map(v=>String(v).padStart(2,"0")).join(":"):"已開始";
    });
    return true;
  }
  tick();
  setInterval(tick, 1000);
  document.addEventListener("click", e=>{
    const album=e.target.closest("[data-album]");
    if(!album)return;
    const form=document.querySelector("#photos-search");
    form.elements.year.value=album.dataset.year;
    form.elements.q.value="";
    form.elements.kind.value="";
    form.elements.album.value=":"+album.dataset.album;
    form.elements.performer.value=album.dataset.artist;
    form.requestSubmit();
  });
  const photos=document.querySelector("#photos-search");
  if(photos){
    for(const type of ["input","reset"])photos.addEventListener(type, e=>{
      if(e.target.name==="kind")return;
      photos.elements.album.value="";
      photos.elements.performer.value="";
    });
  }
  const recap=document.querySelector("#recap");
  if(!recap)return;
  const canvas=document.createElement("canvas");
  canvas.width=1080;canvas.height=1350;
  const ctx=canvas.getContext("2d");
  const gradient=ctx.createLinearGradient(0,0,900,1350);
  gradient.addColorStop(0,"#172554");gradient.addColorStop(1,"#4338ca");
  ctx.fillStyle=gradient;ctx.fillRect(0,0,1080,1350);
  function line(t,x,y,size,color="#fff"){
    ctx.fillStyle=color;ctx.font="bold "+size+"px sans-serif";ctx.fillText(t,x,y,930);
  }
  line("TIXTAR  /  "+recap.dataset.year+" RECAP",70,120,40,"#adffe0");
  line("我的年度演出回顧",70,255,86);
  recap.querySelectorAll(".stats div").forEach((item,i)=>{
    const x=70+i%2*480,y=415+Math.floor(i/2)*310;
    line(item.firstChild.textContent,x,y,38,"#bad8ff");
    line(item.querySelector("strong").textContent,x,y+155,125);
  });
  line(recap.querySelector("h2").textContent,70,1080,50);
  line(recap.querySelector("p").textContent,70,1190,42,"#adffe0");
  canvas.toBlob(blob=>{
    if(!blob)return;
    const file=new File([blob],"tixtar-"+recap.dataset.year+".png",{type:"image/png"});
    const download=()=>{const a=document.createElement("a");a.href=URL.createObjectURL(blob);a.download=file.name;a.click();setTimeout(()=>URL.revokeObjectURL(a.href),3000);};
    document.querySelector("[data-png]").onclick=download;
    document.querySelector("[data-share]").onclick=async()=>{
      const status=document.querySelector("#share-status");
      if(!navigator.canShare?.({files:[file]})){status.textContent="瀏覽器不支援直接分享，已改為下載圖片。";download();return;}
      try {await navigator.share({files:[file]});} catch(e){if(e.name!=="AbortError")status.textContent="無法分享，請下載圖片。";}
    };
  });
})();

const progress = document.getElementById("progress");
const generate = document.getElementById("generate");
async function waitForExport() {
  generate.disabled = true;
  try {
    for (let attempt = 0; attempt < 100; attempt++) {
      const response = await fetch(progress.dataset.url, {signal: AbortSignal.timeout(10000)});
      if (response.redirected) {
        location.reload();
        return;
      }
      if (!response.ok) throw new Error();
      const {status} = await response.json();
      if (status === "ready") {
        progress.textContent = "匯出完成。";
        document.getElementById("download").hidden = false;
        return;
      }
      if (status === "expired" || status === "failed") {
        progress.textContent = status === "expired" ? "匯出已逾時，可重新產生。" : "匯出失敗，可重新產生。";
        return;
      }
      if (status !== "pending") throw new Error();
      await new Promise(resolve => setTimeout(resolve, 3000));
    }
    progress.textContent = "等待逾時，請重新產生檔案。";
  } catch {
    progress.textContent = "目前無法確認匯出結果，請重新整理或稍後再試。";
  } finally {
    generate.disabled = false;
  }
}
if (progress?.dataset.state === "pending") waitForExport();

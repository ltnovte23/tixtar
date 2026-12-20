# Tixtar 列表開發規則

- 新增或改寫資料列表時，一律使用 AJAX。首屏模板提供標題、操作與載入容器，透過 fetch 向 Django 取得當頁資料。搜尋、分頁、重試均只更新該區，不重新載入整頁。
- 後端先做權限與篩選，再依穩定順序分頁，排序相同時用主鍵決定順序。不得把全部資料送到前端再分頁。
- 每個列表獨立處理載入、成功、無資料、查無結果、逾時與錯誤。提供重試及登入失效提示，避免過期回應覆蓋新結果。使用可由輔助技術讀取的狀態訊息。
- 使用 Django 自動跳脫的局部模板或前端 textContent 顯示使用者資料。測試權限、分頁邊界、搜尋和錯誤恢復。
- 可參考 apps/tixtar/views.py 的 overview_page、templates/tixtar/partials/ 與 static/tixtar/js/overview.js（後兩個路徑相對於 apps/tixtar）。

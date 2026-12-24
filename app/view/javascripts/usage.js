async function load() {
  try {
    const data = await api("/usage");
    renderPaginatedTable(data, rows, getPaginationControl("usage"), (item) => {
      const tr = document.createElement("tr");
      for (const value of [
        item.name,
        item.user_id,
        item.model,
        item.input_tokens,
        item.output_tokens,
        Number(item.estimated_price).toFixed(6),
        item.created_at,
      ]) {
        const td = document.createElement("td");
        td.textContent = String(value ?? "");
        tr.appendChild(td);
      }
      rows.appendChild(tr);
    });
  } catch {
    notice.textContent = "Usage is unavailable. Please sign in again.";
  }
}
if (token) load();
window.addEventListener("pageshow", (event) => {
  if (event.persisted && token) load();
});

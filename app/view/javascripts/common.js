const token = localStorage.getItem("w06token");

function authHeaders(json = true) {
  const headers = {
    ...(json ? { "Content-Type": "application/json" } : {}),
    Authorization: `Bearer ${localStorage.getItem("w06token")}`,
  };
  const activeSessionId = typeof session !== "undefined" ? session : null;
  if (activeSessionId) headers["X-Session-ID"] = activeSessionId;
  return headers;
}

function logout() {
  localStorage.removeItem("w06token");
  sessionStorage.removeItem("w06session");
  location.href = "/view/chat.html";
}

async function api(path, options = {}) {
  const response = await fetch(path, {
    ...options,
    headers: { ...authHeaders(), ...(options.headers || {}) },
  });
  if (!response.ok) {
    let message = `Request failed (${response.status})`;
    try {
      const payload = await response.json();
      if (typeof payload.detail === "string") message = payload.detail;
    } catch {
      // Keep the status-based message when the response has no JSON body.
    }
    throw new Error(message);
  }
  return response.status === 204 ? null : response.json();
}

function renderPaginatedTable(
  items,
  rowContainer,
  paginationContainer,
  renderRow,
) {
  const pageSize = 20;
  let currentPage = 1;
  const pageCount = Math.max(1, Math.ceil(items.length / pageSize));

  function render() {
    rowContainer.replaceChildren();
    items
      .slice((currentPage - 1) * pageSize, currentPage * pageSize)
      .forEach(renderRow);
    paginationContainer.replaceChildren();
    const previous = document.createElement("button");
    previous.textContent = "Previous";
    previous.disabled = currentPage === 1;
    previous.onclick = () => {
      currentPage -= 1;
      render();
    };
    const status = document.createElement("span");
    status.textContent = `Page ${currentPage} of ${pageCount}`;
    const next = document.createElement("button");
    next.textContent = "Next";
    next.disabled = currentPage === pageCount;
    next.onclick = () => {
      currentPage += 1;
      render();
    };
    paginationContainer.append(previous, status, next);
  }

  render();
}

function getPaginationControl(name) {
  const existing = document.getElementById(`${name}Pagination`);
  if (existing) return existing;
  const pagination = document.createElement("div");
  pagination.id = `${name}Pagination`;
  pagination.className = "pagination";
  pagination.setAttribute("aria-label", `${name} table pagination`);
  document.querySelector("#rows").closest(".table-wrap").after(pagination);
  return pagination;
}

if (!token && !location.pathname.endsWith("/chat.html"))
  location.href = "/view/chat.html";

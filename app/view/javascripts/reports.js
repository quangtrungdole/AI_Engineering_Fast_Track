let currentUser;
let activeReportId = null;
const evidenceCompleteInput = document.getElementById("complete");
async function load() {
  try {
    currentUser = await api("/auth/me");
    const items = await api("/reports");
    renderPaginatedTable(
      items,
      rows,
      getPaginationControl("report"),
      (item) => {
        const tr = document.createElement("tr");
        for (const value of [
          item.id,
          item.project_id,
          item.title,
          `v${item.current_revision}`,
          item.status,
        ]) {
          const td = document.createElement("td");
          td.textContent = value;
          tr.appendChild(td);
        }
        const actions = document.createElement("td");
        const entries = [
          ["View", () => view(item.id)],
          ["Edit", () => edit(item.id)],
        ];
        if (currentUser.is_admin || currentUser.role === "pm")
          entries.push(
            ["Approve", () => review(item.id, item.current_revision, true)],
            ["Reject", () => review(item.id, item.current_revision, false)],
            ["Send", () => send(item.id, item.current_revision)],
          );
        entries.push(["Delete", () => removeReport(item.id)]);
        for (const [label, fn] of entries) {
          const b = document.createElement("button");
          b.textContent = label;
          b.onclick = fn;
          actions.appendChild(b);
        }
        tr.appendChild(actions);
        rows.appendChild(tr);
      },
    );
    return true;
  } catch {
    notice.textContent =
      "Unable to load reports. Please sign in and try again.";
    return false;
  }
}
async function view(id) {
  try {
    const report = await api(`/reports/${id}`, { cache: "no-store" });
    activeReportId = report.id;
    details.replaceChildren();
    viewHeading.textContent = report.title;
    viewReportId.textContent = report.id;
    viewProjectId.textContent = `Project ID: ${report.project_id}`;
    copyReportId.onclick = async () => {
      try {
        await navigator.clipboard.writeText(String(report.id));
        notice.textContent = "Report ID copied.";
      } catch {
        notice.textContent = "Could not copy report ID.";
      }
    };
    viewReviewActions.replaceChildren();
    const latest = report.revisions.find(
      (revision) => revision.revision === report.current_revision,
    );
    if (!latest) throw new Error("Current report revision is unavailable.");
    if ((currentUser.is_admin || currentUser.role === "pm") && latest.revision === report.current_revision) {
      for (const [label, approved] of [["Approve", true], ["Reject", false]]) {
        const button = document.createElement("button");
        button.textContent = label;
        button.onclick = () => {
          if (approved && !latest.complete) {
            notice.textContent = "Cannot approve this report: Evidence complete must be true.";
            return;
          }
          review(report.id, latest.revision, approved);
        };
        viewReviewActions.append(button);
      }
    }
    const section = document.createElement("article");
    const title = document.createElement("h3");
    title.textContent = `Revision ${latest.revision} · ${latest.approval_status} · updated ${new Date(latest.created_at).toLocaleString()}`;
    const attribution = document.createElement("p");
    attribution.textContent = `Author: ${latest.author_username}${latest.author_agent ? ` + ${latest.author_agent}` : ""} · Updated by: ${latest.updater_username} · Approved by: ${latest.approver_username || "Not approved"}`;
    const evidenceStatus = document.createElement("p");
    evidenceStatus.textContent = `Evidence complete: ${latest.complete ? "Yes" : "No"}`;
    const content = document.createElement("pre");
    content.textContent = JSON.stringify(latest.content, null, 2);
    const refs = document.createElement("pre");
    refs.textContent = `References\n${JSON.stringify(latest.references, null, 2)}\n\nConflicts\n${JSON.stringify(latest.conflicts, null, 2)}`;
    section.append(title, attribution, evidenceStatus, content, refs);
    details.append(section);
    viewDialog.showModal();
  } catch {
    notice.textContent = "Unable to open that report.";
  }
}
function openCreate() {
  createForm.reset();
  reportId.value = "";
  formHeading.textContent = "Create report";
  project.disabled = false;
  content.value = "{}";
  createDialog.showModal();
}
async function createReport(event) {
  event.preventDefault();
  try {
    const reportContent = JSON.parse(content.value);
    if (reportId.value) {
      const old = await api(`/reports/${reportId.value}`);
      const rev = old.revisions.at(-1);
      await api(`/reports/${reportId.value}`, {
        method: "PUT",
        body: JSON.stringify({
          title: title.value,
          content: reportContent,
          references: rev.references,
          conflicts: rev.conflicts,
          complete: evidenceCompleteInput.checked,
          confirmed: true,
        }),
      });
      notice.textContent = "New revision saved; it requires fresh approval.";
    } else {
      const body = {
        project_id: project.value,
        title: title.value,
        content: reportContent,
        complete: evidenceCompleteInput.checked,
      };
      await api("/reports", { method: "POST", body: JSON.stringify(body) });
      notice.textContent = "Report created.";
    }
    const savedReportId = reportId.value;
    createDialog.close();
    await load();
    if (savedReportId) await view(savedReportId);
  } catch {
    notice.textContent =
      "Could not save report. Check the content and project access.";
  }
}
async function edit(id) {
  try {
    const old = await api(`/reports/${id}`);
    const rev = old.revisions.at(-1);
    reportId.value = id;
    project.value = old.project_id;
    project.disabled = true;
    title.value = old.title;
    content.value = JSON.stringify(rev.content, null, 2);
    evidenceCompleteInput.checked = rev.complete;
    formHeading.textContent = "Edit report";
    createDialog.showModal();
  } catch {
    notice.textContent = "Unable to open report for editing.";
  }
}
async function review(id, revision, approve) {
  if (!confirm(`${approve ? "Approve" : "Reject"} revision ${revision}?`))
    return;
  try {
    await api(`/reports/${id}/revisions/${revision}/review`, {
      method: "POST",
      body: JSON.stringify({ approve, confirmed: true }),
    });
    notice.textContent = "Review recorded.";
    viewDialog.close();
    await load();
  } catch (error) {
    notice.textContent = error.message || "Review could not be recorded.";
    await load();
    if (viewDialog.open || activeReportId === id) await view(id);
  }
}
async function send(id, revision) {
  if (
    !confirm(
      `Send approved revision ${revision} to the default mock destination?`,
    )
  )
    return;
  try {
    await api(`/reports/${id}/send`, {
      method: "POST",
      body: JSON.stringify({ revision, confirmed: true }),
    });
    notice.textContent = "Report sent to the mock destination.";
    load();
  } catch {
    notice.textContent =
      "Send failed. The current revision must be complete and approved.";
  }
}
async function removeReport(id) {
  if (!confirm("Delete this report?")) return;
  try {
    await api(`/reports/${id}?confirmed=true`, { method: "DELETE" });
    notice.textContent = "Report deleted.";
    load();
  } catch {
    notice.textContent = "Could not delete report.";
  }
}
createForm.addEventListener("submit", createReport);
function openSelectedReport() {
  const selected = new URLSearchParams(location.search).get("report");
  if (token && selected && !viewDialog.open) view(selected);
}
async function initializeReports() {
  if (!token) return;
  if (await load()) openSelectedReport();
}
initializeReports();
window.addEventListener("pageshow", (event) => {
  if (event.persisted && token) {
    load().then((loaded) => {
      if (loaded) openSelectedReport();
    });
  }
});

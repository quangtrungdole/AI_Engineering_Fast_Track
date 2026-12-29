let currentUser;
async function load() {
  try {
    currentUser = await api("/auth/me");
    if (!currentUser.is_admin && currentUser.role !== "pm") {
      createUserButton.hidden = true;
      notice.textContent = "Your account cannot manage users.";
      return;
    }
    if (!currentUser.is_admin) role.value = "member";
    const users = await api("/admin/users");
    renderPaginatedTable(users, rows, getPaginationControl("user"), (user) => {
      const tr = document.createElement("tr");
      for (const value of [
        user.username,
        user.full_name || "—",
        user.allowed_project || "All",
        user.is_admin ? "Super admin" : user.role,
        String(user.is_active),
      ]) {
        const td = document.createElement("td");
        td.textContent = value;
        tr.appendChild(td);
      }
      const actions = document.createElement("td");
      if (!user.is_admin && user.is_active) {
        const edit = document.createElement("button");
        edit.textContent = "Edit";
        edit.onclick = () => openUserEdit(user);
        actions.appendChild(edit);
        const deactivateButton = document.createElement("button");
        deactivateButton.textContent = "Deactivate";
        deactivateButton.onclick = () => deactivate(user.id);
        actions.appendChild(deactivateButton);
      }
      tr.appendChild(actions);
      rows.appendChild(tr);
    });
  } catch {
    notice.textContent =
      "Unable to load users. User-management access is required.";
  }
}
function openUserCreate() {
  userForm.reset();
  editUserId.value = "";
  newuser.disabled = false;
  newpass.required = true;
  passwordLabel.hidden = false;
  role.disabled = !currentUser.is_admin;
  if (!currentUser.is_admin) {
    role.value = "member";
    project.value = currentUser.allowed_project;
    project.disabled = true;
  } else project.disabled = false;
  userFormHeading.textContent = "Create user";
  userDialog.showModal();
}
function openUserEdit(user) {
  userForm.reset();
  editUserId.value = user.id;
  newuser.value = user.username;
  newuser.disabled = true;
  fullName.value = user.full_name || "";
  project.value = user.allowed_project;
  project.disabled = !currentUser.is_admin;
  role.value = user.role;
  role.disabled = !currentUser.is_admin;
  newpass.value = "";
  newpass.required = false;
  passwordLabel.hidden = false;
  newpass.placeholder = "Leave blank to keep current password";
  userFormHeading.textContent = "Edit user";
  userDialog.showModal();
}
userForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  try {
    const payload = {
      full_name: fullName.value.trim(),
      allowed_project: project.value,
      role: role.value,
    };
    if (newpass.value) payload.password = newpass.value;
    if (editUserId.value) {
      await api(`/admin/users/${editUserId.value}`, {
        method: "PUT",
        body: JSON.stringify(payload),
      });
      notice.textContent = "User updated.";
    } else {
      payload.username = newuser.value;
      payload.password = newpass.value;
      await api("/admin/users", {
        method: "POST",
        body: JSON.stringify(payload),
      });
      notice.textContent = "User created.";
    }
    userDialog.close();
    await load();
  } catch {
    notice.textContent =
      "Could not save user. Check your role and project access.";
  }
});
async function deactivate(id) {
  if (!confirm("Deactivate this account?")) return;
  try {
    await api(`/admin/users/${id}?confirmed=true`, { method: "DELETE" });
    notice.textContent = "User deactivated.";
    load();
  } catch {
    notice.textContent = "Could not deactivate user.";
  }
}
if (token) load();
window.addEventListener("pageshow", (event) => {
  if (event.persisted && token) load();
});

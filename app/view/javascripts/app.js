let session = null;
const conversation = document.getElementById("conversation");
const authPanel = document.getElementById("authPanel");
const logoutButton = document.getElementById("logoutButton");
const loginButton = document.getElementById("loginButton");

function addBubble(text, role = "assistant", html = false) {
  const node = document.createElement("div");
  node.className = `bubble ${role}`;
  if (html) node.innerHTML = text;
  else node.textContent = text;
  conversation.appendChild(node);
  conversation.scrollTop = conversation.scrollHeight;
}

async function login(event) {
  event.preventDefault();
  const result = await fetch("/auth/token", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      username: username.value,
      password: password.value,
    }),
  });
  if (!result.ok) {
    authNotice.textContent = "Sign-in failed. Check your credentials.";
    return;
  }
  const data = await result.json();
  localStorage.setItem("w06token", data.access_token);
  authDialog.close();
  location.reload();
}

async function identityInfo() {
  if (!localStorage.getItem("w06token")) {
    chatForm.hidden = true;
    loginButton.hidden = false;
    return;
  }
  const me = await fetch("/auth/me", {
    headers: { Authorization: `Bearer ${localStorage.getItem("w06token")}` },
  });
  if (!me.ok) {
    localStorage.removeItem("w06token");
    chatForm.hidden = true;
    loginButton.hidden = false;
    return;
  }
  const user = await me.json();
  identity.textContent = `${user.username} · allowed project: ${user.allowed_project || "all projects (admin)"}`;
  const sessionResponse = await fetch("/chat/session", {
    headers: { Authorization: `Bearer ${localStorage.getItem("w06token")}` },
  });
  if (!sessionResponse.ok) {
    notice.textContent = "Could not resume your conversation. Please reload and try again.";
    chatForm.hidden = true;
    return;
  }
  const sessionData = await sessionResponse.json();
  session = sessionData.session_id;
  chatForm.hidden = false;
  loginButton.hidden = true;
  logoutButton.hidden = false;
  await loadHistory();
}

function logout() {
  localStorage.removeItem("w06token");
  sessionStorage.removeItem("w06session");
  location.href = "/view/chat.html";
}

async function loadHistory() {
  const result = await fetch(`/chat/${session}`, {
    headers: { Authorization: `Bearer ${localStorage.getItem("w06token")}` },
  });
  if (!result.ok) return;
  conversation.replaceChildren();
  for (const turn of await result.json()) {
    addBubble(turn.user_message, "user");
    addBubble(turn.response_html || turn.assistant_message, "assistant", !!turn.response_html);
  }
}

async function sendMessage(event) {
  event.preventDefault();
  const text = message.value.trim();
  if (!text) return;
  addBubble(text, "user");
  message.value = "";
  notice.textContent = "Working…";
  try {
    const response = await fetch("/chat/turn", {
      method: "POST",
      headers: {
        Authorization: `Bearer ${localStorage.getItem("w06token")}`,
        "Content-Type": "application/json",
      },
      body: JSON.stringify({ session_id: session, message: text }),
    });
    if (!response.ok) {
      const failure = await response.json().catch(() => ({}));
      const message = response.status === 409 && failure.detail
        ? failure.detail
        : "I could not complete that request. Please try again.";
      addBubble(message);
      notice.textContent = response.status === 409 ? "Chat limit or session restriction reached." : "";
      return;
    }
    const result = await response.json();
    addBubble(
      result.response_html || result.response,
      "assistant",
      !!result.response_html,
    );
    notice.textContent = "";
  } catch {
    addBubble("I could not complete that request. Please try again.");
    notice.textContent = "";
  }
}

async function resetSession() {
  const token = localStorage.getItem("w06token");
  if (token) {
    try {
      const response = await fetch(`/chat/${session}`, {
        method: "DELETE",
        headers: { Authorization: `Bearer ${token}` },
      });
      if (!response.ok) {
        notice.textContent =
          "Could not reset the conversation. Please try again.";
        return;
      }
    } catch {
      notice.textContent =
        "Could not reset the conversation. Please try again.";
      return;
    }
  }
  const sessionResponse = await fetch("/chat/session", {
    headers: { Authorization: `Bearer ${token}` },
  });
  if (!sessionResponse.ok) {
    notice.textContent = "Could not start a new conversation. Please try again.";
    return;
  }
  const sessionData = await sessionResponse.json();
  session = sessionData.session_id;
  conversation.replaceChildren();
  notice.textContent = "New conversation started.";
}

message.addEventListener("keydown", (event) => {
  if (event.key === "Enter" && !event.shiftKey) {
    event.preventDefault();
    chatForm.requestSubmit();
  }
});
identityInfo();

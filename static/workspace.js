const params = new URLSearchParams(location.search);
let spaces = [];
function closeMenu() {
  $("rail").classList.remove("open");
  $("shade").hidden = true;
}
$("menu").onclick = () => {
  $("rail").classList.add("open");
  $("shade").hidden = false;
};
$("shade").onclick = closeMenu;
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") closeMenu();
});
let switching = false;
async function openSpace(id, removed = false) {
  if (switching) return;
  const next = Number(id);
  if (!removed && next === workspaceId) {
    tab("dashboard");
    return;
  }
  $("spacePicker").value = workspaceId || "";
  if (form.dataset.busy) {
    $("switchStatus").textContent = "Wait for the current post to finish saving.";
    $("switchStatus").hidden = false;
    return;
  }
  switching = true;
  closeMenu();
  $("studio").inert = true;
  $("switchStatus").textContent = "Opening workspace…";
  $("switchStatus").hidden = false;
  try {
    const updated = await api("workspaces", undefined, null);
    if (!updated) return;
    const current = updated.find(w => w.id === next) || (removed ? updated[0] : null);
    if (!current && !removed) throw Error("This workspace is no longer available.");
    const snapshot = current ? await api("state", undefined, current.id) : null;
    if (current && !snapshot) return;
    if (data && snapshot && data.email !== snapshot.email) return location.replace("/");
    if (data) reset();
    for (const node of document.querySelectorAll("#studio .inline-message")) {
      node.hidden = true;
      node.textContent = "";
    }
    delete form.dataset.previous;
    delete form.dataset.request;
    $("spaceName").value = "";
    spaces = updated;
    workspaceId = current?.id;
    data = undefined;
    for (const key of Array.from(params.keys())) params.delete(key);
    if (removed) params.set("removed","1");
    if (workspaceId) params.set("workspace", String(workspaceId));
    renderSpaces(current);
    if (current) {
      $("workspaceTitle").textContent = current.name;
      $("spacePicker").value = current.id;
      renderState(snapshot);
    } else {
      $("workspaceTitle").textContent = "";
      $("mode").textContent = "";
      $("team").hidden = true;
      for (const id of ["cards","list","dest","users","feed","recent","dashAccounts","numbers"])
        if ($(id)) $(id).replaceChildren();
    }
    history.replaceState({}, "", workspaceId ? "/?workspace=" + workspaceId : "/");
    tab(removed || !current ? "spaces" : "dashboard");
    $("switchStatus").hidden = true;
  } catch (e) {
    if (removed) return location.replace("/");
    $("switchStatus").textContent = e.message || "Unable to open workspace. Try again.";
  } finally {
    $("studio").inert = false;
    switching = false;
  }
}
$("spacePicker").onchange = (e) => openSpace(e.target.value);
$("newSpace").onsubmit = async (e) => {
  e.preventDefault();
  const button = e.target.querySelector("button");
  button.disabled = true;
  try {
    const space = await api("workspaces", {
      name: $("spaceName").value.trim(),
    });
    if (space) await openSpace(space.id);
  } catch (error) {
    $("spaceMessage").textContent = error.message;
    $("spaceMessage").hidden = false;
  } finally {
    button.disabled = false;
  }
};
function renderDashboard(s) {
  const jobs = s.posts.flatMap((post) => post.jobs);
  const stats = [
    ["Accounts", s.accounts.length],
    ["Drafts", s.posts.filter((p) => p.draft).length],
    ["Queued", jobs.filter((j) => j.status === "queued").length],
    [
      "Needs attention",
      jobs.filter((j) => ["failed", "verify"].includes(j.status)).length,
    ],
  ];
  $("numbers").innerHTML = stats
    .map(
      ([label, value]) =>
        '<div class="card"><small>' +
        label +
        "</small><strong>" +
        value +
        "</strong></div>",
    )
    .join("");
  $("dashAccounts").innerHTML =
    s.accounts
      .map(
        (a) => '<div class="row">' + logo(a.platform) + esc(a.name) + "</div>",
      )
      .join("") || "<p>Connect your first social account to start posting.</p>";
  $("write").hidden = !s.accounts.length;
  $("recent").innerHTML =
    s.posts
      .slice(0, 5)
      .map(
        (p) =>
          '<div class="row"><span>' +
          esc((p.title || p.caption || "Post #" + p.id).slice(0, 68)) +
          "</span><small>" +
          (p.draft ? "Draft" : p.jobs.map((j) => esc(j.status)).join(" · ")) +
          "</small></div>",
      )
      .join("") || "<p>Your latest posts will appear here.</p>";
}
function renderSpaces(current) {
  for (const button of document.querySelectorAll("nav button")) {
    button.disabled = !current && button.dataset.tab !== "spaces";
  }
  $("spacePicker").disabled = !current;
  $("spacePicker").replaceChildren(
    ...spaces.map((w) => new Option(w.name, w.id)),
  );
  $("spaceStatus").textContent = (params.has("removed") ? "Workspace deleted. " : "") +
    (spaces.length ? "Manage your workspaces and connected accounts." : "Create a workspace above to get started.");
  $("spaceList").replaceChildren(
    ...spaces.map((w) => {
      const button = document.createElement("button");
      button.textContent = w.name;
      button.onclick = () => openSpace(w.id);
      const row = document.createElement("div");
      row.className = "workspace-row";
      button.className = "space-open";
      const remove = document.createElement("button");
      remove.className = "space-remove";
      remove.type = "button";
      remove.textContent = "Delete";
      remove.setAttribute("aria-label", "Delete workspace " + w.name);
      remove.onclick = () => confirmSpace(w);
      row.append(button,remove);
      return row;
    }),
  );
}
async function startStudio(afterLogin = false) {
  spaces = await api("workspaces");
  if (!spaces) {
    if (afterLogin) throw Error("Session could not start. Allow cookies for this site and sign in again.");
    return;
  }
  $("gate").hidden = true;
  $("logout").hidden = false;
  const current = params.has("workspace")
    ? spaces.find((w) => w.id === Number(params.get("workspace")))
    : spaces[0];
  renderSpaces(current);
  if (!current) {
    if (params.has("workspace")) {
      $("spaceStatus").textContent = "That workspace is unavailable. Choose another workspace or create one.";
      $("spacePicker").selectedIndex = -1;
    }
    $("studio").hidden = false;
    return tab("spaces");
  }
  workspaceId = current.id;
  $("spacePicker").value = current.id;
  $("workspaceTitle").textContent = current.name;
  await refresh();
  if (!data) return;
  tab(params.has("removed") ? "spaces" : params.has("result") ? "channels" : "dashboard");
  if (params.has("result")) {
    const result = params.get("result");
    note(
      data.notice ||
        {
          connected: "Accounts connected",
          cancelled: "Login cancelled",
          chooseOne: "Choose one channel during consent",
        }[result] ||
        "Connection failed.",
      result === "connected" ? "success" : "error",
    );
  }
  history.replaceState({}, "", "/?workspace=" + workspaceId);
}
let mode = "login";
let challenge;


function setReveal(visible) {
  for (const id of ["password", "confirmPassword"])
    $(id).type = visible ? "text" : "password";
  $("showPass").textContent = visible ? "Hide password" : "Show password";
  $("showPass").setAttribute("aria-pressed", String(visible));
}
$("showPass").onclick = () => setReveal($("password").type === "password");
function showAuth(next) {
  mode = next;
  if (next !== "verify") {
    challenge = undefined;
    $("otp").value = "";
    $("confirmPassword").value = "";
    $("consent").checked = false;
  }
  setReveal(false);
  $("showPass").hidden = next === "verify";
  $("authHint").textContent = next === "login" ? "Sign in with your email and password." :
    next === "verify" ? "Enter the latest six-digit code. Check Spam if it’s missing." :
    "We’ll email you a code to verify your new account.";
  $("password").minLength = next === "login" ? 1 : 10;
  $("password").placeholder = next === "login" ? "Enter your password" : "At least 10 characters";
  $("password").disabled = next === "verify";
  $("confirmPassword").disabled = next !== "send-code";
  const verifying = mode === "verify";
  const creating = mode === "send-code";
  $("authTitle").textContent = verifying
    ? "Verify your email"
    : creating
      ? "Create an account"
      : "Welcome back";
  $("go").textContent = verifying
    ? "Verify and continue"
    : creating
      ? "Send email OTP"
      : "Sign in";
  $("switch").textContent = verifying
    ? "Edit email or password"
    : creating
      ? "Back to sign in"
      : "Create an account";
  $("signupFields").hidden = !creating;
  $("consent").required = $("confirmPassword").required = creating;
  $("loginEmail").readOnly = verifying;
  $("password").parentElement.hidden = verifying;
  $("password").autocomplete =
    mode === "login" ? "current-password" : "new-password";
  $("codeBox").hidden = $("resend").hidden = !verifying;
  $("otp").disabled = !verifying;
  $("otp").required = verifying;
  $("otp").value = "";
  note("");
  if (verifying) $("otp").focus();
}

$("switch").onclick = () =>
  showAuth(mode === "send-code" ? "login" : "send-code");
async function submitAuth(action) {
  if (
    action === "send-code" &&
    $("password").value !== $("confirmPassword").value
  )
    return note("Passwords must match.", "error");
  if ($("go").disabled) return;
  const body = {
    email: $("loginEmail").value.trim(),
    password: $("password").value,
    accepted: $("consent").checked,
  };
  if (action === "verify")
    Object.assign(body, { challenge, code: $("otp").value });
  const previous = $("go").textContent;
  const from = mode;
  $("go").disabled = $("switch").disabled = $("resend").disabled = true;
  $("go").textContent = action === "login" ? "Signing in…" : action === "verify" ? "Verifying…" : "Sending code…";
  $("auth").setAttribute("aria-busy", "true");
  note("");
  try {
    const result = await api("auth/" + action, body);
    if (action !== "send-code") {
      if (!result?.signed_in) throw Error("Sign-in failed. Try again.");
      $("auth").reset();
      showAuth("login");
      history.replaceState({}, "", "/");
      for (const key of Array.from(params.keys())) params.delete(key);
      await bootStudio(true);
      return;
    }
    challenge = result.challenge;
    showAuth("verify");
    note(
      "Check " +
        body.email +
        " for a six-digit code. It expires in 10 minutes.",
    );
    $("resend").textContent = "Resend code";
  } finally {
    $("auth").removeAttribute("aria-busy");
    if (from === mode) $("go").textContent = previous;
    $("go").disabled = $("switch").disabled = false;
    $("resend").disabled = false;
  }
}
$("resend").onclick = () => run(() => submitAuth("send-code"));
$("auth").onsubmit = (e) => {
  e.preventDefault();
  run(() => submitAuth(mode));
};
showAuth("login");
async function bootStudio(afterLogin = false) {
  $("boot").hidden = false;
  $("bootRetry").hidden = true;
  $("bootStatus").textContent = "Opening your workspace…";
  $("gate").hidden = $("studio").hidden = true;
  $("go").disabled = $("switch").disabled = true;
  try {
    await startStudio(afterLogin);
    $("boot").hidden = true;
  } catch (error) {
    if (!$("gate").hidden) return note(error.message, "error");
    $("studio").hidden = true;
    $("boot").hidden = false;
    $("bootStatus").textContent = "Could not load your workspace. Check your connection and try again.";
    $("bootRetry").hidden = false;
  } finally {
    $("go").disabled = $("switch").disabled = false;
  }
}
$("bootRetry").onclick = () => location.reload();
window.addEventListener("pagehide", () => {
  $("studio").hidden = $("gate").hidden = true;
  $("boot").hidden = false;
});
window.addEventListener("pageshow", e => {
  if (e.persisted) location.reload();
});
bootStudio();

let targetSpace, deletingSpace = false;
function confirmSpace(space) {
  targetSpace = space;
  $("deleteForm").reset();
  $("deleteName").textContent = space.name;
  $("deleteError").hidden = true;
  $("eraseSpace").disabled = true;
  $("deleteSpace").showModal();
  $("nameCheck").focus();
}
$("deleteForm").oninput = () => {
  $("eraseSpace").disabled = deletingSpace || !targetSpace ||
    $("nameCheck").value !== targetSpace.name || !$("passwordCheck").value;
};
$("keepSpace").onclick = () => $("deleteSpace").close();
$("deleteSpace").oncancel = e => { if (deletingSpace) e.preventDefault(); };
$("deleteSpace").onclose = () => {
  $("deleteForm").reset();
  targetSpace = null;
};
$("deleteForm").onsubmit = async e => {
  e.preventDefault();
  if (!targetSpace || deletingSpace || $("eraseSpace").disabled) return;
  deletingSpace = true;
  $("eraseSpace").disabled = $("keepSpace").disabled = true;
  $("eraseSpace").textContent = "Deleting…";
  $("deleteError").hidden = true;
  try {
    const result = await api("workspaces/" + targetSpace.id + "/delete", {
      name: $("nameCheck").value, password: $("passwordCheck").value
    });
    if (!result?.deleted) return location.replace("/");
    const keep = workspaceId === targetSpace.id ? 0 : workspaceId;
    $("deleteSpace").close();
    await openSpace(keep, true);
  } catch (error) {
    $("deleteError").hidden = false;
    $("deleteError").textContent = error.message || "Check Workspaces before retrying.";
    $("passwordCheck").focus();
  } finally {
    $("passwordCheck").value = "";
    $("keepSpace").disabled = false;
    $("eraseSpace").textContent = "Delete permanently";
    deletingSpace = false;
    $("deleteForm").oninput();
  }
};

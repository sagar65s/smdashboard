const params = new URLSearchParams(location.search);
let spaces = [];
function closeMenu() {
  $("rail").classList.remove("open");
  $("shade").hidden = true;
  $("menu").setAttribute("aria-expanded", "false");
}
$("menu").onclick = () => {
  $("rail").classList.add("open");
  $("shade").hidden = false;
  $("menu").setAttribute("aria-expanded", "true");
};
$("shade").onclick = closeMenu;
const narrowRail = matchMedia("(max-width: 850px)");
function updateRailToggle() {
  const collapsed = $("studio").classList.contains("rail-collapsed");
  const text = narrowRail.matches ? "Close navigation" : collapsed ? "Expand sidebar" : "Collapse sidebar";
  $("rail-toggle").title = text;
  $("rail-toggle").setAttribute("aria-label", text);
  $("rail-toggle").setAttribute("aria-expanded", String(narrowRail.matches || !collapsed));
}
try { $("studio").classList.toggle("rail-collapsed", localStorage.getItem("cruxhub-rail") === "collapsed"); } catch {}
updateRailToggle();
narrowRail.addEventListener("change",()=>{closeMenu();updateRailToggle();});
$("rail-toggle").onclick = () => {
  if (narrowRail.matches) { closeMenu(); $("menu").focus(); return; }
  const collapsed = $("studio").classList.toggle("rail-collapsed");
  try { localStorage.setItem("cruxhub-rail", collapsed ? "collapsed" : "expanded"); } catch {}
  updateRailToggle();
};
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
    window.aiReset?.();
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
function setReveal(visible) {
  for (const id of ["password","confirmPassword"]) $(id).type = visible ? "text" : "password";
  $("showPass").textContent = visible ? "Hide password" : "Show password";
  $("showPass").setAttribute("aria-pressed",String(visible));
}
$("showPass").onclick = () => setReveal($("password").type === "password");
const authViews = {
  login: ["Welcome back","Sign in with your verified email. New here? Choose Create an account below.","Sign in","Signing in…"],
  register: ["Create an account","Verify your email, then sign in to open your private workspace. No invitation needed.","Send verification link","Creating account…"],
  resend: ["Verify your email","Enter your sign-in details to request a new verification link.","Send another link","Sending link…"],
  reset: ["Reset your password","Enter your account email to receive a password reset link.","Send reset link","Sending link…"]
};
function showAuth(next, email = $("loginEmail").value) {
  mode = next;
  const creating = mode === "register", resetting = mode === "reset";
  $("auth").reset();
  $("loginEmail").value = email;
  setReveal(false);
  $("authTitle").textContent = authViews[mode][0];
  $("authHint").textContent = authViews[mode][1];
  $("go").textContent = authViews[mode][2];
  $("signupFields").hidden = !creating;
  $("loginHelp").hidden = mode !== "login";
  $("password").parentElement.hidden = $("password").disabled = $("showPass").hidden = resetting;
  $("password").required = !resetting;
  $("password").minLength = creating ? 10 : 1;
  $("password").autocomplete = creating ? "new-password" : "current-password";
  $("password").placeholder = creating ? "At least 10 characters" : "Enter your password";
  $("confirmPassword").disabled = $("consent").disabled = !creating;
  $("confirmPassword").required = $("consent").required = creating;
  $("switch").textContent = mode === "login" ? "Create an account" : "Back to sign in";
  note("");
}
$("switch").onclick = () => showAuth(mode === "login" ? "register" : "login");
$("forgot").onclick = () => showAuth("reset");
$("resend").onclick = () => showAuth("resend");
async function submitAuth() {
  if ($("go").disabled) return;
  const action = mode;
  if (action === "register" && $("password").value !== $("confirmPassword").value)
    return note("Passwords must match.","error");
  const body = {email:$("loginEmail").value.trim()};
  if (action !== "reset") body.password = $("password").value;
  if (action === "login") body.create_workspace = true;
  if (action === "register") body.accepted = $("consent").checked;
  const buttons = $("auth").querySelectorAll("button");
  buttons.forEach(el => el.disabled = true);
  $("go").textContent = authViews[action][3];
  $("auth").setAttribute("aria-busy","true");
  note("");
  try {
    const result = await api("auth/" + action,body,null);
    if (action !== "login") {
      if (!result?.message) throw Error("No confirmation received. Check your inbox.");
      history.replaceState({}, "", "/login");
      showAuth("login",body.email);
      note(result.message,"success");
      return;
    }
    if (!result?.signed_in) throw Error("Sign-in failed. Try again.");
    sessionEvents?.postMessage("signed-in");
    showAuth("login","");
    history.replaceState({}, "", "/");
    for (const key of Array.from(params.keys())) params.delete(key);
    await bootStudio(true);
  } finally {
    $("auth").removeAttribute("aria-busy");
    $("go").textContent = authViews[mode][2];
    buttons.forEach(el => el.disabled = false);
  }
}
$("auth").onsubmit = e => { e.preventDefault();run(submitAuth); };
showAuth(location.pathname === "/signup" ? "register" : "login");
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
    if (result?.warning) window.alert(result.warning);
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

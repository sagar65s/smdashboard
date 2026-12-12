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
function openSpace(id) {
  location.assign("/?workspace=" + Number(id));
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
    if (space) openSpace(space.id);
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
async function startStudio(afterLogin = false) {
  spaces = await api("workspaces");
  if (!spaces) {
    if (afterLogin) throw Error("Session could not start. Allow cookies for this site and sign in again.");
    return;
  }
  $("gate").hidden = true;
  $("studio").hidden = false;
  $("logout").hidden = false;
  const current =
    spaces.find((w) => w.id === Number(params.get("workspace"))) || spaces[0];
  for (const button of document.querySelectorAll("nav button")) {
    button.disabled = !current && button.dataset.tab !== "spaces";
  }
  $("spacePicker").disabled = !current;
  $("spacePicker").replaceChildren(
    ...spaces.map((w) => new Option(w.name, w.id)),
  );
  $("spaceList").replaceChildren(
    ...spaces.map((w) => {
      const button = document.createElement("button");
      button.textContent = w.name;
      button.onclick = () => openSpace(w.id);
      return button;
    }),
  );
  if (!current) return tab("spaces");
  workspaceId = current.id;
  $("spacePicker").value = current.id;
  $("workspaceTitle").textContent = current.name;
  await refresh();
  if (!data) return;
  tab(params.has("result") ? "channels" : "dashboard");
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
let resendTimer;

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
    clearInterval(resendTimer);
    resendTimer = null;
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
      clearInterval(resendTimer);
      resendTimer = null;
      $("auth").reset();
      showAuth("login");
      history.replaceState({}, "", "/");
      for (const key of Array.from(params.keys())) params.delete(key);
      await startStudio(true);
      return;
    }
    challenge = result.challenge;
    showAuth("verify");
    note(
      "Check " +
        body.email +
        " for a six-digit code. It expires in 10 minutes.",
    );
    clearInterval(resendTimer);
    let seconds = 60;
    $("resend").textContent = "Resend in 60s";
    resendTimer = setInterval(() => {
      seconds--;
      $("resend").textContent = seconds
        ? "Resend in " + seconds + "s"
        : "Resend code";
      if (!seconds) {
        clearInterval(resendTimer);
        resendTimer = null;
        $("resend").disabled = false;
      }
    }, 1000);
  } finally {
    $("auth").removeAttribute("aria-busy");
    if (from === mode) $("go").textContent = previous;
    $("go").disabled = $("switch").disabled = false;
    $("resend").disabled = Boolean(resendTimer);
  }
}
$("resend").onclick = () => run(() => submitAuth("send-code"));
$("auth").onsubmit = (e) => {
  e.preventDefault();
  run(() => submitAuth(mode));
};
showAuth("login");
window.addEventListener("pageshow", (event) => {
  if (event.persisted) location.reload();
});
$("go").disabled = $("switch").disabled = true;
run(() => startStudio()).finally(() => {
  $("go").disabled = $("switch").disabled = false;
});

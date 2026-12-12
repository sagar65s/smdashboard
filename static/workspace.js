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
async function startStudio() {
  spaces = await api("workspaces");
  if (!spaces) return;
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
let confirmation;
let firebaseAuth;
let sdk;
let captcha;
async function loadPhoneAuth() {
  const config = await api("auth/config");
  if (!config || !Object.values(config).every(Boolean)) {
    throw Error(
      "Phone sign-in needs Firebase setup. Contact the Studio administrator.",
    );
  }
  const base = "https://www.gstatic.com/firebasejs/11.10.0/";
  const app = await import(base + "firebase-app.js");
  sdk = await import(base + "firebase-auth.js");
  firebaseAuth = sdk.initializeAuth(app.initializeApp(config), {
    persistence: sdk.inMemoryPersistence,
  });
  captcha = new sdk.RecaptchaVerifier(firebaseAuth, "captcha", {
    size: "invisible",
  });
}
$("retryOtp").onclick = () => location.reload();
$("auth").onsubmit = (e) => {
  e.preventDefault();
  run(async () => {
    if (!confirmation) {
      const phone = $("phone").value.replace(/[\s()-]/g, "");
      if (!/^\+[1-9]\d{7,14}$/.test(phone))
        throw Error(
          "Include the country code, for example +91 followed by your number.",
        );
      if (!captcha) await loadPhoneAuth();
      try {
        confirmation = await sdk.signInWithPhoneNumber(
          firebaseAuth,
          phone,
          captcha,
        );
      } catch (error) {
        captcha.clear();
        captcha = new sdk.RecaptchaVerifier(firebaseAuth, "captcha", {
          size: "invisible",
        });
        throw Error(
          "SMS could not be sent. Check the number and try again. " +
            (error.code || ""),
        );
      }
      $("phone").readOnly = true;
      $("codeBox").hidden = $("retryOtp").hidden = false;
      $("otp").required = true;
      $("go").textContent = "Verify and continue";
      $("otp").focus();
      note("Enter the six digits sent by SMS.");
      return;
    }
    const body = { accepted: $("consent").checked };
    if ($("legacy").open) {
      body.email = $("oldEmail").value.trim();
      body.password = $("oldPassword").value;
      if (!body.email || !body.password)
        throw Error("Enter your old login or close the linking section.");
    }
    try {
      const result =
        firebaseAuth.currentUser ||
        (await confirmation.confirm($("otp").value)).user;
      body.token = await result.getIdToken();
    } catch (error) {
      throw Error(
        "Check the SMS code or request another. " + (error.code || ""),
      );
    }
    await api("auth/firebase", body);
    location.replace("/");
  }, $("go"));
};
$("go").disabled = false;
window.addEventListener("pageshow", (event) => {
  if (event.persisted) location.reload();
});
run(startStudio);

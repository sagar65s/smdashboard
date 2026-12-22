const $ = (id) => document.getElementById(id),
  form = $("post"),
  field = (k) => form.elements.namedItem(k);
const esc = (x) =>
  String(x ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
const networks = {
  facebook: "Facebook Page",
  instagram: "Instagram",
  youtube: "YouTube",
  linkedin: "LinkedIn",
  telegram: "Telegram Channel",
  threads: "Threads",
};
const logo = (p) =>
  '<i class="' +
  p +
  '">' +
  { facebook: "f", instagram: "◎", youtube: "▶", linkedin: "in", telegram: "➤", threads: "@" }[p] +
  "</i> ";
let data,
  workspaceId,
  page = "dashboard",
  blob,
  prior;
const imageEditor = new ComposeImageEditor({
  onChange: () => {
    closeReview();
    visual();
    if (data) preview();
  },
  onError: note,
});
$("open-editor").onclick = () => imageEditor.open();
$("undo-image").onclick = () => imageEditor.restoreOriginal();

function isVideo(file) {
  return Boolean(
    file && (file.type === "video/mp4" || /\.mp4$/i.test(file.name)),
  );
}

const uploadZone = $("upload-zone");
uploadZone.addEventListener("dragover", (event) => {
  event.preventDefault();
  uploadZone.classList.add("is-dragging");
});
uploadZone.addEventListener("dragleave", () => {
  uploadZone.classList.remove("is-dragging");
});
uploadZone.addEventListener("drop", (event) => {
  event.preventDefault();
  uploadZone.classList.remove("is-dragging");
  const files = event.dataTransfer.files;
  if (files.length !== 1) return note("Drop one JPG, PNG or MP4 at a time.");
  const file = files[0];
  if (data && postContent(selectedAccounts()).youtube && !isVideo(file)) {
    return note("YouTube is selected. Drop an MP4 video.", "error");
  }
  if (!/\.(jpg|jpeg|png|mp4)$/i.test(file.name)) {
    return note("Choose a JPG, PNG or MP4.");
  }
  if (file.size > 100_000_000) return note("Choose a file up to 100 MB.");
  field("file").files = files;
  field("file").dispatchEvent(new Event("change", { bubbles: true }));
});

const themeButton = $("theme");
const themeKey = "cruxhub-theme";
function setTheme(theme) {
  const dark = theme === "dark";
  document.documentElement.dataset.theme = dark ? "dark" : "light";
  themeButton.setAttribute("aria-pressed", String(dark));
  $("theme-label").textContent = dark ? "Light mode" : "Dark mode";
  themeButton.title = $("theme-label").textContent;
  themeButton.setAttribute("aria-label", themeButton.title);
}
let savedTheme;
try {
  savedTheme = localStorage.getItem(themeKey);
} catch {
  savedTheme = null;
}
setTheme(
  savedTheme ||
    (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light"),
);
themeButton.onclick = () => {
  const next =
    document.documentElement.dataset.theme === "dark" ? "light" : "dark";
  setTheme(next);
  try {
    localStorage.setItem(themeKey, next);
  } catch {
    // The active theme can still be used when storage is unavailable.
  }
};

let frame = "original";
function selectFrame(next) {
  frame = next;
  for (const button of $("preview-layout").querySelectorAll("button")) {
    button.setAttribute("aria-pressed", String(button.dataset.frame === next));
  }
}
$("preview-layout").onclick = (event) => {
  const button = event.target.closest("[data-frame]");
  if (!button) return;
  selectFrame(button.dataset.frame);
  $("visual").dataset.frame = frame;
};

function note(msg, kind = "info") {
  const id = data
    ? {
        compose: "compose-message",
        channels: "feedback",
        history: "history-message",
        admin: "admin-message",
      }[page]
    : "auth-message";
  const message = $(id);
  if (!message) return;
  message.textContent = msg;
  message.dataset.kind = kind;
  message.hidden = !msg;
  if (msg && kind === "error") {
    message.tabIndex = -1;
    message.focus({ preventScroll: true });
    message.scrollIntoView({ block: "nearest" });
  }
}

function askAction(message) {
  const dialog = $("confirm-action");
  if (dialog.open) return Promise.resolve(false);
  $("confirm-action-text").textContent = message;
  dialog.returnValue = "cancel";
  return new Promise((resolve) => {
    dialog.addEventListener(
      "close",
      () => resolve(dialog.returnValue === "confirm"),
      { once: true },
    );
    dialog.showModal();
  });
}

async function api(path, body, scope = workspaceId) {
  const r = await fetch(
    "/" + path + (scope ? "?workspace=" + scope : ""),
    body === undefined
      ? {}
      : {
          method: "POST",
          headers: { "X-Crux": "1" },
          body: body instanceof FormData ? body : JSON.stringify(body),
        },
  );
  if (r.status === 401) {
    $("studio").hidden = true;
    $("logout").hidden = true;
    $("email").textContent = "";
    if (data || workspaceId) {
      data = null;
      workspaceId = undefined;
      location.replace("/");
      throw Error("Session expired. Please sign in again.");
    }
    $("gate").hidden = false;
    $("boot").hidden = true;
    return;
  }
  if (!r.ok) {
    const err = await r.json().catch(() => ({}));
    throw Error(err.detail || "Request failed. Check the server.");
  }
  return r.json();
}
async function run(fn, button) {
  if (button) button.disabled = true;
  try {
    await fn();
  } catch (e) {
    note(
      e instanceof TypeError
        ? "Could not reach Cruxhub. Check the server and network, then retry."
        : e.message,
      "error",
    );
  } finally {
    if (button) button.disabled = false;
  }
}
// Tabs on the same browser share the HttpOnly session cookie.
// Clear stale account screens promptly when the active identity changes.
let sessionEvents;
try {
  sessionEvents = new BroadcastChannel("cruxhub-studio-session");
  sessionEvents.onmessage = () => {
    $("studio").hidden = true;
    document.querySelectorAll("dialog[open]").forEach(dialog => dialog.close());
    location.replace("/");
  };
} catch { /* Browser does not allow cross-tab messaging. Server checks still apply. */ }
$("logout").onclick = () =>
  run(async () => {
    await api("auth/logout", {});
    sessionEvents?.postMessage("signed-out");
    location.replace("/");
  });
function tab(next) {
  if (!workspaceId) next = "spaces";
  closeMenu();
  page = next;
  for (const b of document.querySelectorAll("nav button[data-tab]")) {
    $(b.dataset.tab).hidden = b.dataset.tab !== page;
    b.classList.toggle("active", b.dataset.tab === page);
  }
  scrollTo(0, 0);
  $("rail-chats").hidden = page !== "agent";
  if(page !== "agent") $("rail-search").disabled = !workspaceId;
  if (page === "agent") window.aiOpen?.();
}
function media(p, url) {
  if (url.startsWith("/preview/")) url += "?workspace=" + workspaceId;
  return p.media.endsWith(".mp4")
    ? '<video controls src="' + url + '"></video>'
    : '<img alt="Attached post" src="' + url + '">';
}
function selectedAccounts() {
  const ids = new Set(new FormData(form).getAll("account").map(Number));
  return data.accounts.filter((account) => ids.has(account.id));
}

function postContent(accounts) {
  const platforms = new Set(accounts.map((account) => account.platform));
  const file = imageEditor.applied?.file || field("file").files[0];
  const saved = field("remove").checked ? "" : prior?.media || "";
  return {
    linkedin: platforms.has("linkedin"),
    threads: platforms.has("threads"),
    telegram: platforms.has("telegram"),
    facebook: platforms.has("facebook"),
    youtube: platforms.has("youtube"),
    instagram: platforms.has("instagram"),
    file,
    saved,
    attached: Boolean(file || saved),
    video: file ? isVideo(file) : saved.endsWith(".mp4"),
    caption: field("caption").value.trim(),
    title: field("title").value.trim(),
    kids: field("kids").value,
  };
}

function textLimits(c) {
  return [
    c.threads && ["Threads", 500],
    c.telegram && ["Telegram", c.attached ? 1024 : 4096],
    c.linkedin && ["LinkedIn", 3000],
  ].filter(Boolean);
}
function requirementsFor(content) {
  const requirements = [];
  if (content.youtube) {
    requirements.push(
      { field: "title", name: "Video title", ready: Boolean(content.title) },
      {
        field: "kids",
        name: "Made for kids selection",
        ready: Boolean(content.kids),
      },
      { field: "file", name: "MP4 video", ready: content.video },
    );
  } else if (content.instagram) {
    requirements.push({
      field: "file",
      name: "JPG, PNG or MP4",
      ready: content.attached,
    });
  } else if ((content.facebook || content.linkedin || content.threads || content.telegram) && !content.attached) {
    requirements.push({
      field: "caption",
      name: "Post text",
      ready: Boolean(content.caption),
    });
  }
  return requirements;
}

function setSelected(checked) {
  closeReview();
  for (const checkbox of $("dest").querySelectorAll("input")) {
    checkbox.checked = checked && !checkbox.disabled;
  }
  note("");
  preview();
}

$("choose").onclick = () => setSelected(true);
$("clear-destinations").onclick = () => setSelected(false);
$("clear-attachment").onclick = () => {
  field("file").value = "";
  if (prior?.media) field("remove").checked = true;
  closeReview();
  visual();
  preview();
};
$("blog").onchange = async () => {
  const file = $("blog").files[0];
  if (!file) return;
  $("blog").value = "";
  if (!/\.(txt|md)$/i.test(file.name) || file.size > 30000)
    return note("Choose a short UTF-8 .txt or .md file.");
  try {
    const text = new TextDecoder("utf-8", { fatal: true })
      .decode(await file.arrayBuffer())
      .trim();
    if (!text || text.includes("\0") || text.length > 5000)
      return note(
        "Use an excerpt up to 5,000 characters. Your existing caption is unchanged.",
      );
    if (
      field("caption").value &&
      !(await askAction("Replace your current caption with the imported text?"))
    )
      return;
    field("caption").value = text;
    closeReview();
    preview();
  } catch {
    note("Cannot read the file. Save it as UTF-8 text.");
  }
};
function preview() {
  const targets = selectedAccounts();
  const content = postContent(targets);
  const { facebook, youtube, instagram, attached, video, caption } = content;
  const any = targets.length > 0;
  const showTitle = youtube || (facebook && video);
  const needsText = any && !youtube && !instagram && !attached;
  const needsMedia = youtube || instagram;
  const readyCount = data.accounts.filter((account) =>
    data.ready.includes(account.platform),
  ).length;

  $("choose").disabled = readyCount === 0 || readyCount === targets.length;
  $("clear-destinations").hidden = !any;
  $("eligibility").textContent = any
    ? `${targets.length} ${targets.length === 1 ? "account" : "accounts"} selected`
    : readyCount
      ? "Choose where you want this post to go."
      : "";

  $("compose-fields").hidden = !any;
  $("compose-preview").hidden = !any;
  $("compose-delivery").hidden = !any;
  $("select-first").hidden = any;
  $("title-field").hidden = !showTitle;
  $("title-label").textContent = youtube
    ? "YouTube video title"
    : "Facebook video title · optional";
  $("title-required").hidden = !youtube;
  field("title").disabled = !showTitle;
  field("title").setAttribute("aria-required", String(youtube));
  $("yt").hidden = !youtube;
  $("yt").disabled = !youtube;

  $("caption-label").textContent = youtube
    ? targets.every((account) => account.platform === "youtube")
      ? "Video description · optional"
      : "Shared caption / video description · optional"
    : needsText
      ? "Post text"
      : "Caption · optional";
  $("caption-required").hidden = !needsText;
  field("caption").setAttribute("aria-required", String(needsText));
  field("caption").placeholder = youtube
    ? "Describe the video"
    : "What would you like to share?";
  if (!any) $("caption-count").textContent = "";
  else {
    const counts = textLimits(content).map(([name,max]) => `${[...caption].length} / ${max} for ${name}`);
    $("caption-count").classList.toggle("over-limit", textLimits(content).some(([,limit])=>[...caption].length>limit));
    if (instagram)
      counts.push(`${[...caption].length} / 2,200 characters for Instagram`);
    if (youtube)
      counts.push(
        `${new TextEncoder().encode(caption).length} / 5,000 bytes for YouTube`,
      );
    $("caption-count").textContent =
      counts.join(" · ") || `${caption.length} / 5,000 characters`;
  }

  $("upload-label").textContent = youtube ? "MP4 video" : "Photo or video";
  $("upload-required").hidden = !needsMedia;
  $("upload-help").textContent = youtube
    ? "Choose or drop one MP4 up to 100 MB."
    : instagram
      ? "Choose or drop one JPG, PNG or MP4 up to 100 MB. Instagram adjusts the framing."
      : "Optional with text. Choose or drop one JPG, PNG or MP4 up to 100 MB.";
  if (content.telegram) $("upload-help").textContent = youtube ? "Choose one MP4 up to 50 MB for Telegram." : "Telegram accepts one photo or an MP4 up to 50 MB. A media caption can have 1,024 characters.";
  if (content.linkedin) $("upload-help").textContent += " LinkedIn posts are public on your personal profile.";
  field("file").accept = youtube
    ? ".mp4,video/mp4"
    : ".jpg,.jpeg,.png,.mp4,image/jpeg,image/png,video/mp4";
  field("file").setAttribute(
    "aria-required",
    String(needsMedia && !(youtube ? video : attached)),
  );
  $("image-tools").hidden = youtube || !imageEditor.source;
  $("attachment").hidden = !attached;
  $("attachment-name").textContent =
    content.file?.name || (content.saved ? "Saved draft attachment" : "");

  if (youtube && attached && !video) {
    $("attachment-name").textContent =
      (content.file?.name || "Saved draft attachment") +
      " · Replace with MP4 for YouTube.";
  }

  $("required-list").replaceChildren(
    ...requirementsFor(content).map(({ name, ready }) => {
      const item = document.createElement("li");
      const status = document.createElement("span");
      status.className = "requirement-status";
      status.textContent = ready ? "Ready" : "Needed";
      item.dataset.ready = String(ready);
      item.append(name, status);
      return item;
    }),
  );
  $("requirements").hidden = !any || !$("required-list").childElementCount;

  $("targets").innerHTML = targets
    .map((a) => logo(a.platform) + esc(a.name))
    .join(" ");
  const size = imageEditor.dimensions();
  const mediaNote = $("media-delivery");
  mediaNote.textContent = !instagram
    ? ""
    : video
      ? "Instagram prepares a portrait Reel and fits the entire video inside it."
      : size && !instagramImageRatio(...size)
        ? "Instagram will add space around this photo to fit the feed."
        : "";
  mediaNote.hidden = !mediaNote.textContent;
  $("pc").textContent = caption;
  $("pt").textContent = showTitle ? field("title").value : "";
  $("publish").textContent =
    (field("when").value ? "Schedule" : "Publish") +
    " all (" +
    targets.length +
    ")";
}
function visual() {
  const original = field("file").files[0];
  const saved = prior?.media && !field("remove").checked ? prior : null;
  const savedUrl = saved ? "/preview/" + saved.id : null;
  const video = original ? isVideo(original) : saved?.media.endsWith(".mp4");
  imageEditor.setSource(video ? null : original || (savedUrl ? savedUrl + "?workspace=" + workspaceId : null));
  $("preview-layout").hidden = !video;
  $("visual").dataset.frame = video ? frame : "original";
  if (!video) selectFrame("original");
  const rendered = imageEditor.applied?.file || original;

  if (blob) URL.revokeObjectURL(blob);
  blob = rendered ? URL.createObjectURL(rendered) : null;
  $("visual").innerHTML = rendered
    ? media({ media: video ? "video.mp4" : "image.jpg" }, blob)
    : saved
      ? media(saved, savedUrl)
      : "Your media will appear here";

  $("image-tools").hidden = !imageEditor.source;
  $("open-editor").disabled = !$("image-tools").hidden && !imageEditor.image;
  $("undo-image").hidden = !imageEditor.applied;
  const size = imageEditor.dimensions();
  $("image-info").textContent = size
    ? `${size[0]} × ${size[1]} px${imageEditor.applied ? " · edited JPG" : ""}`
    : "";
}
function reset(p) {
  closeReview();
  form.reset();
  for (const input of form.querySelectorAll("[aria-invalid]"))
    input.removeAttribute("aria-invalid");
  note("");
  field("edit").value = "";
  prior = p;
  $("heading").textContent = p ? "Edit draft" : "Create a post";
  if (p) {
    field("edit").value = p.id;
    for (const k of ["title", "caption", "privacy"]) field(k).value = p[k];
    field("kids").value = p.jobs.some((job) => job.platform === "youtube")
      ? p.kids
        ? "yes"
        : "no"
      : "";
    if (p.due > Date.now() / 1000) {
      let d = new Date(p.due * 1000);
      field("when").value = new Date(d - d.getTimezoneOffset() * 60000)
        .toISOString()
        .slice(0, 16);
    }
    for (const a of document.querySelectorAll("[name=account]"))
      a.checked = p.jobs.some((j) => j.account === +a.value);
  }
  visual();
  preview();
}
let confirmed = false;
function closeReview() {
  confirmed = false;
  $("publish-review").hidden = true;
  $("publish").hidden = false;
}
$("publish-cancel").onclick = () => {
  closeReview();
  $("publish").focus();
};
$("publish-confirm").onclick = () => {
  confirmed = true;
  form.requestSubmit($("publish"));
};
$("clearForm").onclick = () => reset();
form.oninput = (event) => {
  event.target.removeAttribute("aria-invalid");
  closeReview();
  preview();
};
form.onchange = (e) => {
  closeReview();
  if (["file", "remove"].includes(e.target.name)) {
    visual();
    preview();
  }
};
form.onsubmit = (e) => {
  e.preventDefault();
  if (form.dataset.busy) return;
  const fd = new FormData(form);
  const draft = e.submitter?.value === "draft";
  const when = fd.get("when");
  const due = when ? new Date(when).getTime() / 1000 : null;
  const selected = data.accounts.filter((a) =>
    fd.getAll("account").includes(String(a.id)),
  );
  const mediaFile = imageEditor.applied?.file || field("file").files[0];
  if (imageEditor.applied) {
    fd.set("file", mediaFile);
    fd.delete("remove");
  }

  const content = postContent(selected);

  const invalid = (message, name) => {
    closeReview();
    note(message, "error");
    if (name) {
      field(name).setAttribute("aria-invalid", "true");
      field(name).focus();
    }
  };
  if (!selected.length) return invalid("Select at least one destination.");
  if (when && (!Number.isFinite(due) || due <= Date.now() / 1000)) {
    return invalid("Choose a future time or clear the schedule.", "when");
  }
  if (mediaFile?.size > 100_000_000)
    return invalid("Choose a file up to 100 MB.", "file");
  const missing = requirementsFor(content).filter((item) => !item.ready);
  if (missing.length) {
    const labels = missing.map((item) => item.name).join(", ");
    return invalid(
      "Complete these required fields: " + labels + ".",
      missing[0].field,
    );
  }
  const unready = selected.find(
    (account) => !data.ready.includes(account.platform),
  );
  if (unready && !draft)
    return invalid(
      networks[unready.platform] + " needs setup. Open Accounts to check.",
    );
  for (const [name,max] of textLimits(content)) {
    if ([...content.caption].length>max) return invalid(name+" allows up to "+max+" characters for this post.", "caption");
  }
  if (content.telegram && content.video && content.file?.size>50000000) return invalid("Choose an MP4 up to 50 MB for Telegram.","file");
  if (content.instagram && [...content.caption].length > 2200) {
    return invalid(
      "Shorten the Instagram caption to 2,200 characters.",
      "caption",
    );
  }
  if (content.youtube) {
    if (new TextEncoder().encode(content.caption).length > 5000) {
      return invalid(
        "Shorten the YouTube description to 5,000 bytes.",
        "caption",
      );
    }
    if (/[<>]/.test(content.title))
      return invalid("Remove < and > from the YouTube title.", "title");
    if (/[<>]/.test(content.caption))
      return invalid("Remove < and > from the YouTube description.", "caption");
  }

  if (!draft && !confirmed) {
    note("");
    $("publish-timing").textContent = when
      ? "Scheduled for " + new Date(when).toLocaleString()
      : "Queued for immediate delivery after confirmation.";
    $("publish-targets").replaceChildren(
      ...selected.map((account) => {
        const item = document.createElement("li");
        item.textContent = networks[account.platform] + " · " + account.name + (account.platform === "linkedin" ? " · Public profile post" : "");
        return item;
      }),
    );
    const plan = $("media-delivery").textContent;
    $("publish-media-plan").textContent = plan;
    $("publish-media-plan").hidden = !plan;
    $("publish").hidden = true;
    $("publish-review").hidden = false;
    $("publish-review").focus();
    return;
  }

  const fingerprint = JSON.stringify(
    [...fd]
      .map(([key, value]) => [
        key,
        value instanceof File
          ? [value.name, value.size, value.lastModified]
          : value,
      ])
      .concat([draft, due]),
  );
  if (form.dataset.previous !== fingerprint) {
    form.dataset.previous = fingerprint;
    form.dataset.request = crypto.randomUUID();
  }
  fd.set("request_id", form.dataset.request);
  fd.set("action", draft ? "draft" : "publish");
  fd.set("due", due === null ? "" : String(due));
  closeReview();
  form.dataset.busy = "1";
  $("publish").disabled = true;
  $("publish-confirm").disabled = true;
  note(draft ? "Saving draft…" : "Sending to the delivery queue…");
  run(async () => {
    try {
      const receipt = await api("posts", fd);
      delete form.dataset.previous;
      reset();
      tab("history");
      note(
        receipt.duplicate
          ? "This post is already in Activity."
          : draft
            ? "Draft saved."
            : when
              ? "Post scheduled. Follow delivery here."
              : "Post queued. Follow each platform’s delivery below.",
        "success",
      );
      await refresh();
    } finally {
      delete form.dataset.busy;
      $("publish").disabled = false;
      $("publish-confirm").disabled = false;
    }
  }, e.submitter);
};
function btn(action, id, label) {
  return (
    '<button data-act="' +
    action +
    '" data-id="' +
    id +
    '">' +
    label +
    "</button>"
  );
}
function job(j) {
  let status = j.status;
  return (
    '<div class="row">' +
    logo(j.platform) +
    "<span>" +
    esc(j.name) +
    '</span><span class="tag ' +
    status +
    '">' +
    status +
    "</span>" +
    (status === "queued"
      ? btn("cancel", j.id, "Cancel")
      : status === "verify"
        ? btn("resend", j.id, "I checked · resend")
        : status === "failed"
          ? btn("retry", j.id, "Retry")
          : status === "submitted" && ["facebook","instagram","youtube"].includes(j.platform)
            ? btn("stats", j.id, "Refresh metrics")
            : "") +
    "</div>" +
    (j.error
      ? '<p class="inline-message" data-kind="error">' + esc(j.error) + "</p>"
      : "") +
    (j.remote ? "<p>Reference · " + esc(j.remote) + "</p>" : "") +
    Object.entries(JSON.parse(j.metrics))
      .map(([k, v]) => esc(k) + " " + esc(v) + " &nbsp; ")
      .join("")
  );
}
function activity() {
  const jobs = data.posts.flatMap((p) => p.jobs);
  $("summary").innerHTML = [
    ["Posts", data.posts.filter((p) => !p.draft).length],
    [
      "Pending",
      jobs.filter((j) => ["queued", "sending"].includes(j.status)).length,
    ],
    ["Failed", jobs.filter((j) => j.status === "failed").length],
  ]
    .map(
      ([k, n]) =>
        '<div class="card">' + k + " · <strong>" + n + "</strong></div>",
    )
    .join("");
  $("feed").innerHTML =
    data.posts
      .map(
        (p) =>
          '<article class="card"><small>' +
          (p.draft ? "DRAFT" : new Date(p.due * 1000).toLocaleString()) +
          "</small><h3>" +
          esc(p.title || "Post #" + p.id) +
          "</h3><p>" +
          esc(p.caption) +
          "</p>" +
          (p.media ? media(p, "/preview/" + p.id) : "") +
          p.jobs.map(job).join("") +
          "<hr>" +
          (p.draft ? btn("edit", p.id, "Edit draft") : "") +
          " " +
          btn("delete", p.id, "Remove locally") +
          "</article>",
      )
      .join("") || "<p>Your posts and drafts will appear here.</p>";
}
async function refresh() {
  const id = workspaceId;
  const s = await api("state");
  if (!s || id !== workspaceId || switching) return;
  renderState(s);
}
function renderState(s) {
  if (data && data.email !== s.email) {
    location.replace("/");
    return;
  }
  data = s;
  renderDashboard(s);
  $("gate").hidden = true;
  $("studio").hidden = false;
  $("logout").hidden = false;
  $("mode").textContent = s.accounts.length ? "My accounts" : "Connect accounts";
  $("connection").textContent = s.accounts.length
    ? "Confirm the selected accounts before publishing."
    : "Open Social accounts to connect a profile. Each platform controls access separately.";
  if (s.notice) {
    $("feedback").textContent = s.notice;
    $("feedback").dataset.kind = "info";
    $("feedback").hidden = false;
  }
  $("email").textContent = s.email;

  $("team").hidden = !s.users.length;
  $("users").innerHTML = s.users
    .map(
      (u) =>
        '<div class="row"><span>' +
        esc(u.email) +
        "</span>" +
        (u.admin
          ? "Administrator"
          : btn("block", u.id, u.blocked ? "Unblock" : "Block")) +
        "</div>",
    )
    .join("");
  const ids = new FormData(form).getAll("account").map(Number);
  $("dest").innerHTML =
    s.accounts
      .map(
        (a) =>
          '<label class="chip destination-option"><input type="checkbox" name="account" value="' +
          a.id +
          '" ' +
          (!s.ready.includes(a.platform)
            ? "disabled"
            : ids.includes(a.id)
              ? "checked"
              : "") +
          ">" +
          logo(a.platform) +
          "<span><strong>" +
          esc(a.name) +
          "</strong><small>" +
          esc(networks[a.platform]) +
          (s.ready.includes(a.platform) ? "" : " · Setup required") +
          "</small></span></label>",
      )
      .join("") || "<p>Connect your first account to start posting.</p>";
  $("cards").innerHTML = Object.entries(networks)
    .map(
      ([p, title]) =>
        '<article class="card">' +
        logo(p) +
        "<h3>" +
        title +
        "</h3>" +
        "<p class='network-description'>" + ({
          linkedin:"Public posts on your personal profile",
          telegram:"Send to a channel through its admin bot",
          threads:"Text, photos and videos on your profile",
          facebook:"Publish to a Page you manage",
          instagram:"Photos and Reels for professional accounts",
          youtube:"Upload videos to your channel"
        })[p] + "</p>" +
        (s.ready.includes(p)
          ? btn(
              "connect",
              p,
              s.accounts.some((a) => a.platform === p)
                ? "Add or renew"
                : "Connect " + title,
            )
          : "<p>Setup required. Contact your administrator.</p>") +
        (s.users.length
          ? "<details><summary>Setup</summary>" +
            esc(s.setup[p].issues.join(" · ")) +
            "<p>" +
            esc(s.setup[p].callback) +
            "</p></details>"
          : "") +
        "</article>",
    )
    .join("");
  $("list").innerHTML = s.accounts
    .map(
      (a) =>
        '<div class="row">' +
        logo(a.platform) +
        "<span>" +
        esc(a.name) +
        " · " +
        esc(a.remote) +
        "</span>" +
        btn("check", a.id, "Check access") +
        btn("disconnect", a.id, "Disconnect") +
        "</div>",
    )
    .join("");
  preview();
  activity();
}
document.addEventListener("click", async (e) => {
  const b = e.target.closest("button");
  if (!b) return;
  const { act, id, tab: next } = b.dataset;
  if (next) return tab(next);
  if (!act) return;
  if (act === "connect" && id === "telegram") {
    $("botForm").reset();
    $("botError").hidden = true;
    $("botDialog").showModal();
    return;
  }
  if (act === "edit") {
    reset(data.posts.find((p) => p.id === +id));
    return tab("compose");
  }
  const warnings = {
    resend:
      "Only resend if you confirmed the original did not publish. Send again?",
    retry: "Check the destination first to avoid a duplicate. Retry?",
    disconnect: data?.accounts?.find(a => a.id === +id)?.platform === "youtube"
      ? "Disconnect YouTube, cancel pending deliveries and revoke Google access? Other Studio connections for this Google identity may need to reconnect. Published videos stay online."
      : "Disconnect locally and cancel pending jobs for this account?",
    delete: "Remove local record and media? Published content stays online.",
    block: "Change user access?",
  };
  if (warnings[act] && !(await askAction(warnings[act]))) return;
  run(async () => {
    const result = await api(
      ["cancel", "stats", "retry", "resend"].includes(act)
        ? "job/" + id + "/" + act
        : act + "/" + id,
      {},
    );
    if (result?.warning) window.alert(result.warning);
    if (result?.message) note(result.message, "success");
    if (result?.url) {
      location.assign(result.url);
      return;
    }
    await refresh();
  }, b);
});
$("botCancel").onclick = () => $("botDialog").close();
$("botDialog").onclose = () => $("botForm").reset();
$("botDialog").oncancel = (e) => { if ($("botSubmit").disabled) e.preventDefault(); };
$("botForm").onsubmit = async (e) => {
  e.preventDefault();
  const space = workspaceId;
  $("botSubmit").disabled = $("botCancel").disabled = true;
  $("botSubmit").textContent = "Checking permissions…";
  $("botError").hidden = true;
  try {
    const outcome = await api("connect/telegram", {channel:$("channelId").value.trim(), token:$("botToken").value.trim()}, space);
    $("botDialog").close();
    if (outcome && space === workspaceId) {
      await run(refresh);
      note(outcome.message,"success");
    }
  } catch(err) {
    $("botError").textContent = err.message;
    $("botError").hidden = false;
  } finally {
    $("botToken").value = "";
    $("botSubmit").disabled = $("botCancel").disabled = false;
    $("botSubmit").textContent = "Connect channel";
  }
};
setInterval(() => {
  if (
    data && !switching && !document.hidden &&
    ["history", "dashboard"].includes(page) &&
    data.posts.some((p) =>
      p.jobs.some((j) => j.status === "sending" || (j.status === "queued" && p.due * 1000 <= Date.now() + 5000)),
    ) &&
    ![...document.querySelectorAll("video")].some((v) => !v.paused)
  )
    run(refresh);
}, 3500);

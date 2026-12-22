/* OneInfer creator: results are private to the current workspace and provisional. */
(() => {
  const el = id => document.getElementById("ai-" + id);
  let scope, result, records = [], enabled = false, videoEnabled = false, models = {};
  let loading = false, transfer = false, publishing = false, mediaReady = false, mediaFailed = false, timer, pendingNonce, pendingFingerprint;
  const receipts = new Map();
  const defaultVideoOptions = {ratios:["9:16","16:9"],durations:[4,6,8],resolution:"720p"};
  let videoOptions = defaultVideoOptions;
  const ratioNames = {"1:1":"Square · 1:1","9:16":"Portrait · 9:16","16:9":"Landscape · 16:9"};
  function fillOptions(select, values, label) {
    const current = select.value;
    const strings = values.map(String);
    if ([...select.options].map(o=>o.value).join("|") !== strings.join("|")) {
      select.replaceChildren(...strings.map(v=>new Option(label(v), v)));
      select.value = strings.includes(current) ? current : strings[0];
    }
  }
  let epoch = 0;
  const active = () => scope === workspaceId && Boolean(data) && !switching;
  const kind = () => el("form").elements.kind.value;
  function message(text, type = "info") {
    el("message").textContent = text;
    el("message").dataset.kind = type;
    el("message").hidden = !text;
  }
  function controls() {
    el("provider").dataset.ready = String(enabled);
    el("provider").title = enabled ? "OneInfer configured; live access is checked on generation" : "OneInfer is not enabled for this account";
    el("form").querySelector('[value="video"]').disabled = !videoEnabled;
    if (kind() === "video" && !videoEnabled) el("form").querySelector('[value="image"]').checked = true;
    el("media-settings").hidden = kind() === "text";
    el("duration-field").hidden = kind() !== "video";
    el("audio-field").hidden = kind() !== "video";
    const video = kind() === "video";
    fillOptions(el("ratio"),video ? videoOptions.ratios : ["1:1","9:16","16:9"],v=>ratioNames[v] || v);
    fillOptions(el("duration"),videoOptions.durations,v=>v+" seconds");
    el("model-note").textContent = models.text ?
      "Models: " + models.text + (kind() !== "text" ? " + " + (models[kind()] || kind()) : "") +
      (kind() === "image" ? ". Aspect ratio is requested; final framing may vary." :
       video ? ". " + videoOptions.resolution + " · " + videoOptions.durations.join(", ") + " seconds." : "") : "";
    el("generate").disabled = !enabled || loading || publishing || records.some(j => j.status === "running");
    el("generate").textContent = loading ? "Starting…" : records.some(j => j.status === "running") ? "Generation in progress…" : "✦ Generate creative";
  }
  el("form").addEventListener("change", controls);
  for (const b of el("form").querySelectorAll("[data-example]")) b.onclick = () => {
    el("prompt").value = b.dataset.example;
    el("prompt").focus();
  };
  function clearView() {
    result = undefined;
    mediaReady = mediaFailed = false;
    publishFeedback("");
    el("results").hidden = el("preview").hidden = el("loading").hidden = el("delivery").hidden = true;
    el("empty").hidden = false;
    el("preview").replaceChildren();
    el("download").removeAttribute("href");
    el("status").textContent = "Ready";
  }
  window.aiReset = () => {
    clearTimeout(timer);
    epoch++;
    scope = undefined;
    records = [];
    models = {};
    videoOptions = defaultVideoOptions;
    enabled = videoEnabled = loading = transfer = publishing = mediaReady = false;
    receipts.clear();
    pendingNonce = pendingFingerprint = undefined;
    el("form").reset();
    el("history-label").hidden = true;
    el("history").replaceChildren();
    clearView();
    message("");
    controls();
  };
  function fileURL(j) { return "/ai/media/" + encodeURIComponent(j.id) + "?workspace=" + scope; }
  function combined() {
    return [el("caption").value.trim(), el("cta").value.trim(), el("tags").value.trim()].filter(Boolean).join("\n\n");
  }
  function selected() {
    return [...el("targets").querySelectorAll("input:checked:not(:disabled)")].map(c => Number(c.value));
  }
  function compatible(a) {
    if (!data.ready.includes(a.platform)) return "Account setup required";
    if (a.platform === "youtube" && !(result.has_media && result.kind === "video"))
      return "YouTube requires video; Community Posts API is limited.";
    if (a.platform === "instagram" && !result.has_media) return "Instagram requires an image or video.";
    return "";
  }
  function publishFeedback(text, type = "info") {
    el("publish-feedback").textContent = text;
    el("publish-feedback").dataset.kind = type;
    el("publish-feedback").hidden = !text;
    el("activity").hidden = type !== "success";
  }
  function deliveryState() {
    const accounts = data.accounts.filter(a => selected().includes(a.id));
    const caption = combined(), title = el("title").value.trim();
    const youtube = accounts.some(a=>a.platform==="youtube");
    const limits = accounts.flatMap(a => ({threads:[500],linkedin:[3000],instagram:[2200],telegram:[result.has_media?1024:4096]})[a.platform] || []);
    const limit = Math.min(5000,...limits), charCount = [...caption].length;
    const error = !accounts.length ? "Select at least one compatible connected account." :
      accounts.length>25 ? "Select up to 25 accounts." :
      charCount>limit ? "Shorten the combined caption, CTA and hashtags to "+limit+" characters." :
      youtube && new TextEncoder().encode(caption).length>5000 ? "Shorten YouTube description to 5,000 bytes." :
      !caption && !result.has_media ? "Enter a caption for this text post." :
      result.has_media && !mediaReady ? "Wait for the media preview to load, or reopen AI Studio if unavailable." : "";
    const settingsError = youtube && !title ? "Enter a YouTube video title." :
      youtube && /[<>]/.test(title+caption) ? "Remove < and > from the YouTube title and caption." :
      youtube && !el("kids").value ? "Select whether the YouTube video is made for kids." : "";
    const privacy = youtube ? el("privacy").value : "private";
    const kids = youtube ? el("kids").value : "";
    const ids = accounts.map(a=>a.id).sort((a,b)=>a-b);
    const fingerprint = JSON.stringify([scope,result.id,ids,title,caption,privacy,kids]);
    return {accounts,caption,title,youtube,privacy,kids,ids,fingerprint,error,settingsError,limit,charCount};
  }
  function deliveryNote() {
    if (!result?.copy || !active()) return;
    const d = deliveryState(), busy = transfer || publishing;
    el("youtube-settings").hidden = !d.youtube;
    el("compose").disabled = busy || Boolean(d.error);
    el("discard").disabled = busy;
    el("history").disabled = busy;
    el("publish").disabled = busy || Boolean(d.error || d.settingsError) || receipts.has(d.fingerprint);
    el("publish").textContent = publishing ? "Submitting…" : receipts.has(d.fingerprint) ? "Already queued" :
      d.accounts.length ? "Publish now ("+d.accounts.length+")" : "Publish now";
    el("media-summary").textContent = result.has_media ? (result.kind==="video"?"Selected video":"Selected image")+" and edited caption will be posted." :
      result.kind==="text" ? "Selected text creative will be posted." : "Media generation failed. Only the text is available.";
    el("delivery-note").textContent = d.error || d.settingsError || d.charCount+" / "+d.limit+" characters for selected destinations.";
  }
  function targets() {
    const checked = new Set(selected());
    el("targets").replaceChildren();
    for (const a of data.accounts) {
      const label = document.createElement("label");
      const input = document.createElement("input");
      input.type = "checkbox";
      input.value = a.id;
      const why = compatible(a);
      input.disabled = Boolean(why);
      input.checked = !why && checked.has(a.id);
      const desc = document.createElement("span");
      desc.textContent = networks[a.platform] + " · " + a.name;
      if (why) {
        const hint = document.createElement("small");
        hint.textContent = why;
        desc.append(hint);
      }
      label.append(input,desc);
      el("targets").append(label);
    }
    if (!data.accounts.length) {
      const hint = document.createElement("p");
      hint.textContent = "Connect an account to publish this creative.";
      const b = document.createElement("button");
      b.type = "button"; b.textContent = "Connect accounts"; b.onclick = () => tab("channels");
      el("targets").append(hint,b);
    }
    deliveryNote();
  }
  function show(job) {
    if (!job) return clearView();
    const same = result?.id === job.id && result?.status === job.status;
    result = job;
    el("status").textContent = job.status === "ready" ? "Ready" : job.status === "partial" ? "Copy only" : job.status === "failed" ? "Failed" : "Working";
    el("progress").textContent = job.stage;
    el("loading").hidden = job.status !== "running";
    el("empty").hidden = job.status !== "failed" && (job.status === "running" || Boolean(job.copy));
    el("results").hidden = el("delivery").hidden = !job.copy || job.status === "running";
    el("preview").hidden = !job.has_media || job.status === "running";
    if (!same) {
      el("targets").replaceChildren();
      mediaReady = !job.has_media;
      mediaFailed = false;
      el("kids").value = "";
      el("privacy").value = "private";
      publishFeedback("");
      el("preview").replaceChildren();
      el("download").hidden = true;
      if (job.has_media) {
        const video = job.kind === "video", m = document.createElement(video?"video":"img");
        if (video) { m.controls = true; m.preload = "metadata"; }
        else m.alt = "Generated creative";
        const ready = () => {if(result?.id===job.id && active()){mediaReady=true;mediaFailed=false;deliveryNote();}};
        m.addEventListener(video?"loadedmetadata":"load",ready);
        m.onerror = () => {if(result?.id===job.id && active()){mediaReady=false;mediaFailed=true;deliveryNote();message("Preview unavailable. It may have expired; try refreshing AI Studio.","error");}};
        m.src = fileURL(job);
        el("preview").append(m);
        el("download").href = fileURL(job);
        el("download").download = video ? "cruxhub-creative.mp4" : "cruxhub-creative.jpg";
        el("download").hidden = false;
      }
      if(job.copy) {
        for(const k of ["title","caption","cta"]) el(k).value = job.copy[k] || "";
        el("tags").value = job.copy.hashtags || "";
        el("visual-prompt").textContent = job.copy.visual_prompt || "";
      }
      message(job.error || "",job.error?"error":"info");
    }
    if (job.copy && job.status !== "running") targets();
    // Failed jobs have no copy to discard; allow a new generation.
    controls();
  }
  function selectJob(id) {
    show(records.find(j=>j.id===id));
    el("history").value = id || "";
  }
  el("history").onchange = () => selectJob(el("history").value);
  async function update(preferred) {
    if (!active()) return;
    const e = epoch, space = scope;
    const state = await api("ai/jobs",undefined,space);
    if (e!==epoch || !active() || !state) return;
    enabled = state.enabled; videoEnabled = state.video_enabled;
    records = state.jobs;
    models = state.models || {};
    videoOptions = state.video_options || defaultVideoOptions;
    const id = preferred || result?.id || records.at(-1)?.id;
    el("history-label").hidden = records.length<2;
    el("history").replaceChildren(...records.map((j,i)=>new Option((j.copy?.title || j.kind+" creative")+" · "+j.status,j.id)));
    selectJob(records.some(j=>j.id===id) ? id : records.at(-1)?.id);
    if (!enabled) message("AI Studio is not enabled for your account. Ask your administrator to configure OneInfer.","info");
    controls();
    clearTimeout(timer);
    if(records.some(j=>j.status==="running") && page==="agent") {
      timer=setTimeout(()=>update().catch(err=>{if(active()) {message(err.message,"error"); timer=setTimeout(()=>window.aiOpen(),5000);}}),3000);
    }
  }
  window.aiOpen = () => {
    if(scope !== workspaceId) {window.aiReset();scope=workspaceId;}
    if(mediaFailed && result?.has_media) {
      const media=el("preview").firstElementChild;
      if(media){mediaFailed=false;media.src=fileURL(result);if(result.kind==="video") media.load();}
    }
    update().catch(err=>{if(active())message(err.message,"error");});
  };
  el("form").onsubmit = async e => {
    e.preventDefault();
    if(!active() || loading || !enabled || !el("consent").checked || el("generate").disabled) return;
    const opts = {prompt:el("prompt").value.trim(),kind:kind(),ratio:el("ratio").value,tone:el("tone").value,
                  duration:Number(el("duration").value),audio:el("audio").checked,confirmed:true};
    if(opts.prompt.length<5) return message("Enter a creative brief of at least five characters.","error");
    if(!await askAction("Generate "+opts.kind+" content with OneInfer? This can consume credits even if the result fails.")) return;
    if(!active() || loading) return;
    const fingerprint = JSON.stringify(opts);
    if(pendingFingerprint!==fingerprint || !pendingNonce) {
      pendingFingerprint=fingerprint;pendingNonce=crypto.randomUUID();
    }
    loading=true;controls();message("");
    const space=scope,e0=epoch;
    try {
      const job=await api("ai/generate",{...opts,nonce:pendingNonce},space);
      if(e0!==epoch || !active()) return;
      pendingNonce=pendingFingerprint=undefined;
      records.push(job);
      show(job);
      await update(job.id);
    } catch(err) {
      if(e0===epoch && active()) {
        message(err instanceof TypeError?"Connection interrupted. Reopen AI Studio to check whether generation started before retrying.":err.message,"error");
        // Keep the nonce for ambiguous network failures. Explicit rejections are safe to reattempt.
        if(!(err instanceof TypeError)) pendingNonce=pendingFingerprint=undefined;
      }
    } finally {if(e0===epoch){loading=false;controls();}}
  };
  el("targets").onchange = deliveryNote;
  for(const name of ["caption","tags","cta","title","privacy","kids"]) el(name).oninput=()=>{if(result) deliveryNote();};
  el("copy").onclick=async()=>{
    try {await navigator.clipboard.writeText([el("title").value,combined()].filter(Boolean).join("\n\n"));message("Creative copy copied.","success");}
    catch{message("Clipboard unavailable. Select and copy the text fields manually.","error");}
  };
  el("discard").onclick=async()=>{
    if(!result || !active() || publishing || transfer || !await askAction("Discard this temporary creative?")) return;
    const id=result.id, e=epoch;
    try {await api("ai/discard/"+id,{},scope);if(epoch===e&&active()){clearView();await update();}}
    catch(err){if(epoch===e&&active())message(err.message,"error");}
  };
  async function generatedFile(job, space) {
    if (!job.has_media) return null;
    const r=await fetch("/ai/media/"+encodeURIComponent(job.id)+"?workspace="+encodeURIComponent(space));
    if(!r.ok) throw Error("Media expired or unavailable. Generate again or download and attach your saved file.");
    const blob=await r.blob();
    if(blob.size>50_000_000 || !blob.size) throw Error("Generated media size is invalid.");
    const video=job.kind==="video", type=video?"video/mp4":"image/jpeg";
    if(blob.type.split(";")[0]!==type) throw Error("Unexpected media format. Generate again.");
    return new File([blob],video?"cruxhub-creative.mp4":"cruxhub-creative.jpg",{type});
  }
  el("activity").onclick=()=>{tab("history");refresh().catch(()=>{});};
  el("publish").onclick=async()=>{
    if(!result || !active() || publishing || transfer || el("publish").disabled) return;
    const job=result, e=epoch, space=scope, d=deliveryState();
    if(d.error || d.settingsError || receipts.has(d.fingerprint)) return;
    publishing=true;controls();deliveryNote();publishFeedback("");
    const stillSelected=()=>epoch===e && active() && space===scope && result?.id===job.id &&
      deliveryState().fingerprint===d.fingerprint;
    try {
      const destinations=d.accounts.map(a=>networks[a.platform]+" · "+a.name+(a.platform==="linkedin"?" (public profile)":a.platform==="youtube"?" ("+d.privacy+", "+(d.kids==="yes"?"made for kids":"not made for kids")+")":"")).join(", ");
      if(!await askAction("Publish "+(job.has_media?job.kind:"text only")+" now to "+destinations+"?")) return;
      if(!stillSelected()) throw Error("Selection changed. Review the creative and confirm again.");
      publishFeedback("Preparing your creative and sending it to the delivery queue…");
      const file=await generatedFile(job,space);
      if(!stillSelected()) throw Error("Selection changed. Review the creative and confirm again.");
      // Stable per creative, content and destinations: a retry after a network error cannot enqueue a duplicate.
      const digest=await crypto.subtle.digest("SHA-256",new TextEncoder().encode(d.fingerprint));
      const requestId=Array.from(new Uint8Array(digest).slice(0,16),b=>b.toString(16).padStart(2,"0")).join("");
      if(!stillSelected()) throw Error("Selection changed. Review the creative and confirm again.");
      const fd=new FormData();
      for(const id of d.ids) fd.append("account",String(id));
      for(const [key,value] of Object.entries({title:d.title,caption:d.caption,privacy:d.privacy,kids:d.kids,action:"publish",request_id:requestId,due:""})) fd.set(key,value);
      if(file) fd.set("file",file);
      const receipt=await api("posts",fd,space);
      if(epoch!==e || !active()) return;
      receipts.set(d.fingerprint,receipt.id);
      if(result?.id===job.id) publishFeedback(receipt.duplicate?"This creative is already in Activity.":"Post queued for "+d.accounts.length+" destination(s). Check Activity for delivery results.","success");
      // Refresh without leaving AI Studio or clearing a separate unsaved Compose draft.
      refresh().catch(()=>{});
    } catch(err) {
      if(epoch===e && active()) publishFeedback(err instanceof TypeError?"Connection interrupted. Check Activity first, then retry the same selection if needed.":err.message,"error");
    } finally {
      if(epoch===e){publishing=false;controls();if(result&&active())deliveryNote();}
    }
  };
  el("compose").onclick=async()=>{
    if(!result || !active() || transfer || publishing || el("compose").disabled) return;
    if(form.dataset.busy) return message("Wait for the current composer operation to finish.","error");
    const chosen=selected(), title=el("title").value.trim(), caption=combined(), job=result, e=epoch, space=scope;
    if((prior || field("file").files.length || field("caption").value || field("title").value) &&
       !await askAction("Replace the unsaved content in Compose? Saved drafts remain in Activity.")) return;
    if(!active() || epoch!==e || transfer) return;
    transfer=true;deliveryNote();
    try {
      const file=await generatedFile(job,space);
      if(epoch!==e || workspaceId!==space || !active() || result?.id!==job.id) return;
      let files;
      if(file){files=new DataTransfer();files.items.add(file);}
      if(!chosen.every(id=>data.accounts.some(a=>a.id===id && !compatible(a)))) throw Error("Account availability changed. Select accounts again.");
      reset();
      for(const input of form.querySelectorAll('[name="account"]')) input.checked=chosen.includes(Number(input.value))&&!input.disabled;
      field("title").value=title.slice(0,100);
      field("caption").value=caption;
      field("privacy").value=el("privacy").value;
      field("kids").value=el("kids").value;
      if(file) field("file").files=files.files;
      tab("compose");visual();preview();
      note("AI creative imported. Review content, destinations and publish settings before submitting.","success");
    } catch(err) {if(epoch===e&&active())message(err.message,"error");}
    finally {if(epoch===e){transfer=false;if(result&&active())deliveryNote();}}
  };
  window.aiReset();
})();

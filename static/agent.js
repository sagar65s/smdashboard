/* OneInfer creator: results are private to the current workspace and provisional. */
(() => {
  const el = id => document.getElementById("ai-" + id);
  let scope, result, records = [], enabled = false, imageEnabled = false, videoEnabled = false, workflowMode=false;
  let loading = false, transfer = false, publishing = false, mediaReady = false, consentGranted = false, timer, pendingNonce, pendingFingerprint;
  const receipts = new Map(), turnNodes = new Map();
  let attachment=null, attachmentURL;
  let epoch = 0, chatId = null, updateSequence=0;
  const LEGACY_CHAT="0".repeat(32);
  const chatOf=j=>j.conversation_id||LEGACY_CHAT;
  const currentTurns=()=>records.filter(j=>chatOf(j)===chatId);
  const newId=()=>crypto.randomUUID().replaceAll("-","");
  const historyLocked=()=>loading||transfer||publishing;
  function groups() {
    const chats=new Map();
    for(const j of records){
      const id=chatOf(j);
      if(!chats.has(id))chats.set(id,{id,title:(j.prompt||j.attachment_name||"Untitled chat").trim().replace(/\s+/g," "),jobs:[],last:0});
      const c=chats.get(id);c.jobs.push(j);c.last=records.indexOf(j);
    }
    return [...chats.values()].sort((a,b)=>b.last-a.last);
  }
  function selectChat(id) {
    if(!active()||historyLocked())return;
    if(id===chatId){setHistoryOpen(false);el("prompt").focus();return;}
    if((el("prompt").value.trim()||attachment)&&!window.confirm("Discard the unsent message and switch chats?"))return;
    chatId=id;pendingNonce=pendingFingerprint=undefined;
    clearAttachment();el("prompt").value="";clearView();message(enabled?"":"AI Agent is not enabled for your account. Ask your administrator to configure OneInfer.");
    setHistoryOpen(false);
    renderTurns();renderHistory();requestAnimationFrame(scrollThread);el("prompt").focus();
  }
  function setHistoryOpen(open,focus=false){
    el("history-panel").hidden=!open;
    el("history-toggle").setAttribute("aria-expanded",String(open));
    if(open){renderHistory();if(focus)el("search-input").focus();}
    else if(focus)el("history-toggle").focus();
  }
  function renderHistory(){
    const q=el("search-input").value.trim().toLowerCase();
    const list=el("history-list");list.replaceChildren();
    const fields=j=>[j.prompt,j.reply,j.attachment_name,j.copy?.title,j.copy?.caption,j.copy?.hashtags,j.copy?.cta,...Object.values(j.variants||{}).flatMap(v=>[v.title,v.caption,v.hashtags,v.keywords])];
    const matches=j=>fields(j).some(v=>String(v||"").toLowerCase().includes(q));
    const chats=groups().filter(c=>!q||c.jobs.some(matches));
    for(const c of chats){
      const b=node("button","");b.type="button";b.disabled=historyLocked();
      b.setAttribute("aria-current",String(c.id===chatId));b.title=c.title;
      const match=q?c.jobs.find(matches):c.jobs.at(-1);
      const snippet=q?fields(match||{}).find(v=>String(v||"").toLowerCase().includes(q)):match?.reply||match?.prompt;
      b.append(node("strong","",c.title),node("small","",(snippet||"Conversation").slice(0,110)));
      b.onclick=()=>selectChat(c.id);
      const drop=node("button","ai-history-delete","×");drop.type="button";drop.disabled=historyLocked();
      drop.title="Delete this chat";drop.setAttribute("aria-label","Delete chat "+c.title);drop.onclick=()=>deleteChat(c);
      const row=node("div","ai-history-row");row.append(b,drop);list.append(row);
    }
    if(!chats.length)list.append(node("p","",q?"No matching conversations.":"No recent conversations."));
  }
  async function deleteChat(chat){
    if(!active()||historyLocked())return;
    const e=epoch,space=scope;
    if(!await askAction("Delete this chat and its images and videos? This cannot be undone. Published posts stay online."))return;
    if(e!==epoch||!active())return;
    try{
      await api("ai/chats/"+chat.id+"/delete",{},space);
      if(e!==epoch||!active())return;
      ++updateSequence;records=records.filter(j=>chatOf(j)!==chat.id);
      if(chatId===chat.id){chatId=newId();clearView();}
      renderTurns();renderHistory();await update();
    }catch(err){if(e===epoch&&active())message(err.message,"error");}
  }
  const active = () => scope === workspaceId && Boolean(data) && !switching;
  function message(text, type = "info") {
    el("message").textContent = text;
    el("message").dataset.kind = type;
    el("message").hidden = !text;
  }
  function controls() {
    const busy = loading || records.some(j=>j.status==="running");
    el("new-chat").disabled = !active() || historyLocked();
    el("history-toggle").disabled = !active() || historyLocked();
    for(const b of el("history-list").querySelectorAll("button")) b.disabled=historyLocked();
    el("provider").dataset.ready = String(enabled);
    el("provider").title = enabled ? "OneInfer configured" : "OneInfer is not enabled";
    el("provider-label").textContent=workflowMode?"OneInfer · Workflow":"OneInfer";
    for(const b of el("empty").querySelectorAll("[data-media]")) b.hidden=!(b.dataset.media==="video"?videoEnabled:imageEnabled);
    el("footnote").textContent=workflowMode?"Your attachments stay in Studio. Each request may use OneInfer credits. Nothing publishes automatically.":"Each message may use OneInfer credits; photos or sampled video frames are sent for analysis. No automatic publishing.";
    el("attach").title=workflowMode?"Attach your own media for publishing; describe it in your prompt":"Attach photo or video";
    el("generate").disabled = !enabled || busy || publishing;
    el("attach").disabled = busy || publishing || !enabled;
    el("file").disabled = el("attach").disabled;
    const remove=el("attachment-preview").querySelector("button");if(remove)remove.disabled=busy;
    el("generate").textContent = busy ? "…" : "↑";
    el("generate").title = busy ? "Waiting for response" : "Send message";
    el("prompt").placeholder = busy ? "Waiting for the agent…" : "Message the AI Agent…";
  }
  function scrollThread() {el("thread").scrollTop=el("thread").scrollHeight;}
  for(const b of el("empty").querySelectorAll("[data-example]")) b.onclick=()=>{
    el("prompt").value=b.dataset.example;el("prompt").focus();
  };
  el("prompt").onkeydown=e=>{
    if(e.key==="Enter"&&!e.shiftKey&&!e.isComposing){e.preventDefault();if(!el("generate").disabled)el("form").requestSubmit();}
  };
  function clearAttachment() {
    if(attachmentURL)URL.revokeObjectURL(attachmentURL);
    attachmentURL=undefined;attachment=null;el("file").value="";
    el("attachment-preview").replaceChildren();el("attachment-preview").hidden=true;
  }
  function chooseAttachment(file) {
    if(!file||!active()||el("attach").disabled)return;
    const ext=file.name.split(".").pop().toLowerCase(), video=ext==="mp4";
    if(!["jpg","jpeg","png","webp","mp4"].includes(ext))return message("Attach a JPG, PNG, WEBP or MP4 file.","error");
    if(!file.size||file.size>(video?50_000_000:20_000_000))return message("Choose a non-empty photo up to 20 MB or MP4 up to 50 MB.","error");
    clearAttachment();pendingNonce=pendingFingerprint=undefined;attachment=file;
    attachmentURL=URL.createObjectURL(file);
    const preview=node(video?"video":"img","ai-attach-thumb");
    if(video){preview.muted=true;preview.preload="metadata";}else preview.alt="Selected photo";
    preview.src=attachmentURL;
    const info=node("div","ai-attach-info");info.append(node("strong","",file.name),node("small","",(file.size<1_000_000?Math.max(1,Math.round(file.size/1000))+" KB":(file.size/1_000_000).toFixed(1)+" MB")+" · "+(video?"Video":"Photo")));
    const remove=node("button","ai-attach-remove","×");remove.type="button";remove.setAttribute("aria-label","Remove attachment");remove.onclick=()=>{clearAttachment();pendingNonce=pendingFingerprint=undefined;message("");};
    el("attachment-preview").append(preview,info,remove);el("attachment-preview").hidden=false;message("");controls();el("prompt").focus();
  }
  el("attach").onclick=()=>el("file").click();
  el("file").onchange=()=>{const file=el("file").files[0];el("file").value="";chooseAttachment(file);};
  el("form").addEventListener("dragover",e=>{if(e.dataTransfer.types.includes("Files")){e.preventDefault();if(!el("attach").disabled)el("form").classList.add("ai-dragging");}});
  el("form").addEventListener("dragleave",e=>{if(!el("form").contains(e.relatedTarget))el("form").classList.remove("ai-dragging");});
  el("form").addEventListener("drop",e=>{if(e.dataTransfer.files.length){e.preventDefault();el("form").classList.remove("ai-dragging");if(e.dataTransfer.files.length!==1)return message("Attach one photo or video per message.","error");chooseAttachment(e.dataTransfer.files[0]);}});
  function clearView() {
    result=undefined;mediaReady=false;
    publishFeedback("");
    el("results").hidden=el("preview").hidden=el("delivery").hidden=true;
    el("preview").replaceChildren();
    if(el("review").open) el("review").close();
  }
  window.aiReset=()=>{
    clearTimeout(timer);epoch++;scope=undefined;records=[];chatId=null;
    setHistoryOpen(false);el("search-input").value="";
    enabled=imageEnabled=videoEnabled=workflowMode=loading=transfer=publishing=mediaReady=consentGranted=false;
    receipts.clear();turnNodes.clear();pendingNonce=pendingFingerprint=undefined;
    clearAttachment();el("form").reset();el("turns").replaceChildren();el("empty").hidden=false;
    clearView();message("");renderHistory();controls();
  };
  function fileURL(j, space=scope) { return "/ai/"+(j.original?"attachment":"media")+"/" + encodeURIComponent(j.id) + "?workspace=" + encodeURIComponent(space); }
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
    const fingerprint = JSON.stringify([scope,result.id,Boolean(result.original||result.reused_attachment),ids,title,caption,privacy,kids]);
    return {accounts,caption,title,youtube,privacy,kids,ids,fingerprint,error,settingsError,limit,charCount};
  }
  function deliveryNote() {
    if (!result?.copy || !active()) return;
    const d = deliveryState(), busy = transfer || publishing;
    el("youtube-settings").hidden = !d.youtube;
    el("compose").disabled = busy || (result.workflow_platform ? (!d.caption.trim() && !result.has_media) || (result.has_media && !mediaReady) : Boolean(d.error));
    el("close-review").disabled = busy;
    el("publish").disabled = busy || Boolean(d.error || d.settingsError) || receipts.has(d.fingerprint);
    el("publish").textContent = publishing ? "Submitting…" : receipts.has(d.fingerprint) ? "Already queued" :
      d.accounts.length ? "Publish now ("+d.accounts.length+")" : "Publish now";
    el("media-summary").textContent = result.has_media ? (result.kind==="video"?"Selected video":"Selected image")+" and edited caption will be posted." :
      result.kind==="text" ? "Selected text creative will be posted." : "Media generation failed. Only the text is available.";
    el("delivery-note").textContent = d.error || d.settingsError || d.charCount+" / "+d.limit+" characters for selected destinations.";
    if(result.workflow_platform && !d.accounts.length)el("delivery-note").textContent += " Use Compose to add media or choose destinations later.";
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
      b.type = "button"; b.textContent = "Connect accounts"; b.onclick = () => {clearView();tab("channels");};
      el("targets").append(hint,b);
    }
    deliveryNote();
  }
  function makeMedia(job, preview=false) {
    const video=job.kind==="video", m=document.createElement(video?"video":"img");
    if(video){m.controls=true;m.preload="metadata";m.playsInline=true;} else{m.alt="Generated creative";m.loading=preview?"eager":"lazy";}
    if(preview) {
      m.addEventListener(video?"loadedmetadata":"load",()=>{if(result?.id===job.id&&active()){mediaReady=true;deliveryNote();}});
      m.onerror=()=>{if(result?.id===job.id&&active()){mediaReady=false;deliveryNote();publishFeedback("Media preview is unavailable or expired.","error");}};
    } else {
      m.addEventListener(video?"loadedmetadata":"load",()=>{if(active()&&page==="agent"&&currentTurns().at(-1)?.id===job.id)requestAnimationFrame(scrollThread);},{once:true});
      m.onerror=()=>{m.hidden=true;const hint=document.createElement("p");hint.textContent="Media preview unavailable or expired.";m.parentElement?.append(hint);};
    }
    m.src=fileURL(job);return m;
  }
  const node=(tag,cls,text)=>{const n=document.createElement(tag);if(cls)n.className=cls;if(text)n.textContent=text;return n;};
  function renderTurns() {
    const before=el("thread").scrollHeight-el("thread").scrollTop-el("thread").clientHeight;
    let changed=false;
    const visible=currentTurns();
    const ids=new Set(visible.map(j=>j.id));
    for(const [id,entry] of turnNodes) if(!ids.has(id)){entry.node.remove();turnNodes.delete(id);changed=true;}
    for(const job of visible) {
      const sig=JSON.stringify([job.status,job.stage,job.kind,job.reply,job.error,job.copy,job.variants,job.has_media,job.attachment_kind,job.attachment_name,job.reused_attachment]);
      const old=turnNodes.get(job.id);
      if(old?.sig===sig)continue;
      const turn=node("article","ai-turn");
      turn.dataset.job=job.id;
      if(job.prompt||job.attachment_kind){
        const user=node("div","ai-user");if(job.prompt)user.append(node("div","",job.prompt));
        if(job.attachment_kind){
          const attached=node("div","ai-chat-attachment");
          attached.append(makeMedia({...job,kind:job.attachment_kind,original:true}));
          attached.append(node("small","",job.attachment_name||"Uploaded attachment"));
          if(job.status!=="running"&&!job.reused_attachment){
            const b=node("button","","Review uploaded media");b.type="button";b.onclick=()=>openReview(job.id,true);attached.append(b);
          }
          user.append(attached);
        }
        turn.append(user);
      }
      const row=node("div","ai-assistant");
      row.append(node("span","ai-avatar","✦"));
      const body=node("div","ai-answer");
      body.append(node("div","ai-name","AI Agent"));
      if(job.status==="running"){
        const progress=node("div","ai-progress");progress.append(node("span","ai-spinner"),node("span","",job.stage||"Thinking…"));body.append(progress);
      } else {
        if(job.reply)body.append(node("p","ai-reply",job.reply));
        if(job.error)body.append(node("p","ai-error",job.error));
        if(job.copy){
          const variants=Object.entries(job.variants||{});
          for(const [platform, brief] of variants.length?variants:[[null,job.copy]]){
            const creative=node("div","ai-creative");
            if(platform)creative.append(node("div","ai-variant-label",networks[platform]||platform));
            if(job.has_media){const box=node("div","ai-preview");box.append(makeMedia(job));creative.append(box);}
            creative.append(node("h3","",brief.title),node("p","ai-caption",brief.caption));
            if(brief.cta)creative.append(node("p","ai-caption",brief.cta));
            if(brief.hashtags)creative.append(node("p","ai-tags",brief.hashtags));
            if(brief.keywords)creative.append(node("p","ai-tags","Video keywords: "+brief.keywords));
            const actions=node("div","ai-actions");
            const publish=node("button","primary","Review & publish");publish.type="button";publish.onclick=()=>openReview(job.id,false,platform);actions.append(publish);
            const copy=node("button","","Copy");copy.type="button";copy.onclick=async()=>{try{await navigator.clipboard.writeText([brief.title,brief.caption,brief.cta,brief.hashtags,brief.keywords?"Video keywords: "+brief.keywords:""].filter(Boolean).join("\n\n"));copy.textContent="Copied";}catch{message("Clipboard unavailable.","error");}};actions.append(copy);
            if(job.has_media){const download=node("a","ai-download","Download");download.href=fileURL(job);download.download=job.kind==="video"?"cruxhub-creative.mp4":"cruxhub-creative.jpg";actions.append(download);}
            if(platform && !job.has_media && ["youtube","instagram"].includes(platform))creative.append(node("p","ai-footnote",platform==="youtube"?"Add a video in Compose to publish on YouTube.":"Add media in Compose to publish on Instagram."));
            creative.append(actions);body.append(creative);
          }
        } else if(!job.reply&&!job.error) body.append(node("p","ai-reply",job.status==="failed"?"Generation failed. Try again.":"Response unavailable."));
      }
      row.append(body);turn.append(row);
      if(old)old.node.replaceWith(turn);else el("turns").append(turn);
      turnNodes.set(job.id,{node:turn,sig});changed=true;
    }
    el("empty").hidden=Boolean(visible.length);
    if(changed&&(before<120||visible.length===1))requestAnimationFrame(scrollThread);
  }
  function openReview(id, original=false, platform=null) {
    if(publishing||transfer||!active())return;
    let job=records.find(j=>j.id===id);
    if(!job||job.status==="running")return;
    if(original&&job.attachment_kind){
      job={...job,original:true,kind:job.attachment_kind,has_media:true,
            copy:job.kind==="text"&&job.copy?job.copy:{title:"",caption:"",cta:"",hashtags:""}};
    }
    if(platform && job.variants?.[platform])job={...job,copy:job.variants[platform],workflow_platform:platform};
    if(!job.copy)return;
    clearView();result=job;
    mediaReady=!job.has_media;
    el("privacy").value="private";el("kids").value="";
    el("targets").replaceChildren();
    for(const k of ["title","caption","cta"])el(k).value=job.copy[k]||"";
    el("tags").value=job.copy.hashtags||"";
    el("results").hidden=el("delivery").hidden=false;
    el("preview").hidden=!job.has_media;
    if(job.has_media)el("preview").append(makeMedia(job,true));
    targets();
    if(platform){for(const input of el("targets").querySelectorAll("input:not(:disabled)")){if(data.accounts.some(a=>a.id===Number(input.value)&&a.platform===platform))input.checked=true;}deliveryNote();}
    el("review").showModal();
  }
  el("close-review").onclick=()=>{if(!publishing&&!transfer)clearView();};
  el("review").addEventListener("cancel",e=>{e.preventDefault();if(!publishing&&!transfer)clearView();});
  async function update() {
    if(!active())return;
    const e=epoch,space=scope,sequence=++updateSequence;
    const state=await api("ai/jobs",undefined,space);
    if(e!==epoch||sequence!==updateSequence||!active()||!state)return;
    enabled=state.enabled;imageEnabled=state.image_enabled;videoEnabled=state.video_enabled;workflowMode=state.mode==="workflow";records=state.jobs;
    if(chatId===null)chatId=groups()[0]?.id||newId();
    renderTurns();renderHistory();
    if(result&&!records.some(j=>j.id===result.id)&&!publishing&&!transfer)clearView();
    if(!enabled)message("AI Agent is not enabled for your account. Ask your administrator to configure OneInfer.");
    controls();clearTimeout(timer);
    if(page==="agent")timer=setTimeout(()=>{if(page==="agent"&&active())update().catch(err=>{if(active()){message(err.message,"error");timer=setTimeout(()=>{if(page==="agent")window.aiOpen();},5000);}});},records.some(j=>j.status==="running")?2000:30000);
  }
  window.aiOpen=()=>{if(scope!==workspaceId){window.aiReset();scope=workspaceId;}update().catch(err=>{if(active())message(err.message,"error");});};
  el("new-chat").onclick=()=>selectChat(newId());
  el("history-toggle").onclick=()=>{
    if(!active()||historyLocked())return;
    const opening=el("history-panel").hidden;
    if(opening)el("search-input").value="";
    setHistoryOpen(opening,true);
  };
  el("search-close").onclick=()=>setHistoryOpen(false,true);
  el("search-input").oninput=renderHistory;
  el("history-panel").addEventListener("keydown",e=>{if(e.key==="Escape"){e.preventDefault();setHistoryOpen(false,true);}});
  el("form").onsubmit=async e=>{
    e.preventDefault();
    if(!active()||loading||!enabled||el("generate").disabled)return;
    const typed=el("prompt").value.trim(), file=attachment;
    if(!typed&&!file)return;
    if(workflowMode&&file&&!typed)return message("Describe your attachment in the prompt. This workflow does not analyze photos or video.","error");
    const prompt=typed||"Write a social media caption for this attachment.";
    const e0=epoch,space=scope;
    loading=true;clearTimeout(timer);++updateSequence;controls();
    try {
      if(!consentGranted){
        if(!await askAction(workflowMode?"Enable OneInfer workflow for this session? Your prompts and recent text context will be sent to AgentWorks and may consume credits. Attached media stays in Studio. Do not share confidential information. Nothing is published automatically.":"Enable AI chat in this workspace for this session? Each message you send may use OneInfer text, image or video credits based on the request. Attached photos or sampled video frames will be shared with OneInfer for analysis. Do not share confidential information. Nothing is published automatically."))return;
        if(epoch!==e0||!active())return;
        consentGranted=true;
      }
      if(epoch!==e0||!active())return;
      if(!chatId)chatId=newId();
      const opts={prompt,conversation_id:chatId,kind:"auto",ratio:"1:1",tone:"Professional",duration:4,audio:true,confirmed:true};
      const fingerprint=JSON.stringify([opts,file?[file.name,file.size,file.lastModified]:null]);
      if(pendingFingerprint!==fingerprint||!pendingNonce){pendingFingerprint=fingerprint;pendingNonce=crypto.randomUUID();}
      message("");
      let payload={...opts,nonce:pendingNonce};
      if(file){const fd=new FormData();fd.set("options",JSON.stringify(payload));fd.set("attachment",file);payload=fd;}
      const job=await api("ai/generate",payload,space);
      if(epoch!==e0||!active())return;
      pendingNonce=pendingFingerprint=undefined;
      if(el("prompt").value.trim()===typed)el("prompt").value="";
      if(attachment===file)clearAttachment();
      if(!records.some(j=>j.id===job.id))records.push({...job,conversation_id:job.conversation_id||chatId,prompt:job.prompt||prompt});
      renderTurns();renderHistory();requestAnimationFrame(scrollThread);await update();
    }catch(err){
      if(epoch===e0&&active()){
        message(err instanceof TypeError?"Connection interrupted. Retry the same message to avoid duplicate generation.":err.message,"error");
        if(!(err instanceof TypeError))pendingNonce=pendingFingerprint=undefined;
      }
    }finally{if(epoch===e0){loading=false;controls();if(active()&&page==="agent"&&!records.some(j=>j.status==="running")){clearTimeout(timer);timer=setTimeout(()=>{if(page==="agent")window.aiOpen();},30000);}}}
  };
  el("targets").onchange=deliveryNote;
  for(const name of ["caption","tags","cta","title","privacy","kids"])el(name).oninput=()=>{if(result)deliveryNote();};
  async function generatedFile(job, space) {
    if (!job.has_media) return null;
    const r=await fetch(fileURL(job,space));
    if(!r.ok) throw Error("Media expired or unavailable. Generate again or download and attach your saved file.");
    const blob=await r.blob();
    if(blob.size>50_000_000 || !blob.size) throw Error("Generated media size is invalid.");
    const video=job.kind==="video", type=video?"video/mp4":"image/jpeg";
    if(blob.type.split(";")[0]!==type) throw Error("Unexpected media format. Generate again.");
    return new File([blob],video?"cruxhub-creative.mp4":"cruxhub-creative.jpg",{type});
  }
  el("activity").onclick=()=>{clearView();tab("history");refresh().catch(()=>{});};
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
      clearView();tab("compose");visual();preview();
      note("AI creative imported. Review content, destinations and publish settings before submitting.","success");
    } catch(err) {if(epoch===e&&active())publishFeedback(err.message,"error");}
    finally {if(epoch===e){transfer=false;if(result&&active())deliveryNote();}}
  };
  window.aiReset();
})();

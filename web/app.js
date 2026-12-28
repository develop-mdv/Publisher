"use strict";
const $ = id => document.getElementById(id);
const state = {
  config: null, user: null, csrf: "", authMode: "login", panel: "", accounts: [], posts: [],
  post: null, creator: null, localPreviewUrl: null, previewEpoch: 0, reviewEpoch: 0,
  pollTimer: null, pollAttempts: 0, busy: false
};
const API = "/api/v1";
const privacyNames = {
  PUBLIC_TO_EVERYONE: "Everyone (public)",
  MUTUAL_FOLLOW_FRIENDS: "Friends",
  FOLLOWER_OF_CREATOR: "Followers",
  SELF_ONLY: "Only me (private)"
};
const statusNames = {
  draft: "Draft", approved: "Approved", uploading: "Uploading", submitted: "Submitted",
  pending: "Pending", processing: "Processing", submitting: "Submitting", published: "Published", simulated: "Simulated (demo, not published)",
  private: "Private", limited: "Limited audience", failed: "Failed", unknown: "Unknown",
  expired: "Expired", canceled: "Canceled", cancelled: "Canceled", created: "Draft",
  publish_complete: "Complete", send_failed: "Failed"
};
const processing = new Set(["uploading","submitted","pending","processing","submitting"]);
const editableStatuses = new Set(["draft","created"]);
const formatDate = val => {
  if (val == null || val === "") return "—";
  const raw = typeof val === "number" && val < 1e12 ? val * 1000 : val;
  const d = new Date(raw);
  return Number.isNaN(d.getTime()) ? String(val) : d.toLocaleString();
};
const sizeLabel = n => !Number.isFinite(Number(n)) ? "—" : Number(n) >= 1024*1024 ? (Number(n)/(1024*1024)).toFixed(1)+" MB" : (Number(n)/1024).toFixed(0)+" KB";
const text = (tag, content, className="") => {
  const d = document.createElement(tag); if (className) d.className = className; d.textContent = String(content ?? ""); return d;
};
function button(label, fn, className="btn small") {
  const b = text("button", label, className); b.type="button"; b.addEventListener("click", fn); return b;
}
function replaceChildren(el, ...children) { el.replaceChildren(...children); }
function notice(id, msg, type="") {
  const el=$(id); el.hidden=!msg; el.textContent=msg || "";
  el.className = "notice" + (type ? " "+type : "");
}
let noticeTimer;
function notify(msg, type="success") {
  clearTimeout(noticeTimer);
  const el = $("global-message");
  replaceChildren(el);
  if (!msg) return;
  el.append(text("div",msg,"notice "+type));
  if (type !== "error") noticeTimer = setTimeout(()=>replaceChildren(el),8000);
}
function formatError(err) {
  if (!err) return "Something went wrong. Please try again.";
  if (typeof err === "string") return err;
  if (typeof err.message === "string") return err.message;
  return "Request failed. Please try again.";
}
function apiError(data, fallback) {
  const err = data?.detail ?? data?.error ?? data?.message;
  if (typeof err === "string") return err;
  if (Array.isArray(err)) return err.map(e => e?.msg || e?.message || "Invalid field").join(". ");
  if (err?.message) return String(err.message);
  return fallback;
}
async function request(path, {method="GET", body, auth=true}={}) {
  const headers = {"Accept":"application/json"};
  if (auth && state.csrf && method !== "GET" && method !== "HEAD") headers["X-CSRF-Token"]=state.csrf;
  if (body !== undefined && !(body instanceof FormData)) { headers["Content-Type"]="application/json"; body=JSON.stringify(body); }
  const resp=await fetch(API+path, {method,headers,body,credentials:"same-origin",cache:"no-store"});
  let data;
  try { data=await resp.json(); } catch { data={}; }
  if (!resp.ok) {
    const err = new Error(apiError(data,"Request failed ("+resp.status+")"));
    err.status=resp.status; throw err;
  }
  return data;
}
function currentPostId() {
  const p=new URL(location.href).searchParams;
  return p.get("post") || p.get("draft") || p.get("post_id") || "";
}
function setReviewURL(id) {
  const u = new URL(location.href);
  u.searchParams.delete("post"); u.searchParams.delete("draft"); u.searchParams.delete("post_id");
  if (id) u.searchParams.set("post",id);
  history.replaceState(null,"",u.pathname+u.search+u.hash);
}
function authExpired(e) {
  if (e?.status!==401 || !state.user) return false;
  showAuth("Your session expired. Sign in again to continue.");
  return true;
}
async function action(btn, fn, errorTarget=null) {
  if (btn?.disabled || state.busy) return;
  const orig=btn?.textContent;
  state.busy=true;
  if (btn) {btn.disabled=true; btn.textContent="Working…";}
  if(errorTarget) notice(errorTarget,"");
  try { await fn(); }
  catch(e) { if (!authExpired(e)) { if(errorTarget) notice(errorTarget,formatError(e),"error"); else notify(formatError(e),"error"); } }
  finally { state.busy=false; if (btn) {btn.disabled=false; btn.textContent=orig;} refreshFormAvailability(); }
}
function formatMode(config) {
  return String(config?.mode || "unknown").toLowerCase();
}
function renderMode() {
  const mode=formatMode(state.config);
  const badge=$("mode-tag"); badge.hidden=false; badge.className="tag";
  if (mode==="demo"||mode==="mock") {badge.textContent="DEMO · no real TikTok posts";badge.classList.add("warn");}
  else if (mode==="sandbox"||mode==="test") {badge.textContent="SANDBOX · private only";badge.classList.add("warn");}
  else if (mode==="production"||mode==="live") {badge.textContent="Production configuration";badge.classList.add("green");}
  else {badge.textContent="Mode: "+mode;badge.classList.add("warn");}
  const info=mode==="demo"||mode==="mock"?"Demo mode: account connections and publication results are simulated. No video is sent to TikTok.":mode==="sandbox"||mode==="test"?"Sandbox mode: real API testing, if configured. TikTok restricts this mode to private visibility and may require a private test account.":state.config?.tiktok_configured?"TikTok connection is configured. Available privacy options and posting permissions come from TikTok; approval and audit are platform decisions.":"TikTok credentials are not configured on this server. Configure them before attempting a real connection.";
  notice("mode-notice",info,(mode==="production"||mode==="live") && state.config?.tiktok_configured ? "" : "warn");
  notice("auth-mode",info,"warn");
  $("register-tab").disabled=state.config?.registration_open!==true;
  $("connect-account").disabled= !state.config?.tiktok_configured && !["demo","mock"].includes(mode);
  const n=Number(state.config?.max_upload_bytes);
  if(Number.isFinite(n) && n>0) $("file-limit").textContent="Maximum "+sizeLabel(n)+". Video duration and codec will be checked.";
}
function authMode(mode) {
  if(mode==="register"&&state.config?.registration_open!==true) return;
  state.authMode=mode;
  const isRegister=mode==="register";
  $("login-tab").setAttribute("aria-pressed",String(!isRegister));
  $("register-tab").setAttribute("aria-pressed",String(isRegister));
  $("auth-title").textContent=isRegister?"Create your account.":"Welcome back.";
  $("auth-subtitle").textContent=isRegister?"Your private creator workspace, separate from TikTok.":"Sign in to your Secret Site account.";
  $("auth-submit").textContent=isRegister?"Create account":"Sign in";
  $("auth-password").autocomplete=isRegister?"new-password":"current-password";
  $("auth-password").minLength=isRegister?12:1;
  $("password-hint").hidden=!isRegister;
  $("registration-consent").hidden=!isRegister;
  $("registration-terms").required=isRegister;
  $("registration-terms").checked=false;
  notice("auth-error","");
}
function clearToken() { $("new-token").value=""; $("token-display").hidden=true; }
function cleanLocalPreview() {
  const p = $("create-preview");
  if(state.localPreviewUrl) { URL.revokeObjectURL(state.localPreviewUrl); state.localPreviewUrl=null; }
  p.removeAttribute("src");p.load();p.hidden=true;$("create-placeholder").hidden=false;
}
function stopPolling() {clearTimeout(state.pollTimer);state.pollTimer=null;state.pollAttempts=0;}
function showAuth(error="") {
  stopPolling();clearToken();cleanLocalPreview();state.user=null;state.csrf="";state.post=null;state.creator=null;state.accounts=[];state.posts=[];
  $("loading").hidden=true;$("workspace").hidden=true;$("auth").hidden=false;$("auth-footer").hidden=false;
  $("auth-password").value=""; $("delete-password").value="";
  authMode("login");if(error) notice("auth-error",error,"error");
}
async function showWorkspace(auth) {
  state.user=auth.user;state.csrf=auth.csrf_token || "";
  $("loading").hidden=true;$("auth").hidden=true;$("workspace").hidden=false;$("auth-footer").hidden=true;
  $("user-email").textContent=state.user.email;
  $("settings-email").textContent="Signed in as "+state.user.email;
  $("auth-password").value=""; $("delete-password").value="";
  await refreshAccounts().catch(e=>{if(!authExpired(e)) notify(formatError(e),"error")});
  if(!state.user)return;
  const id=currentPostId();
  if(id) {await openReview(id);return;}
  const params=new URLSearchParams(location.search);
  if(params.has("connected")||params.has("error")||params.has("tiktok")||params.has("oauth")) {
    if(params.get("error")||params.get("oauth")) notify("TikTok connection was not completed. Try connecting again.","error");
    else notify("Returned from authorization. Check the connected accounts below.");
    await openPanel("accounts");
    history.replaceState(null,"",location.pathname);
  } else await openPanel("accounts");
}
async function openPanel(name, {preserveURL=false}={}) {
  if(!state.user) return;
  if(name!=="review") {
    stopPolling();
    state.reviewEpoch++;
    state.post=null;state.creator=null;
    $("review-video").removeAttribute("src");$("review-video").load();
    if(!preserveURL)setReviewURL("");
  }
  if(name!=="tokens")clearToken();
  state.panel=name;
  document.querySelectorAll(".panel").forEach(p=>p.hidden=p.id!=="panel-"+name);
  document.querySelectorAll(".rail-button").forEach(b=>b.setAttribute("aria-current",String(b.dataset.panel===name || (name==="review"&&b.dataset.panel==="posts"))));
  if(name==="accounts")await refreshAccounts().catch(e=>{if(!authExpired(e))notify(formatError(e),"error")});
  else if(name==="compose")await refreshAccounts().catch(e=>{if(!authExpired(e))notify(formatError(e),"error")});
  else if(name==="posts")await refreshPosts().catch(e=>{if(!authExpired(e))notify(formatError(e),"error")});
  else if(name==="tokens")await refreshTokens().catch(e=>{if(!authExpired(e))notify(formatError(e),"error")});
}
function accountName(account) {return account ? ((account.nickname||account.username||"TikTok account")+(account.username?" (@"+String(account.username).replace(/^@/,"")+")":"")) : "Account unavailable";}
function empty(list,message){list.replaceChildren(text("div",message,"empty"))}
async function refreshAccounts() {
  const data=await request("/tiktok/accounts");
  state.accounts=Array.isArray(data.accounts)?data.accounts:[];
  const sel=$("create-account"),old=sel.value;
  sel.replaceChildren(new Option("Select an account…",""));
  for(const a of state.accounts)sel.add(new Option(accountName(a),String(a.id)));
  if(state.accounts.some(a=>String(a.id)===old))sel.value=old;
  $("no-accounts").hidden=state.accounts.length>0;
  renderAccounts();refreshFormAvailability();
}
function renderAccounts() {
  const list=$("accounts-list");
  replaceChildren(list);
  if(!state.accounts.length){empty(list,"No accounts connected yet. Connect TikTok to begin.");return;}
  for(const a of state.accounts) {
    const details=document.createElement("div");details.className="item-details";details.append(text("strong",accountName(a)),text("small","Authorized creator account"));
    const row=document.createElement("div");row.className="list-item";
    const bx=button("Disconnect",()=>action(bx,async()=>{
      if(!confirm("Disconnect "+accountName(a)+"? Existing TikTok posts will not be deleted.")) return;
      const result=await request("/tiktok/accounts/"+encodeURIComponent(a.id),{method:"DELETE"});await refreshAccounts();notify(result.provider_revoke_failed?"Local account disconnected. Revoke any remaining access in TikTok settings.":"Account disconnected.",result.provider_revoke_failed?"warn":"success");
    }),"btn small danger");
    row.append(details,bx);list.append(row);
  }
}
function statusKey(post) {return String(post?.status||"draft").toLowerCase();}
function statusBadge(s) {return text("span",statusNames[s]||s,"tag "+(["published","private","limited","publish_complete"].includes(s)?"green":s==="failed"||s==="send_failed"?"err":processing.has(s)||s==="approved"||s==="unknown"||s==="simulated"?"warn":""));}
async function refreshPosts() {
  const data=await request("/posts");state.posts=Array.isArray(data.posts)?data.posts:[];
  const list=$("post-list");replaceChildren(list);
  if(!state.posts.length){empty(list,"Your drafts and publication records will appear here.");return;}
  for(const p of state.posts) {
    const title=p.caption?.trim()||"Untitled video";
    const account=state.accounts.find(a=>String(a.id)===String(p.account_id));
    const s=statusKey(p);
    const details=document.createElement("div");details.className="item-details";
    details.append(text("strong",title.length>100?title.slice(0,100)+"…":title));
    const meta=document.createElement("div");meta.className="meta";meta.append(statusBadge(s),text("small",accountName(account)+" · "+formatDate(p.created_at)));details.append(meta);
    const row=document.createElement("div");row.className="list-item";
    const b=button(editableStatuses.has(s)||s==="approved"?"Review":"View",()=>openReview(String(p.id)).catch(e=>notify(formatError(e),"error")));
    row.append(details,b);list.append(row);
  }
}
function currentCount(textarea,counter) {
  $(counter).textContent=[...$(textarea).value].length+" / 2200 characters";
}
function metadataFromForm() {
  const branded=$("review-commercial").checked;
  const rawCover=$("review-cover").value;
  return {
    caption:$("review-caption").value,
    privacy_level:$("review-privacy").value || "",
    is_aigc:$("review-ai").checked,
    allow_comment:$("review-comment").checked&&!$("review-comment").disabled,
    allow_duet:$("review-duet").checked&&!$("review-duet").disabled,
    allow_stitch:$("review-stitch").checked&&!$("review-stitch").disabled,
    brand_organic:branded&&$("review-organic").checked,
    brand_content:branded&&$("review-branded").checked,
    video_cover_timestamp_ms:rawCover===""?null:Number(rawCover)
  };
}
function readPostField(post,key) {return post?.[key]===true||post?.[key]===1||post?.[key]==="true";}
function savedCommercialSuggestion(post) {
  return ["brand_organic","brand_content"].filter(key=>readPostField(post,key)).map(key=>key==="brand_organic"?"Your brand":"Branded content");
}
function commercialDecisionComplete() {
  if($("review-commercial").checked)return $("review-organic").checked||$("review-branded").checked;
  return !savedCommercialSuggestion(state.post).length||$("review-no-commercial").checked;
}
function applyCreator(creator,post,editable) {
  const select=$("review-privacy");
  const opts=Array.isArray(creator?.privacy_level_options)?creator.privacy_level_options.filter(a=>typeof a==="string"):[];
  select.replaceChildren(new Option("Choose privacy…",""));
  for(const item of opts)select.add(new Option(privacyNames[item]||item,item));
  // An API caller may propose a privacy choice, but browser approval always
  // requires the creator to select the audience explicitly.
  if(!editable && post.privacy_level && !opts.includes(post.privacy_level)) select.add(new Option(privacyNames[post.privacy_level]||post.privacy_level,post.privacy_level));
  select.value=editable?"":post.privacy_level||"";
  const account=state.accounts.find(a=>String(a.id)===String(post.account_id));
  $("review-account").textContent=creator?accountName(creator)+(creator.max_video_post_duration_sec?" · maximum "+creator.max_video_post_duration_sec+"s":""):accountName(account);
  $("privacy-help").textContent=opts.length ? (editable&&post.privacy_level?"Draft previously requested: "+(privacyNames[post.privacy_level]||post.privacy_level)+". Select the audience yourself to confirm.":"Choose a visibility permitted by TikTok. There is no default audience.") : "TikTok has not returned available privacy options. Try refreshing the account.";
  for(const [id,key] of [["review-comment","comment_disabled"],["review-duet","duet_disabled"],["review-stitch","stitch_disabled"]]){
    const el=$(id); el.disabled=!editable||!creator||creator[key]!==false; el.checked=!editable?readPostField(post,id.replace("review-","allow_")):false;
    if(editable&&el.disabled)el.checked=false;
  }
  select.disabled=!editable||!opts.length;
}
function renderReview(post,creator) {
  state.post=post;state.creator=creator;
  const s=statusKey(post);
  const editable=editableStatuses.has(s);
  const approved=s==="approved";
  $("review-heading").textContent=editable?"Draft details":approved?"Approved draft":"Publication details";
  $("review-state").textContent=editable?"Saved only in Secret Site. Choose settings before approving.":approved?"Approved settings are locked. Confirm publication when ready.":"Current status: "+(statusNames[s]||s);
  const b=$("review-badge"),badge=statusBadge(s);b.textContent=badge.textContent;b.className=badge.className;
  $("review-caption").value=post.caption||"";
  $("review-cover").value=post.video_cover_timestamp_ms??"";
  const duration=Number(post.duration_seconds);
  if(Number.isFinite(duration)&&duration>0)$("review-cover").max=String(Math.max(0,Math.floor(duration*1000)-1));else $("review-cover").removeAttribute("max");
  $("review-ai").checked=readPostField(post,"is_aigc");
  // A saved or API-proposed commercial disclosure is not a creator choice.
  // Every editable review starts with the switch off. Approved records stay locked.
  $("review-organic").checked=!editable&&readPostField(post,"brand_organic");$("review-branded").checked=!editable&&readPostField(post,"brand_content");
  $("review-commercial").checked=$("review-organic").checked||$("review-branded").checked;
  $("review-no-commercial").checked=false;
  $("review-consent").checked=false;
  for(const id of ["review-caption","review-ai","review-commercial","review-organic","review-branded","review-no-commercial","review-cover","set-cover","review-consent"])$(id).disabled=!editable;
  applyCreator(creator,post,editable);
  $("consent-box").hidden=!editable;
  $("save-draft").hidden=!editable;$("approve-draft").hidden=!editable;$("publish-draft").hidden=!approved;
  $("delete-draft").hidden=!editable&&s!=="expired";
  $("revoke-approval").hidden=!approved;
  $("review-video-missing").hidden=!post.video_deleted;
  $("review-video").hidden=!!post.video_deleted;
  $("check-status").hidden=editable;
  $("publish-draft").disabled=!approved;
  const facts=$("review-facts");
  const fields=[["Duration",duration>0?duration.toFixed(2)+"s":"—"],["File",sizeLabel(post.size_bytes)],["Created",formatDate(post.created_at)],["Post reference",post.id],["Provider status",post.provider_status||"Not submitted"]];
  replaceChildren(facts,...fields.map(([n,v])=>{const d=document.createElement("div");d.append(text("dt",n),text("dd",v));return d;}));
  currentCount("review-caption","review-count");
  notice("review-result",post.provider_error?String(post.provider_error):approved?"Approval expires: "+formatDate(post.approval_expires_at)+". Review your selected settings before confirming.":processing.has(s)?"The status is not final. Keep this page open or check again later.":s==="published"||s==="private"||s==="limited"?"TikTok status: "+(statusNames[s]||s)+". Check your creator profile for the final post.":s==="simulated"?"Demo simulation only: no video was sent to TikTok.":"",post.provider_error?"error":approved?"success":"");
  updateCommercial();refreshFormAvailability();
}
async function openReview(id) {
  if(!id)return;
  const epoch=++state.reviewEpoch;
  stopPolling();setReviewURL(id);
  await openPanel("review",{preserveURL:true});
  state.post=null;state.creator=null;
  $("review-heading").textContent="Draft details";$("review-state").textContent="Loading…";
  $("review-badge").textContent="Loading";$("review-meta").hidden=true;$("review-form").hidden=false;
  $("review-video").removeAttribute("src");$("review-video").load();
  notice("review-error","");notice("review-result","");
  for(const el of ["save-draft","approve-draft","publish-draft","revoke-approval","check-status","delete-draft"])$(el).hidden=true;
  try {
    const data=await request("/posts/"+encodeURIComponent(id));
    const p=data.post||data;
    if(epoch!==state.reviewEpoch||state.panel!=="review")return;
    if(String(p.id)!==String(id))throw Error("Post could not be opened.");
    let creator=null;
    if(editableStatuses.has(statusKey(p))||statusKey(p)==="approved") {
      try {const x=await request("/tiktok/accounts/"+encodeURIComponent(p.account_id)+"/creator");creator=x.creator||x;} catch(e) {notice("review-error","Creator info is unavailable: "+formatError(e),"error");}
    }
    if(epoch!==state.reviewEpoch||state.panel!=="review")return;
    $("review-meta").hidden=false;if(!p.video_deleted)$("review-video").src=API+"/posts/"+encodeURIComponent(p.id)+"/video";
    renderReview(p,creator);
    if(processing.has(statusKey(p)))startPolling();
  } catch(e) {
    if(epoch!==state.reviewEpoch)return;
    if(!authExpired(e)){notice("review-error",formatError(e),"error");$("review-state").textContent="Unable to open the requested publication.";}
  }
}
function updateCommercial() {
  const checked=$("review-commercial").checked;
  const suggestions=editableStatuses.has(statusKey(state.post))&&state.post?savedCommercialSuggestion(state.post):[];
  $("commercial-suggestion").hidden=!suggestions.length;
  $("commercial-suggestion").textContent=suggestions.length?"Saved draft suggested: "+suggestions.join(" and ")+". Please explicitly choose the accurate disclosure.":"";
  $("commercial-no-row").hidden=!suggestions.length||checked;
  if(checked||!suggestions.length)$("review-no-commercial").checked=false;
  $("commercial-details").hidden=!checked;
  if(!checked) {$("review-organic").checked=false;$("review-branded").checked=false;}
  const branded=checked&&$("review-branded").checked;
  $("branded-consent").hidden=!branded;
  // TikTok prohibits branded content with a private audience.
  const privacy=$("review-privacy");
  const opt=[...privacy.options].find(o=>o.value==="SELF_ONLY");
  if(opt) {opt.disabled=branded && !privacy.disabled; if(opt.disabled&&privacy.value==="SELF_ONLY")privacy.value="";}
  if(branded) $("commercial-hint").textContent="Paid partnership content cannot use the private audience.";
  else $("commercial-hint").textContent="Choose which disclosure describes this video.";
}
function draftValid(requirePrivacy) {
  const data=metadataFromForm(),post=state.post;
  if(!post||!editableStatuses.has(statusKey(post)))throw Error("This post cannot be edited.");
  if(requirePrivacy&&!data.privacy_level)throw Error("Choose privacy manually before approving.");
  if(data.privacy_level && !state.creator?.privacy_level_options?.includes(data.privacy_level))throw Error("This audience is not available for your TikTok account.");
  if([...data.caption].length>2200)throw Error("Caption cannot exceed 2200 characters.");
  if(!commercialDecisionComplete())throw Error("Choose the accurate commercial disclosure or explicitly confirm that the video is not commercial content.");
  if(data.brand_content&&data.privacy_level==="SELF_ONLY")throw Error("Paid partnership content cannot use private visibility.");
  const max=Number(state.creator?.max_video_post_duration_sec);
  if(requirePrivacy&&Number.isFinite(max)&&Number(post.duration_seconds)>max)throw Error("The video is longer than your account permits.");
  if(data.video_cover_timestamp_ms!==null&&(!Number.isInteger(data.video_cover_timestamp_ms)||data.video_cover_timestamp_ms<0||data.video_cover_timestamp_ms>=Number(post.duration_seconds)*1000))throw Error("Choose a valid cover frame inside the video.");
  if(requirePrivacy&&!$("review-consent").checked)throw Error("Review all settings and confirm consent.");
  return data;
}
async function saveDraft(requirePrivacy=false) {
  const data=draftValid(requirePrivacy);
  const ret=await request("/posts/"+encodeURIComponent(state.post.id),{method:"PATCH",body:data});
  state.post=ret.post||ret;
  updateCommercial();
}
async function approveDraft() {
  const data=draftValid(true);
  if(!confirm("Approve the video for "+(privacyNames[data.privacy_level]||data.privacy_level)+" on "+accountName(state.creator)+"? Approval does not submit the post yet."))return;
  await saveDraft(true);
  const ret=await request("/posts/"+encodeURIComponent(state.post.id)+"/approve",{method:"POST",body:{consent:true}});
  state.post=ret.post||ret;
  renderReview(state.post,state.creator);
  notify("Approved. You can now confirm publication.");
}
async function publishDraft() {
  if(statusKey(state.post)!=="approved")throw Error("Approve the current video first.");
  const mode=formatMode(state.config);
  const audience=privacyNames[state.post.privacy_level]||state.post.privacy_level;
  const destination=accountName(state.creator||state.accounts.find(a=>String(a.id)===String(state.post.account_id)));
  const simulated=["mock","demo"].includes(mode);
  if(!confirm((simulated?"Simulate publication":"Submit video to TikTok")+" for "+destination+" with audience "+audience+"? This is your final confirmation."))return;
  const res=await request("/posts/"+encodeURIComponent(state.post.id)+"/publish",{method:"POST",body:{}});
  state.post=res.post||res;
  renderReview(state.post,state.creator);
  if(processing.has(statusKey(state.post)))startPolling();
  notify(simulated?"Demo result recorded. Nothing was sent to TikTok.":"Publication request submitted; check the status before assuming it is live.");
}
async function updateStatus() {
  const post=state.post,epoch=state.reviewEpoch;
  if(!post)return;
  const res=await request("/posts/"+encodeURIComponent(post.id)+"/status");
  if(epoch!==state.reviewEpoch||String(state.post?.id)!==String(post.id)||state.panel!=="review")return;
  state.post=res.post||res;renderReview(state.post,state.creator);
  if(!processing.has(statusKey(state.post)))stopPolling();
}
function startPolling() {
  if(state.pollTimer) return;
  state.pollAttempts=0;
  const tick=async()=>{
    state.pollTimer=null;
    if(state.panel!=="review"||!state.post||!processing.has(statusKey(state.post)))return;
    state.pollAttempts++;
    try {await updateStatus();} catch(e) {if(authExpired(e))return;notice("review-error","Could not refresh status: "+formatError(e),"error");return;}
    if(state.pollAttempts<12&&state.panel==="review"&&processing.has(statusKey(state.post)))state.pollTimer=setTimeout(tick,5000);
    else if(state.panel==="review"&&processing.has(statusKey(state.post)))notice("review-result","Still awaiting a final status. Use Refresh status to check again.");
  };
  state.pollTimer=setTimeout(tick,4000);
}
function refreshFormAvailability() {
  $("create-submit").disabled=state.busy||!state.accounts.length;
  const s=statusKey(state.post);
  if(state.panel==="review"&&state.post) {
    const draft=editableStatuses.has(s),privacy=$("review-privacy");
    let valid=!!state.creator&&!!privacy.value&&$("review-consent").checked;
    valid=valid&&commercialDecisionComplete();
    if($("review-branded").checked&&privacy.value==="SELF_ONLY")valid=false;
    const max=Number(state.creator?.max_video_post_duration_sec);
    if(Number.isFinite(max)&&Number(state.post.duration_seconds)>max)valid=false;
    $("approve-draft").disabled=state.busy||!draft||!valid;
    $("save-draft").disabled=state.busy||!draft;
    let expired=false;
    if(state.post.approval_expires_at){
      const raw=state.post.approval_expires_at;
      const t=typeof raw==="number"&&raw<1e12?raw*1000:raw;
      expired=new Date(t).getTime()<=Date.now();
    }
    $("publish-draft").disabled=state.busy||s!=="approved"||expired;
    if(s==="approved"&&expired)notice("review-result","Approval expired. Refresh the publication before requesting a new approval.","warn");
  }
}
async function refreshTokens() {
  const res=await request("/tokens");const items=Array.isArray(res.tokens)?res.tokens:[];
  const list=$("token-list");replaceChildren(list);
  if(!items.length){empty(list,"No API keys created yet.");return;}
  for(const key of items) {
    const details=document.createElement("div");details.className="item-details";details.append(text("strong",key.name||"API key"),text("small",(key.prefix?key.prefix+" · ":"")+"Created "+formatDate(key.created_at)+" · Expires "+formatDate(key.expires_at)));
    const row=document.createElement("div");row.className="list-item";
    const b=button("Revoke",()=>action(b,async()=>{
      if(!confirm("Revoke this API key? Tools using it will no longer have access."))return;
      await request("/tokens/"+encodeURIComponent(key.id),{method:"DELETE"});clearToken();await refreshTokens();notify("API key revoked.");
    }),"btn small danger");
    row.append(details,b);list.append(row);
  }
}
// Events
$("login-tab").addEventListener("click",()=>authMode("login"));
$("register-tab").addEventListener("click",()=>authMode("register"));
$("auth-form").addEventListener("submit",e=>{
  e.preventDefault();const mode=state.authMode;
  action($("auth-submit"),async()=>{
    const user={email:$("auth-email").value,password:$("auth-password").value};
    let auth=await request("/auth/"+mode,{method:"POST",body:user,auth:false});
    if(!auth.user)auth=await request("/auth/me",{auth:false});
    await showWorkspace(auth);
  },"auth-error");
});
document.querySelectorAll("[data-panel],[data-panel-link]").forEach(b=>b.addEventListener("click",()=>{
  if(state.busy)return;
  openPanel(b.dataset.panel||b.dataset.panelLink).catch(e=>{if(!authExpired(e))notify(formatError(e),"error");});
}));
$("logout").addEventListener("click",()=>action($("logout"),async()=>{await request("/auth/logout",{method:"POST",body:{}});showAuth();setReviewURL("");}));
$("connect-account").addEventListener("click",()=>action($("connect-account"),async()=>{
  const data=await request("/tiktok/connect",{method:"POST",body:{}});
  const target=new URL(data.url,location.origin);
  const valid=target.origin===location.origin||(target.protocol==="https:"&&["www.tiktok.com","tiktok.com"].includes(target.hostname)&&!target.username&&!target.password);
  if(!valid)throw Error("Secret Site did not receive a valid TikTok authorization URL.");
  location.assign(target.href);
}));
$("refresh-accounts").addEventListener("click",()=>action($("refresh-accounts"),refreshAccounts));
$("refresh-posts").addEventListener("click",()=>action($("refresh-posts"),refreshPosts));
$("refresh-tokens").addEventListener("click",()=>action($("refresh-tokens"),refreshTokens));
$("create-caption").addEventListener("input",()=>currentCount("create-caption","create-count"));
$("create-video").addEventListener("change",()=>{
  cleanLocalPreview();notice("create-error","");$("file-info").textContent="";
  const f=$("create-video").files[0];if(!f)return;
  if(!f.name.toLowerCase().endsWith(".mp4")) {notice("create-error","Choose an MP4 video.","error");$("create-video").value="";return;}
  const max=Number(state.config?.max_upload_bytes);
  if(max>0&&f.size>max){notice("create-error","File exceeds "+sizeLabel(max)+".","error");$("create-video").value="";return;}
  state.localPreviewUrl=URL.createObjectURL(f);$("create-preview").src=state.localPreviewUrl;$("create-preview").hidden=false;$("create-placeholder").hidden=true;
  $("file-info").textContent=f.name+" · "+sizeLabel(f.size);
});
$("create-form").addEventListener("submit",e=>{
  e.preventDefault();action($("create-submit"),async()=>{
    const f=$("create-video").files[0],acct=$("create-account").value;
    if(!f||!acct)throw Error("Select an account and MP4 video.");
    if(!$("create-rights").checked)throw Error("Confirm you have the right to publish.");
    const body=new FormData();body.set("video",f);body.set("account_id",acct);body.set("caption",$("create-caption").value);
    for(const flag of ["is_aigc","allow_comment","allow_duet","allow_stitch","brand_organic","brand_content"]) body.set(flag,"false");
    const result=await request("/posts",{method:"POST",body});const post=result.post||result;
    if(!post.id)throw Error("Secret Site did not return a draft.");
    $("create-form").reset();cleanLocalPreview();$("file-info").textContent="";currentCount("create-caption","create-count");
    notify("Draft uploaded. Review the current account and choose privacy.");
    await openReview(String(post.id));
  },"create-error");
});
$("review-caption").addEventListener("input",()=>currentCount("review-caption","review-count"));
["review-privacy","review-consent","review-commercial","review-organic","review-branded","review-no-commercial","review-ai","review-comment","review-duet","review-stitch","review-cover"].forEach(id=>$(id).addEventListener("change",()=>{updateCommercial();refreshFormAvailability()}));
$("set-cover").addEventListener("click",()=>{
  if(!state.post||!editableStatuses.has(statusKey(state.post)))return;
  const t=$("review-video").currentTime;
  const ms=Math.floor(t*1000);
  if(Number.isFinite(ms)&&ms>=0)$("review-cover").value=String(ms);
});
$("save-draft").addEventListener("click",()=>action($("save-draft"),async()=>{await saveDraft(false);notify("Draft settings saved. No publication has started.");},"review-error"));
$("review-form").addEventListener("submit",e=>{e.preventDefault();action($("approve-draft"),approveDraft,"review-error");});
$("publish-draft").addEventListener("click",()=>action($("publish-draft"),publishDraft,"review-error"));
$("check-status").addEventListener("click",()=>action($("check-status"),async()=>{
  if(statusKey(state.post)==="approved"){await openReview(state.post.id);return;}
  await updateStatus();
},"review-error"));
$("revoke-approval").addEventListener("click",()=>action($("revoke-approval"),async()=>{
  if(!confirm("Revoke approval and unlock this draft for editing?"))return;
  const id=state.post.id;
  await request("/posts/"+encodeURIComponent(id)+"/revoke-approval",{method:"POST",body:{}});
  await openReview(id);notify("Approval revoked. Review new settings before approving again.");
},"review-error"));
$("delete-draft").addEventListener("click",()=>action($("delete-draft"),async()=>{
  if(!confirm("Delete the unpublished draft and its uploaded media?"))return;
  await request("/posts/"+encodeURIComponent(state.post.id),{method:"DELETE"});await openPanel("posts");notify("Draft deleted.");
},"review-error"));
$("token-form").addEventListener("submit",e=>{
  e.preventDefault();const b=e.currentTarget.querySelector('button[type="submit"]');
  action(b,async()=>{
    clearToken();const result=await request("/tokens",{method:"POST",body:{name:$("token-name").value}});
    if(!result.token)throw Error("Token was not returned.");
    $("new-token").value=String(result.token);$("token-display").hidden=false;$("token-name").value="";await refreshTokens();
  });
});
$("copy-token").addEventListener("click",async()=>{
  const input=$("new-token");try{await navigator.clipboard.writeText(input.value);notify("API key copied.");}
  catch{input.focus();input.select();notify("Select and copy the token manually.","warn");}
});
$("clear-token").addEventListener("click",clearToken);
$("delete-account-form").addEventListener("submit",e=>{
  e.preventDefault();const b=e.currentTarget.querySelector('button[type="submit"]');
  action(b,async()=>{
    if(!confirm("Delete your Secret Site account, keys, local drafts and uploaded media? This cannot be undone. TikTok posts already submitted are unaffected."))return;
    const result=await request("/auth/account",{method:"DELETE",body:{password:$("delete-password").value}});setReviewURL("");showAuth();notice("auth-error",result.message||"Your local account was deleted. TikTok posts already submitted are unaffected.","success");
  });
});
(async()=>{
  try {
    state.config=await request("/config",{auth:false});renderMode();
    try {const auth=await request("/auth/me",{auth:false});await showWorkspace(auth);}
    catch(e){if(e.status===401||e.status===403)showAuth();else throw e;}
  } catch(e) {showAuth("Workspace is unavailable: "+formatError(e));}
})();

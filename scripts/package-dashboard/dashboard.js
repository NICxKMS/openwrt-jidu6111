import {api, read, write, token} from "./api.js";
import {featured, filterPackages, actionFor} from "./catalog.js";
const $ = id => document.getElementById(id);
const node = (tag, text, cls) => {
  const e = document.createElement(tag);
  if (text !== undefined) e.textContent = text;
  if (cls) e.className = cls;
  return e;
};
const button = (text, handler, kind="secondary") => {
  const e = node("button", text, "button " + kind);
  e.type = "button";
  e.addEventListener("click", handler);
  return e;
};
const bytes = n => {
  if (!Number.isFinite(n) || n < 0) return "Unknown";
  const power = n ? Math.min(3, Math.floor(Math.log(n)/Math.log(1024))) : 0;
  return (n/1024**power).toLocaleString(undefined,{maximumFractionDigits:power?1:0}) + " " + ["B","KiB","MiB","GiB"][power];
};
const time = n => n ? new Date(n*1000).toLocaleString() : "Not checked";
const pendingKey = "pending:" + token;
const state = {page:"packages", filter:"all", index:0, data:null, selected:new Map(), preview:null,
  job:null, viewed:null, reviewError:null, busy:false, closed:false, online:false, pending:read(pendingKey,null), timer:null, restored:false};
const allowed = () => state.online && !state.busy && !state.closed && !state.pending && !["running","unverified"].includes(state.job?.state);
const currentPackages = () => state.data?.packages || [];
const find = name => currentPackages().find(p=>p.name===name);
function notice(message="", error=false) {
  $("notice").hidden=!message; $("notice").textContent=message; $("notice").dataset.error=String(error);
}
function setPending(id) { state.pending=id; write(pendingKey,id); }
function saveQueue() {if(state.data) write("queue:"+token,[...state.selected]);}
function controls() {
  $("connection").dataset.connected=String(state.online && !state.closed);
  $("connection").textContent=state.closed?"Session ended":state.online?"Router checked · "+state.data.router:"Connection needs refresh";
  $("refresh").disabled=state.busy||state.closed||state.job?.state==="running";
  $("end").disabled=state.busy||state.closed||!!state.pending||state.job?.state==="running";
  $("search").disabled=!state.data;
  $("export").disabled=!allowed();
  $("profile-file").disabled=!allowed();
  $("review").disabled=!allowed()||!state.selected.size;
  $("clear").disabled=!allowed();
  $("queue-review").disabled=!allowed()||!state.selected.size;
}
function busy(value) {state.busy=value;controls();renderLibrary();renderTransaction();renderQueueDialog();}
function route(page, focus=false) {
  const previous = state.page;
  state.page=page;
  if (previous!==page && ["packages","updates"].includes(page)) {
    $("search").value=""; $("category").value="all";
  }
  for (const id of ["overview","transactions","profiles"]) $(id).hidden=id!==page;
  $("library").hidden=!["packages","updates"].includes(page);
  for (const b of $("nav").querySelectorAll("button")) {
    if(b.dataset.page===page)b.setAttribute("aria-current","page");else b.removeAttribute("aria-current");
  }
  $("library-title").textContent=page==="updates"?"Updates":"Packages";
  $("library-description").textContent=page==="updates"?"Newer versions confirmed by the router's APK version comparison.":"Find software, inspect versions and queue changes for your router.";
  $("filters").hidden=page==="updates";
  state.index=0;
  if(page==="transactions") renderTransaction();
  if(["packages","updates"].includes(page))renderLibrary();
  if(focus)$("main").focus({preventScroll:true});
}
function selectPackage(name) {
  if(!allowed())return;
  const action=actionFor(find(name));
  if(!action)return;
  if(state.selected.has(name))state.selected.delete(name);
  else {
    // Keep updates individually reviewed until mixed transactions are validated
    // against the native APK version on the supported firmware.
    if((action==="update" && state.selected.size) || [...state.selected.values()].includes("update")) {
      notice("Review the existing selection first. Updates are reviewed one at a time.",true);return;
    }
    state.selected.set(name,action);
  }
  saveQueue();renderLibrary();controls();renderQueueDialog();
  document.querySelectorAll("[data-package]").forEach(b=>{if(b.dataset.package===name)b.focus({preventScroll:true});});
}
function packageRow(p) {
  const row=node("article",undefined,"package-row");
  row.dataset.selected=String(state.selected.has(p.name));
  const n=node("div",undefined,"name");
  const title=node("button",p.title||p.name,"package-title");title.addEventListener("click",()=>showDetails(p.name));
  n.append(title);
  if(p.title)n.append(node("code",p.name));
  n.append(node("p",featured[p.name]?.description||p.description||"No description supplied.","description"));
  const version=node("div",p.installed||p.version,"version");
  if(p.installed && p.available && p.installed!==p.version)version.append(node("small","Feed: "+p.version));
  const status=node("span",p.update_available?"Update available":p.installed?(p.available?"Installed":"Installed only"):"Available","status");
  status.dataset.kind=p.update_available?"update":p.installed?"installed":"available";
  const action=actionFor(p);
  const add=button(state.selected.has(p.name)?"Queued ✓":action==="update"?"Queue update":action?"Add +":"Details",()=>action?selectPackage(p.name):showDetails(p.name));
  add.dataset.package=p.name;
  add.disabled=!!action&&!allowed();
  if(action)add.setAttribute("aria-pressed",String(state.selected.has(p.name)));
  add.setAttribute("aria-label",add.textContent+" "+p.name);
  const size=node("span",bytes(p.size),"size");
  size.title=p.available?"Feed package installed size, excluding dependencies":"Installed package size";
  row.append(n,version,size,status,add);
  return row;
}
function renderLibrary() {
  if(!state.data)return;
  const list=filterPackages(currentPackages(),{query:$("search").value,filter:state.filter,group:$("category").value,sort:$("sort").value,updates:state.page==="updates"});
  const pageSize=20, pages=Math.max(1,Math.ceil(list.length/pageSize));
  state.index=Math.min(state.index,pages-1);
  const head=node("div",undefined,"table-head");
  for(const label of ["Package","Version","Size","Status","Action"])head.append(node("span",label));
  $("package-list").replaceChildren();
  if(list.length)$("package-list").append(head,...list.slice(state.index*pageSize,(state.index+1)*pageSize).map(packageRow));
  else $("package-list").append(node("p",state.page==="updates"&&!state.data.updates_checked?"Update comparison unavailable. Refresh to retry.":"No matching packages. Try another filter or search.","empty"));
  $("package-list").setAttribute("aria-busy","false");
  $("result-count").textContent=list.length+(list.length===1?" package":" packages");
  $("library-total").textContent=currentPackages().filter(p=>p.available).length+" in matching feed";
  $("pagination").hidden=pages===1;
  $("page-count").textContent="Page "+(state.index+1)+" of "+pages;
  $("prev").disabled=state.index===0;$("next").disabled=state.index===pages-1;
  $("selection").hidden=!state.selected.size;
  $("selection-count").textContent=state.selected.size+" selected";
  $("selection-hint").textContent=[...state.selected.keys()].slice(0,2).join(", ")+(state.selected.size>2?" + "+(state.selected.size-2)+" more":"");
  controls();
}
function renderQueueDialog(){
  const list=$("queue-items");
  if(!$("queue-dialog").open)return;
  list.replaceChildren();
  for(const [name,action] of state.selected){
    const row=node("div",undefined,"queue-item"), label=node("div");
    label.append(node("strong",find(name)?.title||name),node("code",name),node("span",action==="update"?"Update":"Install","muted"));
    const remove=button("Remove",()=>selectPackage(name),"quiet");remove.disabled=!allowed();remove.setAttribute("aria-label","Remove "+name+" from queue");
    row.append(label,remove);list.append(row);
  }
  if(!state.selected.size)list.append(node("p","Nothing selected.","empty"));
}
function routerUrl(path="/"){const host=state.data.router;return "https://"+(host.includes(":")?"["+host+"]":host)+path;}
function showDetails(name) {
  const p=find(name);if(!p)return;
  $("detail-title").textContent=p.title||name;
  const body=$("detail-content"), dl=node("dl",undefined,"identity");
  for(const [k,v] of [["Package",name],["Installed",p.installed||"Not installed"],["Feed version",p.available?p.version:"Not in feed"],["Installed size",bytes(p.size)],["Download",bytes(p.download)],["Architecture",p.arch||"Unknown"],["License",p.license||"Unknown"]])dl.append(node("dt",k),node("dd",v));
  body.replaceChildren(node("p",featured[name]?.description||p.description||"No description supplied."),dl);
  if(featured[name]?.note)body.append(node("p",featured[name].note,"notice"));
  if(name==="luci-app-adblock-fast"&&!p.installed){
    const tools=["gawk","grep","sed","coreutils-sort"].filter(n=>actionFor(find(n))==="install"&&!state.selected.has(n));
    if(tools.length){
      const add=button("Queue recommended processing tools",()=>{
        if(!allowed()||[...state.selected.values()].includes("update"))return;
        for(const n of tools)if(actionFor(find(n))==="install")state.selected.set(n,"install");
        saveQueue();$("details").close();renderLibrary();
      });
      add.disabled=!allowed()||[...state.selected.values()].includes("update");
      body.append(add);
    }
  }
  if(p.depends?.length){const deps=node("ul",undefined,"dependencies");for(const dep of p.depends)deps.append(node("li",dep));body.append(node("h3","Direct dependencies"),deps);}
  const actions=node("div",undefined,"action-row");
  try{const u=new URL(p.url);if(["https:","http:"].includes(u.protocol)){const a=node("a","Project website ↗","button secondary");a.href=u.href;a.target="_blank";a.rel="noopener noreferrer";actions.append(a);}}catch{}
  if(actionFor(p)){const b=button(state.selected.has(name)?"Remove from queue":"Add to queue",()=>{$("details").close();selectPackage(name);},"primary");b.disabled=!allowed();actions.append(b);}
  body.append(actions);if(!$("details").open)$("details").showModal();
}
function applyCatalog(data) {
  state.data=data;state.online=data.connected;state.job=data.job||null;
  if(state.pending && state.job?.preview_id===state.pending)setPending(null);
  if(!state.restored){const saved=read("queue:"+token,[]);if(Array.isArray(saved))for(const item of saved)if(Array.isArray(item)&&item.length===2&&actionFor(find(item[0]))===item[1])state.selected.set(...item);state.restored=true;}
  for(const [name,action] of state.selected)if(actionFor(find(name))!==action)state.selected.delete(name);
  saveQueue();
  $("router-address").textContent=data.router;$("feed-name").textContent=data.feed_label;
  $("luci").href=routerUrl();$("luci").hidden=false;
  $("update-count").textContent=data.updates_checked===false?"?":data.packages.filter(p=>p.update_available).length;
  $("checked").textContent="Checked "+time(data.checked_at);
  const metrics=$("metrics");metrics.replaceChildren();
  for(const [label,value,sub] of [
    ["Installed packages",data.packages.filter(p=>p.installed).length,data.feed_label],
    ["Writable storage",bytes(data.resources?.storage?.free),"Free on /overlay"],
    ["Available memory",bytes(data.resources?.memory?.available),"At last refresh"]
  ]){const m=node("div",undefined,"metric");m.append(node("span",label),node("strong",value),node("span",sub));metrics.append(m);}
  $("identity").replaceChildren();
  for(const [key,value] of Object.entries({...data.identity,kernel:data.kernel}))if(value)$("identity").append(node("dt",key.replaceAll("_"," ").replace(/^./,c=>c.toUpperCase())),node("dd",value));
  $("trust-copy").textContent=data.feed_label+" · kernel compatibility checked at startup. "+(data.feed_label.startsWith("Local")?"A manually supplied feed is not equivalent to a verified release manifest.":"The release feed is matched to the router identity.");
  controls();renderLibrary();renderTransaction();
}
function download(text,name){const url=URL.createObjectURL(new Blob([text],{type:"text/plain"}));const a=node("a");a.href=url;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);}
function logView(parent, output) {
  if(!output)return;
  const details=node("details"), pre=node("pre",output);pre.tabIndex=0;
  details.append(node("summary","APK output"),button("Save log ↓",()=>download(output,"jidu6111-transaction.log")),pre);parent.append(details);
}
function renderTransaction() {
  const content=$("transaction-content");
  if(state.page!=="transactions")return;
  const plan=state.preview, job=state.viewed||state.job;
  const oldLog=content.querySelector("details")?.open;
  const focused = content.contains(document.activeElement) ? document.activeElement.textContent : null;
  const oldPre = content.querySelector("pre");
  const oldScroll = oldPre ? oldPre.scrollTop : 0;
  const atEnd = oldPre ? oldPre.scrollTop + oldPre.clientHeight >= oldPre.scrollHeight - 20 : true;
  content.replaceChildren();
  if(plan){
    content.append(node("h2","Review package changes"),node("p","The native APK solver selected these exact versions. Confirm only if the changes are expected.","muted"));
    content.append(node("p","Target: "+state.data.router+" · "+state.data.feed_label,"transaction-target"));
    const summary=node("div",undefined,"plan-summary");
    for(const [k,v] of [["Operations",plan.changes.length],["Estimated installed size",bytes(plan.size)],["Free storage",bytes(plan.storage?.free)]]){const cell=node("div");cell.append(node("span",k),node("strong",v));summary.append(cell);}
    content.append(summary,node("p","Estimate includes full installed sizes, not the net storage difference. Plan expires at "+time(plan.expires_at)+".","muted"));
    for(const change of plan.changes){const row=node("div",undefined,"change-row");const name=node("div");name.append(node("code",change.name),node("small",change.version));row.append(node("strong",change.action),name,node("span",(change.requested?"Requested":"Dependency")+" · "+bytes(change.size)));content.append(row);}
    logView(content,plan.output);
    const actions=node("div",undefined,"action-row");
    const confirm=button("Confirm and apply",submit,"primary");confirm.disabled=!allowed()||Date.now()/1000>=plan.expires_at;confirm.id="confirm";
    const back=button("Back to selection",()=>{state.preview=null;route("packages",true);});back.disabled=state.busy;
    actions.append(confirm,back);content.append(actions);
  }else if(state.pending){
    content.append(node("h2","Checking submitted transaction"),node("p","Waiting for the installer to acknowledge the reviewed plan. Do not submit another transaction."));
    const refreshButton=button("Refresh status",refresh);
    refreshButton.disabled=state.busy||state.job?.state==="running";
    content.append(refreshButton);
  }else if(state.reviewError){
    content.append(node("h2","Review could not complete"),node("p",state.reviewError.message));
    logView(content,state.reviewError.output);
    content.append(button("Back to selection",()=>{state.reviewError=null;route("packages",true);}));
  }else if(state.busy && !job?.state?.includes("running")){
    content.append(node("h2","Checking router state"),node("p","Waiting for the installer to complete the request.","muted"));
  }else if(job){
    const running=job.state==="running";
    content.append(node("h2",running?"Applying package changes":job.success?"Transaction verified":job.state==="unverified"?"Verification required":"Transaction not verified"),node("p",job.message));
    if(running){
      const progress=node("progress");
      progress.setAttribute("aria-label","APK package operation progress");
      const last=[...(job.output||"").matchAll(/\(\s*(\d+)\/\s*(\d+)\) ([^\n]+)/g)].at(-1);
      if(last && Number(last[2])>0 && Number(last[1])<=Number(last[2])){
        progress.max=Number(last[2]);progress.value=Number(last[1]);
        content.append(node("p",last[1]+" of "+last[2]+" · "+last[3],"muted"));
      }
      content.append(progress,node("p","Keep the WSL terminal open. You can continue browsing.","muted"));
    }
    content.append(node("p",job.names.join(", "),"muted"));
    logView(content,job.output);
    const actions=node("div",undefined,"action-row");
    actions.append(button("Browse packages",()=>route("packages",true)));
    if(!running)actions.append(button("Save receipt ↓",()=>download(JSON.stringify({
      transaction:job.id, started:job.started, finished:job.finished, state:job.state, success:job.success,
      apk_exit:job.apk_exit, names:job.names, versions:job.versions, message:job.message,
      firmware:state.data.identity, feed:state.data.feed_label
    },null,2)+"\n","jidu6111-transaction.json")));
    if(job.state==="unverified"){const b=button("Refresh verification",refresh,"primary");b.disabled=state.busy;actions.append(b);}
    content.append(actions);
    if(job.success&&!running)for(const name of job.names){
      const feature=featured[name];if(!feature?.note)continue;
      const next=node("p",feature.note,"notice");
      if(feature.path){const link=node("a"," "+feature.label+" ↗");link.href=routerUrl(feature.path);link.target="_blank";link.rel="noopener noreferrer";next.append(link);}
      content.append(next);
    }
  }else content.append(node("h2","No active transaction"),node("p","Select packages in the library to review a transaction.","muted"),button("Browse packages",()=>route("packages",true),"primary"));
  if(oldLog&&content.querySelector("details"))content.querySelector("details").open=true;
  const pre=content.querySelector("pre");
  if(pre)pre.scrollTop=atEnd?pre.scrollHeight:oldScroll;
  if(focused)for(const b of content.querySelectorAll("button,summary"))if(b.textContent===focused&&!b.disabled){b.focus({preventScroll:true});break;}
  $("history").replaceChildren();
  for(const item of state.data?.history||[]){const row=node("div",undefined,"history-row");row.append(node("span",item.names.join(", ")),node("span",item.state==="running"?"Running":item.success?"Verified":item.state==="unverified"?"Unverified":"Failed"),button("View",async()=>{try{state.viewed=await api("job/"+item.id);state.preview=null;state.reviewError=null;renderTransaction();}catch(e){notice(e.message,true);}}));$("history").append(row);}
  if(!$("history").childElementCount)$("history").append(node("p","No completed or active transactions yet.","muted"));
}
async function review() {
  if(!allowed()||!state.selected.size)return;
  state.preview=null;state.viewed=null;state.reviewError=null;busy(true);route("transactions",true);notice("Checking native package dependencies and router state…");
  try {
    const names=[...state.selected.keys()], updates=[...state.selected].filter(([,a])=>a==="update").map(([n])=>n);
    const plan=await api("preview",{names,upgrade:updates.length===1});
    applyCatalog(plan.catalog);state.preview=plan;notice("");
  }catch(e){state.reviewError=e;notice(e.message,true);if(e.status===503)state.online=false;}
  finally{busy(false);}
}
async function submit() {
  if(!allowed()||!state.preview)return;
  const id=state.preview.id;setPending(id);state.preview=null;busy(true);notice("Submitting reviewed plan…");
  try{state.job=await api("install",{id});setPending(null);state.viewed=null;notice("");}
  catch(e){if(e.status===400||e.status===422){setPending(null);}notice(e.message+" Refresh to verify whether the request started.",true);}
  finally{busy(false);schedule(300);}
}
async function refresh() {
  if(state.busy||state.closed||state.job?.state==="running")return;
  busy(true);
  try {
    const data=await api("refresh",{});
    applyCatalog(data);setPending(null);state.preview=null;state.viewed=null;state.reviewError=null;
    notice(data.job?.state==="unverified"?data.job.message:"Router inventory refreshed.",data.job?.state==="unverified");
  } catch(e){state.online=false;notice(e.message,true);}
  finally{busy(false);}
}
function schedule(ms=1200){clearTimeout(state.timer);if(!state.closed&&(state.job?.state==="running"||state.pending))state.timer=setTimeout(poll,ms);}
async function poll(){
  try{
    const job=await api("job");
    if(job && (!state.pending || state.pending===job.preview_id)){if(job.state!=="running")state.online=false;state.job=job;if(state.pending===job.preview_id)setPending(null);
      if(job.state!=="running"){applyCatalog(await api("catalog"));notice(job.message,!job.success);}
      else{controls();renderTransaction();}
    }
  }catch(e){state.online=false;notice(e.message,true);controls();}
  if(state.job?.state==="running"||state.pending)schedule(1500);
}
$("nav").addEventListener("click",e=>{const b=e.target.closest("[data-page]");if(b)route(b.dataset.page,true);});
$("filters").addEventListener("click",e=>{const b=e.target.closest("[data-filter]");if(!b)return;state.filter=b.dataset.filter;state.index=0;for(const f of $("filters").querySelectorAll("button"))f.setAttribute("aria-pressed",String(f===b));renderLibrary();});
for(const id of ["search","category","sort"])$(id).addEventListener(id==="search"?"input":"change",()=>{state.index=0;renderLibrary();});
for(const [id,n] of [["prev",-1],["next",1]])$(id).addEventListener("click",()=>{state.index+=n;renderLibrary();$("library-title").scrollIntoView({block:"nearest"});});
$("clear").addEventListener("click",()=>{if(allowed()){state.selected.clear();saveQueue();renderLibrary();}});
$("review").addEventListener("click",review);
$("show-selection").addEventListener("click",()=>{$("queue-dialog").showModal();renderQueueDialog();});
$("close-queue").addEventListener("click",()=>$("queue-dialog").close());
$("queue-review").addEventListener("click",()=>{$("queue-dialog").close();review();});
$("refresh").addEventListener("click",refresh);
$("close-details").addEventListener("click",()=>$("details").close());
$("end").addEventListener("click",async()=>{busy(true);try{await api("close",{});state.closed=true;state.online=false;clearTimeout(state.timer);write("dashboard-token","");notice("Session ended. You can close this tab.");}catch(e){notice(e.message,true);}finally{busy(false);}});
$("export").addEventListener("click",async()=>{if(!allowed())return;busy(true);try{const data=await api("profile",{});download(data.names.join("\n")+"\n","jidu6111-packages.txt");notice("Package list exported.");}catch(e){notice(e.message,true);}finally{busy(false);}});
$("profile-file").addEventListener("change",async e=>{
  const file=e.target.files[0];e.target.value="";if(!file||!allowed())return;
  try{
    if(file.size>262144)throw new Error("Package list is too large.");
    const names=[...new Set((await file.text()).split(/\r?\n/).map(s=>s.trim()).filter(Boolean))];
    if(names.some(n=>!/^[A-Za-z0-9][A-Za-z0-9_.+-]*$/.test(n)))throw new Error("Choose a plain text file containing one package name per line.");
    const installed=names.filter(n=>find(n)?.installed), available=names.filter(n=>actionFor(find(n))==="install"), missing=names.filter(n=>!installed.includes(n)&&!available.includes(n));
    const panel=$("restore-result");panel.hidden=false;panel.replaceChildren(node("h2","Restore preview"));
    for(const [label,items] of [["Already installed",installed],["Available to install",available],["Unavailable or protected",missing]]){const d=node("details");d.append(node("summary",label+" ("+items.length+")"),node("p",items.join(", ")||"None","muted"));panel.append(d);}
    const add=button("Queue "+available.length+" available packages",()=>{if(!allowed())return;if([...state.selected.values()].includes("update")){notice("Review or clear the queued update first.",true);return;}for(const n of available)if(actionFor(find(n))==="install")state.selected.set(n,"install");saveQueue();route("packages",true);},"primary");add.disabled=!available.length;panel.append(add);
  }catch(error){notice(error.message,true);}
});
const theme=read("theme",matchMedia("(prefers-color-scheme: dark)").matches?"dark":"light",true);
function setTheme(value){document.documentElement.dataset.theme=value==="dark"?"dark":"light";$("theme").textContent=value==="dark"?"Light":"Dark";$("theme").setAttribute("aria-label","Switch to "+(value==="dark"?"light":"dark")+" theme");}
setTheme(theme);
$("theme").addEventListener("click",()=>{const value=document.documentElement.dataset.theme==="dark"?"light":"dark";setTheme(value);write("theme",value,true);});
document.addEventListener("keydown",e=>{if(e.key==="/"&&!$("details").open&&!$("queue-dialog").open&&!e.target.matches("input,textarea,select")){e.preventDefault();if(!["packages","updates"].includes(state.page))route("packages");$("search").focus();}});
api("catalog").then(data=>{applyCatalog(data);if(state.job?.state==="running"||state.pending){route("transactions");schedule();}}).catch(e=>{notice(e.message,true);$("package-list").replaceChildren(node("p","Open the dashboard URL printed in WSL.","empty"));controls();});

import {api, read, write, token} from "./api.js";
import {featured, filterPackages, actionFor, category, packageRoles, dependencyName} from "./catalog.js";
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
  job:null, viewed:null, reviewError:null, busy:false, closed:false, online:false, pending:read(pendingKey,null), timer:null, restored:false, awaitingCatalog:false};
const allowed = () => state.online && !state.busy && !state.closed && !state.pending && !state.awaitingCatalog && !["running","unverified"].includes(state.job?.state);
const libraryPages = ["packages","all","installed","updates"];
const currentPackages = () => state.data?.packages || [];
const find = name => currentPackages().find(p=>p.name===name);
let roles = new Map();
const role = name => roles.get(name)||{component:false,referencedBy:[]};
function notice(message="", error=false) {
  $("notice").hidden=!message; $("notice").textContent=message; $("notice").dataset.error=String(error);
}
function setPending(id) { state.pending=id; write(pendingKey,id); }
function saveQueue() {
  if(state.preview && JSON.stringify([...state.selected.keys()].sort())!==JSON.stringify(state.preview.changes.filter(c=>c.requested).map(c=>c.name).sort()))state.preview=null;
  if(state.data)write("queue:"+token,[...state.selected]);
}
function controls() {
  $("connection").dataset.connected=String(state.online && !state.closed);
  $("connection").textContent=state.closed?"Session ended":state.online?"Router checked":"Connection needs refresh";
  $("refresh").disabled=state.busy||state.closed||state.job?.state==="running";
  $("end").disabled=state.busy||state.closed||!!state.pending||state.awaitingCatalog||state.job?.state==="running";
  $("search").disabled=!state.data;
  $("activity-indicator").hidden=!(state.job?.state==="running"||state.pending||state.awaitingCatalog||state.job?.state==="unverified");
  $("export").disabled=!allowed();
  $("profile-file").disabled=!allowed();
  $("review").disabled=!allowed()||!state.selected.size;
  $("clear").disabled=!allowed();
  $("queue-review").disabled=!allowed()||!state.selected.size;
}
function busy(value) {state.busy=value;controls();renderLibrary();renderTransaction();renderQueueDialog();}
function route(page, focus=false) {
  const previous=state.page;
  if(previous==="transactions"&&page!==previous)state.preview=null;
  state.page=page;
  if(previous!==page && $("notice").dataset.error!=="true" && !state.busy)notice("");
  if(previous!==page && libraryPages.includes(page)) {
    $("search").value=""; $("category").value="all"; $("components").checked=false; state.filter="all";
    for(const b of $("filters").querySelectorAll("button"))b.setAttribute("aria-pressed",String(b.dataset.filter==="all"));
  }
  for(const id of ["overview","transactions","profiles"])$(id).hidden=id!==page;
  $("library").hidden=!libraryPages.includes(page);
  for(const b of $("nav").querySelectorAll("button")) {
    if(b.dataset.page===page)b.setAttribute("aria-current","page");else b.removeAttribute("aria-current");
  }
  const labels={
    packages:["Discover","Recommended packages for this router."],
    all:["All packages","Browse software and optional hardware support. Dependencies are automatic."],
    installed:["Installed","Packages currently installed on this router."],
    updates:["Updates","Newer versions confirmed by APK."]
  };
  if(labels[page]){
    $("library-title").textContent=labels[page][0];
    $("library-description").textContent=labels[page][1];
  }
  $("filters").hidden=["installed","updates"].includes(page);
  $("components").closest("label").hidden=page==="updates";
  $("search").placeholder=page==="installed"?"Search installed packages…":page==="updates"?"Search available updates…":"Search packages or features…";
  $("search").setAttribute("aria-label",$("search").placeholder.replace("…",""));
  state.index=0;
  if(page==="transactions")renderTransaction();
  if(libraryPages.includes(page))renderLibrary();
  renderSelection();
  if(focus){$("main").focus({preventScroll:true});window.scrollTo({top:0});}
}
function selectPackage(name) {
  if(!allowed())return;
  const action=actionFor(find(name));
  if(!action)return;
  if(state.selected.has(name))state.selected.delete(name);
  else {
    // Keep updates individually reviewed until mixed transactions are validated
    // against the native APK version on the supported firmware.
    if((action!=="install" && state.selected.size) || [...state.selected.values()].some(a=>a!=="install")) {
      notice("Review the existing selection first. Updates and engine switches are reviewed one at a time.",true);return;
    }
    state.selected.set(name,action);
  }
  saveQueue();renderLibrary();controls();renderQueueDialog();
  if($("queue-dialog").open){
    const next=$("queue-items").querySelector("button")||$("close-queue");next.focus();
  }else{
    const target=[...document.querySelectorAll("[data-package]")].find(b=>b.dataset.package===name);
    target?.focus({preventScroll:true});
  }
}
const featureNames={
  "luci-app-sqm":"Smart Queue Management","luci-app-nicx-telemetry":"Nicx Router Monitor",
  "luci-app-adguardhome":"AdGuard Home settings (LuCI)","luci-app-adblock-fast":"Adblock Fast",
  "luci-app-https-dns-proxy":"Encrypted DNS","luci-proto-wireguard":"WireGuard",
  "luci-app-nlbwmon":"Bandwidth monitor","luci-app-statistics":"System graphs",
  "vnstat2":"Traffic totals","zram-swap":"Compressed swap","htop":"Process monitor"
};
const groupNames={network:"Networking & VPN",dns:"DNS & privacy",monitoring:"Monitoring",system:"System & storage",drivers:"Drivers & libraries",other:"Other"};
const featureOrder=["luci-app-sqm","luci-proto-wireguard","luci-app-adblock-fast","adguardhome","luci-app-adguardhome","luci-app-https-dns-proxy","luci-app-nicx-telemetry","luci-app-nlbwmon","vnstat2","htop","zram-swap","luci-app-statistics"];
function packageName(p){return p.name==="adguardhome" ? (p.title||p.name) : (featureNames[p.name]||p.title||p.name);}
function packageAction(p){
  const action=actionFor(p);
  const selected=state.selected.has(p.name);
  const component=role(p.name).component;
  const label=selected?"Selected":component?"Details":action==="switch"?"Switch engine":action==="update"?"Queue update":action?"Add":"Details";
  const add=button(label,()=>action&&(!component||selected)?selectPackage(p.name):showDetails(p.name),action&&!selected&&!component?"primary":"secondary");
  add.dataset.package=p.name;
  add.disabled=!!action&&!allowed()&&(!component||selected);
  if(action&&(!component||selected))add.setAttribute("aria-pressed",String(selected));
  add.setAttribute("aria-label",label+" "+packageName(p));
  return add;
}
function statusFor(p){
  const status=node("span",p.engine_switch_available?"Switch available":p.update_available?"Update available":p.installed?(p.available?"Installed":"Outside feed"):"Not installed","status");
  status.dataset.kind=p.engine_switch_available||p.update_available?"update":p.installed?"installed":"available";
  return status;
}
function featureCard(p){
  const card=node("article",undefined,"package-row feature-card");
  card.dataset.selected=String(state.selected.has(p.name));
  const top=node("div",undefined,"feature-top");
  const title=node("button",packageName(p),"package-title");title.addEventListener("click",()=>showDetails(p.name));
  top.append(title,statusFor(p));
  const bottom=node("div",undefined,"feature-bottom"),meta=node("div",undefined,"feature-meta");
  meta.append(node("code",p.name,"feature-name"));
  if(p.name==="adguardhome"){
    meta.append(node("small",p.installed?"Installed: "+p.installed:"Not installed"));
    if(p.available)meta.append(node("small","Feed: "+p.version));
  }
  bottom.append(meta,packageAction(p));
  card.append(node("span",groupNames[category(p.name)],"feature-category"),top,node("p",featured[p.name]?.description||p.description||"No description supplied.","feature-description"),bottom);
  return card;
}
function packageRow(p) {
  const row=node("article",undefined,"package-row");
  row.dataset.selected=String(state.selected.has(p.name));
  const n=node("div",undefined,"name");
  const title=node("button",packageName(p),"package-title");title.addEventListener("click",()=>showDetails(p.name));
  n.append(title);
  if(packageName(p)!==p.name)n.append(node("code",p.name));
  n.append(node("p",featured[p.name]?.description||p.description||"No description supplied.","description"));
  const version=node("div",p.installed||p.version,"version");
  if(p.installed && p.available && p.installed!==p.version)version.append(node("small","Feed: "+p.version));
  if(role(p.name).component)n.append(node("span",p.installed&&p.requested===true?"Requested component":"Supporting package","component-label"));
  const status=statusFor(p),add=packageAction(p);
  const size=node("span",bytes(p.size),"size");
  size.title=p.available?"Feed package installed size, excluding dependencies":"Installed package size";
  row.append(n,version,size,status,add);
  return row;
}
function renderSelection(){
  $("selection").hidden=!state.selected.size||state.page==="transactions"||state.closed;
  $("selection-count").textContent=state.selected.size+" selected";
  $("selection-hint").textContent=[...state.selected.keys()].slice(0,2).map(n=>packageName(find(n)||{name:n})).join(", ")+(state.selected.size>2?" + "+(state.selected.size-2)+" more":"");
}
function renderLibrary() {
  if(!state.data)return;
  const query=$("search").value.trim();
  const discover=state.page==="packages"&&!query&&!$("components").checked;
  const candidates=filterPackages(currentPackages(),{query,filter:state.page==="installed"?"installed":state.filter,group:$("category").value,sort:$("sort").value,updates:state.page==="updates"})
    .filter(p=>!discover||Object.hasOwn(featured,p.name));
  const hiddenCount=candidates.filter(p=>role(p.name).component).length;
  const list=candidates.filter(p=>state.page==="updates"||$("components").checked||!role(p.name).component);
  if(discover&&$("sort").value==="recommended")list.sort((a,b)=>Number(!actionFor(a))-Number(!actionFor(b))||featureOrder.indexOf(a.name)-featureOrder.indexOf(b.name));
  const pageSize=discover?24:30, pages=Math.max(1,Math.ceil(list.length/pageSize));
  state.index=Math.min(state.index,pages-1);
  const root=$("package-list");
  root.className=discover?"feature-grid":list.length?"package-table":"";
  root.replaceChildren();
  if(list.length){
    if(!discover){
      const head=node("div",undefined,"table-head");
      for(const label of ["Package","Version","Package size","Status","Action"])head.append(node("span",label));
      root.append(head);
    }
    root.append(...list.slice(state.index*pageSize,(state.index+1)*pageSize).map(discover?featureCard:packageRow));
  }else{
    const message=hiddenCount&&!$("components").checked?"Matching packages are supporting components.":state.page==="updates"&&!state.data.updates_checked?"Could not check for updates. Refresh to retry.":state.page==="updates"&&!query&&$("category").value==="all"?"No available updates in this repository.":"No matching packages.";
    const empty=node("div",undefined,"empty");empty.append(node("strong",message));
    if(hiddenCount&&!$("components").checked)empty.append(button("Show "+hiddenCount+" supporting packages",()=>{
      $("components").checked=true;state.index=0;renderLibrary();
    }));
    else if(state.page!=="updates"||query||$("category").value!=="all")empty.append(button("Reset filters",()=>{
      $("search").value="";$("category").value="all";$("components").checked=false;state.filter="all";state.index=0;
      for(const b of $("filters").querySelectorAll("button"))b.setAttribute("aria-pressed",String(b.dataset.filter==="all"));
      renderLibrary();
    }));
    root.append(empty);
  }
  root.setAttribute("aria-busy","false");
  $("search-clear").hidden=!query;
  $("browse-more").hidden=!discover;
  $("result-count").textContent=list.length+(list.length===1?" package":" packages")+(state.page!=="updates"&&!$("components").checked&&hiddenCount?" · "+hiddenCount+" supporting hidden":"");
  $("library-title").textContent=query&&state.page==="packages"?"Search results":({packages:"Discover",all:"All packages",installed:"Installed",updates:"Updates"})[state.page]||"Software";
  $("library-description").textContent=query&&state.page==="packages"?"Software matches. Include supporting packages if needed.":({packages:"Recommended packages for this router.",all:"Browse software and optional hardware support. Dependencies are automatic.",installed:"Packages currently installed on this router.",updates:"Newer versions confirmed by APK."})[state.page]||"";
  $("pagination").hidden=pages===1;
  $("page-count").textContent="Page "+(state.index+1)+" of "+pages;
  $("prev").disabled=state.index===0;$("next").disabled=state.index===pages-1;
  renderSelection();controls();
}
function renderQueueDialog(){
  const list=$("queue-items");
  if(!$("queue-dialog").open)return;
  list.replaceChildren();
  for(const [name,action] of state.selected){
    const row=node("div",undefined,"queue-item"), label=node("div");
    label.append(node("strong",packageName(find(name)||{name})),node("code",name),node("span",action==="switch"?"Switch engine":action==="update"?"Update":"Install","muted"));
    const remove=button("Remove",()=>selectPackage(name),"quiet");remove.disabled=!allowed();remove.setAttribute("aria-label","Remove "+name+" from queue");
    row.append(label,remove);list.append(row);
  }
  if(!state.selected.size)list.append(node("p","Nothing selected.","empty"));
}
function routerUrl(path="/"){const host=state.data.router;return "https://"+(host.includes(":")?"["+host+"]":host)+path;}
function showDetails(name) {
  const p=find(name);if(!p)return;
  $("detail-title").textContent=packageName(p);
  const body=$("detail-content"), dl=node("dl",undefined,"identity");
  for(const [k,v] of [["Package",name],["Installed",p.installed||"Not installed"],["Feed version",p.available?p.version:"Not in feed"],["Package installed size",bytes(p.size)],["Package download",bytes(p.download)],["Architecture",p.arch||"Unknown"],["License",p.license||"Unknown"]])dl.append(node("dt",k),node("dd",v));
  if(p.installed&&p.requested!==null&&p.requested!==undefined)dl.append(node("dt","APK world"),node("dd",p.requested?"Requested (may be a firmware default)":"Not explicitly requested"));
  body.replaceChildren(node("p",featured[name]?.description||p.description||"No description supplied."),dl,node("p","Sizes exclude dependencies. Review the resolved installation plan for the combined estimate.","muted"));
  if(role(name).component)body.append(node("p","This is a supporting package. Normally, select the software that needs it instead. APK installs required components automatically.","notice"));
  if(featured[name]?.note)body.append(node("p",featured[name].note,"notice"));
  if(name==="luci-app-adblock-fast"&&!p.installed){
    const tools=["gawk","grep","sed","coreutils-sort"].filter(n=>actionFor(find(n))==="install"&&!state.selected.has(n));
    if(tools.length){
      const add=button("Queue recommended processing tools",()=>{
        if(!allowed()||[...state.selected.values()].some(a=>a!=="install"))return;
        for(const n of tools)if(actionFor(find(n))==="install")state.selected.set(n,"install");
        saveQueue();$("details").close();renderLibrary();
      });
      add.disabled=!allowed()||[...state.selected.values()].some(a=>a!=="install");
      body.append(add);
    }
  }
  const declared=p.available?p.depends:p.installed_depends;
  if(declared?.length){
    const section=node("details"),deps=node("ul",undefined,"dependencies");
    for(const dep of declared){
      const target=dependencyName(dep), item=node("li");
      if(target&&find(target)){
        const link=button(dep,()=>showDetails(target),"quiet");item.append(link);
        if(find(target).installed)item.append(node("small"," · installed"));
      }else item.textContent=dep;
      deps.append(item);
    }
    section.append(node("summary","Declared dependencies ("+declared.length+")"),deps,node("p","APK resolves version constraints, providers and indirect dependencies during review.","muted"));
    body.append(section);
  }
  if(role(name).referencedBy.length){
    const section=node("details"),list=node("ul",undefined,"dependencies");
    for(const target of role(name).referencedBy){const item=node("li");item.append(button(packageName(find(target)),()=>showDetails(target),"quiet"));list.append(item);}
    section.append(node("summary","Referenced by ("+role(name).referencedBy.length+")"),list,node("p","Direct named references in the catalog, not a complete solver result.","muted"));body.append(section);
  }
  const actions=node("div",undefined,"action-row");
  try{const u=new URL(p.url);if(["https:","http:"].includes(u.protocol)){const a=node("a","Project website ↗","button secondary");a.href=u.href;a.target="_blank";a.rel="noopener noreferrer";actions.append(a);}}catch{}
  if(actionFor(p)){const b=button(state.selected.has(name)?"Remove from queue":role(name).component?"Queue component explicitly":actionFor(p)==="switch"?"Switch engine":"Add to queue",()=>{$("details").close();selectPackage(name);},"primary");b.disabled=!allowed();actions.append(b);}
  body.append(actions);if(!$("details").open)$("details").showModal();else $("close-details").focus();
}
function applyCatalog(data) {
  state.data=data;roles=packageRoles(data.packages);state.online=data.connected;state.job=data.job||null;
  if(state.pending && state.job?.preview_id===state.pending)setPending(null);
  if(!state.restored){const saved=read("queue:"+token,[]);if(Array.isArray(saved))for(const item of saved)if(Array.isArray(item)&&item.length===2&&actionFor(find(item[0]))===item[1])state.selected.set(...item);state.restored=true;}
  for(const [name,action] of state.selected)if(actionFor(find(name))!==action)state.selected.delete(name);
  saveQueue();
  $("router-address").textContent="JIDU6111 · "+data.router;
  $("connection").title="Last checked: "+time(data.checked_at);$("feed-name").textContent=data.feed_label;
  $("luci").href=routerUrl();$("luci").hidden=false;
  $("installed-count").textContent=data.packages.filter(p=>p.installed).length;
  const storage=data.resources?.storage;
  $("storage-short").textContent=Number.isFinite(storage?.free)?bytes(storage.free)+" free":"Storage unknown";
  $("storage-meter").hidden=!(Number.isFinite(storage?.total)&&storage.total>0&&Number.isFinite(storage?.free));
  if(!$("storage-meter").hidden)$("storage-meter").value=Math.max(0,Math.min(100,100*(1-storage.free/storage.total)));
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
  controls();renderLibrary();renderTransaction();renderQueueDialog();
}
function download(text,name){const url=URL.createObjectURL(new Blob([text],{type:"text/plain"}));const a=node("a");a.href=url;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);}
function logView(parent, output) {
  if(!output)return;
  const details=node("details",undefined,"apk-log"), pre=node("pre",output);pre.tabIndex=0;
  details.append(node("summary","APK output"),button("Save log ↓",()=>download(output,"jidu6111-transaction.log")),pre);parent.append(details);
}
function renderTransaction() {
  const content=$("transaction-content");
  if(state.page!=="transactions")return;
  const plan=state.preview, job=state.viewed?.id===state.job?.id ? state.job : state.viewed||state.job;
  const oldLog=content.querySelector(".apk-log")?.open;
  const oldDependencies=content.querySelector(".dependency-plan")?.open;
  const focused = content.contains(document.activeElement) ? document.activeElement.textContent : null;
  const oldPre = content.querySelector("pre");
  const oldScroll = oldPre ? oldPre.scrollTop : 0;
  const atEnd = oldPre ? oldPre.scrollTop + oldPre.clientHeight >= oldPre.scrollHeight - 20 : true;
  content.replaceChildren();
  if(plan){
    content.append(node("h2","Review package changes"),node("p","The native APK solver selected these exact versions. Confirm only if the changes are expected.","muted"));
    content.append(node("p","Target: "+state.data.router+" · "+state.data.feed_label,"transaction-target"));
    if(plan.engine_switch)content.append(node("p","This switches the AdGuard Home filtering engine and may interrupt DNS. Before confirming, keep a configuration backup, working DNS fallback, and the previous signed engine feed. A successful APK transaction does not prove DNS service health.","notice"));
    const summary=node("div",undefined,"plan-summary");
    for(const [k,v] of [["Operations",plan.changes.length],["Estimated installed size",bytes(plan.size)],["Free storage",bytes(plan.storage?.free)]]){const cell=node("div");cell.append(node("span",k),node("strong",v));summary.append(cell);}
    content.append(summary,node("p","Estimate includes full installed sizes, not the net storage difference. Plan expires at "+time(plan.expires_at)+".","muted"));
    const selected=plan.changes.filter(c=>c.requested), dependencies=plan.changes.filter(c=>!c.requested);
    content.append(node("p",selected.length+" selected · "+dependencies.length+" automatic dependency changes. Shared dependencies are counted once.","muted"));
    for(const [label,items] of [["Selected packages",selected],["Required dependency changes",dependencies]]){
      if(!items.length)continue;
      const automatic=label==="Required dependency changes";
      const group=automatic?node("details",undefined,"dependency-plan"):node("section");
      const subtotal=items.reduce((sum,item)=>sum+item.size,0);
      group.append(node(automatic?"summary":"h3",label+" ("+items.length+") · "+bytes(subtotal),"change-heading"));
      content.append(group);
      for(const change of items){
        const row=node("div",undefined,"change-row");const name=node("div");
        name.append(node("code",change.name),node("small",change.version));
        row.append(node("strong",change.action==="Installing"?"Install":change.action==="Downgrading"?"Downgrade":"Update"),name,node("span",bytes(change.size),"muted"));group.append(row);
      }
    }
    logView(content,plan.output);
    const actions=node("div",undefined,"action-row");
    const confirm=button(plan.engine_switch?"Confirm engine switch":"Confirm installation",submit,"primary");confirm.disabled=!allowed()||Date.now()/1000>=plan.expires_at;confirm.id="confirm";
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
    if(!running&&state.awaitingCatalog)content.append(node("p","Refreshing the installed package inventory. Changes remain disabled until it is current.","muted"));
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
      const feature=featured[name];if(!feature?.note&&!feature?.path)continue;
      const next=node("p",feature.note,"notice");
      if(feature.path){const link=node("a"," "+feature.label+" ↗");link.href=routerUrl(feature.path);link.target="_blank";link.rel="noopener noreferrer";next.append(link);}
      content.append(next);
    }
  }else content.append(node("h2","No active transaction"),node("p","Select packages in the library to review a transaction.","muted"),button("Browse packages",()=>route("packages",true),"primary"));
  if(oldLog&&content.querySelector(".apk-log"))content.querySelector(".apk-log").open=true;
  if(oldDependencies&&content.querySelector(".dependency-plan"))content.querySelector(".dependency-plan").open=true;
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
    const plan=await api("preview",{names,upgrade:updates.length===1,engine_switch:names.length===1&&state.selected.get(names[0])==="switch"});
    applyCatalog(plan.catalog);
    if(state.page==="transactions"){
      state.preview=plan;notice("");
      setTimeout(()=>{if(state.preview?.id===plan.id){renderTransaction();notice("The review has expired. Return to the selection and review again.",true);}},Math.max(0,plan.expires_at*1000-Date.now())+100);
    }else notice("Review discarded because you left Activity. Review your selection again.");
  }catch(e){state.reviewError=e;notice(e.message,true);if(e.status===503)state.online=false;}
  finally{busy(false);}
}
async function submit() {
  if(!allowed()||!state.preview||Date.now()/1000>=state.preview.expires_at)return;
  const id=state.preview.id;setPending(id);state.preview=null;busy(true);notice("Submitting reviewed plan…");
  try{state.job=await api("install",{id});state.awaitingCatalog=true;setPending(null);state.viewed=null;notice("");}
  catch(e){if(e.status===400||e.status===422){setPending(null);}notice(e.message+" Refresh to verify whether the request started.",true);}
  finally{busy(false);schedule(300);}
}
async function refresh() {
  if(state.busy||state.closed||state.job?.state==="running")return;
  busy(true);
  try {
    const data=await api("refresh",{});
    state.awaitingCatalog=false;applyCatalog(data);setPending(null);state.preview=null;state.viewed=null;state.reviewError=null;
    notice(data.job?.state==="unverified"?data.job.message:"Router inventory refreshed.",data.job?.state==="unverified");
  } catch(e){state.online=false;notice(e.message,true);}
  finally{busy(false);}
}
function schedule(ms=1200){clearTimeout(state.timer);if(!state.closed&&(state.job?.state==="running"||state.pending||state.awaitingCatalog))state.timer=setTimeout(poll,ms);}
async function poll(){
  if(state.busy){schedule(1000);return;}
  try{
    const job=await api("job");
    if(job && (!state.pending || state.pending===job.preview_id)){if(job.state!=="running"){state.online=false;state.awaitingCatalog=true;}state.job=job;if(state.pending===job.preview_id)setPending(null);
      if(job.state!=="running"){const data=await api("catalog");state.awaitingCatalog=false;applyCatalog(data);notice(job.message,!job.success);}
      else{controls();renderTransaction();}
    }
  }catch(e){state.online=false;notice(e.message,true);controls();}
  if(state.job?.state==="running"||state.pending||state.awaitingCatalog)schedule(1500);
}
$("home-link").addEventListener("click",e=>{e.preventDefault();route("packages",true);});
$("router-details").addEventListener("click",()=>route("overview",true));
$("browse-all").addEventListener("click",()=>route("all",true));
$("return-library").addEventListener("click",()=>route("packages",true));
$("search-clear").addEventListener("click",()=>{$("search").value="";state.index=0;renderLibrary();$("search").focus();});
$("nav").addEventListener("click",e=>{const b=e.target.closest("[data-page]");if(b)route(b.dataset.page,true);});
$("filters").addEventListener("click",e=>{const b=e.target.closest("[data-filter]");if(!b)return;state.filter=b.dataset.filter;state.index=0;for(const f of $("filters").querySelectorAll("button"))f.setAttribute("aria-pressed",String(f===b));renderLibrary();});
for(const id of ["search","category","sort","components"])$(id).addEventListener(id==="search"?"input":"change",()=>{state.index=0;renderLibrary();});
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
    const add=button("Queue "+available.length+" available packages",()=>{if(!allowed())return;if([...state.selected.values()].some(a=>a!=="install")){notice("Review or clear the queued package change (including an engine switch) first.",true);return;}for(const n of available)if(actionFor(find(n))==="install")state.selected.set(n,"install");saveQueue();route("packages",true);},"primary");add.disabled=!available.length;panel.append(add);
  }catch(error){notice(error.message,true);}
});
const theme=read("theme",matchMedia("(prefers-color-scheme: dark)").matches?"dark":"light",true);
function setTheme(value){document.documentElement.dataset.theme=value==="dark"?"dark":"light";$("theme").textContent=value==="dark"?"Light":"Dark";$("theme").setAttribute("aria-label","Switch to "+(value==="dark"?"light":"dark")+" theme");}
setTheme(theme);
$("theme").addEventListener("click",()=>{const value=document.documentElement.dataset.theme==="dark"?"light":"dark";setTheme(value);write("theme",value,true);});
document.addEventListener("keydown",e=>{if(e.key==="/"&&!$("details").open&&!$("queue-dialog").open&&!e.target.matches("input,textarea,select")){e.preventDefault();if(!libraryPages.includes(state.page))route("all");$("search").focus();}});
route("packages");
api("catalog").then(data=>{applyCatalog(data);if(state.job?.state==="running"||state.pending){route("transactions");schedule();}}).catch(e=>{notice(e.message,true);const empty=node("div",undefined,"empty");empty.append(node("p","Check the WSL installer and open its session URL."),button("Retry connection",()=>location.reload()));$("package-list").replaceChildren(empty);$("package-list").setAttribute("aria-busy","false");controls();});

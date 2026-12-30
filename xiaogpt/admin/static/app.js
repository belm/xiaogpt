import {icon as i,logo} from "./icons.js";
import {wave} from "./wave.js";
import {plannerPage,loadPlanner,plannerAction,savePlan} from "./planner.js";
import {notebook,habitPanel,noteFields,analysisStats,analysisUsage,retrieval,testRecall,runRecall,showReferences,digestRows} from "./memory_plus.js";
import {voiceFields,voiceValues} from "./voice.js";
import {modes,searchPanel,searchSettings,sourceLinks,testSearch} from "./web_search.js";
import {backupPanel,backupAction,restoreSettings} from "./backup.js";
import {insightsPage,loadInsights,voiceDetails} from "./insights.js";
export {$,i,logo,esc,act,tool,options,date,state,api,refresh,accept,pop,toast,title,patch,input,saveButton,page,dialog,busy,fail,empty,changeMemory,toggle,seconds,memoryData,loadMemory};
const $=s=>document.querySelector(s);
const view=$("#view"), dialog=$("#dialog");
const esc=value=>String(value??"").replace(/[&<>"']/g,ch=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[ch]));
const pages={home:["grid","运行概览"],insights:["chart","数据看板"],history:["chat","对话记录"],memory:["memory","共享记忆"],planner:["day","日程提醒"],models:["bot","语音助手"],events:["pulse","运行日志"],settings:["settings","服务设置"]};
const phase={running:"监听中",paused:"已暂停",unstable:"连接不稳",retrying:"正在重试",connecting:"连接中",offline:"服务离线"};
const sources={web:"后台",voice:"语音"};
const act=(name,label,ic,cls="",data="")=>`<button type="button" class="btn ${cls}" data-act="${name}" ${data}>${ic?i(ic,16):""}${label}</button>`;
const tool=(name,label,ic,attr="")=>`<button type="button" class="tool" aria-label="${label}" title="${label}" data-act="${name}" ${attr}>${i(ic)}</button>`;
const options=(values,sel)=>Object.entries(values).map(([key,label])=>`<option value="${esc(key)}" ${String(sel)===key?"selected":""}>${esc(label)}</option>`).join("");
const pad=x=>String(x).padStart(2,"0");
function date(t,full=false){
  const d=new Date(t*1000);
  const clock=`${pad(d.getHours())}:${pad(d.getMinutes())}`;
  return full?`${d.getFullYear()}-${pad(d.getMonth()+1)}-${pad(d.getDate())} ${clock}:${pad(d.getSeconds())}`:
    (d.toDateString()===new Date().toDateString()?clock:`${d.getMonth()+1}月${d.getDate()}日 ${clock}`);
}
const seconds=ms=>(ms/1000).toFixed(2);
let state,offline=false,active="",lastConfig="",cached=[],more=false,historyRequest=0;
let timer,syncAt,filterTimer,historyDepth=0,refreshSeq=0,chatSession=0;
const page=()=>Object.hasOwn(pages,location.hash.slice(1))?location.hash.slice(1):"home";
const model=id=>state.settings.profiles.find(p=>p.id===id);
const dark=()=>document.documentElement.dataset.theme==="dark";
document.documentElement.dataset.theme=localStorage.getItem("xiaogpt-theme")||"light";
function toast(message,bad=false){
  clearTimeout(timer);
  const node=$("#toast");
  if(dialog.open)dialog.append(node);
  node.textContent=message;
  node.className=bad?"show error":"show";
  timer=setTimeout(()=>{node.className="";document.body.append(node);},3500);
}
async function api(path,body){
  const opts={headers:{"X-XiaoGPT":"1"},cache:"no-store",signal:AbortSignal.timeout(body?85000:9000)};
  if(body){
    opts.method="POST";
    opts.headers["Content-Type"]="application/json";
    opts.body=JSON.stringify(body);
  }
  const r=await fetch("/api/"+path,opts);
  if(r.status===401){
    document.body.replaceChildren();
    location.reload();
    throw new Error("请重新登录");
  }
  const data=await r.json();
  if(!r.ok)throw new Error(data.error||"操作未完成，请检查服务");
  return data;
}
function shell(){
  const nav=key=>`<a href="#${key}" class="nav-link ${page()===key?"selected":""}" ${page()===key?'aria-current="page"':""}>${i(pages[key][0],19)}${pages[key][1]}</a>`;
  $("#sidebar").innerHTML=`<a class="brand" href="#home"><img src="/mark.svg" alt="">XiaoGPT</a>
    <nav><div class="caption">工作空间</div>${nav("home")}${nav("insights")}${nav("history")}${nav("memory")}${nav("planner")}${nav("models")}
    <div class="caption">系统管理</div>${nav("events")}${nav("settings")}</nav>
    <div class="side-end"><button data-act="help" class="nav-link">${i("help",19)}使用帮助</button>
    <button data-act="account" class="nav-link">${i("lock",19)}账号与退出</button>
    <div class="host"><span class="hosticon">${i("laptop",20)}</span><div><b>本地服务</b><small>${esc(location.host)}</small></div></div></div>`;
  $("#bar").innerHTML=`${tool("nav","切换侧边栏","menu")}<span class="divider"></span><span class="crumb">控制台</span>${i("right",14)}<b>${pages[page()][1]}</b>
    <div class="spacer"></div><span id="privacy"></span><span id="online"></span><span class="divider"></span>${tool("reload","刷新数据","refresh") }${tool("theme",dark()?"浅色模式":"深色模式",dark()?"sun":"moon")}`;
  document.title=pages[page()][1]+" · XiaoGPT";
  online();
}
function online(){
  if($("#online"))$("#online").innerHTML=`<span class="dot ${offline?"bad":""}"></span>${offline?"后台离线":"实时更新"}`;
}
const newChat=()=>act("new","新对话","plus","primary");
const title=(right="",text=pages[page()][1])=>`<div class="heading"><h1>${text}</h1><div class="actions">${right}</div></div>`;
function tick(){
  if(!state||!$("#uptime")||offline)return;
  let n=Math.max(0,Math.floor(state.now-state.started+(Date.now()-syncAt)/1000));
  $("#uptime").textContent=(n>=86400?Math.floor(n/86400)+" 天 ":"")+[Math.floor(n/3600)%24,Math.floor(n/60)%60,n%60].map(pad).join(":");
}
function overview(){
  return title(newChat())+`<div id="alerts" role="status"></div><section class="summary panel"><div class="hero">
    <canvas id="wave" aria-hidden="true"></canvas><div class="hero-body" id="speaker"></div></div><div id="stats"></div></section>
    <div class="overview-grid">
    <section class="panel"><div class="panel-title"><h2>最近对话</h2><a href="#history">查看全部 ${i("arrow",15)}</a></div><div id="recent"></div></section>
    <section class="panel assistants"><div class="panel-title"><h2>语音助手 <small class="count">${state.settings.profiles.length}</small></h2><a href="#models">管理 ${i("arrow",15)}</a></div>
      ${state.settings.profiles.map(p=>`<button class="assistant" data-act="edit" data-id="${esc(p.id)}">
        ${logo(p.model)}<div class="assistant-info"><b>${esc(p.name)}</b><small title="${esc(p.model)}">${esc(p.model)}</small>
        <span class="tag">${i("sound",14)}${esc(p.keyword.replaceAll(" ",""))}</span></div>${i("right",16)}</button>`).join("")}
        <div id="quick-voice"></div></section>
    </div>`;
}
function patch(selector,html){
  const node=$(selector);
  if(node&&node._html!==html){node.innerHTML=html;node._html=html;}
}
function renderStatus(){
  const followSeconds=state.settings.followup_seconds, wake=state.followup;
  const last=wake?.last;
  const followLabel=state.private?"隐私中 · 暂停追问":wake?.active?"等待追问":followSeconds?"已开启 · "+followSeconds+" 秒":"已关闭";
  const followHint=followSeconds?"说「结束对话」退出，点名可换助手。":"开启后音箱会尝试再次唤醒，附近人的话也可能发给模型。";
  const quick=`<div class="voice-quick"><div class="row wrap"><b>连续追问</b><small class="${followSeconds&&!state.private?"good":""}">${followLabel}</small>
    <div class="spacer"></div>${act("followup",followSeconds?"关闭追问":"开启 15 秒追问",null,"subtle")}</div>
    <small>${followHint}</small>
    ${last&&followSeconds?`<small class="${last.confirmed?"":"danger"}">${date(last.at)} · ${last.confirmed?"音箱已确认唤醒指令":"音箱未确认唤醒，请继续点名"}</small>`:""}</div>`;
  patch("#quick-voice",quick);
  patch("#alerts",(state.alerts||[]).map(a=>`<div class="issue panel row wrap">${i("pulse",20)}
    <div class="grow"><b>${esc(a.title)}${a.assistant?" · "+esc(a.assistant):""}</b><small>${esc(a.hint)}</small></div>
    <time>${date(a.since)} 起</time><a class="row" href="#${a.kind==="memory"?"memory":a.kind==="model"?"models":"events"}">查看${i("right",14)}</a></div>`).join(""));
  patch("#privacy",state.private?act("privacy","隐私中","lock","subtle"):tool("privacy","开启隐私模式","lock"));
  const status=offline?"offline":state.state;
  const paused=state.paused;
  const badge=`<span class="badge ${status}"><span class="dot"></span>${phase[status]}</span>`;
  const actions=act("control",paused?"恢复监听":"暂停监听",paused?"play":"pause","light",`data-id="${paused?"resume":"pause"}"`)
    +(!paused?act("control","重新连接","refresh","ghost",'data-id="restart"'):"");
  const s=state.stats;
  const metric=(ic,label,val,unit,color)=>`<div class="metric"><span class="tile ${color}">${i(ic,21)}</span><div><small>${label}</small><strong>${val}</strong><span class="unit">${unit}</span></div></div>`;
  patch("#speaker",`<div class="speaker-title">${i("speaker",28)}<h2>小米智能音箱</h2>${badge}</div>
    <div class="speaker-meta">型号 ${esc(state.settings.hardware)}<em></em>${i("clock",15)} 服务已运行 <span id="uptime"></span></div>
    <div class="controls">${actions}</div>${state.error?`<div class="warn">${esc(state.error)}</div>`:""}`);
  tick();
  patch("#stats",metric("chat","今日对话",s.total,"次","mint")+metric("mic","语音提问",s.voice,"次","blue")
    +metric("spark","平均响应",s.latency===null?"—":seconds(s.latency),"秒","violet")
    +metric("success","回答成功率",s.total?Math.round(s.success/s.total*100):"—","%","orange"));
  patch("#recent",state.recent.length?state.recent.map(row).join(""):empty("还没有对话","向音箱提问，或从后台开始新对话",true));
  patch("#health",`<div class="row wrap"><h2>音箱监听</h2>${badge}<div class="spacer"></div>${actions}</div>
    <p class="muted">${esc(state.error|| (state.last_poll?"上次成功获取小米会话 · "+date(state.last_poll,true):"暂无会话同步记录"))}</p>${quick}`);
}
function empty(label,sub,chat=false){
  return `<div class="empty"><div class="empty-icon">${i("chat",30)}</div><b>${label}</b><span>${sub}</span>${chat?act("new","发起对话","plus","subtle"):""}</div>`;
}
function row(r){
  return `<button class="record" data-act="record" data-id="${r.id}">
    <span class="record-icon ${r.source}">${i(r.source==="voice"?"mic":"keyboard",18)}</span>
    <span class="record-inner"><span class="row"><b>${esc(r.question)}</b><time>${date(r.created)}</time></span>
    <span class="preview"><span class="by ${r.ok?"":"danger"}">${r.fallback_from?"备用 · ":""}${esc(r.assistant)}</span><span>${esc(r.answer)}</span></span></span></button>`;
}
function historyView(){
  const names=Object.fromEntries(state.settings.profiles.map(p=>[p.name,p.name]));
  return title(newChat())+`<section class="panel"><div class="filters">
    <label class="search">${i("search",17)}<input type="search" id="search" maxlength="200" placeholder="搜索问题或回答" aria-label="搜索记录"></label>
    <select aria-label="助手" id="who">${options({"":"全部助手",...names},"")}</select>
    <select id="source" aria-label="来源">${options({"":"全部来源",voice:"音箱语音",web:"后台文字"},"")}</select></div>
    <div id="records"></div><div id="pager"></div></section>`;
}
async function history(append=false){
  if(!$("#search"))return;
  const ticket=++historyRequest;
  const params=new URLSearchParams({q:$("#search").value,assistant:$("#who").value,source:$("#source").value});
  if(append&&cached.length)params.set("before",cached.at(-1).id);
  const data=await api("history?"+params);
  if(ticket!==historyRequest||!$("#records"))return;
  cached=append?[...cached,...data.items]:data.items;
  more=data.more;
  historyDepth=append?historyDepth+1:0;
  patch("#records",cached.length?cached.map(row).join(""):empty("暂无匹配的对话","试试其他关键词或筛选条件"));
  patch("#pager",more?act("more","加载更多",null,"subtle"):"");
}
async function events(){
  const data=await api("events");
  patch("#events",data.map(r=>`<div class="event"><time>${date(r.created,true)}</time><span class="severity ${r.level}">${r.level==="error"?"异常":"正常"}</span>${esc(r.message)}</div>`).join(""));
}
let memoryData, memoryRequest=0, analysisIndex;
const memoryPage=()=>title(act("analysis","分析日志","clock")+act("add-note","添加记忆","plus","primary"))+`<div id="memory-page" aria-live="polite"></div>`;
function analysisResult(r){
  const failure={retry:"失败 · 已安排重试",failed:"连续失败 · 已跳过",discarded:"结果已丢弃"};
  if(r.status!=="done")return failure[r.status];
  return [["新增",r.added],["更新",r.updated],["淘汰",r.evicted]]
    .filter(([,n])=>n).map(([label,n])=>label+" "+n+" 条").join(" · ")||"记忆无变化";
}
function analysisRows(log){
  if(!log.items.length)return `<div class="analysis-empty">${i("clock",22)}<b>暂无分析记录</b><small>自动整理完成后，这里会显示处理结果。没有记忆变化的批次也会记录。</small></div>`;
  return log.items.map(r=>`<button class="analysis-row row" data-act="analysis-detail" data-id="${r.id}">
    <span class="grow"><span class="row wrap">
      <b class="${r.status==="done"?(r.added+r.updated?"good":""):"danger"}">${analysisResult(r)}</b>
      <time title="${date(r.created,true)}">${date(r.created)}</time></span>
      <small title="${esc(r.model)}">${r.turns} 轮 · ${seconds(r.elapsed)} 秒 · ${esc(r.model)}</small>
    </span>${i("right",16)}</button>`).join("");
}
async function analysisList(){
  const log=await api("analysis");
  if(page()!=="memory")return;
  analysisIndex=log;
  pop("记忆分析日志",`<div class="analysis-list">
    <small>本机保留最近 ${log.limit} 次分析。删除对话或记录到期会一并清除关联批次。</small>
    ${analysisStats(log)}${analysisRows(log)}</div>${log.items.length?`<div class="dialog-actions">
      <small>共 ${log.count} 次</small><div class="spacer"></div>${act("clear-analysis","清空分析日志","trash","danger",`data-id="${log.items[0].id}"`)}</div>`:""}`);
  dialog.scrollTop=0;
}
function changeRow(c){
  if(c.kind==="evicted")return "";
  const add=c.kind==="added";
  return `<div class="analysis-change"><span class="tag">${add?"新增":"更新"}</span>
    <div class="grow">${c.after_text===null?'<small>记忆已更改或删除，旧内容已清除</small>':
      `${add?"":`<div class="muted"><s>${esc(c.before_text)}</s></div>`}${esc(c.after_text)}`}</div></div>`;
}
async function analysisDetail(id){
  const fromList=!!$(".analysis-list");
  const r=(fromList?analysisIndex:memoryData.analysis).items.find(r=>r.id===id);
  if(!r)return;
  const info=await api("analysis?id="+id);
  if(page()!=="memory"||(fromList&&!$(".analysis-list"))||(!fromList&&dialog.open))return;
  const done=r.status==="done";
  const result=done?(info.changes.map(changeRow).join("")+
    (r.evicted?`<p class="muted">达到容量上限，已淘汰 ${r.evicted} 条旧的自动记忆。</p>`:"")
    ||'<p class="muted">本次分析未新增或更新长期记忆。</p>'):
    `<p class="muted">${esc(r.reason)}。${r.retry_at?"计划重试时间为 "+date(r.retry_at,true)+"。":""}</p>`;
  pop("分析详情",`<div class="form-body analysis-detail">
    <div class="row wrap"><b class="${done?"good":"danger"}">${analysisResult(r)}</b><time>${date(r.created,true)}</time></div>
    <div class="row">${logo(r.model)}<div class="grow"><b>${esc(r.model)}</b><small>第 ${r.attempt} 次尝试 · 用时 ${seconds(r.elapsed)} 秒</small></div></div>
    <div class="analysis-stats"><span>${done?"分析":"本批"} ${r.turns} 轮</span><span>${done?"参考":"已有"} ${r.existing} 条记忆</span>${done?`<span>${r.uncited} 轮未引用</span>`:""}</div>
    ${analysisUsage(r)}${result}
    <details><summary>本批用户发言（${r.turns} 轮）</summary>
      ${done&&r.kind!=="habit"?"<small>按写入或印证记忆时引用的原文片段匹配。同一片段出现在多轮时，每轮都会标为「引用匹配」。</small>":""}
      ${info.inputs.map(t=>`<div class="analysis-source">
        <div class="row wrap"><b>${esc(t.assistant)}</b><span>${sources[t.source]}</span><time>${date(t.created,true)}</time>
        ${done?`<span class="${t.cited?"good":""}">${t.cited?"引用匹配":"未引用"}</span>`:""}</div>
        <p>${esc(t.question)}</p>${t.decision?`<small>${esc(t.decision)}</small>`:""}</div>`).join("")}
    </details></div><div class="dialog-actions">${act("analysis","全部日志","left")}<div class="spacer"></div>${act("close","关闭",null,"primary")}</div>`);
  dialog.scrollTop=0;
}
async function loadMemory(){
  const ticket=++memoryRequest;
  const data=await api("memory");
  if(ticket!==memoryRequest||!$("#memory-page"))return;
  memoryData=data;
  const {members,rounds,items,recent,limits,automatic,pending}=data;
  const people=state.settings.profiles.filter(p=>members.includes(p.id));
  const analyzer=state.settings.memory_model;
  const example=people[0]?.keyword.replaceAll(" ","")||"小弟";
  const learning=!state.private&&automatic&&people.length&&state.settings.days;
  const status=state.private?"隐私中 · 自动整理暂停":!automatic?"自动整理已关闭":!people.length?"等待选择助手":!state.settings.days?"已暂停 · 对话记录已关闭":pending?`待整理 ${pending} 轮`:"自动整理已开启";
  const hint=learning?"照常聊天就好。停聊 15 分钟、累计 5 轮或等待 30 分钟后，助手会对照已有记忆整理新发言。手动保存的记忆受保护，可设置有效期。":
    people.length?`说「小爱同学，${esc(example)}，记住我喜欢清淡的菜」可以立即保存偏好。`:"可先添加记忆，选中助手后生效。";
  const count=items.reduce((n,item)=>n+Array.from(item.text).length,0);
  const channel=source=>{
    const rows=recent[source], shorter=data.digests[source].length;
    return `<section class="channel"><div class="row">
      ${i(source==="voice"?"mic":"keyboard",17)}<b>${source==="voice"?"音箱语音":"后台文字"}</b>
      <small>${rounds?rows.length+" / "+rounds+" 轮":"已关闭"}</small><div class="spacer"></div>
      ${rows.length?tool("clear-context","清空"+sources[source]+"上下文","trash",`data-id="${source}"`):""}</div>
      ${rows.length?`<button class="last-turn" data-act="preview-context" data-id="${source}">
        <span class="grow"><small>上次由${esc(rows.at(-1).assistant)}回答${shorter?" · 另有 "+shorter+" 轮摘要":""}</small>${esc(rows.at(-1).question)}</span>${i("right",16)}</button>`:`<small>${rounds?"暂无可接续的对话":"仅使用长期记忆"}</small>`}
    </section>`;
  };
  patch("#memory-page",`<section class="panel inset sharing">
    <div class="row wrap"><h2>共享助手</h2><span class="tag">${i(pending?"clock":"spark",15)}${status}</span><div class="spacer"></div>${act("sharing","共享设置","settings")}</div>
    <div class="row wrap">${people.map(p=>`<span class="person">${logo(p.model)}${esc(p.name)}</span>`).join("")||"<small>尚未开启，请先选择共享记忆的助手。</small>"}</div>
    <p>正常提问时，当前助手的模型接口会收到按需选取的长期记忆${rounds?"、同一入口的最近 "+rounds+" 轮对话"+(data.extend&&state.settings.days?"和更早对话的摘要":""):""}。请勿保存敏感信息。</p>
    <div class="analyzer">
      <div class="row"><h2>记忆分析模型</h2><div class="spacer"></div>${act("analyzer","配置模型","edit")}</div>
      <div class="row">${analyzer?`${logo(analyzer.model)}<div class="grow"><b>${esc(analyzer.model)}</b>
        <small title="${esc(analyzer.base)}">${esc(analyzer.base)}</small></div>${analyzer.has_key?"":'<span class="danger">缺少密钥</span>'}`:
        `<span class="tag">${i("bot",15)}由原助手分别整理</span>`}</div>
      <p>${analyzer?"自动整理时，所有共享助手收到的新发言和已有长期记忆会分批发送到这个接口。":"自动整理时，各助手只分析自己收到的新发言，并对照已有长期记忆。可配置一个模型统一整理。"}</p>
    </div>
  </section><div class="overview-grid">
    <section class="panel notes"><div class="panel-title wrap"><h2>长期记忆 <small class="count">${items.length} / ${limits.count}</small></h2>
    <small>${count} / ${limits.total} 字</small></div>
    ${retrieval(data)}
    <div class="hint">${i("bulb",17)}<span>${hint}</span></div>
    ${notebook(data,learning)}
    </section><div class="memory-side"><section class="panel contexts"><div class="panel-title"><h2>最近上下文</h2></div>
      <p>两位助手可在同一入口接着聊。语音和文字分开，闲置 30 分钟后清空。</p>
      ${channel("voice")}${channel("web")}
    </section>
    ${habitPanel(data,learning)}
    <section class="panel analysis-panel"><div class="panel-title"><h2>记忆分析日志</h2>
      <button class="row" data-act="analysis">查看全部 ${i("arrow",15)}</button></div>
      ${analysisRows(data.analysis)}
    </section></div></div>`);
}
function editNote(item,fromRecord=false){
  const revision=fromRecord?state.sharing.revision:memoryData.revision;
  pop(item?.id?"编辑记忆":"添加记忆",`<form id="note" autocomplete="off">
    <input type="hidden" name="revision" value="${esc(revision)}">
    ${item?.id?`<input type="hidden" name="id" value="${item.id}">`:""}
    <div class="form-body"><label class="field">记忆内容<textarea name="text" maxlength="200" rows="4" required placeholder="例如，我喜欢简短的回答，先说结论。">${esc(item?.text)}</textarea></label>
    ${noteFields(item)}<small>每条最多 200 字。回答相关问题时，参与共享的助手可将这条内容发给自己的模型接口。${item?.id?"修改后将保护这条记忆，并清空近期上下文。":""}</small></div>
    <div class="dialog-actions"><div class="spacer"></div>${saveButton("保存记忆")}</div></form>`);
  $("#note textarea").focus();
}
function sharingOptions(){
  const m=memoryData;
  const analyzer=state.settings.memory_model;
  const target=analyzer?`统一交给 ${esc(analyzer.model)}（${esc(analyzer.base)}）整理`:"由各助手分别整理";
  pop("共享设置",`<form id="sharing">
    <input type="hidden" name="revision" value="${esc(m.revision)}">
    <input type="hidden" name="settings_revision" value="${esc(state.settings.revision)}">
    <div class="form-body"><h3>选择可以读取和添加记忆的助手</h3>
    ${state.settings.profiles.map(p=>`<label class="member row">${logo(p.model)}<span class="grow"><b>${esc(p.name)}</b><small>${esc(p.base)}</small></span>
    <input type="checkbox" name="members" value="${esc(p.id)}" ${m.members.includes(p.id)?"checked":""}></label>`).join("")}
    <label class="field">每个入口共享的最近对话<select name="rounds">${options({0:"仅共享长期记忆",3:"最近 3 轮",5:"最近 5 轮",10:"最近 10 轮"},m.rounds)}</select></label>
    ${toggle("extend","较早对话摘要","超过所选轮数后，从已记录的对话中摘选重点，一并提供给共享助手。仅保存在内存中。仅共享长期记忆时不生效。",m.extend)}
    <small>保存设置会清空最近上下文和摘要，保留长期记忆和历史记录。</small>
    ${toggle("automatic","自动整理长期记忆",`共享助手收到的新发言和已有记忆${target}，可能产生额外费用。需开启对话记录。关闭将取消待整理任务。`,m.automatic)}
    <small>自动提炼的内容可更新，空间不足时优先淘汰临期或依据较少的旧自动记忆。手动保存或编辑的内容受保护。</small></div>
    <div class="dialog-actions"><div class="spacer"></div>${saveButton("保存共享设置")}</div></form>`);
}
function previewContext(source){
  const rows=memoryData.recent[source];
  pop(sources[source]+"上下文",`<div class="form-body transcript">${digestRows(memoryData.digests[source])}${rows.map(r=>`<div class="bubble self">${esc(r.question)}</div><b>${esc(r.assistant)}</b><div class="bubble">${esc(r.answer)}</div>`).join("")}</div>`);
}
async function changeMemory(data,notice){
  await api("memory",data);
  if(dialog.open)dialog.close();
  await refresh();
  toast(notice);
}
function models(){
  return title(act("add","添加助手","plus","primary"))+`<form class="panel inset" id="recognize" autocomplete="off">
    <div class="row wrap"><h2>触发词测试</h2><small>按已保存的设置在本机识别，不调用模型，也不记录对话。</small></div>
    <div class="row"><input class="grow" name="query" required maxlength="500" aria-label="小爱识别出的文字" placeholder="输入小爱识别出的文字，例如「小鸥小欧，为什么会下雨？」">
      <button class="btn subtle" type="submit">${i("sound",17)}试识别</button></div>
    <output aria-live="polite"></output></form>
    <div class="profile-grid">${state.settings.profiles.map(p=>`<article class="panel profile">
    <div class="row">${logo(p.model)}<div class="grow"><h2>${esc(p.name)}</h2><small>${esc(p.model)}</small></div>
    ${tool("edit","编辑助手","edit",`data-id="${esc(p.id)}"`)}</div>
    <dl><dt>触发词</dt><dd><span class="tag">${i("sound",14)}${esc(p.keyword)}</span></dd>
    <dt>匹配方式</dt><dd>${p.uses_pinyin?"同音匹配 · 忽略声调":"精确匹配"}${p.keyword_aliases.length?" · "+p.keyword_aliases.length+" 个别名":""}</dd>
    <dt>接口地址</dt><dd>${esc(p.base)}</dd><dt>接口格式</dt><dd>${p.format==="chat"?"Chat Completions":"Responses"}</dd>
    <dt>API 密钥</dt><dd class="row ${p.has_key?"good":"danger"}">${i("lock",14)}${p.has_key?"已保存到钥匙串":"需要设置"}</dd>
    <dt>联网搜索</dt><dd class="row">${modes[state.settings.web_search.modes[p.id]]}<div class="spacer"></div>
      <button type="button" class="good" data-act="web-search">设置</button></dd>
    <dt>故障转移</dt><dd class="row">${p.fallback?"备用 · "+esc(model(p.fallback)?.name):"关闭"}<div class="spacer"></div>
      <button type="button" data-act="fallback" class="good" data-id="${esc(p.id)}">设置</button></dd></dl>
    <div class="profile-actions">${act("test","测试连接","pulse","",`data-id="${esc(p.id)}"`)}${act("new","发起对话","chat","subtle",`data-id="${esc(p.id)}"`)}</div></article>`).join("")}</div>`;
}
function fallback(p){
  const others=state.settings.profiles.filter(r=>r.id!==p.id&&r.has_key);
  const targets=Object.fromEntries(others.map(r=>[r.id,r.name+" · "+r.model]));
  pop("故障转移",`<form id="fallback" method="post"><div class="form-body">
    <input type="hidden" name="id" value="${esc(p.id)}"><input type="hidden" name="revision" value="${state.settings.revision}">
    <label class="field">${esc(p.name)} 的备用助手<select name="target">${options({"":"关闭",...targets},p.fallback)}</select></label>
    <p id="destination" class="example"></p>
    <small>主模型请求失败、返回空回答或 25 秒未返回文字时，会将本轮问题另发给所选接口一次。两次请求都可能产生费用。</small>
    <small>备用请求不附带历史和长期记忆。已开始回答、私密提问、联网搜索和记忆分析不会转发。更换任一模型、地址或格式后需重新授权。</small>
    ${input("password","当前管理员密码","","required type=password autocomplete=current-password")}
    </div><div class="dialog-actions">${act("close","取消")}<div class="spacer"></div>${saveButton("确认设置")}</div></form>`);
  const target=$("#fallback select");
  const describe=()=>{$("#destination").textContent=target.value?"允许发送至 "+model(target.value).base:
    (others.length?"故障时不转发给其他助手":"请先配置另一位有可用密钥的助手。");};
  target.onchange=describe;describe();
}
async function recognize(form){
  const query=form.elements.query.value, out=form.querySelector("output");
  out.replaceChildren();
  const r=await api("recognize",{query});
  if(form.elements.query.value!==query)return;
  const method={exact:"精确匹配",pinyin:"同音匹配",alias:"别名匹配"};
  if(r.matched){
    out.innerHTML=`<b class="good">${esc(r.name)} · ${method[r.method]}</b><span>${esc(r.question)}</span>`;
  }else{
    out.textContent=r.name?`已识别「${r.name}」，请在触发词后加上问题。`:"没有匹配到助手。请检查开头的触发词，或在编辑助手时添加别名。";
  }
}
const input=(name,label,value,attrs="")=>`<label class="field">${label}<input name="${name}" value="${esc(value)}" ${attrs}></label>`;
const toggle=(name,label,desc,checked=state.settings[name])=>`<label class="setting"><span><b>${label}</b><small>${desc}</small></span><input type="checkbox" role="switch" name="${name}" ${checked?"checked":""}></label>`;
const saveButton=text=>`<button class="btn primary" type="submit">${i("check",17)}${text}</button>`;
function volumeHint(value){
  if(value===null)return "提示和回答都使用音箱当前音量。";
  if(value===0)return "仅生成文字回答，跳过 AI 提示和语音播报。";
  return "所有助手的提示和回答共用。播完恢复原音量，中途手动调整会保留。";
}
function updateVolume(){
  const slider=$("#ai-volume"), follow=$("#volume-mode").value==="follow";
  $("#volume-controls").hidden=follow;
  slider.disabled=follow;
  slider.setAttribute("aria-valuetext",slider.value+"%");
  $("#volume-value").value=slider.value+"%";
  $("#volume-hint").textContent=volumeHint(follow?null:slider.valueAsNumber);
}
function settings(){
  const s=state.settings, follow=s.ai_volume==null, level=follow?30:s.ai_volume;
  return title()+`<div id="alerts" role="status"></div><div class="panel inset" id="health"></div><form class="panel inset" id="settings">
    <input type="hidden" name="revision" value="${s.revision}"><h2>设备与播报</h2>
    <div class="form-grid">${input("hardware","硬件型号",s.hardware,"required maxlength=32") }${input("did","设备 DID",s.did,"required inputmode=numeric maxlength=32")}</div>
    <div class="setting volume-setting"><label for="volume-mode"><b>AI 回答音量</b>
      <small id="volume-hint">${volumeHint(s.ai_volume??null)}</small></label>
      <select id="volume-mode" aria-controls="volume-controls">${options({follow:"跟随音箱",custom:"自定义"},follow?"follow":"custom")}</select></div>
    <div id="volume-controls" ${follow?"hidden":""}>
      ${tool("quieter","音量减一","minus")}
      <input type="range" name="ai_volume" id="ai-volume" min="0" max="100" step="1" value="${esc(level)}" aria-label="AI 播报音量" aria-valuetext="${esc(level)}%" aria-describedby="volume-hint" ${follow?"disabled":""}>
      ${tool("louder","音量加一","plus")}
      <output id="volume-value" for="ai-volume">${esc(level)}%</output>
    </div>
    ${toggle("mute_xiaoai","打断小爱原生回答","只在匹配助手触发词时暂停小爱的回答。")}
    ${toggle("stream","流式回答","模型生成完整句子后逐句播报。")}
    ${toggle("use_command","使用 MIoT 指令播报","关闭时使用小米原生语音接口，建议 OH2P 保持关闭。")}
    ${voiceFields(s)}
    <div class="setting retention"><label for="days"><b>对话记录保留时间</b><small>缩短期限会删除更早的记录。关闭记录会暂停自动整理并取消待整理任务，保留已有记录。</small></label>
    <select id="days" name="days">${options({0:"不再记录",7:"7 天",30:"30 天",90:"90 天",365:"365 天"},s.days)}</select></div>
    <div class="form-end"><span class="muted">只改音量会从下次提问生效。修改其他设置会重新连接音箱并清空临时上下文。</span>${saveButton("保存设置")}</div></form>${searchPanel()}${backupPanel()}`;
}
function render(force=false){
  if(!state)return;
  const key=page(), cfg=state.settings.revision;
  const changed=active!==key;
  if(changed||force||(lastConfig!==cfg&&key!=="settings")){
    if(changed){scrollTo(0,0);if(dialog.open)dialog.close();}
    shell();active=key;lastConfig=cfg;
    view.innerHTML=({home:overview,insights:insightsPage,history:historyView,memory:memoryPage,planner:plannerPage,models,events:()=>title()+`<div id="alerts" role="status"></div><section id="events" class="panel"></section>`,settings})[key]();
    wave();
    if(key==="history") history().catch(fail);
    if(key==="insights") loadInsights().catch(fail);
    if(key==="events") events().catch(fail);
    if(key==="memory") loadMemory().catch(fail);
    if(key==="planner") loadPlanner().catch(fail);
  }
  renderStatus();
}
function fail(err){toast(err.message||"请求未完成",true);}
function accept(data,force=false){
  state=data;syncAt=Date.now();offline=false;online();render(force);
}
async function refresh(manual=false){
  const seq=++refreshSeq;
  try{
    const data=await api("status");
    if(seq!==refreshSeq)return;
    const changed=state?.recent[0]?.id!==data.recent[0]?.id;
    accept(data);
    if(page()==="events")await events();
    if(page()==="insights")await loadInsights(manual||changed);
    if(page()==="memory"&&!dialog.open)await loadMemory();
    if(page()==="planner"&&!dialog.open)await loadPlanner();
    if(page()==="history"&&(manual||changed&&!historyDepth))await history();
    if(manual)toast("已更新");
  }catch(e){
    if(seq!==refreshSeq)return;
    offline=true;online();
    if(!state){shell();view.innerHTML=`<div class="empty">暂时无法连接本地服务${act("reload","重试","refresh")}</div>`;}
    else renderStatus();
    if(manual)fail(e);
  }
}
function pop(name,content,cls=""){
  if(dialog.contains($("#toast")))document.body.append($("#toast"));
  dialog.className=cls;
  dialog.innerHTML=`<div class="dialog-title"><h2>${esc(name)}</h2>${tool("close","关闭","close")}</div>${content}`;
  if(!dialog.open)dialog.showModal();
}
function modelFields(p){
  return `<div class="form-grid">${input("model","模型 ID",p.model,'required maxlength="160" placeholder="填写服务商提供的模型 ID"')}
    <label class="field">接口格式<select name="format">${options({chat:"Chat Completions",responses:"Responses"},p.format)}</select></label></div>
    ${input("base","API 地址",p.base,'type="url" required maxlength="512" placeholder="https://example.com/v1"')}
    ${input("key","API 密钥","",`type="password" autocomplete="new-password" placeholder="${p.has_key?"已保存，留空保持不变":"输入对应接口的密钥"}" maxlength="2048"`)}`;
}
function editAnalyzer(){
  const {profiles,memory_model:p,revision}=state.settings;
  pop("记忆分析模型",`<form id="memory_model" autocomplete="off">
    <input type="hidden" name="revision" value="${esc(revision)}">
    <div class="form-body">
      <div class="form-grid">
        <label class="field">分析方式<select name="mode">${options({original:"由原助手分别整理",dedicated:"统一使用独立模型"},p?"dedicated":"original")}</select></label>
        <label class="field">快速填入<select id="analyzer-preset">${options({"":"从语音助手填入…",...Object.fromEntries(profiles.map(a=>[a.id,a.name+" · "+a.model]))},"")}</select></label>
      </div>
      <small id="analyzer-scope"></small>
      <fieldset id="analyzer-fields">${modelFields(p||{format:"chat"})}
        <small>留空可沿用同一地址的密钥。新填的密钥单独存入 macOS 钥匙串，只供记忆分析使用。</small>
        <small>测试分析只发送虚构样例，不会读取或写入实际记忆。</small>
      </fieldset>
      <small>切换分析方式或接口地址会取消待整理任务。对话记录、最近上下文和长期记忆均保留。</small>
    </div>
    <div class="dialog-actions"><div class="spacer"></div>${act("test","测试分析","pulse")}${saveButton("保存设置")}</div>
  </form>`);
  const form=$("#memory_model"), fields=form.elements;
  const updateKey=()=>{
    const base=fields.base.value.trim().replace(/\/+$/,"");
    const saved=base===p?.base?p:profiles.find(a=>a.base===base);
    fields.key.placeholder=saved?.has_key?"已保存，留空沿用此接口密钥":"输入对应接口的密钥";
  };
  const updateMode=()=>{
    const single=fields.mode.value==="dedicated";
    $("#analyzer-fields").disabled=!single;
    form.querySelector('[data-act="test"]').hidden=!single;
    $("#analyzer-scope").textContent=single?
      "自动整理时，所有共享助手的新发言和已有记忆都会发给此模型。模型设置独立保存，不影响日常回答。":
      "自动整理时，各助手分别处理自己收到的新发言和已有记忆。";
    updateKey();
  };
  $("#analyzer-preset").onchange=e=>{
    const source=profiles.find(a=>a.id===e.target.value);
    if(!source)return;
    fields.mode.value="dedicated";
    for(const name of ["model","format","base"])fields[name].value=source[name];
    fields.key.value="";
    e.target.value="";
    updateMode();
    fields.model.focus();
  };
  fields.mode.onchange=updateMode;
  fields.base.oninput=updateKey;
  updateMode();
}
function edit(p){
  const existing=!!p;
  p=p||{name:"",keyword:"",model:"",format:"chat",prompt:"你是小爱音箱上的语音助手。请用简短自然的中文回答，不要使用 Markdown 或网址。"};
  pop(existing?"编辑助手":"添加助手",`<form id="profile" autocomplete="off">
    <input type="hidden" name="id" value="${esc(p.id)}"><input type="hidden" name="revision" value="${state.settings.revision}">
    <div class="form-body">
    <div class="form-grid">${input("name","助手名称",p.name,'required maxlength="24" placeholder="例如 小欧"')}${input("keyword","触发词",p.keyword,'required maxlength="40" placeholder="例如 小欧 小欧"')}</div>
    <div class="form-grid"><label class="field">匹配方式<select name="keyword_match">${options({auto:"自动（重叠词按同音匹配）",pinyin:"同音匹配（忽略声调）",exact:"精确匹配"},p.keyword_match||"auto")}</select></label>
    ${input("keyword_aliases","触发词别名（可选）",(p.keyword_aliases||[]).join("，"),'maxlength="409" placeholder="多个完整别名用逗号分隔"')}</div>
    <small>自动模式下，即使小爱把「小欧小欧」听成「小鸥小欧」，也能触发。其他读音可添加完整别名，如「小奥小奥」。别名按文字匹配。</small>
    ${modelFields(p)}
    <small>密钥按接口地址存入 macOS 钥匙串。同一地址共用密钥。</small>
    <label class="field">系统提示词<textarea name="prompt" rows="4" maxlength="4000">${esc(p.prompt)}</textarea></label>
    <p class="form-note"></p></div>
    <div class="dialog-actions">${p.id&&p.id!=="main"?tool("remove","删除助手","trash",`data-id="${esc(p.id)}"`):""}
    <div class="spacer"></div>${act("test","测试连接","pulse") }${saveButton("保存更改")}</div>
  </form>`);
}
function record(id){
  const msg=state.recent.find(r=>r.id===id)||cached.find(r=>r.id===id);
  if(!msg)return;
  pop("对话详情",`<div class="form-body transcript">
    <div class="row muted wrap">${i(msg.source==="voice"?"mic":"keyboard",16)}${sources[msg.source]} · ${date(msg.created,true)} · ${seconds(msg.elapsed)} 秒</div>
    ${msg.fallback_from?`<small>${esc(msg.fallback_from)} 无法回答，已转至备用助手 ${esc(msg.assistant)}</small>`:""}
    ${voiceDetails(msg)}
    <div class="bubble self">${esc(msg.question)}</div>
    <div class="row">${logo(msg.model)}<div class="grow"><b>${esc(msg.assistant)}</b><small>${esc(msg.model)}</small></div></div>
    <div class="bubble ${msg.ok?"":"danger"}" id="answer">${esc(msg.answer)}</div>
    <div class="references" hidden></div>
    </div><div class="dialog-actions wrap">${act("delete","删除记录","trash","danger",`data-id="${msg.id}"`)}<div class="spacer"></div>
    ${act("note-record","提取记忆","memory","",`data-id="${msg.id}"`)}${act("copy","复制回答","copy")}</div>`);
  if(msg.ok&&!msg.fallback_from)showReferences(id,dialog.querySelector(".references")).catch(fail);
}
async function copyAnswer(){
  const answer=$("#answer");
  if(navigator.clipboard?.writeText){
    await navigator.clipboard.writeText(answer.textContent);
  }else{
    // Browsers may withhold the Clipboard API on a Tailscale HTTP address.
    const selection=window.getSelection();
    selection.selectAllChildren(answer);
    if(!document.execCommand?.("copy"))return toast("回答已选中，请手动复制");
    selection.removeAllRanges();
  }
  toast("已复制回答");
}
function newChatModal(id){
  const roster=state.settings.profiles;
  const pid=id||roster[0].id;
  pop("新对话",`<div class="chat-head"><select id="select-model" aria-label="选择助手">
    ${options(Object.fromEntries(roster.map(p=>[p.id,p.name+" · "+p.model])),pid)}</select></div>
    <div id="messages" aria-live="polite"></div>
    <form id="chat"><textarea name="question" rows="2" maxlength="3000" placeholder="输入问题，按 Enter 发送" aria-label="输入问题" required></textarea>
    <div class="row"><small>仅在后台回答，音箱不播报</small><div class="spacer"></div><button class="btn primary" type="submit" aria-label="发送">${i("send",16)}发送</button></div></form>`,"chat-dialog");
  resetChat();
}
function resetChat(){
  chatSession++;
  const p=model($("#select-model").value);
  $("#messages").dataset.pid=p.id;
  $("#messages").innerHTML=`<div class="greeting">${logo(p.model)}<b>和${esc(p.name)}对话</b><small>直接输入问题，无需触发词</small></div>`;
  $("#chat small").textContent=state.private?"隐私模式 · 本机不保存":state.sharing.members.includes(p.id)?"使用共享记忆 · 仅文字回答":"仅在后台回答，音箱不播报";
  $("#chat textarea").focus();
}
function switchChat(){
  const box=$("#messages"), id=$("#select-model").value, s=state.sharing;
  if(box.querySelector(".greeting")||!s.rounds||!s.members.includes(box.dataset.pid)||!s.members.includes(id))return resetChat();
  box.dataset.pid=id;
  box.insertAdjacentHTML("beforeend",`<small class="chat-switch">已切换到${esc(model(id).name)}，可接着聊</small>`);
  box.scrollTop=box.scrollHeight;
  $("#chat textarea").focus();
}
async function chat(form){
  const box=$("#messages"), pick=$("#select-model"), input=form.elements.question;
  const session=chatSession, question=input.value.trim(), p=model(pick.value);
  if(!question||form.dataset.busy)return;
  const reset=!!box.querySelector(".greeting");
  if(reset)box.replaceChildren();
  box.insertAdjacentHTML("beforeend",`<div class="bubble self">${esc(question)}</div><div class="row">${logo(p.model)}<b>${esc(p.name)}</b></div><div class="bubble">正在回答…</div>`);
  box.scrollTop=box.scrollHeight;
  const reply=box.lastElementChild;
  input.value="";pick.disabled=true;form.dataset.busy="1";
  try{
    const data=await api("chat",{id:p.id,question,reset});
    if(data.fallback)reply.previousElementSibling.querySelector("b").textContent="备用助手 · "+data.fallback;
    reply.textContent=data.answer;
    if(data.search)reply.insertAdjacentHTML("afterend",sourceLinks(data.search));
  }catch(err){
    reply.classList.add("danger");reply.textContent=err.message;
    if(!input.value)input.value=question;
  }finally{
    delete form.dataset.busy;pick.disabled=false;box.scrollTop=box.scrollHeight;
    if(session===chatSession&&dialog.open)input.focus();
    refresh();
  }
}
async function account(){
  const user=await api("auth");
  pop("管理员账号",`<form id="account" method="post">
    <div class="form-body">
    ${input("username","用户名",user.username,'autocomplete="username" required maxlength="40"')}
    ${input("current","当前密码","",'type="password" required autocomplete="current-password" maxlength="128"')}
    ${input("password","新密码","",'type="password" required autocomplete="new-password" minlength="10" maxlength="128"')}
    ${input("confirm","再次输入新密码","",'type="password" required autocomplete="new-password" minlength="10" maxlength="128"')}
    <small>密码为 10 到 128 个字符。保存后其他设备需重新登录。</small></div>
    <div class="dialog-actions">${act("logout","退出登录","lock","danger")}<div class="spacer"></div>${saveButton("更新账号")}</div>
  </form>`);
}
function help(){
  const p=state?.settings.profiles||[];
  pop("使用帮助",`<div class="form-body guide">
    <h3>如何唤醒助手</h3><p>先用「小爱同学」唤醒音箱，再说助手的触发词和问题。开启连续追问后，可以在设定时间内继续问上一位助手。</p>
    ${p.map(m=>`<p class="example">小爱同学，${esc(m.keyword.replaceAll(" ",""))}，请介绍一下自己。</p>`).join("")}
    <h3>小爱听错了字怎么办</h3><p>在「语音助手」页测试小爱识别出的文字。自动模式对连续说两遍、每遍至少两个汉字的触发词启用同音匹配。触发词可以连读，也可以停顿。其他读音可另加别名。</p>
    <h3>如何调整回答音量</h3><p>在「服务设置」里将「AI 回答音量」改为「自定义」，调节后保存。所有助手共用该设置，播完会恢复原音量。设为 0% 时仍会生成回答，但不会播报 AI 提示和回答。</p>
    <h3>如何管理服务</h3><p>Mac 登录后，XiaoGPT 会在后台启动。关闭网页不会停止监听。暂停状态会保留，要再次接收语音请点「恢复监听」。小米登录失效时，在项目目录运行「重新登录小米.command」。</p>
    <h3>如何让助手记住偏好</h3><p>在「共享设置」里选择助手并开启自动整理。助手会从新增对话中提炼长期偏好，结合已有记忆去重、更新。说「记住我喜欢清淡的菜」可以立即保存。说「清空上下文」可换话题。</p>
    <h3>如何联网搜索</h3><p>在「服务设置 → 联网搜索」接入 Magpie，按助手选择模式。说「帮我搜一下」再问具体问题，可在对话详情中查看来源。</p>
    <h3>如何设置提醒</h3><p>点名助手后说「五分钟后提醒我喝水」或「每天早上八点播报今日简报」。日程使用这台 Mac 的时间，电脑休眠时无法准点播报。用「取消喝水的提醒」可暂停，后台能编辑或删除。</p>
    <h3>记录与隐私</h3><p>共享助手会将按需选取的长期记忆和同一入口的最近几轮对话发给自己的模型接口。可在「共享记忆」中配置独立的记忆分析模型，统一整理各助手收到的新发言和已有记忆。删除对话会取消该轮待整理任务，已保存的长期记忆需单独删除。</p><p>说「这句别记」再加上问题，本机不会记录这一轮。说「开启隐私模式」可同时暂停两个入口的记录、记忆和提醒。提问仍会发送给当前模型。</p></div>`);
}
function busy(el,yes){
  if(!el)return;
  el.disabled=yes;
  el.classList.toggle("busy",yes);
}
async function save(data){
  const result=await api("save",data);
  refreshSeq++;
  if(dialog.open)dialog.close();
  accept(result,true);
  toast("设置已保存");
}
async function action(btn){
  const {act:name,id}=btn.dataset;
  if(name.startsWith("backup-"))return await backupAction(btn);
  if(name.startsWith("planner-"))return await plannerAction(btn);
  switch(name){
    case "fallback":fallback(model(id));break;
    case "web-search":searchSettings();break;
    case "search-test":await testSearch(btn.form);break;
    case "nav":
      if(innerWidth<=850)document.body.classList.toggle("menu-open");
      else document.body.classList.toggle("fold");
      break;
    case "theme":
      document.documentElement.dataset.theme=dark()?"light":"dark";
      localStorage.setItem("xiaogpt-theme",document.documentElement.dataset.theme);
      shell();break;
    case "help":help();break;
    case "privacy":{
      const enable=!state.private;
      if(!confirm(enable?"开启隐私模式？音箱和网页均暂停记录、联网搜索、共享记忆与提醒。当前提问仍会交给所选模型回答。":"关闭隐私模式？恢复原有的记录、记忆和提醒设置。"))break;
      const result=await api("control",{action:enable?"privacy_on":"privacy_off"});
      refreshSeq++;accept(result);
      toast(enable?"隐私模式已开启":"已关闭隐私模式");break;
    }
    case "account":await account();break;
    case "recall-test":testRecall();break;
    case "followup":{
      const form=$("#settings"), revision=form?.elements.revision.value||state.settings.revision;
      const seconds=state.settings.followup_seconds?0:15;
      const result=await api("save",{action:"followup",revision,seconds});
      refreshSeq++;accept(result);
      if(form?.isConnected){
        form.elements.revision.value=result.settings.revision;
        form.elements.followup_seconds.value=seconds;
      }
      toast(seconds?"已开启 15 秒追问，下次语音回答后生效":"已关闭连续追问");break;
    }
    case "logout":
      await api("auth",{action:"logout"});
      document.body.replaceChildren();
      location.reload();break;
    case "reload":await refresh(true);break;
    case "quieter":$("#ai-volume").stepDown();updateVolume();break;
    case "louder":$("#ai-volume").stepUp();updateVolume();break;
    case "control":{
      const data=await api("control",{action:id});
      refreshSeq++;accept(data);
      toast(id==="pause"?"已暂停监听":"正在连接音箱");break;
    }
    case "close":dialog.close();break;
    case "edit":edit(model(id));break;
    case "add":edit();break;
    case "new":newChatModal(id);break;
    case "record":record(Number(id));break;
    case "add-note":
      if(!memoryData)await loadMemory();
      if(memoryData)editNote();
      break;
    case "edit-note":editNote(memoryData.items.find(r=>r.id===Number(id)));break;
    case "note-record":{
      const row=state.recent.find(r=>r.id===Number(id))||cached.find(r=>r.id===Number(id));
      if(row)editNote({text:row.question},true);
      break;
    }
    case "delete-note":
      if(confirm("删除这条长期记忆并清空最近上下文和待整理任务？原始对话记录会保留。"))
        await changeMemory({action:"delete",id:Number(id),revision:memoryData.revision},"已删除记忆");
      break;
    case "sharing":sharingOptions();break;
    case "analyzer":editAnalyzer();break;
    case "analysis":await analysisList();break;
    case "analysis-detail":await analysisDetail(Number(id));break;
    case "clear-analysis":
      if(confirm("清空当前分析日志和变更详情？原对话、长期记忆和待处理任务均保留。"))
        await changeMemory({action:"clear_analysis",through:Number(id)},"已清空分析日志");
      break;
    case "preview-context":previewContext(id);break;
    case "clear-context":
      if(confirm("清空"+sources[id]+"上下文？长期记忆和对话记录会保留。"))
        await changeMemory({action:"clear",source:id,revision:memoryData.revision},"已清空上下文");
      break;
    case "copy":await copyAnswer();break;
    case "test":{
      const data=id?model(id):{...Object.fromEntries(new FormData(btn.form)),action:btn.form.getAttribute("id")};
      const res=await api("test",data);
      toast((data.action==="memory_model"?"分析测试通过":"连接成功")+"，用时 "+seconds(res.elapsed)+" 秒");
      break;
    }
    case "remove":
      if(confirm("删除该助手并重新连接音箱？已保存的对话记录与钥匙串密钥将保留。")){
        await save({action:"delete",id,revision:$("#profile").elements.revision.value});
      }
      break;
    case "delete":
      if(confirm("永久删除这条本地对话记录？")){
        await api("delete",{id:Number(id)});
        dialog.close();
        await refresh();
        if(page()==="history")await history();
        toast("已删除记录");
      }
      break;
    case "more":await history(true);break;
  }
}
document.addEventListener("click",async e=>{
  if(e.target.closest("#sidebar a"))document.body.classList.remove("menu-open");
  const btn=e.target.closest("[data-act]");
  if(!btn)return;
  busy(btn,true);
  try{await action(btn);}catch(err){fail(err);}finally{busy(btn,false);}
});
document.addEventListener("submit",async e=>{
  e.preventDefault();
  const f=e.target, kind=f.getAttribute("id"), btn=f.querySelector('button[type="submit"]');
  if(btn.disabled)return;
  busy(btn,true);
  try{
    if(kind==="chat")return await chat(f);
    if(kind==="backup-restore")return await restoreSettings(f);
    if(kind==="planner-item")return await savePlan(f);
    if(kind==="recognize")return await recognize(f);
    if(kind==="recall-preview")return await runRecall(f);
    const data=Object.fromEntries(new FormData(f));
    if(kind==="fallback"||kind==="web_search")f.elements.password.value="";
    if(kind==="web_search"){
      data.modes=Object.fromEntries([...f.querySelectorAll("[data-profile]")].map(el=>[el.dataset.profile,el.value]));
    }
    if(kind==="account"){
      if(data.password!==data.confirm)throw new Error("两次密码不一致");
      await api("auth",{action:"change",username:data.username.trim(),password:data.password,current:data.current});
      dialog.close();toast("账号已更新，其他设备需重新登录");return;
    }
    if(kind==="note"){
      if(data.id)data.id=Number(data.id);
      return await changeMemory({...data,action:"save"},"已保存到长期记忆");
    }
    if(kind==="sharing"){
      data.members=new FormData(f).getAll("members");
      data.rounds=Number(data.rounds);
      data.automatic=f.elements.automatic.checked;
      data.extend=f.elements.extend.checked;
      return await changeMemory({...data,action:"configure"},"共享设置已保存");
    }
    if(kind==="settings"){
      f.querySelectorAll("input[type=checkbox]").forEach(el=>data[el.name]=el.checked);
      data.ai_volume=$("#volume-mode").value==="follow"?null:f.elements.ai_volume.valueAsNumber;
      Object.assign(data,voiceValues(f));
      data.days=Number(data.days);
      if(data.days>0&&(!state.settings.days||data.days<state.settings.days)&&!confirm("较早的本地对话将按新期限删除，确定继续？"))return;
    }
    await save({...data,action:kind});
  }catch(err){fail(err);}finally{busy(btn,false);}
});
document.addEventListener("keydown",e=>{
  if(e.key==="Escape")document.body.classList.remove("menu-open");
  if(e.target.matches("#chat textarea")&&e.key==="Enter"&&!e.shiftKey&&!e.isComposing){
    e.preventDefault();$("#chat").requestSubmit();
  }
});
document.addEventListener("input",e=>{
  if(e.target.id==="ai-volume")updateVolume();
  if(e.target.matches("#recognize input"))$("#recognize output").replaceChildren();
  if(e.target.matches("#recall-preview input"))$("#recall-preview .recall-results").replaceChildren();
  if(e.target.id==="search"){
    clearTimeout(filterTimer);filterTimer=setTimeout(()=>history().catch(fail),230);
  }
});
document.addEventListener("change",e=>{
  if(e.target.id==="volume-mode")updateVolume();
  if(e.target.matches("#source,#who")) history().catch(fail);
  if(e.target.id==="select-model")switchChat();
});
dialog.addEventListener("close",()=>{
  if(dialog.open)return;
  if(dialog.contains($("#toast")))document.body.append($("#toast"));
  dialog.replaceChildren();
  chatSession++;
});
addEventListener("hashchange",()=>render());
document.addEventListener("visibilitychange",()=>{if(!document.hidden)refresh();});
setInterval(()=>{if(!document.hidden)refresh();},4500);
setInterval(tick,1000);
shell();refresh();

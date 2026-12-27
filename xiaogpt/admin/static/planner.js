import {$, i, esc, act, tool, options, state, api, pop, toast, title, patch, input, saveButton, page, dialog} from "./app.js";

const kinds={reminder:"到点提醒",broadcast:"定时播报",briefing:"日程简报"};
const icons={reminder:"clock",broadcast:"sound",briefing:"day"};
const repeats={once:"仅一次",daily:"每天",weekdays:"周一至周五"};
const statuses={sending:"正在播报",done:"已播报",skipped:"暂停或隐私模式，已跳过",
  muted:"设为静音，已跳过",missed:"已过期",interrupted:"播报中断",error:"播报失败"};

let plans, request=0, tab="active";
const group=r=>r.enabled?"active":r.result&&r.repeat==="once"?"finished":"paused";
// All timestamps are the Mac's local calendar values, including on mobile clients abroad.
function when(value){
  const [day,clock]=value.split("T");
  const prefix=day===plans.now.slice(0,10)?"今天":day.slice(0,4)===plans.now.slice(0,4)?
    day.slice(5).replace("-","/"):day.replaceAll("-","/");
  return prefix+" "+clock.slice(0,5);
}
function plusTen(){
  const d=new Date(plans.now+"Z");
  d.setUTCMinutes(d.getUTCMinutes()+10);
  return d.toISOString().slice(0,16);
}
function planRow(row){
  const id=`data-id="${row.id}"`, finished=group(row)==="finished";
  const invalid=!row.enabled&&row.repeat==="once"&&row.due<=plans.now;
  const status=row.result?`<small class="${["missed","error","interrupted"].includes(row.result)?"danger":""}">${row.previous&&row.repeat!=="once"?when(row.previous)+" · ":""}${statuses[row.result]}</small>`:"";
  const stamp=row.repeat==="once"||row.enabled?when(row.due):row.due.slice(11,16);
  return `<article class="plan-row row ${row.enabled?"":"inactive"}">
    <span class="record-icon ${row.enabled?"voice":""}">${i(icons[row.kind])}</span>
    <div class="grow"><b>${esc(row.title)}</b>
      <small>${stamp} · ${repeats[row.repeat]} · ${kinds[row.kind]}</small>${status}</div>
    ${row.result==="sending"?"":`<div class="row">
      ${row.enabled?tool("planner-pause","暂停这项日程","pause",id):finished||invalid||plans.private?"":tool("planner-resume","启用这项日程","play",id)}
      ${plans.private?"":tool("planner-edit",invalid?"重新安排":"编辑日程","edit",id)}
      ${tool("planner-delete","删除日程","trash",id)}</div>`}
    </article>`;
}

export function plannerPage(){
  plans=undefined;
  tab="active";
  return title(act("planner-new","新建日程","plus","primary"))+
    `<div id="planner-page"><section id="plan-summary" class="panel inset"></section>
      <div class="overview-grid"><section class="panel">
        <div id="plan-tabs" class="row"></div><div id="plan-list"></div></section>
      <aside class="panel inset" id="plan-guide"></aside></div></div>`;
}
function draw(){
  const add=$('[data-act="planner-new"]');
  add.disabled=plans.private;
  add.title=plans.private?"关闭隐私模式后可以新建日程":"";
  const upcoming=plans.items.filter(r=>r.enabled), next=upcoming[0];
  const blocked=plans.private?"隐私模式中":state.paused?"音箱已暂停":state.settings.ai_volume===0?"AI 音量为 0%":"";
  patch("#plan-summary",`<div class="row wrap">
    <span class="tile mint">${i("day",23)}</span>
    <div class="grow"><small>${blocked||"下次播报"}</small>
    <h2>${next?when(next.due)+" · "+esc(next.title):"暂无待播报日程"}</h2></div>
    <small>Mac 本地时间 · ${esc(plans.zone)}</small></div>
    ${blocked?'<small class="danger">当前到期的日程会跳过本次播报。</small>':""}`);
  const tabs={active:"待播报",paused:"已暂停",finished:"已结束"};
  patch("#plan-tabs",Object.entries(tabs).map(([name,label])=>
    `<button type="button" data-act="planner-tab" data-id="${name}" aria-pressed="${tab===name}">${label} <span>${plans.items.filter(r=>group(r)===name).length}</span></button>`).join(""));
  const rows=plans.items.filter(r=>group(r)===tab);
  patch("#plan-list",rows.length?rows.map(planRow).join(""):
    `<div class="empty"><span class="empty-icon">${i("clock",29)}</span>
      <b>${({active:"暂无待播报日程",paused:"暂无暂停的日程",finished:"暂无已结束的日程"})[tab]}</b>
      ${tab==="active"&&!plans.private?`<span>设一个提醒，或每天听听今天的安排。</span>
        ${act("planner-brief","设置每日简报","day","subtle")}`:""}</div>`);
  const keyword=state.settings.profiles[0]?.keyword||"小弟";
  patch("#plan-guide",`<h2>试试对音箱说</h2>
      <p class="example">小爱同学，${esc(keyword)}，五分钟后提醒我喝水。</p>
      <p class="example">小爱同学，${esc(keyword)}，明天有哪些日程？</p>
      <p class="example">小爱同学，${esc(keyword)}，取消喝水的提醒。</p>
      <h3>播报规则</h3>
      <small>音箱忙或离线时最多等 ${plans.grace} 分钟。暂停监听、隐私模式或 AI 静音时跳过本次。请保持 Mac 和服务运行。</small>
      <small>日程单独保存在本机，最多 ${plans.limit} 条。不调用聊天模型，播报使用小米语音服务。请及时删除不需要的日程。</small>`);
}
export async function loadPlanner(){
  const ticket=++request;
  const result=await api("planner");
  if(ticket!==request||page()!=="planner"||!$("#planner-page"))return;
  plans=result;
  draw();
}

function edit(row,brief=false){
  if(plans.private)throw new Error("请先关闭隐私模式，再添加或修改日程");
  const due=row&&(row.repeat!=="once"||row.due>plans.now)?row.due:plusTen();
  const kind=row?.kind||(brief?"briefing":"reminder");
  const repeat=row?.repeat||(brief?"daily":"once");
  pop(row?"编辑日程":"新建日程",`<form id="planner-item" autocomplete="off">
    <div class="form-body"><div class="form-grid">
      <label class="field">日程类型<select name="kind">${options(kinds,kind)}</select></label>
      <label class="field">重复方式<select name="repeat">${options(repeats,repeat)}</select></label>
    </div>
    <div class="form-grid">
      ${input("day","日期",due.slice(0,10),`type="date" required min="${plans.now.slice(0,10)}"`)}
      ${input("clock","播报时间",brief?"08:00":due.slice(11,16),'type="time" required')}
    </div>
    <small>按音箱所在 Mac 的时间（${esc(plans.zone)}）执行。周一至周五包含节假日。</small>
    <label class="field">播报内容<textarea name="title" maxlength="${plans.length}" rows="3" placeholder="如，出门前带上雨伞" required>${esc(row&&kind!=="briefing"?row.title:"")}</textarea></label>
    <small id="plan-tip"></small></div>
    <div class="dialog-actions"><div class="spacer"></div>${saveButton(row&&!row.enabled?"保存并启用":"保存日程")}</div>
  </form>`);
  const form=$("#planner-item"), fields=form.elements;
  form.item=row;
  function sync(){
    fields.day.disabled=fields.repeat.value!=="once";
    fields.day.parentElement.hidden=fields.day.disabled;
    fields.title.disabled=fields.kind.value==="briefing";
    fields.title.parentElement.hidden=fields.title.disabled;
    $("#plan-tip").textContent=({briefing:"播报当天日期、剩余日程数和最近三项安排。",broadcast:"到点直接播报这段文字，不调用聊天模型。",reminder:"音箱会先说「提醒你」，再读出这段内容。"})[fields.kind.value];
  }
  fields.repeat.onchange=fields.kind.onchange=sync;
  sync();
}

export async function savePlan(form){
  const row=form.item, fields=form.elements;
  const prefix=fields.day.disabled?plans.now.slice(0,10):fields.day.value;
  const minute=prefix+"T"+fields.clock.value;
  const due=row&&minute===row.due.slice(0,16)?row.due:minute+":00";
  const payload={action:"save",kind:fields.kind.value,title:fields.title.value,repeat:fields.repeat.value,due};
  if(row)Object.assign(payload,{id:row.id,version:row.version});
  await update(payload,"日程已保存",form);
}
async function update(data,message,form){
  const result=await api("planner",data);
  if(form?.isConnected)dialog.close();
  if(page()!=="planner")return;
  ++request;
  plans=result;
  if(data.action==="save"||data.action==="resume")tab="active";
  draw();
  toast(message);
}
export async function plannerAction(btn){
  const {act:name,id}=btn.dataset;
  if(!plans)await loadPlanner();
  if(!plans||!$("#planner-page"))return;
  if(name==="planner-tab"){tab=id;draw();return;}
  if(name==="planner-new"||name==="planner-brief")return edit(null,name==="planner-brief");
  const row=plans.items.find(r=>r.id===Number(id));
  if(!row)return;
  if(name==="planner-edit")return edit(row);
  if(name==="planner-delete"&&!confirm("永久删除这条日程和它的播报内容？"))return;
  const action=name.slice("planner-".length);
  await update({action,id:row.id,version:row.version},({delete:"已删除日程",pause:"已暂停日程",resume:"日程已启用"})[action]);
}

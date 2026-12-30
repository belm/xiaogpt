import {i,esc,tool,date,options,empty,memoryData,busy,fail,pop,api,page,dialog,changeMemory,loadMemory} from "./app.js";
import {sourceLinks} from "./web_search.js";

const categories={fact:"基本信息",preference:"个人偏好",habit:"行为习惯",plan:"临时计划",style:"回答偏好",topic:"近期话题"};
const authors={voice:"语音添加",web:"对话添加",manual:"手动保存",auto:"自动提炼"};
const confidence={explicit:"手动确认",repeated:"多日印证",single:"单日依据",unknown:"暂无依据"};
let selected="";
addEventListener("hashchange",()=>{selected="";});

export function noteFields(item){
  const lifetimes={0:"长期保留",1:"1 天",7:"7 天",30:"30 天",90:"90 天"};
  if(item?.expires)lifetimes.keep="保留至 "+date(item.expires,true).slice(0,16);
  return `<div class="form-grid">
    <label class="field">记忆分类<select name="category">${options({"":"自动分类",...categories},item?.category||"")}</select></label>
    <label class="field">保留时间<select name="lifetime">${options(lifetimes,item?.expires?"keep":"0")}</select></label>
  </div><small>手动保存的记忆受保护。选择保留天数后，从本次保存开始计时，到期自动清除。</small>`;
}

function note(item,issue){
  const {id,text,source,category,updated,evidence,days,expires,pattern}=item;
  const origin=pattern?"跨天整理":authors[source];
  const credibility=source==="auto"?confidence[item.confidence]:"已保护";
  return `<article class="note">
    <div class="grow">
      <div class="note-kind row wrap"><span class="tag">${esc(categories[category])}</span>
        <span>${esc(origin)}</span>
        <span class="row">${i(source==="auto"?"pulse":"lock",13)}${esc(credibility)}</span>
        ${issue?`<span class="danger">${esc(issue)}</span>`:""}
      </div>
      <p>${esc(text)}</p>
      <div class="row wrap note-info">
        <time title="${date(updated,true)}">${date(updated)} 更新</time>
        ${expires?`<time>${date(expires,true).slice(0,16)} 到期</time>`:""}
        ${evidence?`<button type="button" data-evidence="${id}" class="row">查看依据 · ${days} 天 ${evidence} 轮${i("right",13)}</button>`:""}
      </div>
    </div>
    ${tool("edit-note","编辑记忆","edit",`data-id="${id}"`)}
    ${tool("delete-note","删除记忆","trash",`data-id="${id}"`)}
  </article>`;
}

export function notebook(data,learning){
  const {items}=data;
  if(!items.length)return empty("还没有长期记忆",learning?"从新对话中提炼的习惯和偏好会显示在这里":"可以先记下称呼、习惯或偏好");
  const filters=[["","全部"],...Object.entries(categories)]
    .map(([key,label])=>[key,label,items.filter(n=>!key||n.category===key).length])
    .filter(([, ,count])=>count);
  if(!filters.some(([key])=>key===selected))selected="";
  return `<div class="row wrap note-filters" role="group" aria-label="按分类筛选">
    ${filters.map(([key,label,count])=>`<button type="button" data-category="${key}" aria-pressed="${key===selected}">${label} ${count}</button>`).join("")}
  </div>${items.filter(n=>!selected||n.category===selected).map(n=>note(n,data.review[n.id])).join("")}`;
}

const engines={ready:"本机语义检索",loading:"语义模型加载中",missing:"本机词语与话题检索",failed:"语义模型不可用，已切换到词语检索"};
export function retrieval(data){
  const issues=Object.keys(data.review).length;
  return `<div class="retrieval">
    <div class="row wrap">${i("search",17)}<b>${engines[data.semantic]}</b><div class="spacer"></div>
    <button type="button" class="btn subtle" data-act="recall-test">测试检索</button></div>
    ${issues?`<small class="danger">有 ${issues} 条记忆可能重复或冲突，已在列表中标注。</small>`:""}
    </div>`;
}

function hitRows(hits){
  return hits.map(h=>`<div class="hit"><small>${esc(h.reason)}</small><p>${esc(h.text)}</p></div>`).join("");
}

export function testRecall(){
  pop("测试记忆检索",`<form id="recall-preview"><div class="form-body">
    <label class="field">模拟提问<input name="query" maxlength="500" required autocomplete="off" placeholder="例如，今晚吃点什么好？"></label>
    <small>仅在这台 Mac 上匹配长期记忆，不使用近期上下文，不保存测试内容，也不调用聊天模型。</small>
    <div role="status" class="recall-results"></div></div>
    <div class="dialog-actions"><div class="spacer"></div><button class="btn primary" type="submit">${i("search",16)}开始检索</button></div></form>`);
}

export async function runRecall(form){
  const box=form.querySelector(".recall-results");
  box.textContent="";
  const query=form.elements.query.value;
  const {hits}=await api("memory",{action:"preview",query});
  if(form.isConnected&&form.elements.query.value===query){
    box.innerHTML=hits.length?`<b>选中 ${hits.length} 条记忆</b>${hitRows(hits)}`:"没有选中记忆。";
  }
}

export async function showReferences(id,node){
  const data=await api("recall?id="+id);
  if(!node.isConnected||!(data.hits||data.search))return;
  node.hidden=false;
  if(data.search){
    node.innerHTML=sourceLinks(data.search);
    return;
  }
  node.innerHTML=`<details><summary>本轮上下文 · 近期 ${data.recent} 轮${data.compressed?" · 摘要 "+data.compressed+" 轮":""} · 记忆 ${data.hits.length} 条</summary>
    <small>以下是当时发给回答模型且仍可查看的记忆。编辑或删除后不再显示原文，模型未必采用每一条。</small>
    ${hitRows(data.hits)}</details>`;
}

export function digestRows(rows){
  if(!rows.length)return "";
  return `<details class="digest" open><summary>较早对话摘要 · ${rows.length} 轮</summary>
    <small>本机自动摘选，可能省略细节。清空上下文时一并清除。</small>
    ${rows.map(r=>`<div class="hit"><b>${esc(r.question)}</b><p>${esc(r.answer)}</p></div>`).join("")}</details>`;
}

export function habitPanel(data,learning){
  if(!learning&&!data.habits.length)return "";
  return `<section class="panel habit-panel"><div class="panel-title">
    <h2>候选习惯 <small class="count">${data.habits.length}</small></h2><span class="tag">${i("laptop",14)}本机整理</span>
    </div>
    <p>根据最近 30 天的新发言，按常见话题统计。出现 2 天后列为候选，满 3 天后在凌晨 3 点起整理，休眠时顺延。整理时无需额外调用模型。</p>
    ${data.habits.map(h=>`<div class="row habit-candidate">
      <div class="grow"><b>${esc(h.topic)}</b><small>已出现 ${h.days} 天</small></div>
      <button type="button" data-dismiss-habit="${esc(h.topic)}">忽略</button>
    </div>`).join("")}
  </section>`;
}

async function evidence(key){
  const item=memoryData.items.find(r=>r.id===key);
  if(!item)return;
  const revision=memoryData.revision;
  const result=await api("memory",{action:"evidence",id:key});
  if(page()!=="memory"||dialog.open||memoryData?.revision!==revision)return;
  pop("记忆依据",`<div class="form-body analysis-detail">
    <div><span class="tag">${esc(categories[item.category])}</span><h3>${esc(item.text)}</h3></div>
    <small>${item.pattern?"按天展示该话题的首条发言。跨天习惯只反映这台音箱的使用情况。":"按引用片段匹配原话，最多显示最近 30 轮。"} 删除原对话后，对应依据随之清除。</small>
    ${result.items.map(r=>`<div class="analysis-source">
      <div class="row wrap"><b>${esc(r.assistant)}</b>${r.source==="voice"?"语音":"后台"}<time>${date(r.created,true)}</time></div>
      <p>${esc(r.question)}</p></div>`).join("")||"<small>原记录已清除。</small>"}
  </div>`);
  dialog.scrollTop=0;
}

document.addEventListener("click",async e=>{
  const btn=e.target.closest("#memory-page [data-category],#memory-page [data-evidence],#memory-page [data-dismiss-habit]");
  if(!btn)return;
  const data=btn.dataset;
  busy(btn,true);
  try{
    if(data.category!==undefined){
      selected=data.category;
      await loadMemory();
      document.querySelector(`.note-filters [data-category="${selected}"]`)?.focus({preventScroll:true});
    }else if(data.evidence){
      await evidence(Number(data.evidence));
    }else if(confirm("忽略这个话题已经累计的天数？以后有新发言时会重新统计。")){
      await changeMemory({action:"dismiss_habit",topic:data.dismissHabit,revision:memoryData.revision},"已清除该话题的候选记录");
    }
  }catch(error){fail(error);}finally{busy(btn,false);}
});

export function analysisStats(log){
  if(!log.count)return "";
  const s=log.stats;
  const rate=(n,d)=>d?Math.round(100*n/d)+"%":"—";
  const tokens=s.reported?(s.input_tokens+s.output_tokens).toLocaleString():"—";
  return `<div class="review-stats">
    <div><b>${s.attempts}</b><small>模型分析</small></div>
    <div><b>${rate(s.changes,s.done)}</b><small>提取率</small></div>
    <div><b>${rate(s.failed+s.retries,s.attempts)}</b><small>失败率</small></div>
    <div><b>${tokens}</b><small>Token</small></div>
    <small>按保留日志统计。提取率按成功分析中新增或更新记忆的比例计算。失败率包含需要重试的请求。${s.reported?`用量来自 ${s.reported} 次接口报告。`:"接口尚未提供用量。"}${s.habits?`另有 ${s.habits} 次本机跨天整理。`:""}</small>
  </div>`;
}

export function analysisUsage(r){
  if(r.kind==="habit")return "<small>按天统计同一话题的首条发言，本次未调用模型。</small>";
  return r.input_tokens==null?"":`<small>输入 ${r.input_tokens.toLocaleString()} · 输出 ${r.output_tokens.toLocaleString()} Token</small>`;
}

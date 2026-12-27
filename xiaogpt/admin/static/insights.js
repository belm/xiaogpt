import {$,i,esc,patch,api,page,fail,title,state,seconds} from "./app.js";

const outcomes={done:"播报完成",muted:"静音",interrupted:"已中断",playback_error:"播报异常",model_error:"模型异常",timeout:"请求超时"};
const methods={exact:"原词",pinyin:"同音",alias:"别名",followup:"连续追问",conversation:"持续对话",empty:"只喊名字",rejected:"已拦截",unmatched:"未命中"};
const stages={poll_ms:"等待轮询",first_token_ms:"模型首字",first_sentence_ms:"首句送播",total_ms:"回答至播完"};
const fmt=n=>n==null?"—":n.toLocaleString("zh-CN");
const rate=(n,d)=>d?Math.round(n/d*100)+"%":"—";
const sec=n=>n==null?"—":seconds(n)+" 秒";
const sum=(rows,key)=>rows.reduce((n,r)=>n+r[key],0);
const short=day=>day.slice(5).replace("-","/");
const opts=(key,values,picked)=>`<div class="segmented" role="group" aria-label="${key==="range"?"统计日期":"趋势指标"}">
  ${Object.entries(values).map(([v,label])=>`<button type="button" data-insight="${key}" value="${v}" aria-pressed="${v===picked}">${label}</button>`).join("")}</div>`;
let range="7",metric="total",seq=0,last=0,data;

export function voiceDetails(msg){
  if(!msg.status)return "";
  return `<div class="voice-detail"><b>${outcomes[msg.status]}</b>
    <small>${Object.entries(stages).filter(([key])=>msg[key]!=null).map(([key,label])=>label+" "+sec(msg[key])).join(" · ")}</small></div>`;
}

export function insightsPage(){
  last=0;
  return title(opts("range",{7:"近 7 天",30:"近 30 天"},range))+`<div id="insights"><div class="loading">正在统计…</div></div>`;
}

function chart(rows){
  const counts=metric==="total",scale=Math.max(1,...rows.map(d=>d[metric]));
  const detail=r=>`${short(r.day)} · ${r.total} 轮，语音 ${r.voice} 轮，平均响应 ${sec(r.elapsed)}`;
  const latest=rows.at(-1);
  const points=rows.map((r,j)=>{
    const val=r[metric],h=100*val/scale,voice=counts?100*r.voice/scale:0;
    const label=rows.length===7||[0,7,14,21,29].includes(j)?short(r.day):"";
    return `<button type="button" class="trend-day" aria-label="${detail(r)}" data-point="${j}" aria-pressed="${r===latest}">
      <svg width="100%" height="144" viewBox="0 0 24 144" preserveAspectRatio="none" aria-hidden="true">
        <rect x="0" y="${142-1.35*h}" width="24" height="${val?Math.max(2,1.35*h):0}" rx="3" class="${counts?"trend-web":"trend-time"}"/>
        ${voice?`<rect x="0" y="${142-1.35*voice}" width="24" height="${Math.max(2,1.35*voice)}" rx="3" class="trend-voice"/>`:""}
      </svg><span>${label}</span></button>`;
  }).join("");
  return `<section class="panel inset trend">
    <div class="row wrap"><h2>每日趋势</h2><div class="spacer"></div>${opts("metric",{total:"对话量",elapsed:"响应时间"},metric)}</div>
    <div class="row trend-legend">${counts?"<b>语音</b><b>后台</b>":"<b>成功回答的平均耗时</b>"}<div class="spacer"></div>峰值 ${rows.some(d=>d[metric]!=null)?(counts?Math.max(...rows.map(d=>d.total))+" 轮":sec(Math.max(...rows.map(d=>d.elapsed)))):"—"}</div>
    <div class="trend-days">${points}</div><small id="chart-readout" aria-live="polite">${detail(latest)}</small></section>`;
}

function share(items,total){
  return `<section class="panel inset share"><div class="row"><h2>助手占比</h2><div class="spacer"></div><small>按应答助手</small></div>${items.map(p=>`<div class="share-entry">
    <div class="row"><b class="grow">${esc(p.assistant)||"主助手"}</b><span>${p.total} 轮　${rate(p.total,total)}</span></div>
    <progress aria-label="${esc(p.assistant)}" value="${p.total}" max="${total}"></progress>
    <small>成功率 ${rate(p.ok,p.total)} · 响应 ${sec(p.elapsed)}${p.fallback?" · 备用接管 "+p.fallback+" 轮":""}</small></div>`).join("")||"<small>有对话记录后显示各助手的使用比例。</small>"}</section>`;
}

const stats=(items,cls="")=>`<div class="vitals ${cls}">${items.map(([label,value,hint])=>
  `<div><small>${label}</small><strong>${value}</strong>${hint?`<small>${hint}</small>`:""}</div>`).join("")}</div>`;

function draw(){
  const {daily,assistants,timings:t,outcomes:status,wake,learning:s,log_limit:limit}=data;
  const total=sum(daily,"total"),voice=sum(daily,"voice"),ok=sum(daily,"ok"),count=Object.values(status).reduce((a,b)=>a+b,0);
  const timing=Object.entries(stages).map(([key,label])=>[label,sec(t[key]),t[key+"_n"]+" 个样本"]);
  patch("#insights",`<div class="panel inset">${stats([["对话总量",fmt(total)],["语音占比",rate(voice,total),voice+" 轮语音"],["回答成功率",rate(ok,total),(total-ok)+" 轮失败"],["备用接管",sum(assistants,"fallback")+" 轮"]])}</div>
    <div class="insight-grid">${chart(daily)}${share(assistants,total)}</div>
    <section class="panel inset"><div class="row wrap"><h2>语音耗时</h2><div class="spacer"></div><a href="#history">查看对话 ${i("arrow",15)}</a></div>
    ${stats(timing)}
    <div class="row wrap outcomes">${count?Object.entries(outcomes).map(([key,name])=>status[key]?`<span>${name}　<b>${status[key]}</b></span>`:"").join(""):"升级后有语音回答时，会在这里显示分段耗时和异常次数。"}</div>
    <small>按完成播报的记录取平均值。轮询延时从小米记录时间算起，其他三项从开始请求模型算起。首句送播表示交给语音服务，实际出声可能更晚。</small></section>
    <div class="insight-grid secondary"><section class="panel inset">
      <div class="row"><h2>记忆分析</h2><div class="spacer"></div><a href="#memory">共享记忆 ${i("arrow",15)}</a></div>
      ${stats([["模型请求",s.attempts+" 次"],["提取率",rate(s.changes,s.done)],["失败率",rate(s.failed+s.retries,s.attempts)],["本机整理",s.habits+" 次"]],"pairs")}
      <small>输入 ${fmt(s.input_tokens)} · 输出 ${fmt(s.output_tokens)} Token</small>
      <small>按保留的最近 ${limit} 条日志统计。成功分析中有 ${s.changes} 批写入记忆。失败率含重试。${s.reported?`用量来自 ${s.reported} 次接口报告。`:"接口尚未报告用量。"}</small>
    </section><section class="panel inset"><div class="row"><h2>唤醒诊断</h2><div class="spacer"></div><a href="#settings">服务设置 ${i("arrow",15)}</a></div>
      <div class="wake-breakdown">${Object.entries(methods).map(([key,name])=>`<span>${name}<b>${fmt(wake[key]||0)}</b></span>`).join("")}</div>
      <small>${state.settings.wake_diagnostics?"已开启，按天累计次数。":"当前关闭，可在服务设置开启。"}未命中也包含对小爱的普通指令，无法据此推算漏识别率。</small>
    </section></div>
    <section class="panel inset model-usage"><h2>问答模型用量</h2>
      ${data.models.map(r=>`<div class="row wrap">
        <div class="grow"><b>${esc(r.model)}</b><small>${r.turns} 轮回答 · ${r.reported} 轮报告用量</small></div>
        <span>输入 ${fmt(r.input_tokens)}</span><span>输出 ${fmt(r.output_tokens)}</span>
      </div>`).join("")}
      <small>仅统计成功回答中接口返回的 Token。未报告的用量显示为「—」，实际费用请以接口账单为准。</small>
    </section>
    <small>按 Mac 本地日期统计已保留的对话。删除记录会同步移除对应耗时和用量。隐私模式暂停采集。</small>`);
}

export async function loadInsights(force=false){
  if(!force&&Date.now()-last<15000)return;
  const id=++seq;
  last=Date.now();
  const result=await api("metrics?days="+range);
  if(id!==seq||page()!=="insights")return;
  data=result;draw();
}

function inspect(e){
  const btn=e.target.closest("[data-point]");
  if(!btn)return;
  document.querySelectorAll("[data-point]").forEach(b=>b.setAttribute("aria-pressed",String(b===btn)));
  $("#chart-readout").textContent=btn.getAttribute("aria-label");
}
for(const event of ["pointerover","focusin","click"])document.addEventListener(event,inspect);
document.addEventListener("click",e=>{
  const btn=e.target.closest("[data-insight]");
  if(!btn)return;
  if(btn.dataset.insight==="range"){
    range=btn.value;
    document.querySelectorAll('[data-insight="range"]').forEach(b=>b.setAttribute("aria-pressed",String(b===btn)));
    loadInsights(true).catch(fail);
  }else{
    metric=btn.value;
    draw();
    document.querySelector(`[data-insight="metric"][value="${metric}"]`)?.focus();
  }
});

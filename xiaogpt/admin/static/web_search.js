import {act,api,esc,i,input,options,pop,saveButton,seconds,state} from "./app.js";

export const modes={off:"关闭",manual:"手动搜索",auto:"自动搜索"};

export function searchPanel(){
  const {web_search:s,profiles}=state.settings;
  const summary=profiles.map(p=>esc(p.name)+" · "+modes[s.modes[p.id]]).join("　");
  return `<section class="panel inset backup-panel"><div class="row wrap">
    <h2>联网搜索</h2><span class="tag">${i("search",14)}Magpie</span><div class="spacer"></div>
    ${act("web-search","搜索设置","settings","subtle")}</div>
    <small>${s.has_key?summary:"尚未接入。填写 Magpie MCP 地址和密钥，再为助手选择搜索模式。"}</small>
    <small>试着说「帮我搜一下中国国家博物馆每周哪天闭馆」。在对话详情中可查阅来源。</small></section>`;
}

export function searchSettings(){
  const {web_search:s,profiles,revision}=state.settings;
  pop("联网搜索",`<form id="web_search" method="post" autocomplete="off">
    <input type="hidden" name="revision" value="${esc(revision)}">
    <div class="form-body">
      ${input("url","Magpie MCP 地址",s.url,'type="url" required maxlength="512" placeholder="https://example.com/mcp/magpie/web-search"')}
      ${input("key","搜索密钥","",'type="password" autocomplete="new-password" maxlength="2048"')}
      <small>密钥仅存入此地址的 macOS 钥匙串条目。测试会向 Magpie 查询中国国家博物馆的闭馆日，不保存记录。</small>
      <div id="search-result" role="status"></div>
      <div class="form-grid">${profiles.map(p=>`<label class="field">${esc(p.name)}<select data-profile="${esc(p.id)}">${options(modes,s.modes[p.id])}</select></label>`).join("")}</div>
      <small>手动模式下说「联网搜索」或「帮我搜一下」即可。自动模式还会识别新闻、天气、行情等时效性问题。说「不用联网」可跳过。</small>
      <small>搜索词来自本轮问题，可能产生费用。搜索时不附带记忆和历史，不转发至备用助手。隐私模式会暂停搜索。</small>
      ${input("password","保存时确认管理员密码","","type=password required autocomplete=current-password")}
    </div>
    <div class="dialog-actions">${act("search-test","测试搜索","search")}<div class="spacer"></div>${saveButton("保存设置")}</div>
  </form>`);
  const form=document.getElementById("web_search"), fields=form.elements;
  const update=()=>{
    const saved=s.has_key&&fields.url.value.trim()===s.url;
    fields.key.required=!saved;
    fields.key.placeholder=saved?"已保存，留空沿用此地址的密钥":"填写令牌，可包含 Bearer 前缀";
    form.querySelector("#search-result").replaceChildren();
  };
  fields.url.oninput=fields.key.oninput=update;
  update();
}

export async function testSearch(form){
  const {key,url}=form.elements;
  if(!url.reportValidity()||!key.reportValidity())return;
  const output=form.querySelector("#search-result");
  const data={action:"web_search",url:url.value,key:key.value};
  output.textContent="正在向 Magpie 查询博物馆闭馆日…";
  try{
    const result=await api("test",data);
    if(data.url===url.value&&data.key===key.value)output.innerHTML=sourceLinks(result);
  }catch(err){
    output.textContent=err.message;
  }
}

export function sourceLinks(data){
  if(!data)return "";
  const links=[];
  for(const source of data.sources){
    let url;
    try{url=new URL(source);}catch{continue;}
    if(!["http:","https:"].includes(url.protocol)||url.username||url.password)continue;
    links.push(`<a href="${esc(url.href)}" target="_blank" rel="noopener noreferrer" title="${esc(url.href)}">
      <b>${links.length+1}. ${esc(url.hostname)}</b><span>${esc(url.pathname)}</span>${i("arrow",14)}</a>`);
  }
  return `<details class="web-sources"><summary>联网搜索 · ${links.length} 个来源 · ${seconds(data.elapsed)} 秒</summary>${links.join("")}</details>`;
}

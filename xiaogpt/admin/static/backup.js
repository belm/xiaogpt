import {$, act, api, accept, dialog, esc, fail, input, page, pop, refresh, saveButton, toast} from "./app.js";

export function backupPanel(){
  return `<section class="panel inset backup-panel"><div class="row wrap">
    <h2>配置备份与恢复</h2><div class="spacer"></div>
    ${act("backup-download","导出备份","copy")}${act("backup-open","恢复配置","refresh","subtle")}
    </div><small>备份播报设置、助手名称、触发词、别名、模型 ID 和接口格式。更换 Mac 时，请先设置相同的助手名称、接口地址和密钥。</small>
    <small>接口地址、密钥、登录信息、设备、提示词、记忆、日程与对话不会写入文件。恢复只更新本机已配置且接口一致的助手和记忆分析模型。</small></section>`;
}

function display(label,value){
  if(value===null)return label==="AI 回答音量"?"跟随音箱":"关闭";
  if(typeof value==="boolean")return value?"开启":"关闭";
  if(Array.isArray(value))return value.join("、")||"无";
  if(typeof value==="object")return `${value.start}–${value.end} · ${value.volume}%`;
  if(label.endsWith(" · 匹配方式"))return ({pinyin:"同音匹配",auto:"自动",exact:"精确匹配"})[value];
  return String(value);
}

async function choose(node){
  const file=node.files[0];
  if(!file)return;
  let backup;
  if(file.size>49152)throw new Error("请使用小于 48 KB 的 XiaoGPT 配置备份");
  try{backup=JSON.parse(await file.text());}
  catch{throw new Error("文件格式无效，请选择导出的 JSON 备份");}
  const {changes,skipped,token,revision}=await api("backup",{backup});
  if(!dialog.open||!node.isConnected||node.files[0]!==file)return;
  pop("恢复预览",`<form id="backup-restore" method="post"><div class="form-body guide">
    <h3>${changes.length?`将更新 ${changes.length} 项设置`:"没有可更新的设置"}</h3>
    ${changes.map(c=>`<p class="example"><b>${esc(c.label)}</b><br>
      <s class="muted">${esc(display(c.label,c.before))}</s> → ${esc(display(c.label,c.after))}</p>`).join("")}
    ${skipped.length?`<h3>跳过 ${skipped.length} 项</h3>${skipped.map(s=>`<p>${esc(s)}</p>`).join("")}`:""}
    ${changes.length?`<small>请核对以上变更。确认后音箱会重新连接，临时上下文将清空。长期记忆和历史记录会保留。预览 5 分钟内有效。</small>
      ${input("password","当前管理员密码","","type=password required autocomplete=current-password")}`:""}
    </div><div class="dialog-actions">${act("backup-open","重新选择","left")}<div class="spacer"></div>
      ${changes.length?saveButton("确认恢复"):act("close","关闭",null,"primary")}</div></form>`);
  $("#backup-restore").preview={backup,revision,token};
  dialog.scrollTop=0;
}

export async function backupAction(btn){
  if(btn.dataset.act==="backup-download"){
    const backup=await api("backup");
    if(page()!=="settings")return;
    const blob=new Blob([JSON.stringify(backup)],{type:"application/json"});
    const a=document.createElement("a");
    a.href=URL.createObjectURL(blob);
    a.download=`xiaogpt-settings-${new Date().toISOString().slice(0,10)}.json`;
    document.body.append(a);
    a.click();a.remove();
    setTimeout(()=>URL.revokeObjectURL(a.href),30000);
    return;
  }
  pop("恢复配置",`<div class="form-body guide">
    <label class="field">选择 XiaoGPT 配置备份<input id="backup-file" type="file" accept=".json,application/json"></label>
    <small>选择后先展示变更详情，输入管理员密码并确认后才会应用。仅使用可信备份。</small></div>`);
  const node=$("#backup-file");
  node.onchange=()=>choose(node).catch(err=>{node.value="";fail(err);});
}

export async function restoreSettings(form){
  if(!form.preview||!form.elements.password)return;
  const password=form.elements.password.value;
  form.elements.password.value="";
  const data=await api("save",{...form.preview,action:"restore",password});
  if(form.isConnected)dialog.close();
  accept(data,true);
  await refresh();
  toast("配置已恢复");
}

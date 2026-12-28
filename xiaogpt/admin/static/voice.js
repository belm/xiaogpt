// The server independently validates the fields, including imported settings.
const time=(s,fallback)=>/^(?:[01]\d|2[0-3]):[0-5]\d$/.test(s)?s:fallback;
const number=(n,fallback)=>Number.isInteger(n)?n:fallback;
const toggle=(name,title,hint,checked)=>`<label class="setting"><span><b>${title}</b><small>${hint}</small></span>
  <input type="checkbox" role="switch" name="${name}" ${checked?"checked":""}></label>`;

export function voiceFields(s) {
  const night=s.quiet_hours, delay=number(s.notice_delay_ms,1500);
  const delays=[...new Set([0,500,1000,1500,2000,3000,5000,delay,-1])];
  return `${toggle("night_enabled","定时音量","按服务所在电脑的本地时间调整回答和提醒音量。可跨午夜，0% 静音。",night)}
    <div id="night-fields" ${night?"":"hidden"}>
      <div class="form-grid">
        <label class="field">开始时间<input type="time" name="night_start" required value="${time(night?.start,"22:00")}" ${night?"":"disabled"}></label>
        <label class="field">结束时间<input type="time" name="night_end" required value="${time(night?.end,"07:00")}" ${night?"":"disabled"}></label>
      </div>
      <div class="form-grid"><label class="field">时段音量（%）<input type="number" name="night_volume" min="0" max="100" required value="${number(night?.volume,20)}" ${night?"":"disabled"}></label>
        <small>时段结束后恢复常规设置。常规音量设为 0% 时全天静音。</small></div>
    </div>
    ${toggle("brief_voice","精简语音回答","日常问题先说结论，通常一两句。说「展开讲」或要求讲故事时按需展开。后台文字对话保持原样。",s.brief_voice)}
    <div class="setting retention">
      <label for="notice-delay"><b>等待提示</b><small>到时仍未收到首句才播报提示。直接回答和本地指令可跳过等待。</small></label>
      <select id="notice-delay" name="notice_delay_ms">${delays.map(n=>`<option value="${n}" ${n===delay?"selected":""}>${n<0?"不播报":n===0?"立即提示":n/1000+" 秒后"}</option>`).join("")}</select>
    </div>
    <div class="form-grid">
      <label class="field">连续追问（秒）<input name="followup_seconds" type="number" min="0" max="120" required value="${number(s.followup_seconds,0)}"></label>
      <small>0 表示关闭。开启后每次答完会尝试唤醒音箱，时限内的下一句话可能发给上一位助手。可点名切换，说「结束对话」退出。需要音箱支持主动唤醒。</small>
    </div>
    ${toggle("wake_diagnostics","唤醒诊断","统计同音、别名、未命中等次数。诊断中不保存发言内容。",s.wake_diagnostics)}
    ${toggle("health_notifications","Mac 健康通知","登录、监听、模型或记忆整理异常时通知这台 Mac。同类通知间隔至少 15 分钟。后台始终显示当前异常。",s.health_notifications)}`;
}

document.addEventListener("change",event=>{
  if(!event.target.matches('#settings input[name="night_enabled"]'))return;
  const box=event.target.form.querySelector("#night-fields");
  box.hidden=!event.target.checked;
  box.querySelectorAll("input").forEach(input=>{input.disabled=box.hidden;});
});

export function voiceValues(form) {
  const f=form.elements;
  return {
    brief_voice:f.brief_voice.checked,
    health_notifications:f.health_notifications.checked,
    followup_seconds:f.followup_seconds.valueAsNumber,
    notice_delay_ms:Number(f.notice_delay_ms.value),
    wake_diagnostics:f.wake_diagnostics.checked,
    quiet_hours:f.night_enabled.checked?{start:f.night_start.value,end:f.night_end.value,volume:f.night_volume.valueAsNumber}:null
  };
}

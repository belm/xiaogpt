import {wave} from "./wave.js";
const $=s=>document.querySelector(s);
document.documentElement.dataset.theme=localStorage.getItem("xiaogpt-theme")||"light";
wave();
const form=$("form"), notice=$("#notice"), button=$("form button");
const again=$("#again");
again.onclick=()=>location.reload();
async function auth(data){
  const headers={"X-XiaoGPT":"1","Content-Type":"application/json"};
  const response=await fetch("/api/auth",{headers,method:data?"POST":"GET",body:JSON.stringify(data),cache:"no-store",signal:AbortSignal.timeout(15000)});
  const info=await response.json();
  if(!response.ok)throw new Error(info.error||"登录失败，请重试");
  return info;
}
try{
  const {setup,local,username}=await auth();
  if(username)location.reload();
  else if(setup&&!local){
    $("h1").textContent="等待管理员初始化";
    $("#info").textContent="请先在运行 XiaoGPT 的 Mac 上打开本机后台创建账号，再回到这里登录。";
    again.hidden=false;
  }else{
    $("h1").textContent=setup?"创建管理员":"登录管理后台";
    $("#info").textContent=setup?"仅首次在本机设置。请使用 10 到 128 个字符的密码。":"请使用这台 Mac 上设置的管理员账号登录。";
    if(setup){
      form.elements.password.autocomplete="new-password";
      form.elements.password.minLength=10;
      $("#confirm").hidden=false;
      form.elements.confirm.required=true;
      button.textContent="创建并登录";
    }
    form.hidden=false;
    form.onsubmit=async event=>{
      event.preventDefault();
      if(button.disabled)return;
      const {username,password,confirm}=Object.fromEntries(new FormData(form));
      notice.textContent="";
      if(setup&&password!==confirm){notice.textContent="两次密码不一致";return;}
      button.disabled=true;
      try{
        await auth({username:username.trim(),password,action:setup?"setup":"login"});
        form.reset();
        location.reload();
      }catch(error){notice.textContent=error.message;button.disabled=false;}
    };
  }
}catch{
  $("h1").textContent="服务暂时不可用";
  again.hidden=false;
}

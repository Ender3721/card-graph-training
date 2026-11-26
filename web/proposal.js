export async function showProposal({doc,models,api,modal,field,opt,esc,apply}) {
  const key=doc.key, query="?key="+encodeURIComponent(key);
  let info=await api("teacher"+query), timer=0, promptLoaded=false, busy=false;
  const $=q=>document.querySelector(q);
  modal("模型初标",
    field("初标来源",`<select id="proposal-method" name="method">${opt("api","教师 API · 自动分批")}${models.length?opt("student","使用已训练的小模型"):""}${opt("teacher","导入已有教师 JSON")}</select>`)+
    '<div id="api-fields" class="form-stack"><div id="teacher-status" class="teacher-status" aria-live="polite"></div><div class="actions"><button type="button" class="button primary" id="teacher-run"></button><button type="button" class="button small" id="teacher-reload">刷新配置</button></div></div>'+
    `<div class="form-stack" id="teacher-fields" hidden>${field("教师提示词",'<textarea class="code" readonly rows="3" id="teacher-prompt"></textarea>')}
    ${field("教师回复 JSON",'<textarea class="code" name="response" rows="4" placeholder="粘贴已有的 JSON"></textarea>')}</div>
    <div id="student-fields" hidden>${field("模型",`<select name="model">${models.map(m=>opt(m.id,m.title)).join("")}</select>`)}</div>
    <p class="form-hint">应用初标会替换当前草稿的边界与连线。核对后再保存或确认审阅。</p>`,
    async form=>{
      const mode=form.get("method");let result;
      if(mode==="api") result=await api("teacher/result"+query);
      else{
        let response;
        if(mode==="teacher"){try{response=JSON.parse(form.get("response"));}catch{throw Error("请输入有效的教师回复 JSON");}}
        result=await api("proposal",{key,mode,response,model:form.get("model")});
      }
      apply(result.graph);
    },"应用到当前草稿");
  const dialog=$("#dialog"),method=$("#proposal-method"),status=$("#teacher-status"),start=$("#teacher-run");
  const current=()=>dialog.open&&method.isConnected;
  function draw(){
    if(!current())return;
    const mode=method.value,apiMode=mode==="api",running=info.status==="running",done=info.status==="done";
    $("#api-fields").hidden=!apiMode;$("#student-fields").hidden=mode!=="student";$("#teacher-fields").hidden=mode!=="teacher";
    $("#modal-submit").hidden=apiMode&&!done;$("#modal-cancel").textContent=running?"关闭":"取消";
    $("#teacher-reload").hidden=running||info.configured;
    start.hidden=!info.configured;start.disabled=busy||running;
    start.textContent=done?"重新初标":running?"初标进行中":info.status==="idle"?"开始 API 初标":"继续初标";
    start.classList.toggle("primary",!done);
    const details=[];
    if(info.status!=="idle"){
      const name={running:"正在分批初标",failed:"本批未完成",interrupted:"初标已中断",done:"初标完成"}[info.status];
      details.push(`<strong>${esc(name)}</strong><progress max="${info.total}" value="${info.completed}" aria-label="已定稿的单元"></progress>
        <span class="meta">完整卡片覆盖 ${info.completed} / ${info.total} 个单元 · ${info.cards} 张卡 · 已处理 ${info.batches} 批</span>`);
      if(info.current_range.length) details.push(`<span class="meta">本批 U${info.current_range[0]}–U${info.current_range[1]}</span>`);
      if(running&&info.retries)details.push(`<span class="meta">${esc(info.retry_note)}。正在重试本批（${info.retries}/2），本批上限 ${info.job_limit} 个单元。</span>`);
      if(info.error)details.push(`<p class="error-text">${esc(info.error)}</p>`);
    }
    if(!info.configured)details.push(`<p>${esc(info.config_error||"请填写 private/teacher_api.py")}</p><span class="meta">保存配置后点击“刷新配置”。</span>`);
    else details.push(`<span class="meta">${esc(running?info.job_model:info.model)} · 每批最多 ${running?info.job_limit:info.limit} 个原文单元，未闭合的尾卡在下一批续标。</span>`);
    status.innerHTML=details.join("");
  }
  async function poll(){
    clearTimeout(timer);if(!current())return;
    try{info=await api("teacher"+query);draw();}
    catch(e){if(current())$("#modal-error").textContent=e.message;}
    if(current()&&info.status==="running")timer=setTimeout(poll,1100);
  }
  start.onclick=async()=>{
    if(busy)return;busy=true;draw();$("#modal-error").textContent="";
    try{info=await api("teacher/start",{key,restart:info.status==="done"});}
    catch(e){if(current())$("#modal-error").textContent=e.message;}
    finally{busy=false;draw();if(current()&&info.status==="running")timer=setTimeout(poll,600);}
  };
  $("#teacher-reload").onclick=poll;
  method.onchange=async()=>{
    draw();
    if(method.value!=="teacher"||promptLoaded)return;
    try{const p=await api("proposal",{key,mode:"prompt"});if(current()){$("#teacher-prompt").value=p.prompt;promptLoaded=true;}}
    catch(e){if(current())$("#modal-error").textContent=e.message;}
  };
  dialog.addEventListener("close",()=>clearTimeout(timer),{once:true});
  draw();if(info.status==="running")timer=setTimeout(poll,700);
}

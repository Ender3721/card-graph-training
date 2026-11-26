export function experiments(ui) {
  const {$,esc,icon,button,field,opt,page,section,modal,toast,api,refresh,state,act,main,go,splitName,fail}=ui;
  let timer=0, generation=0, selected="", result=null, comparison=null, taskID="", readerID="", ratingTab="task";
  const config={dataset:"example",backend:"linear",epochs:8,budget:210,split:"test"};
  const modelNames={linear:"Linear · 线性学生",tiny:"Tiny · 小型 Transformer"};
  const modeName=m=>m==="graph"?"沿图补查":"直接检索";
  const origin=d=>d==="private"?"我的语料":"合成示例";
  const tri=(name,value)=>`<select name="${name}">${opt("","待评",value==null)}${opt("true","通过",value===true)}${opt("false","未通过",value===false)}</select>`;
  const bool=v=>v===""?null:v==="true";
  const rate=m=>m.rate==null?"待评":Math.round(m.rate*100)+"%";
  const startable=()=>state.summary.docs.filter(d=>d.dataset===config.dataset&&d.trainable&&d.split==="train").length;
  function stop(){clearTimeout(timer);generation++;}
  async function poll(){
    try{await refresh();if(state.view!=="train")return;historyRows();updateTrainState();}
    catch(err){if(state.view==="train")fail(err);}
    if(state.view==="train"&&state.summary.jobs.some(j=>["queued","running"].includes(j.status)))timer=setTimeout(poll,1100);
  }
  function updateTrainState(){
    const node=$("#train-state");if(!node)return;
    const n=startable(),busy=state.summary.jobs.some(j=>["queued","running"].includes(j.status));
    node.textContent=origin(config.dataset)+"中有 "+n+" 份已审训练材料。开发集和测试集用于评估。";
    const b=$("#start-run");b.disabled=busy||!n;b.textContent=busy?"训练运行中":"开始训练";
  }
  function train(){
    main.innerHTML=page("模型训练","使用已审阅的卡片和有向关系，从随机初始化训练学生模型。",button("definitions","评估任务与迁移题","book"))+
    `<div class="train-grid"><section class="panel">${section("训练配置","cpu")}<form id="training-form" class="section-body form-stack">
    <div class="form-grid">${field("语料来源",`<select name="dataset">${opt("example","合成示例",config.dataset==="example")}${opt("private","我的语料",config.dataset==="private")}</select>`)}
    ${field("学生模型",`<select name="backend">${Object.entries(modelNames).map(([v,s])=>opt(v,s,v===config.backend)).join("")}</select>`)}</div>
    <div class="form-grid">${field("训练轮数",`<input name="epochs" type="number" required min="1" max="100" value="${config.epochs}">`)}
    ${field("评估划分",`<select name="split">${opt("none","仅训练",config.split==="none")}${opt("dev","开发集",config.split==="dev")}${opt("test","测试集",config.split==="test")}</select>`)}</div>
    ${field("每题检索上下文预算（token）",`<input name="budget" type="number" required min="32" max="32768" value="${config.budget}">`)}
    <p class="form-hint" id="train-state"></p><div><button id="start-run" class="button primary" type="submit">开始训练</button></div></form></section>
    <section class="panel">${section("运行记录","clock")}<div class="section-body" id="job-list"></div></section></div>`;
    const form=$("#training-form");
    form.oninput=e=>{const f=e.target;if(!f.name)return;config[f.name]=["epochs","budget"].includes(f.name)?Number(f.value):f.value;
      if(f.name==="dataset"){config.split=f.value==="private"?"none":"test";form.elements.split.value=config.split;}updateTrainState();};
    form.onsubmit=async e=>{e.preventDefault();const b=$("#start-run");b.disabled=true;
      try{const job=await api("train",config);await refresh();if(state.view!=="train")return;historyRows();updateTrainState();toast("已开始 "+job.backend+" 训练");clearTimeout(timer);timer=setTimeout(poll,550);}
      catch(err){fail(err);if(state.view==="train")updateTrainState();}};
    historyRows();updateTrainState();if(state.summary.jobs.some(j=>["queued","running"].includes(j.status)))timer=setTimeout(poll,800);
  }
  function historyRows(){
    const target=$("#job-list");if(!target)return;
    const jobs=state.summary.jobs;
    target.innerHTML=jobs.map(j=>{const done=j.status==="done",busy=["queued","running"].includes(j.status);
      return `<div class="job-row"><div class="row-between"><strong>${esc(modelNames[j.backend]||j.backend)}</strong><span class="status-chip ${busy?"busy":done?"":"error"}">${esc(j.stage)}</span></div><p class="meta">${esc(j.created)} · ${origin(j.dataset)} · ${j.train_documents} 份训练材料 · ${j.epochs} 轮</p>
      ${lossChart(j)}${j.error?`<p class="error-text preserve">${esc(j.error)}</p>`:""}<div class="actions">${j.has_model?`<a class="button small" href="/api/download?id=${encodeURIComponent(j.id)}" download>${icon("download")}下载模型</a>`:""}
      ${state.summary.evaluations.some(e=>e.id===j.id+"-graph")?button("open-evaluation","查看评估","chart","small",`data-id="${esc(j.id)}-graph"`):""}</div></div>`;}).join("")||
      '<p class="empty-small">还没有从网页发起的训练。选择语料和模型后即可开始。</p>';
  }
  function lossChart(job){
    const values=job.losses;if(!values?.length)return "";
    const max=Math.max(...values,0.000001)*1.06, width=300, height=55;
    const points=values.map((loss,i)=>[4+(width-8)*i/Math.max(1,job.epochs-1),height-4-(height-8)*loss/max]);
    const last=points[points.length-1],end=values.length;
    return `<figure class="loss-chart"><figcaption><span>每轮边界损失</span><b>${values[end-1].toFixed(4)}</b></figcaption>
      <svg viewBox="0 0 ${width} ${height}" preserveAspectRatio="none" role="img" aria-label="第 ${end} 轮边界损失 ${values[end-1].toFixed(4)}"><line x1="0" y1="51" x2="300" y2="51"/>
      <polyline points="${points.map(p=>p.join(",")).join(" ")}"/><circle cx="${last[0]}" cy="${last[1]}" r="2.8"/></svg>
      <div class="loss-axis"><span>第 1 轮</span><span>第 ${job.epochs} 轮</span></div></figure>`;
  }
  act.definitions=async()=>{
    const dataset=config.dataset,defs=await api("definitions?dataset="+dataset),ro=dataset==="example";
    modal(ro?"示例评估任务与迁移题":"编辑我的评估任务与迁移题",
      '<p class="form-hint">任务的 evidence_sets 填一组或多组可独立完成任务的原文证据。锚点格式是「材料名称#单元编号」。迁移题用于检验读者能否把知识用到新情境。</p>'+
      field("任务数组",`<textarea class="code" rows="8" name="tasks" ${ro?"readonly":""} placeholder='[{"id":"q1","split":"dev","question":"…","evidence_sets":[["材料名称#1"]]}]'>${esc(JSON.stringify(defs.tasks,null,2))}</textarea>`)+
      field("迁移题数组",`<textarea class="code" rows="5" name="probes" ${ro?"readonly":""} placeholder='[{"anchor":"材料名称#1","question":"…"}]'>${esc(JSON.stringify(defs.probes,null,2))}</textarea>`),
      ro?null:async f=>{let tasks,probes;try{tasks=JSON.parse(f.get("tasks"));probes=JSON.parse(f.get("probes"));}catch{throw Error("任务和迁移题都需要有效的 JSON 数组");}
        await api("definitions",{tasks,probes,revision:defs.revision});toast("评估题目已保存");},"保存题目");
  };
  act["open-evaluation"]=async b=>{selected=b.dataset.id;await go("evaluate");};
  async function evaluate(){
    const ticket=++generation,options=state.summary.evaluations;
    if(!options.length){
      main.innerHTML=page("评估结果","对照直接检索与沿图补查，记录任务完成情况和读者反馈。")+
        `<div class="panel empty"><p>还没有评估结果。训练时选择开发集或测试集即可生成两组结果。</p><div class="spaced">${button("go-train","进入模型训练","cpu")}</div></div>`;return;
    }
    if(!options.some(e=>e.id===selected))selected=options.find(e=>e.mode==="graph")?.id||options[0].id;
    const key=selected,paired=key.replace(/-(graph|flat)$/,key.endsWith("-graph")?"-flat":"-graph");
    const get=id=>api("evaluation?id="+encodeURIComponent(id));
    const [view,peer]=await Promise.all([get(key),options.some(e=>e.id===paired)?get(paired):null]);
    if(ticket!==generation||state.view!=="evaluate")return;
    result=view;comparison=peer;drawEvaluation();
  }
  act["go-train"]=()=>go("train");
  function compareBar(title,extract,format){
    const pair=result.mode==="graph"?[comparison,result]:[result,comparison];
    const values=pair.map(v=>extract(v.metrics));const max=Math.max(1,...values);
    return `<div class="compare-item"><strong>${title}</strong>${pair.map((v,i)=>`<div class="compare-line"><span>${modeName(v.mode)}</span><span class="track"><i class="${v.mode}" style="width:${100*values[i]/max}%"></i></span><b>${format(v.metrics)}</b></div>`).join("")}</div>`;
  }
  function drawEvaluation(){
    const m=result.metrics,x=result.experiment,options=state.summary.evaluations,metric=(title,value,text)=>
      `<div class="metric-card"><div class="metric-label">${title}</div><b>${esc(value)}</b><div class="muted">${esc(text)}</div></div>`;
    if(!(taskID in result.tasks))taskID=Object.keys(result.tasks)[0];
    if(!(readerID in result.cards))readerID=Object.keys(result.cards)[0];
    const model=selected.slice(0,selected.lastIndexOf("-")),versions=options.filter(o=>o.mode==="graph"||!options.some(a=>a.id===o.id.replace(/-flat$/,"-graph")));
    main.innerHTML=page("评估结果","对照检索路径，并分别记录任务完成、可读性和可学性。")+
      `<div class="document-bar"><div class="experiment-picker">${field("评估运行",`<select id="eval-picker">${versions.map(o=>opt(o.id,o.title,model===o.id.slice(0,o.id.lastIndexOf("-")))).join("")}</select>`)}</div><div class="tabs">${options.filter(o=>o.id.slice(0,o.id.lastIndexOf("-"))===model).map(o=>`<button data-act="switch-eval" data-id="${esc(o.id)}" class="${o.id===selected?"picked":""}">${modeName(o.mode)}</button>`).join("")}</div></div>
      <div class="metric-grid">${metric("有证据的任务完成",rate(m.grounded_task_completion),m.grounded_task_completion.assessed+" / "+m.tasks+" 项已评")}
      ${metric("卡片可读性",rate(m.readability),m.readability.assessed+" / "+m.cards+" 张已评")}
      ${metric("知识可迁移性",rate(m.learnability),m.learnability.assessed+" / "+m.cards+" 张已评")}
      ${metric("检索上下文 token",m.context_tokens,m.tasks+" 项任务合计 · "+m.tokenizer)}</div>
      ${comparison?`<section class="panel spaced">${section("同一模型的检索对照","chart",`<span class="meta">${esc(splitName[x.split])} · 每题预算 ${x.context_budget} token</span>`)}<div class="compare-grid">${compareBar("必要证据覆盖",m=>m.retrieval_evidence.rate||0,m=>m.retrieval_evidence.assessed?m.retrieval_evidence.passed+"/"+m.retrieval_evidence.assessed:"无可答任务")}${compareBar("检索上下文 token",m=>m.context_tokens,m=>m.context_tokens)}</div></section>`:""}
      <div class="eval-grid spaced"><section class="panel">${section("检索轨迹","graph")}<div class="section-body form-stack" id="trace-panel"></div></section>
      <section class="panel">${section("人工评审","read",`<div class="tabs"><button data-act="rating-tab" data-tab="task" class="${ratingTab==="task"?"picked":""}">任务</button><button data-act="rating-tab" data-tab="reader" class="${ratingTab==="reader"?"picked":""}">阅读</button></div>`)}<div class="section-body form-stack" id="rating-panel"></div></section></div>
      <p class="tooltip-note">每个成功任务的实测输入输出 token 均值 · ${m.observed_tokens_per_success==null?"待完整用量与任务评审":esc(m.observed_tokens_per_success)}</p>`;
    $("#eval-picker").onchange=async e=>{selected=e.target.value;try{await evaluate();}catch(err){fail(err);}};
    drawTrace();drawRatings();
  }
  act["switch-eval"]=async b=>{selected=b.dataset.id;await evaluate();};
  act["rating-tab"]=b=>{ratingTab=b.dataset.tab;drawEvaluation();};
  function drawTrace(){
    const x=result.experiment,t=x.tasks[taskID];if(!t)return;
    $("#trace-panel").innerHTML=field("选择检索任务",`<select id="task-picker">${Object.entries(result.tasks).map(([k,v])=>opt(k,v.question,k===taskID)).join("")}</select>`)+
      `<div class="row-between"><span class="meta">${t.trace.length} 张卡 · ${t.tokens} token · 最多 ${x.hops} 跳</span><span class="pill">${t.sufficient_evidence==null?"资料不足题":t.sufficient_evidence?"已覆盖必要证据":"证据未覆盖"}</span></div>
      <div>${t.trace.map((s,i)=>`<div class="trace-row"><span class="trace-num">${i+1}</span><div><div class="row-between"><b class="mono">${esc(s.card)}</b><span class="tag">${s.via?"沿图补查":"直接检索"}</span></div><p>${esc(x.cards[s.card].text)}</p>${s.via?`<div class="meta">${esc(s.via)}</div>`:""}</div></div>`).join("")||'<p class="empty-small">本题没有检索到预算内的卡片。</p>'}</div>`;
    $("#task-picker").onchange=e=>{taskID=e.target.value;drawTrace();drawRatings();};
  }
  function drawRatings(){
    const target=$("#rating-panel");
    if(ratingTab==="reader"){
      const r=result.cards[readerID];
      target.innerHTML=field("选择卡片",`<select id="reader-picker">${Object.keys(result.cards).map(k=>opt(k,k,k===readerID)).join("")}</select>`)+
        `<blockquote class="quote">${esc(r.text)}</blockquote><p class="meta">可读性 · ${r.readable==null?"待评":r.readable?"通过":"未通过"}　可学性 · ${r.learnable==null?"待评":r.learnable?"通过":"未通过"}</p>${button("rate-reader","填写阅读评审","edit") }`;
      $("#reader-picker").onchange=e=>{readerID=e.target.value;drawRatings();};
    }else{
      const r=result.tasks[taskID];target.innerHTML=`<strong>${esc(r.question)}</strong><p class="quote">${esc(r.answer||"等待实际作答")}</p><p class="meta">任务判定 · ${r.completed==null?"待评":r.completed?"完成":"未完成"}　评审人 · ${esc(r.assessor||"待填写")}</p>${button("rate-task","填写任务评审","edit")}`;
    }
  }
  async function saveRating(group,item,values){
    result=await api("rate",{id:selected,group,item,revision:result[group+"_revisions"][item],values});drawEvaluation();toast("评审已保存，指标已更新");
  }
  const textInput=(name,value,rows=0)=>rows?`<textarea rows="${rows}" name="${name}">${esc(value)}</textarea>`:`<input name="${name}" value="${esc(value)}">`;
  act["rate-reader"]=()=>{
    const r=result.cards[readerID],fixed=result.experiment.cards[readerID].probes.length>0;
    modal("填写阅读评审",`<div class="quote">${esc(r.text)}</div>`+field("读者姓名",textInput("reader",r.reader))+
      field("用自己的话复述卡片",textInput("retelling",r.retelling,2))+field("可读性",tri("readable",r.readable))+
      field("迁移问题",`<textarea rows="2" name="transfer_question" ${fixed?"readonly":""}>${esc(r.transfer_question)}</textarea>`)+
      field("读者对新情境的实际回答",textInput("transfer_answer",r.transfer_answer,2))+field("可学性",tri("learnable",r.learnable))+
      field("卡片拆合建议（可选）",textInput("boundary_edit",r.boundary_edit,2)),
      f=>{
        const values={...Object.fromEntries(f),readable:bool(f.get("readable")),learnable:bool(f.get("learnable"))};
        if(values.readable!==null&&(!values.reader.trim()||!values.retelling.trim()))throw Error("评定可读性前，请填写读者姓名和实际复述。");
        if(values.learnable!==null&&(!values.reader.trim()||!values.transfer_question.trim()||!values.transfer_answer.trim()))throw Error("评定可学性前，请填写读者、迁移问题和实际回答。");
        return saveRating("cards",readerID,values);
      },"保存评审");
  };
  act["rate-task"]=()=>{
    const r=result.tasks[taskID],visible=result.experiment.tasks[taskID].trace.map(t=>t.card);
    modal("填写任务评审",`<strong>${esc(r.question)}</strong><details><summary>查看本题检索上下文</summary><p class="quote">${esc(r.context)}</p></details>`+
      field("实际回答",textInput("answer",r.answer,3))+field("引用的卡片",`<select name="citations" multiple size="${Math.min(5,Math.max(2,visible.length))}">${visible.map(c=>opt(c,c,r.citations.includes(c))).join("")}</select><span class="field-hint">按住 Ctrl 或 ⌘ 可以多选。</span>`)+
      field("作答方式",`<select name="abstained">${opt("","待填写",r.abstained==null)}${opt("false","已依据材料作答",r.abstained===false)}${opt("true","已说明材料不足",r.abstained===true)}</select>`)+
      `<div class="form-grid">${field("评审人",textInput("assessor",r.assessor))}${field("任务完成判定",tri("completed",r.completed))}</div>`,
      f=>{
        const values={...Object.fromEntries(f),citations:f.getAll("citations"),abstained:bool(f.get("abstained")),completed:bool(f.get("completed"))};
        if(values.completed!==null&&(!values.answer.trim()||!values.assessor.trim()||values.abstained===null))throw Error("判定任务完成情况前，请填写实际回答、作答方式和评审人。");
        return saveRating("tasks",taskID,values);
      },"保存评审");
  };
  return {train,evaluate,stop};
}

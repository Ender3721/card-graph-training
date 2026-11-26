import {cardText, mountGraph, range, color} from "./graph.js";
import {experiments} from "./experiments.js";
import {boundaryEditor, mergeAt, moveCut, splitAt} from "./boundaries.js";
import {showProposal} from "./proposal.js";

const paths={
  graph:'<rect x="2.5" y="9" width="6" height="6" rx="1.4"/><rect x="16" y="3" width="5.5" height="5.5" rx="1.1"/><rect x="16" y="15.5" width="5.5" height="5.5" rx="1.1"/><path d="M8.5 12h3.3l2.2-6h2m-4.2 6 2.2 6h2"/>',
  library:'<path d="M3.5 4.5h4v15h-4zm6.5 0h4v15h-4zm6.1 1.2 3.2-.8 3.3 13.9-3.2.8z"/>',
  cpu:'<rect x="5" y="5" width="14" height="14" rx="2"/><rect x="9" y="9" width="6" height="6" rx="1"/><path d="M9 2v3m6-3v3M9 19v3m6-3v3M2 9h3m-3 6h3m14-6h3m-3 6h3"/>',
  chart:'<path d="M3 3v17h18M7 16v-4m5 4V7m5 9v-6"/>', server:'<rect x="3" y="4" width="18" height="6" rx="1.6"/><rect x="3" y="14" width="18" height="6" rx="1.6"/><path d="M6 7h1m-1 10h1"/>',
  layers:'<path d="M12 3 2.5 8 12 13l9.5-5zM3 12l9 5 9-5M3 16l9 5 9-5"/>',
  file:'<path d="M6 2.5h8l4.5 4.8v14H6zM14 3v5h4m-9 5h6m-6 4h5"/>', plus:'<path d="M12 5v14M5 12h14"/>', minus:'<path d="M5 12h14"/>',
  fit:'<path d="M8 3H3v5m13-5h5v5M3 16v5h5m8 0h5v-5"/>', close:'<path d="m6 6 12 12m0-12L6 18"/>',
  link:'<path d="m10 14 4-4M8 16l-1 1a3.5 3.5 0 0 1-5-5l4-4a3.5 3.5 0 0 1 5 0m2 8a3.5 3.5 0 0 0 5 0l4-4a3.5 3.5 0 0 0-5-5l-1 1"/>',
  check:'<path d="m4 12 5 5L20 6"/>', save:'<path d="M4 3h13l3 3v15H4zM8 3v6h8V3M8 21v-7h8v7"/>',
  read:'<path d="M3 5q5-2 9 1 4-3 9-1v14q-5-2-9 1-4-3-9-1zM12 6v14"/>',
  split:'<path d="M4 12h6c3 0 3-5 6-5h4m-4-3 4 3-4 3m-6 2c3 0 3 5 6 5h4m-4-3 4 3-4 3"/>',
  merge:'<path d="M3 6h3c4 0 4 6 8 6h6M3 18h3c4 0 4-6 8-6m2-4 4 4-4 4"/>', arrow:'<path d="M3 12h17m-6-6 6 6-6 6"/>',
  edit:'<path d="m4 16 11-11 4 4L8 20l-5 1zM13 7l4 4"/>',
  upload:'<path d="M12 16V3m-5 5 5-5 5 5M4 15v5h16v-5"/>',
  wand:'<path d="m4 20 11-11 3 3L7 23zM15 3v3m4-2-2 2m4 2h-3M6 4v4M4 6h4"/>',
  play:'<path d="m7 4 13 8-13 8z"/>', book:'<path d="M6 3h13v18H6a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2zm0 14h13"/>',
  download:'<path d="M12 3v12m-5-5 5 5 5-5M4 16v5h16v-5"/>', clock:'<circle cx="12" cy="12" r="9"/><path d="M12 6v6l4 2"/>',
  swap:'<path d="M3 7h17m-4-4 4 4-4 4M21 17H4m4-4-4 4 4 4"/>',
};
const $=q=>document.querySelector(q);
const esc=v=>String(v??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const icon=id=>`<svg class="icon" viewBox="0 0 24 24" aria-hidden="true">${paths[id]||""}</svg>`;
document.querySelectorAll("[data-icon]").forEach(el=>el.innerHTML=icon(el.dataset.icon));
const button=(action,label,ico="",cls="",extra="")=>`<button type="button" class="button ${cls}" data-act="${action}" ${extra}>${ico?icon(ico):""}${esc(label)}</button>`;
const field=(label,control)=>`<label class="field"><span>${esc(label)}</span>${control}</label>`;
const opt=(v,label,selected=false)=>`<option value="${esc(v)}"${selected?" selected":""}>${esc(label)}</option>`;
const section=(title,ic,other="")=>`<div class="panel-head"><div class="section-title">${icon(ic)}<h2>${esc(title)}</h2></div>${other}</div>`;
const page=(title,desc,actions="")=>`<div class="page-head"><div><h1>${esc(title)}</h1><p>${esc(desc)}</p></div><div class="page-actions">${actions}</div></div>`;
const names={graph:"卡片图谱",library:"语料库",train:"模型训练",evaluate:"评估结果"};
const splitName={train:"训练集",dev:"开发集",test:"测试集"};
const state={view:"graph",summary:null,doc:null,node:null,dirty:false,graph:null,library:"all",search:"",inspector:"units"};
const act={};
const main=$("#main"),dialog=$("#dialog");
let submit=null,toastTimer=0,documentRequest=0;
let editor=null,editorHost=null,editorDoc=null,boundaryHistory=[];
function toast(message){$("#toast").textContent=message;clearTimeout(toastTimer);toastTimer=setTimeout(()=>$("#toast").textContent="",4200);}
async function api(path,body){
  const response=await fetch("/api/"+path,body===undefined?{}:{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)});
  const payload=await response.json();if(!response.ok)throw Error(payload.error||"请求失败");return payload;
}
function modal(title,markup,callback,label="确认"){
  $("#modal-title").textContent=title;$("#modal-body").innerHTML=`<div class="form-stack">${markup}</div>`;
  $("#modal-error").textContent="";$("#modal-submit").textContent=label;$("#modal-submit").hidden=!callback;
  $("#modal-submit").disabled=false;$("#modal-cancel").textContent=callback?"取消":"关闭";submit=callback;
  if(!dialog.open)dialog.showModal();
}
act["close-modal"]=()=>dialog.close();
dialog.addEventListener("click",e=>{if(e.target===dialog){const r=dialog.getBoundingClientRect();if(e.clientX<r.left||e.clientX>r.right||e.clientY<r.top||e.clientY>r.bottom)dialog.close();}});
$("#dialog-form").addEventListener("submit",async e=>{
  e.preventDefault();if(!submit||$("#modal-submit").disabled)return;
  const callback=submit;
  $("#modal-submit").disabled=true;$("#modal-error").textContent="";
  try{await callback(new FormData(e.target));if(submit===callback)dialog.close();}
  catch(err){if(dialog.open&&submit===callback)$("#modal-error").textContent=err.message;else toast(err.message);}
  finally{if(submit===callback)$("#modal-submit").disabled=false;}
});
function fail(error){if(dialog.open)$("#modal-error").textContent=error.message;else toast(error.message);}
document.addEventListener("click",async e=>{
  const b=e.target.closest("[data-act],[data-view]");if(!b||b.disabled)return;
  try{if(b.dataset.view) await go(b.dataset.view);else await act[b.dataset.act]?.(b);}
  catch(err){fail(err);}
});
async function refresh(){state.summary=await api("workspace");}
function canReplace(){return !state.dirty||window.confirm("当前图谱有未保存的修改。放弃这些修改并打开其他材料？");}
window.addEventListener("beforeunload",e=>{if(state.dirty){e.preventDefault();e.returnValue="";}});
function accept(doc){
  boundaryHistory=[];
  state.doc=doc;state.node=doc.graph.nodes[0].id;state.dirty=false;
  try{sessionStorage.setItem("cardgraph-document",doc.key);}catch{}
}
async function openDoc(key){
  if(key!==state.doc?.key){
    if(!canReplace())return;
    const request=++documentRequest,doc=await api("document?key="+encodeURIComponent(key));
    if(request!==documentRequest)return;accept(doc);
  }
  if(dialog.open)dialog.close();await go("graph");
}
const node=()=>state.doc.graph.nodes.find(n=>n.id===state.node);
const nodeName=id=>{const i=state.doc.graph.nodes.findIndex(n=>n.id===id);return "卡片 "+String(i+1).padStart(2,"0");};
const nodeOpts=selected=>state.doc.graph.nodes.map(n=>opt(n.id,nodeName(n.id)+" · "+range(n.start,n.end),n.id===selected)).join("");
function selectNode(id,scroll=false){
  state.node=id;state.graph?.select(id);renderSource();
  if(scroll){
    const box=$("#source-scroll"),row=box?.querySelector(".on");
    if(row){const offset=row.getBoundingClientRect().top-box.getBoundingClientRect().top;
      if(offset<0||offset+row.offsetHeight>box.clientHeight)box.scrollTop+=offset;}
  }
}
function releaseEditor(){editor?.destroy();editor=null;editorHost=null;editorDoc=null;}
function renderSource(){
  const d=state.doc,n=node(),scroll=$("#source-scroll");if(!scroll||!n)return;
  const old=scroll.scrollTop;
  const reading=state.inspector==="card";
  document.querySelectorAll("[data-act=inspect]").forEach(b=>{
    const on=b.dataset.mode===state.inspector;
    b.setAttribute("aria-pressed",String(on));b.classList.toggle("picked",on);
  });
  if(reading){
    releaseEditor();
    scroll.innerHTML=`<article class="card-reading"><div class="section-title">${icon("book")}<h3>${esc(nodeName(n.id))}</h3></div><p>${esc(cardText(d,n))}</p></article>`;
  }else{
    if(editorHost!==scroll||editorDoc!==d){
      releaseEditor();editorHost=scroll;editorDoc=d;editor=boundaryEditor(scroll,d,esc,applyBoundary,undoBoundary);
    }
    editor.update(n);
  }
  $("#cut-guide").hidden=reading;
  scroll.scrollTop=old;$("#current-span").textContent=nodeName(n.id)+" · "+range(n.start,n.end);
  $("#boundary-tools").innerHTML=button("undo-boundary","撤销调整","","quiet",boundaryHistory.length?"":"disabled")+
    button("split","按编号拆分","split","quiet","id=split-card "+(n.start===n.end?"disabled":""))+
    button("merge","合并","merge","quiet","id=merge-card "+(d.graph.nodes.length<2?"disabled":""));
}
act.unit=b=>{const i=Number(b.dataset.unit),n=state.doc.graph.nodes.find(n=>n.start<=i&&n.end>=i);selectNode(n.id);$("#source-scroll").querySelector('[data-unit="'+i+'"]')?.focus({preventScroll:true});};
act.inspect=b=>{state.inspector=b.dataset.mode;renderSource();$("#source-scroll").scrollTop=0;};
const graphChange=()=>{boundaryHistory=[];state.dirty=true;renderGraphPage(true);};
function applyBoundary(kind,cut,target){
  const graph=state.doc.graph;
  const before={graph:structuredClone(graph),node:state.node,dirty:state.dirty,cut};
  const selected=kind==="insert"?splitAt(graph,cut):kind==="delete"?mergeAt(graph,cut):moveCut(graph,cut,target);
  if(!selected)return;
  boundaryHistory.push(before);if(boundaryHistory.length>20)boundaryHistory.shift();
  state.node=selected;state.dirty=true;renderGraphPage(true);editor?.focus(kind==="move"?target:cut);
}
function undoBoundary(){
  const before=boundaryHistory.pop();if(!before)return;
  state.doc.graph=before.graph;state.node=before.node;state.dirty=before.dirty;
  renderGraphPage(true);editor?.focus(before.cut);
}
act["undo-boundary"]=undoBoundary;
function renderGraphPage(preserve=false){
  const oldScroll=preserve?$("#source-scroll"):null,top=oldScroll?.scrollTop||0;
  const oldGraph=preserve?$("#graph-board"):null,graphY=oldGraph?.scrollTop||0,graphX=oldGraph?.scrollLeft||0;
  if(!preserve)releaseEditor();
  state.graph?.destroy();state.graph=null;
  const d=state.doc;if(!d){main.innerHTML=page("卡片图谱","导入一份材料，标出卡片和有向关系。",button("import","导入材料","plus","primary"));return;}
  const status=state.dirty?"有未保存修改":d.review.status==="approved"?"已审阅":"待审阅";
  const stat=(v,label)=>`<div class="stat"><b>${String(v).padStart(2,"0")}</b><span>${label}</span></div>`;
  const zoom=`<div class="zoom-tools"><button data-act="zoom-out" aria-label="缩小图谱">${icon("minus")}</button><output id="zoom-value">100%</output><button data-act="zoom-in" aria-label="放大图谱">${icon("plus")}</button><button data-act="zoom-fit" aria-label="还原图谱视图">${icon("fit")}</button></div>`;
  main.innerHTML=page("卡片图谱","对照原文审阅卡片边界，沿有向关系核对证据。",
    button("import","导入材料","upload")+button("save-draft","保存草稿","save","",state.dirty?"":"disabled")+button("approve","确认审阅","check","primary"))+
    `<section class="document-bar" aria-label="当前材料"><div class="doc-ident"><div class="file-tag">${icon("file")}</div><div><div class="doc-name">${esc(d.title)} <span class="pill">${d.dataset==="example"?"合成示例":"我的材料"}</span></div><div class="doc-meta">${splitName[d.source.split]} · ${esc(d.source.family)} · ${status}</div></div>${button("choose-doc","切换","swap","quiet small")}</div><div class="stats">${stat(d.lines.length,"原文单元")}${stat(d.graph.nodes.length,"卡片节点")}${stat(d.graph.edges.length,"有向关系")}</div></section>
    <div class="workspace-grid"><section class="panel">${section("关系画布","graph",zoom)}<div class="graph-board" id="graph-board"></div><div class="graph-foot"><span class="legend"><b></b>选中节点</span><span class="legend"><svg class="wire" viewBox="0 0 24 12" aria-hidden="true"><path d="M1 6h20m-5-4 5 4-5 4"/></svg>关系方向</span></div></section>
    <section class="panel source-panel">${section("原文对照","read",button("proposal","模型初标","wand","small"))}<div class="inspector-switch"><button data-act="inspect" data-mode="units">原文单元</button><button data-act="inspect" data-mode="card">卡面全文</button><span class="panel-note" id="current-span"></span></div><p id="cut-guide" class="cut-guide">点击两行之间插入分隔，拖动分隔调整位置，右键删除。</p><div id="source-scroll" class="source-scroll"></div><div class="source-foot"><div class="actions" id="boundary-tools"></div></div></section></div>
    <section class="panel relation-panel">${section("关系清单","link",button("add-edge","添加关系","plus","small",d.graph.nodes.length<2?"disabled":""))}
    ${d.graph.edges.length?`<div class="table-scroll"><table class="relation-table"><thead><tr><th>起点与终点</th><th>关系</th><th>关系描述</th><th>原文证据</th><th aria-label="操作"></th></tr></thead><tbody>${d.graph.edges.map((e,i)=>`<tr><td><span class="rel-dir">${esc(nodeName(e.from))}${icon("arrow")}${esc(nodeName(e.to))}</span></td><td><span class="type-badge ${color(e.type)}">${esc(e.type)}</span></td><td>${esc(e.description)}</td><td>${e.evidence.map(j=>`<span class="num-tag">U${String(j).padStart(2,"0")}</span>`).join(" ")}</td><td><button type="button" class="icon-button" data-act="edit-edge" data-index="${i}" aria-label="编辑第 ${i+1} 条关系">${icon("edit")}</button></td></tr>`).join("")}</tbody></table></div>`:'<p class="empty-small">尚无连线。拆出两张卡后，可以添加有原文依据的关系。</p>'}</section>`;
  if(oldScroll)$("#source-scroll").replaceWith(oldScroll);
  renderSource();if(oldScroll)oldScroll.scrollTop=top;
  state.graph=mountGraph($("#graph-board"),d,state.node,id=>selectNode(id,true),editEdge,$("#zoom-value"));
  if(oldGraph)$("#graph-board").scrollTo(graphX,graphY);
}
act["zoom-in"]=()=>state.graph.zoom(.25);act["zoom-out"]=()=>state.graph.zoom(-.25);act["zoom-fit"]=()=>state.graph.zoom(0);
act["choose-doc"]=()=>go("library");
act.split=()=>{
  const n=node(),d=state.doc;
  const options=d.lines.slice(n.start,n.end).map((_,i)=>{const u=n.start+i+1;return opt(u,"U"+String(u).padStart(2,"0")+" · "+d.lines[u-1]);}).join("");
  modal("拆分"+nodeName(n.id),field("新卡从哪个原文单元开始",`<select name="cut">${options}</select>`)+
    '<p class="form-hint">原卡保留前半段与现有连线。拆分后可在关系清单中调整端点。</p>',form=>{
    applyBoundary("insert",Number(form.get("cut")));
  },"拆分卡片");
};
act.merge=()=>{
  const n=node(),g=state.doc.graph,i=g.nodes.indexOf(n);
  const neighbors=[g.nodes[i-1],g.nodes[i+1]].filter(Boolean);
  modal("合并相邻卡片",field("与哪张卡合并",`<select name="other">${neighbors.map(x=>opt(x.id,nodeName(x.id)+" · "+range(x.start,x.end))).join("")}</select>`)+
    '<p class="form-hint">与其他卡的连线转接到合并后的卡片。同类连线汇总证据，两张卡之间的内部连线移除。</p>',form=>{
    const other=g.nodes.find(x=>x.id===form.get("other"));applyBoundary("delete",Math.max(n.start,other.start));
  },"合并卡片");
};
function editEdge(index=null){
  const d=state.doc,old=index===null?null:d.graph.edges[index],from=old?.from||state.node,to=old?.to||d.graph.nodes.find(n=>n.id!==from)?.id;
  if(!to)return;
  modal(old?"审阅有向关系":"添加有向关系",
    `<div class="form-grid">${field("起点",`<select name="from">${nodeOpts(from)}</select>`)}${field("终点",`<select name="to">${nodeOpts(to)}</select>`)}</div>`+
    field("关系类型",`<input required maxlength="80" name="type" list="edge-types" value="${esc(old?.type||"")}"><datalist id="edge-types"><option>限定</option><option>排错</option><option>前置条件</option><option>补充</option></datalist>`)+
    field("关系描述",`<textarea required name="description" rows="2" placeholder="写清具体的动作、条件或对象">${esc(old?.description||"")}</textarea>`)+
    field("证据单元编号",`<input required name="evidence" placeholder="例如 2, 3" value="${esc(old?.evidence.join(", ")||"")}">`)+
    `<div class="quote">${d.lines.map((t,i)=>"U"+String(i+1).padStart(2,"0")+"  "+esc(t)).join("\n")}</div>`+
    (old?button("delete-edge","移除这条关系","","danger small",`data-index="${index}"`):""),form=>{
      const v=Object.fromEntries(form),ev=v.evidence.trim().split(/[\s,，、]+/).map(Number);
      if(v.from===v.to)throw Error("请选择不同的起点和终点");
      if(!v.type.trim()||!v.description.trim()||!ev.every(k=>Number.isInteger(k)&&k>=1&&k<=d.lines.length))throw Error("请填写关系和有效的证据编号");
      if(d.graph.edges.some((x,i)=>i!==index&&x.from===v.from&&x.to===v.to&&x.type===v.type.trim()))throw Error("已存在相同方向和类型的关系");
      const edge={from:v.from,to:v.to,type:v.type.trim(),description:v.description.trim(),evidence:[...new Set(ev)]};
      if(old)d.graph.edges[index]=edge;else d.graph.edges.push(edge);graphChange();
    },"应用修改");
}
act["edit-edge"]=b=>editEdge(Number(b.dataset.index));act["add-edge"]=()=>editEdge();
act["delete-edge"]=b=>{state.doc.graph.edges.splice(Number(b.dataset.index),1);dialog.close();graphChange();toast("已从当前草稿移除关系");};
async function save(approve,reviewer=""){
  const d=state.doc,sent=JSON.stringify(d.graph);
  const stored=await api("save",{key:d.key,revision:d.revision,graph:d.graph,approve,reviewer});
  if(state.doc===d){
    if(JSON.stringify(d.graph)===sent){
      const current=state.node;accept(stored);state.node=current;
    }else{
      d.revision=stored.revision;d.review=stored.review;state.dirty=true;boundaryHistory=[];
    }
    if(state.view==="graph")renderGraphPage(true);
  }
  await refresh();toast(state.doc===d&&state.dirty?"已保存上一版，当前还有新修改":approve?"已签入已审语料":"草稿已保存");
}
act["save-draft"]=()=>save(false);
act.approve=()=>modal("确认审阅",field("审阅人",'<input name="reviewer" required autocomplete="name" placeholder="填写实际审阅人">')+
  `<p class="form-hint">${state.doc.dataset==="example"?"本次审阅保存到示例练习语料。":"本次审阅保存到我的语料。"}当前材料属于${splitName[state.doc.source.split]}。</p>`,
  form=>save(true,form.get("reviewer").trim()),"确认并签入语料");
async function readImportFile(file){
  const suffix=file.name.match(/\.[^.]+$/)?.[0].toLowerCase();
  if(suffix===".docx"||suffix===".doc"){
    if(file.size>64*1024*1024)throw Error("单份 Word 文件上限为 64 MiB");
    const response=await fetch("/api/word-preview?format="+suffix,{
      method:"POST",headers:{"Content-Type":"application/octet-stream"},body:file
    });
    const data=await response.json();
    if(!response.ok)throw Error(data.error||"Word 文档读取失败");
    return data;
  }
  if(![".txt",".md",".markdown"].includes(suffix)&&!file.type.startsWith("text/"))throw Error("请选择 Word、TXT 或 Markdown 文件");
  if(file.size>6*1024*1024)throw Error("单份文本文件上限为 6 MiB");
  return {text:await file.text()};
}

act.import=()=>{
  if(!canReplace())return;
  let batch=[],finished=0,images=0,lastDoc=null,selection=0,reading=false;
  const fileTitle=f=>f.name.replace(/\.[^.]+$/,"");
  modal("导入专业材料",field("材料名称",'<input name="title" id="import-title" required maxlength="160" placeholder="例如 设备点检手册">')+
    `<div class="form-grid">${field("来源组",'<input name="family" required maxlength="160" placeholder="同系列资料使用同一名称">')}${field("数据划分",'<select name="split">'+Object.entries(splitName).map(([k,v])=>opt(k,v)).join("")+'</select>')}</div>`+
    field("读取 Word、TXT 或 Markdown 文件（可多选）",'<input id="text-file" type="file" multiple accept=".docx,.doc,.txt,.md,.markdown,application/vnd.openxmlformats-officedocument.wordprocessingml.document,application/msword,text/plain,text/markdown">')+
    '<p class="form-hint" id="batch-info" aria-live="polite" hidden></p>'+
    field("原文",'<textarea id="import-text" required name="text" rows="7" placeholder="粘贴原文，保留段落、标题和操作步骤。"></textarea>'),
    async form=>{
      if(reading)throw Error("请等待文档读取完成");
      if(!batch.length){
        const doc=await api("import",Object.fromEntries(form));accept(doc);await refresh();await go("graph");toast("材料已导入，可以拆分或进行模型初标");return;
      }
      const failed=[],errors=[],total=finished+batch.length;
      const info=$("#batch-info");
      const picker=$("#text-file");
      picker.disabled=true;
      for(const f of batch){
        if(!dialog.open||!info.isConnected)break;
        info.textContent=`正在导入 ${f.name} · 已完成 ${finished} / ${total}`;
        try{
          const parsed=await readImportFile(f);
          if(!dialog.open||!info.isConnected)break;
          lastDoc=await api("import",{title:fileTitle(f),family:form.get("family"),split:form.get("split"),text:parsed.text});
          finished++;images+=parsed.images||0;
        }catch(err){failed.push(f);errors.push(f.name+" · "+err.message);}
      }
      picker.disabled=false;await refresh();batch=failed;
      if(!dialog.open||!info.isConnected){if(state.view==="library")library();toast(`已导入 ${finished} 份材料`);return;}
      if(failed.length){
        info.textContent=`已导入 ${finished} / ${total} 份，重试仅处理失败文件。`;
        throw Error(errors.slice(0,4).join("；"));
      }
      accept(lastDoc);state.library="private";state.search="";await go("library");
      toast(`已导入 ${finished} 份材料`+(images?`，其中 ${images} 处插图的文字需要另做 OCR`:"，点开材料即可审阅"));
    },"导入材料");
  $("#text-file").onchange=async e=>{
    const version=++selection,picker=e.target,info=$("#batch-info"),body=$("#import-text"),title=$("#import-title"),confirm=$("#modal-submit");
    const current=()=>version===selection&&dialog.open&&picker.isConnected;
    try{
      const files=[...picker.files],multi=files.length>1;
      batch=multi?files:[];finished=0;images=0;lastDoc=null;$("#modal-error").textContent="";
      for(const input of [title,body]){input.required=!multi;input.closest(".field").hidden=multi;}
      info.hidden=!files.length;reading=files.length===1;confirm.disabled=reading;body.readOnly=reading;
      if(multi){info.textContent=`将按文件名导入 ${files.length} 份材料，共用上方的来源组和数据划分。`;return;}
      if(!files.length)return;
      const f=files[0];body.value="";title.value=fileTitle(f);info.textContent="正在读取 "+f.name+"…";
      const parsed=await readImportFile(f);
      if(!current())return;
      body.value=parsed.text;info.hidden=parsed.tables===undefined;
      if(!info.hidden)info.textContent=`已提取正文 · ${parsed.tables} 张表`+(parsed.images?` · ${parsed.images} 处插图，图中文字需另做 OCR`:"");
    }catch(err){if(current()){info.hidden=true;fail(err);}}
    finally{if(current()){reading=false;confirm.disabled=false;body.readOnly=false;}}
  };
};
act.proposal=()=>{
  const doc=state.doc;
  return showProposal({doc,models:state.summary.models,api,modal,field,opt,esc,apply:graph=>{
    if(state.doc!==doc)throw Error("材料已切换，请重新打开初标结果");
    doc.graph=graph;state.node=graph.nodes[0].id;graphChange();
  }});
};
async function library(){
  main.innerHTML=page("语料库","按来源组和数据划分管理原材料，打开文档即可审阅卡片。",button("import","导入材料","upload","primary"))+
    `<div class="filter-line"><div class="tabs">${[["all","全部"],["private","我的语料"],["example","合成示例"]].map(([k,v])=>`<button data-act="filter" data-key="${k}" class="${k===state.library?"picked":""}">${v}</button>`).join("")}</div><input id="search" class="search" type="search" aria-label="搜索材料" placeholder="搜索名称或来源组" value="${esc(state.search)}"></div><div id="doc-list" class="collection"></div>`;
  $("#search").oninput=e=>{state.search=e.target.value;drawDocs();};drawDocs();
}
function drawDocs(){
  const filtered=state.summary.docs.filter(d=>(state.library==="all"||d.dataset===state.library)&&(d.title+" "+d.family+" "+d.id).toLowerCase().includes(state.search.toLowerCase()));
  $("#doc-list").innerHTML=filtered.map(d=>`<button class="doc-tile" data-act="open-doc" data-key="${esc(d.key)}"><span class="topline">${icon("file")}<span class="pill">${d.dataset==="example"?"合成示例":"我的材料"}</span></span><strong>${esc(d.title)}</strong><span class="doc-meta">${splitName[d.split]} · ${esc(d.family)} · ${d.status==="draft"?"待审阅":"已审阅"}</span></button>`).join("")||'<p class="empty-small">没有符合条件的材料。</p>';
}
act.filter=b=>{state.library=b.dataset.key;library();};act["open-doc"]=b=>openDoc(b.dataset.key);
const exp=experiments({$,esc,icon,button,field,opt,page,section,modal,toast,api,refresh,state,act,main,go,splitName,fail});
async function go(view){
  if(!names[view])view="graph";if(state.view!==view)window.scrollTo(0,0);state.graph?.destroy();state.graph=null;exp.stop();
  if(view!=="graph")releaseEditor();
  state.view=view;const address=new URL(location.href);address.hash=view;
  if(view==="graph"&&state.doc)address.searchParams.set("doc",state.doc.key);else address.searchParams.delete("doc");
  history.replaceState(null,"",address);$("#crumb").textContent=names[view];
  document.title=names[view]+" · Co-Growth 训练工作台";
  document.querySelectorAll("[data-view]").forEach(b=>{b.classList.toggle("active",b.dataset.view===view);
    if(b.dataset.view===view)b.setAttribute("aria-current","page");else b.removeAttribute("aria-current");});
  if(view==="graph")renderGraphPage();else if(view==="library")await library();else if(view==="train")exp.train();else await exp.evaluate();
}
async function boot(){
  try{await refresh();let previous;try{previous=sessionStorage.getItem("cardgraph-document");}catch{}
    const linked=new URL(location.href).searchParams.get("doc");
    const d=linked?state.summary.docs.find(x=>x.key===linked):
      state.summary.docs.find(x=>x.key===previous)||state.summary.docs.find(x=>x.dataset==="example"&&x.id==="labels")||state.summary.docs[0];
    if(linked&&!d){$("#connection").innerHTML="<b></b>本地已连接";await go("library");toast("链接中的材料已不存在，请在语料库中选择材料");return;}
    if(d)accept(await api("document?key="+encodeURIComponent(d.key)));
    $("#connection").innerHTML="<b></b>本地已连接";await go(location.hash.slice(1));
  }catch(err){$("#connection").innerHTML="<b></b>连接失败";$("#connection").classList.add("off");
    main.innerHTML=`<div class="body-error">${esc(err.message)} ${button("retry","重新连接")}</div>`;}
}
act.retry=boot;window.addEventListener("hashchange",()=>{if(state.summary)go(location.hash.slice(1)).catch(fail);});boot();

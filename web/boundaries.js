const label = number => "U"+String(number).padStart(2,"0");

export function splitAt(graph, cut) {
  const index = graph.nodes.findIndex(n => n.start < cut && cut <= n.end);
  if (index < 0) return null;
  const left = graph.nodes[index], used = new Set(graph.nodes.map(n=>n.id));
  let id = 1;
  while (used.has("n"+id)) id++;
  const right = {id:"n"+id, start:cut, end:left.end};
  left.end = cut-1;
  graph.nodes.splice(index+1, 0, right);
  return right.id;
}

function bounds(graph, cut) {
  const index = graph.nodes.findIndex(n=>n.start===cut);
  if (index<=0) return null;
  return {index, left:graph.nodes[index-1], right:graph.nodes[index]};
}

export function moveCut(graph, cut, target) {
  const pair = bounds(graph,cut);
  if (!pair || target===cut || target<=pair.left.start || target>pair.right.end) return null;
  pair.left.end = target-1;
  pair.right.start = target;
  return pair.right.id;
}

export function mergeAt(graph, cut) {
  const pair = bounds(graph,cut);
  if (!pair) return null;
  const {left,right,index} = pair;
  left.end = right.end;
  graph.nodes.splice(index,1);
  const remapped = new Map();
  for (const edge of graph.edges) {
    const from = edge.from===right.id ? left.id : edge.from;
    const to = edge.to===right.id ? left.id : edge.to;
    if (from===to) continue;
    const key = JSON.stringify([from,to,edge.type]), existing = remapped.get(key);
    if (existing) {
      existing.evidence = [...new Set([...existing.evidence,...edge.evidence])].sort((a,b)=>a-b);
      if (existing.description!==edge.description) existing.description += " "+edge.description;
    } else remapped.set(key,{...edge,from,to});
  }
  graph.edges = [...remapped.values()];
  return left.id;
}

// Attach once per scroll container. Keep the numbered paragraphs in place while editing cuts.
export function boundaryEditor(scroll, doc, esc, edit, undo) {
  const gaps = new Map();
  const fragments = doc.lines.map((line,i)=>{
    const u=i+1, where="在 "+label(u-1)+" 与 "+label(u)+" 之间插入分隔";
    const gap=i?`<button type="button" class="unit-gap" data-cut="${u}" aria-label="${where}" title="${where}"><span class="gap-line"></span><span class="gap-grip" aria-hidden="true"></span></button>`:"";
    return gap+`<button type="button" class="unit" data-act="unit" data-unit="${u}"><code>${label(u)}</code><span>${esc(line)}</span></button>`;
  });
  scroll.innerHTML=fragments.join("");
  const rows=scroll.querySelectorAll(".unit");
  for (const gap of scroll.querySelectorAll(".unit-gap")) gaps.set(Number(gap.dataset.cut),gap);
  let cuts=new Set(), active=null, drag=null, frame=0, ignoreClick=false;
  const cancelEvents=new AbortController(), options={signal:cancelEvents.signal};
  function update(node) {
    const next=new Set(doc.graph.nodes.slice(1).map(n=>n.start));
    const changed=new Set([...cuts,...next]);
    for (const u of changed) {
      if (next.has(u)===cuts.has(u)) continue;
      const gap=gaps.get(u), on=next.has(u);
      const hint=on ? `${label(u-1)} 与 ${label(u)} 的分隔，拖动调整，右键删除` : `在 ${label(u-1)} 与 ${label(u)} 之间插入分隔`;
      gap.classList.toggle("divided",on);
      gap.setAttribute("aria-label",hint);gap.title=hint;
    }
    cuts=next;
    if (!active || node.start!==active[0] || node.end!==active[1]) {
      if (active) for (let u=active[0];u<=active[1];u++) {
        if (u<node.start||u>node.end) rows[u-1].classList.remove("on");
      }
      for (let u=node.start;u<=node.end;u++) {
        if (!active||u<active[0]||u>active[1]) rows[u-1].classList.add("on");
      }
      active=[node.start,node.end];
    }
  }
  function endDrag() {
    if (!drag) return;
    const current=drag;drag=null;
    cancelAnimationFrame(frame);frame=0;
    gaps.get(current.cut)?.classList.remove("drag-origin");
    gaps.get(current.target)?.classList.remove("drop-here");
    scroll.classList.remove("moving-cut");
    if(scroll.hasPointerCapture(current.pointer)) scroll.releasePointerCapture(current.pointer);
    return current;
  }
  function pointAt(x,y) {
    const rect=scroll.getBoundingClientRect();
    const el=document.elementFromPoint(Math.max(rect.left+3,Math.min(rect.right-7,x)),
      Math.max(rect.top+2,Math.min(rect.bottom-2,y)));
    if(!el || !scroll.contains(el)) return;
    const gap=el.closest("[data-cut]"), row=el.closest("[data-unit]");
    let u;
    if(gap) u=Number(gap.dataset.cut);
    else if(row) {
      const box=row.getBoundingClientRect();
      u=Number(row.dataset.unit)+(y>=box.top+box.height/2?1:0);
    } else return;
    u=Math.max(drag.min,Math.min(drag.max,u));
    if(u!==drag.target){
      gaps.get(drag.target)?.classList.remove("drop-here");
      drag.target=u;gaps.get(u)?.classList.add("drop-here");
    }
  }
  function autoScroll(){
    frame=0;
    if(!drag?.moving)return;
    const rect=scroll.getBoundingClientRect(),y=drag.y,margin=42;
    const speed=y<rect.top+margin?-Math.ceil((rect.top+margin-y)/3):
                y>rect.bottom-margin?Math.ceil((y-rect.bottom+margin)/3):0;
    if(!speed)return;
    const old=scroll.scrollTop;
    scroll.scrollTop+=Math.max(-28,Math.min(28,speed));
    pointAt(drag.x,y);
    if(old!==scroll.scrollTop)frame=requestAnimationFrame(autoScroll);
  }
  scroll.addEventListener("pointerdown",event=>{
    const gap=event.target.closest(".unit-gap.divided");
    if(!gap||event.button!==0||!event.isPrimary)return;
    const cut=Number(gap.dataset.cut),pair=bounds(doc.graph,cut);
    if(!pair)return;
    drag={pointer:event.pointerId,cut,target:cut,min:pair.left.start+1,max:pair.right.end,
          startY:event.clientY,x:event.clientX,y:event.clientY,moving:false};
    gap.focus({preventScroll:true});
    scroll.setPointerCapture(event.pointerId);
  },options);
  scroll.addEventListener("pointermove",event=>{
    if(!drag||event.pointerId!==drag.pointer)return;
    drag.x=event.clientX;drag.y=event.clientY;
    if(!drag.moving&&Math.abs(drag.y-drag.startY)<3)return;
    drag.moving=true;scroll.classList.add("moving-cut");gaps.get(drag.cut).classList.add("drag-origin");
    pointAt(drag.x,drag.y);if(!frame)frame=requestAnimationFrame(autoScroll);
  },options);
  scroll.addEventListener("pointerup",event=>{
    if(!drag||event.pointerId!==drag.pointer)return;
    if(drag.moving)pointAt(event.clientX,event.clientY);
    const last=endDrag();
    if(last.moving){
      ignoreClick=true;setTimeout(()=>{ignoreClick=false;},0);
      if(last.target!==last.cut)edit("move",last.cut,last.target);
    }
  },options);
  scroll.addEventListener("pointercancel",endDrag,options);
  scroll.addEventListener("lostpointercapture",endDrag,options);
  scroll.addEventListener("click",e=>{
    const gap=e.target.closest(".unit-gap");
    if(gap&&!ignoreClick&&!gap.classList.contains("divided"))edit("insert",Number(gap.dataset.cut));
  },options);
  scroll.addEventListener("contextmenu",e=>{
    const gap=e.target.closest(".unit-gap.divided");
    if(gap){e.preventDefault();endDrag();edit("delete",Number(gap.dataset.cut));}
  },options);
  scroll.addEventListener("keydown",e=>{
    if(e.key==="Escape"){endDrag();return;}
    if((e.ctrlKey||e.metaKey)&&!e.shiftKey&&e.key.toLowerCase()==="z"){e.preventDefault();undo();return;}
    const gap=e.target.closest(".unit-gap.divided");
    if(!gap)return;
    const u=Number(gap.dataset.cut);
    if(["Delete","Backspace","ArrowUp","ArrowDown"].includes(e.key)){
      e.preventDefault();
      if(e.key==="Delete"||e.key==="Backspace") edit("delete",u);
      else edit("move",u,u+(e.key==="ArrowUp"?-1:1));
    }
  },options);
  return {update,focus:u=>gaps.get(u)?.focus({preventScroll:true}),
          destroy:()=>{endDrag();cancelEvents.abort();}};
}

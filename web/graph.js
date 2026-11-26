const svgNS = "http://www.w3.org/2000/svg";
const esc = value => String(value ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const two = n => String(n).padStart(2, "0");
export const range = (a, b) => a === b ? `U${two(a)}` : `U${two(a)}–${two(b)}`;
export const color = type => type === "限定" ? "gold" : type === "排错" ? "purple" : "green";
const tone = {green:"#447d69", purple:"#806b9e", gold:"#a37836"};
const offsets = new WeakMap();

export function cardText(doc, node) {
  const source = doc.source;
  if (!offsets.has(source)) {
    let units = source.units;
    if (/[\uD800-\uDBFF][\uDC00-\uDFFF]/.test(source.text)) {
      // Python counts Unicode code points. JavaScript string indices count UTF-16 units.
      let point = 0, index = 0;
      function advance(target) {
        while (point < target) {
          index += source.text.codePointAt(index) > 0xffff ? 2 : 1;
          point++;
        }
        return index;
      }
      units = source.units.map(u => ({start:advance(u.start), end:advance(u.end)}));
    }
    offsets.set(source, units);
  }
  const units = offsets.get(source);
  return source.text.slice(units[node.start-1].start, units[node.end-1].end);
}

function layout(nodes, edges, mobile) {
  const degree = new Map(nodes.map(n => [n.id, 0]));
  for (const e of edges) degree.set(e.to, degree.get(e.to) + 1);
  const hub = nodes.reduce((a,b) => degree.get(b.id) > degree.get(a.id) ? b : a);
  const others = nodes.filter(n => n !== hub);
  const pos = new Map();
  if (mobile) {
    const width = 354, w = others.length ? 151 : 225, h = 106;
    const rows = Math.ceil(others.length / 2);
    pos.set(hub.id, {x:(width-w)/2, y:16, w, h});
    others.forEach((n,i) => pos.set(n.id, {x:i%2 === 0 ? 8 : width-w-8, y:181+Math.floor(i/2)*160, w, h}));
    return {pos, width, height:rows ? 195+(rows-1)*160+h : 150};
  }
  const width = 622, w = 206, h = 126, step = 158;
  const height = Math.max(238, (others.length-1)*step+h+40);
  pos.set(hub.id, {x:others.length ? 30 : (width-w)/2, y:(height-h)/2, w, h});
  others.forEach((n,i) => pos.set(n.id, {x:width-w-30, y:others.length === 1 ? (height-h)/2 : 20+i*step, w, h}));
  return {pos, width, height};
}

function connector(a,b,mobile,lane) {
  if (mobile && a.y !== b.y) {
    const down = b.y > a.y;
    const offset = (Math.sign(a.x-b.x)*19);
    const x1 = a.x+a.w/2-offset*.45, x2=b.x+b.w/2+offset*.45;
    const y1 = a.y+(down?a.h:0), y2=b.y+(down?0:b.h), ym=(y1+y2)/2+lane;
    return {d:`M${x1} ${y1} C${x1} ${ym}, ${x2} ${ym}, ${x2} ${y2}`, x:(x1+x2)/2, y:ym};
  }
  if (a.x !== b.x) {
    const right=b.x>a.x, x1=a.x+(right?a.w:0), x2=b.x+(right?0:b.w);
    const shift=Math.max(-22,Math.min(22,(a.y-b.y)*.16));
    const y1=a.y+a.h/2-shift, y2=b.y+b.h/2+shift, xm=(x1+x2)/2;
    return {d:`M${x1} ${y1} C${xm+lane} ${y1}, ${xm+lane} ${y2}, ${x2} ${y2}`, x:xm+lane*.75, y:(y1+y2)/2};
  }
  const x=a.x+a.w, xr=x+20+Math.abs(lane), y1=a.y+a.h/2, y2=b.y+b.h/2;
  return {d:`M${x} ${y1} C${xr} ${y1}, ${xr} ${y1}, ${xr} ${(y1+y2)/2} S${xr} ${y2}, ${x} ${y2}`, x:xr, y:(y1+y2)/2};
}

export function mountGraph(host, doc, selected, onNode, onEdge, scaleLabel) {
  const viewport = document.createElement("div");
  viewport.className = "graph-viewport";
  host.replaceChildren(viewport);
  let zoom = 1, lastWidth = 0, lastHeight = 0;
  const {nodes, edges} = doc.graph;
  function draw() {
    const mobile = host.clientWidth < 475;
    const {pos, width, height} = layout(nodes, edges, mobile);
    const frame = document.createElementNS(svgNS, "svg");
    frame.classList.toggle("compact",mobile);
    frame.setAttribute("viewBox", `0 0 ${width} ${height}`);
    frame.setAttribute("aria-label","可交互的卡片与有向关系图");
    frame.setAttribute("role","group");
    const fit = Math.min((host.clientWidth-10)/width, (host.clientHeight-14)/height, 1.18);
    const scale = Math.max(nodes.length > 5 ? .72 : 0, fit) * zoom;
    frame.style.width = `${Math.round(width*scale)}px`;
    frame.style.height = `${Math.round(height*scale)}px`;
    const lanes = new Map(), pair = e => JSON.stringify([e.from,e.to].sort());
    edges.forEach((e,i) => {const k=pair(e); if(!lanes.has(k)) lanes.set(k,[]); lanes.get(k).push(i);});
    const paths = edges.map((e,i) => {
      const group=lanes.get(pair(e)), lane=(group.indexOf(i)-(group.length-1)/2)*25;
      const p=connector(pos.get(e.from),pos.get(e.to),mobile,lane), c=color(e.type);
      const label=e.type.length > 6 ? e.type.slice(0,6)+"…" : e.type;
      const w=Math.max(45,label.length*14+16);
      return `<g class="graph-edge ${c}" data-edge-index="${i}" tabindex="0" role="button" aria-label="${esc(e.type+"，"+e.from+" 指向 "+e.to)}">
        <title>${esc(e.description)}</title><path class="edge-hit" d="${p.d}"/><path class="edge-line" d="${p.d}" stroke="${tone[c]}" marker-end="url(#arrow-${c})"/>
        <rect x="${p.x-w/2}" y="${p.y-11}" width="${w}" height="22" rx="11"/><text x="${p.x}" y="${p.y+4.5}" text-anchor="middle">${esc(label)}</text></g>`;
    }).join("");
    const boxes=nodes.map((n,i)=>{
      const p=pos.get(n.id), focus=n.id===selected;
      const related=edges.find(e=>e.from===n.id), category=related ? color(related.type) : "green";
      const raw=cardText(doc,n),text=raw.slice(0,220).replace(/\s+/g," ")+(raw.length>220?"…":"");
      return `<foreignObject x="${p.x}" y="${p.y}" width="${p.w}" height="${p.h}"><button xmlns="http://www.w3.org/1999/xhtml" type="button" class="graph-node ${category}${focus ? " chosen" : ""}" data-node-index="${i}" aria-pressed="${focus}" title="${esc(text)}"><span class="node-top"><span class="node-symbol"></span>卡片 ${two(i+1)}</span><span class="node-text">${esc(text)}</span><span class="node-range">${range(n.start,n.end)}</span></button></foreignObject>`;
    }).join("");
    frame.innerHTML=`<defs>${Object.entries(tone).map(([id,c])=>`<marker id="arrow-${id}" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0 0L8 4L0 8Z" fill="${c}"/></marker>`).join("")}</defs>${paths}${boxes}`;
    viewport.replaceChildren(frame);
    scaleLabel.textContent=Math.round(zoom*100)+"%";
  }
  const select = el=>{
    const n=el.closest("[data-node-index]"),e=el.closest("[data-edge-index]");
    if(n) onNode(nodes[Number(n.dataset.nodeIndex)].id);
    if(e) onEdge(Number(e.dataset.edgeIndex));
  };
  viewport.addEventListener("click",e=>select(e.target));
  viewport.addEventListener("keydown",e=>{
    if(e.target.closest("[data-edge-index]") && ["Enter"," "].includes(e.key)) { e.preventDefault(); select(e.target); }
  });
  const observer=new ResizeObserver(()=>{
    if (lastWidth!==host.clientWidth || lastHeight!==host.clientHeight) {
      lastWidth=host.clientWidth; lastHeight=host.clientHeight; draw();
    }
  });
  observer.observe(host);
  draw();
  return {destroy:()=>observer.disconnect(), select:id=>{
    selected=id;
    viewport.querySelectorAll("[data-node-index]").forEach((button,i)=>{
      const active=nodes[i].id===id;
      button.classList.toggle("chosen",active); button.setAttribute("aria-pressed",String(active));
    });
  }, zoom:delta=>{zoom=delta===0?1:Math.max(.5,Math.min(2.5,zoom+delta)); draw();
    if(delta===0) host.scrollTo(0,0);}};
}

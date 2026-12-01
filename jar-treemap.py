#!/usr/bin/env python3
"""
jar-treemap - render a JAR/ZIP as a self-contained interactive treemap HTML.

Reads the archive index (no extraction), descends into nested jars
(Spring Boot BOOT-INF/lib style), groups by package and writes one HTML file.

  jar-treemap app.jar -o app-treemap.html
  jar-treemap app.jar --open
"""
import argparse
import html
import io
import json
import os
import sys
import zipfile

MAX_NESTED_DEPTH = 2


def new_node(name):
    return {"n": name, "v": 0, "c": {}}


def walk_all(node):
    yield node
    for k in node["c"].values():
        yield from walk_all(k)


def add_entry(root, parts, size, sub=None):
    """Insert a path with a size, optionally attaching a subtree (nested jar)."""
    cur = root
    root["v"] += size
    for part in parts[:-1]:
        nxt = cur["c"].get(part)
        if nxt is None:
            nxt = new_node(part)
            cur["c"][part] = nxt
        nxt["v"] += size
        cur = nxt
    leaf = parts[-1]
    node = cur["c"].get(leaf)
    if node is None:
        node = new_node(leaf)
        cur["c"][leaf] = node
    node["v"] += size
    if sub is not None:
        # a nested jar occupies `size` bytes in the outer archive, but its inner
        # entries are uncompressed. Scale the subtree so areas stay consistent.
        inner = sub["v"]
        if inner > 0 and abs(inner - size) > 1:
            k = size / inner
            for n in walk_all(sub):
                n["v"] = n["v"] * k
        node["c"] = sub["c"]
        node["j"] = True


def subtree_from_zip(zf, depth):
    """Build a node-dict subtree for every entry in an open ZipFile."""
    root = new_node("")
    for info in zf.infolist():
        name = info.filename
        if name.endswith("/"):
            continue
        size = info.file_size
        parts = [p for p in name.split("/") if p]
        if not parts:
            continue
        sub = None
        if depth < MAX_NESTED_DEPTH and size > 512 and name.lower().endswith((".jar", ".zip")):
            try:
                with zf.open(info) as fh:
                    sub = subtree_from_zip(zipfile.ZipFile(io.BytesIO(fh.read())), depth + 1)
            except Exception:
                sub = None
        add_entry(root, parts, size, sub)
    return root


def to_js(node):
    kids = sorted(node["c"].values(), key=lambda k: -k["v"])
    out = {"name": node["n"], "value": node["v"]}
    if kids:
        out["children"] = [to_js(k) for k in kids]
    if node.get("j"):
        out["jar"] = 1
    return out


def count_nodes(tree):
    n = 1
    for k in tree.get("children", ()):
        n += count_nodes(k)
    return n


def build(path):
    with zipfile.ZipFile(path) as zf:
        root = subtree_from_zip(zf, 0)
        entries = len(zf.infolist())
    tree = to_js(root)
    tree["name"] = os.path.basename(path)
    nested = sum(1 for _ in walk_jars(tree))
    return tree, entries, nested


def walk_jars(node):
    if node.get("jar"):
        yield node
    for k in node.get("children", ()):
        yield from walk_jars(k)


HTML = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__ - treemap</title>
<style>
  :root{
    --bg:#0d1117; --panel:#11161d; --line:#232b36; --fg:#e6edf3; --dim:#8b949e;
    --accent:#58a6ff;
  }
  *{box-sizing:border-box}
  html,body{height:100%}
  body{margin:0;background:var(--bg);color:var(--fg);
       font:13px/1.45 ui-sans-serif,system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;
       display:flex;flex-direction:column;overflow:hidden}
  header{padding:12px 16px;border-bottom:1px solid var(--line);display:flex;
         gap:16px;align-items:baseline;flex-wrap:wrap;flex:none}
  h1{font-size:14px;margin:0;font-weight:600;letter-spacing:.2px}
  .stat{color:var(--dim);font-size:12px;font-variant-numeric:tabular-nums}
  .stat b{color:var(--fg);font-weight:600}
  main{flex:1;display:flex;min-height:0}
  #map{position:relative;flex:1;margin:10px;border-radius:8px;overflow:hidden;background:#0a0e13}
  .cell{position:absolute;overflow:hidden;border-radius:4px;padding:4px 5px;cursor:default;
        border:1px solid rgba(0,0,0,.55);transition:filter .12s ease,outline-color .12s ease;
        outline:1px solid transparent}
  .cell.drill{cursor:zoom-in}
  .cell:hover{filter:brightness(1.45);outline-color:rgba(255,255,255,.35);z-index:2}
  .cell .nm{font-size:11px;font-weight:600;line-height:1.2;word-break:break-all;
            text-shadow:0 1px 2px rgba(0,0,0,.65);pointer-events:none}
  .cell .sz{font-size:10px;opacity:.78;font-variant-numeric:tabular-nums;pointer-events:none}
  aside{width:290px;flex:none;border-left:1px solid var(--line);background:var(--panel);
        display:flex;flex-direction:column;min-height:0}
  .crumb{padding:9px 14px;border-bottom:1px solid var(--line);font-size:12px;color:var(--dim);
         overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
  .crumb a{color:var(--accent);text-decoration:none;cursor:pointer}
  .crumb a:hover{text-decoration:underline}
  .list{overflow:auto;padding:8px 10px 20px}
  .row{display:block;padding:4px 6px;border-radius:5px;cursor:pointer;text-decoration:none;color:inherit}
  .row:hover{background:#1b2330}
  .row .t{display:flex;justify-content:space-between;gap:8px;font-size:11.5px}
  .row .t span:first-child{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
  .row .t span:last-child{color:var(--dim);font-variant-numeric:tabular-nums;flex:none}
  .bar{height:3px;border-radius:2px;background:#1f2937;margin-top:3px;overflow:hidden}
  .bar i{display:block;height:100%;border-radius:2px}
  #tip{position:fixed;pointer-events:none;z-index:99;background:#161b22;border:1px solid #30363d;
       border-radius:6px;padding:6px 8px;font-size:11.5px;max-width:440px;display:none;
       box-shadow:0 8px 24px rgba(0,0,0,.5)}
  #tip .p{color:var(--dim);word-break:break-all;margin-bottom:2px}
  #tip .m{font-variant-numeric:tabular-nums}
  .hint{padding:0 16px 8px;color:var(--dim);font-size:11px}
</style>
</head>
<body>
<header>
  <h1>__TITLE__</h1>
  <div class="stat">size <b id="s-size"></b></div>
  <div class="stat">entries <b id="s-ent"></b></div>
  <div class="stat">nested jars <b id="s-jars"></b></div>
  <div class="stat">focus <b id="s-focus"></b></div>
</header>
<div class="hint">click a block to zoom in &middot; click the path above to zoom out &middot; areas = uncompressed bytes</div>
<main>
  <div id="map"></div>
  <aside>
    <div class="crumb" id="crumb"></div>
    <div class="list" id="list"></div>
  </aside>
</main>
<div id="tip"></div>
<script>
const ROOT = __DATA__;

const fmt = b => b >= 1048576 ? (b/1048576).toFixed(1)+' MB'
              : b >= 1024 ? (b/1024).toFixed(0)+' KB' : b+' B';
const pct = (a,b) => b ? (a/b*100).toFixed(a/b < .01 ? 2 : 1)+'%' : '0%';

/* ---- squarified treemap ---- */
function worst(row, sum, next, side){
  const s = sum + next, mx = Math.max(...row, next), mn = Math.min(...row, next);
  return Math.max((side*side*mx)/(s*s), (s*s)/(side*side*mn));
}
function layout(items, x, y, w, h){
  const out = [], total = items.reduce((a,d)=>a+d.value, 0);
  if (!total || w <= 0 || h <= 0) return out;
  const k = (w*h)/total, areas = items.map(d=>d.value*k);
  let i = 0, rx = x, ry = y, rw = w, rh = h;
  while (i < areas.length){
    const side = Math.min(rw, rh);
    let row = [], sum = 0, best = Infinity, j = i;
    while (j < areas.length){
      const r = row.length ? worst(row, sum, areas[j], side) : Infinity;
      if (row.length && r > best) break;
      best = r; row.push(areas[j]); sum += areas[j]; j++;
    }
    const thick = sum/side;
    let off = 0;
    for (let n = 0; n < row.length; n++){
      const len = row[n]/thick;
      if (rw >= rh) out.push({i:i+n, x:rx, y:ry+off, w:thick, h:len});
      else          out.push({i:i+n, x:rx+off, y:ry, w:len, h:thick});
      off += len;
    }
    if (rw >= rh){ rx += thick; rw -= thick; } else { ry += thick; rh -= thick; }
    i = j;
  }
  return out;
}

/* ---- colour: hue from top ancestor, lightness by depth ---- */
function hueOf(name, seed){
  let h = 0;
  for (const ch of name) h = (h*31 + ch.charCodeAt(0)) % 360;
  return h;
}
const PALETTE = ['#1f6feb','#2ea043','#a371f7','#db6d28','#d29922','#1f9ea8','#bf4b8a','#6e7681'];

let path = [], focus = ROOT, focusLabel = ROOT.name;

/* a node that owns >=90% of its parent is a wrapper (jar -> BOOT-INF -> lib);
   skip it so we never open on a single flat block */
function descend(n){
  for (;;){
    const kids = n.children;
    if (!kids || !kids.length) break;
    const top = kids.reduce((a,b)=> b.value > a.value ? b : a);
    if (top.value < n.value * 0.9) break;
    n = top;
  }
  return n;
}
function setFocus(node){
  const p = [];
  (function rec(n){
    if (n === node) return true;
    for (const c of n.children || []){
      if (rec(c)){ p.unshift(c); return true; }
    }
    return false;
  })(ROOT);
  path = p; focus = node; focusLabel = node.name; render();
}
function up(){
  if (!path.length) return;
  setFocus(path.length > 1 ? path[path.length-2] : ROOT);
}

function render(){
  hideTip();
  const map = document.getElementById('map');
  map.textContent = '';
  const W = map.clientWidth, H = map.clientHeight;
  const kids = (focus.children || []).slice().sort((a,b)=>b.value-a.value);
  document.getElementById('s-focus').textContent = focusLabel;
  document.getElementById('s-size').textContent = fmt(ROOT.value);
  document.getElementById('s-ent').textContent = __ENTRIES__;
  document.getElementById('s-jars').textContent = __JARS__;

  // breadcrumb
  const crumb = document.getElementById('crumb');
  crumb.textContent = '';
  const mk = (label, idx) => {
    const a = document.createElement('a');
    a.textContent = label;
    a.onclick = () => setFocus(idx ? path[idx-1] : ROOT);
    return a;
  };
  crumb.appendChild(mk(ROOT.name, 0));
  path.forEach((n, i) => { crumb.appendChild(document.createTextNode(' / ')); crumb.appendChild(mk(n.name, i+1)); });

  // cells
  const rects = layout(kids, 0, 0, W, H);
  const hue = hueOf(kids[0] ? kids[0].name : 'x');
  kids.forEach((d, i) => {
    const r = rects.find(q => q.i === i); if (!r) return;
    const el = document.createElement('div');
    el.className = 'cell' + (d.children ? ' drill' : '');
    el.style.cssText = `left:${r.x}px;top:${r.y}px;width:${r.w}px;height:${r.h}px`;
    const hh = (hue + i*47) % 360;
    el.style.background = `hsl(${hh} 42% ${26 - Math.min(path.length,4)*2}%)`;
    if (r.w > 46 && r.h > 22){
      const nm = document.createElement('div'); nm.className = 'nm';
      nm.textContent = d.name.length > 34 ? d.name.slice(0,32)+'..' : d.name;
      el.appendChild(nm);
      if (r.h > 38){
        const sz = document.createElement('div'); sz.className = 'sz';
        sz.textContent = fmt(d.value) + '  ' + pct(d.value, ROOT.value);
        el.appendChild(sz);
      }
    }
    el.onmousemove = ev => showTip(ev, d);
    el.onmouseleave = hideTip;
    if (d.children) el.onclick = () => setFocus(descend(d));
    map.appendChild(el);
  });

  // side list
  const list = document.getElementById('list');
  list.textContent = '';
  const max = kids.length ? kids[0].value : 1;
  kids.slice(0, 60).forEach((d, i) => {
    const row = document.createElement('div');
    row.className = 'row';
    const t = document.createElement('div'); t.className = 't';
    const a = document.createElement('span'); a.textContent = d.name;
    const b = document.createElement('span'); b.textContent = fmt(d.value);
    t.append(a, b);
    const bar = document.createElement('div'); bar.className = 'bar';
    const fill = document.createElement('i');
    fill.style.cssText = `width:${Math.max(1, d.value/max*100)}%;background:hsl(${(hue+i*47)%360} 55% 48%)`;
    bar.appendChild(fill);
    row.append(t, bar);
    if (d.children) row.onclick = () => setFocus(descend(d));
    list.appendChild(row);
  });
}

const tip = document.getElementById('tip');
function showTip(ev, d){
  const full = path.map(p=>p.name).concat(d.name).join('/');
  tip.innerHTML = `<div class="p">${esc(full)}</div>` +
    `<div class="m">${fmt(d.value)} &middot; ${pct(d.value, ROOT.value)} of jar` +
    (d.children ? ` &middot; ${d.children.length} items` : '') + `</div>`;
  tip.style.display = 'block';
  const w = tip.offsetWidth, h = tip.offsetHeight;
  tip.style.left = Math.min(ev.clientX+14, innerWidth-w-8)+'px';
  tip.style.top  = Math.min(ev.clientY+14, innerHeight-h-8)+'px';
}
const hideTip = () => tip.style.display = 'none';
const esc = s => s.replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));

addEventListener('keydown', e => {
  if (e.key === 'Escape' || e.key === 'Backspace'){ e.preventDefault(); up(); }
});
addEventListener('resize', render);
setFocus(descend(ROOT));
</script>
</body>
</html>
"""


def build_page(jar_path, name=None):
    """Return (html, tree, entries, nested) for a jar on disk."""
    tree, entries, nested = build(jar_path)
    tree["name"] = name or os.path.basename(jar_path)
    page = (HTML
            .replace("__TITLE__", html.escape(tree["name"]))
            .replace("__ENTRIES__", str(entries))
            .replace("__JARS__", str(nested))
            .replace("__DATA__", json.dumps(tree, separators=(",", ":"))))
    return page, tree, entries, nested


def cmd_build(a):
    if not os.path.isfile(a.jar):
        sys.exit(f"no such file: {a.jar}")
    print(f"reading {a.jar} ...", file=sys.stderr)
    page, tree, entries, nested = build_page(a.jar)
    out = a.out or os.path.join(
        os.path.dirname(os.path.abspath(a.jar)),
        os.path.splitext(os.path.basename(a.jar))[0] + "-treemap.html",
    )
    with open(out, "w", encoding="utf-8") as fh:
        fh.write(page)
    print(f"{fmt_bytes(tree['value'])}  {entries} entries  {nested} nested jars  -> {out}",
          file=sys.stderr)
    if a.open:
        os.system(f'xdg-open "{out}" >/dev/null 2>&1 &')


# --------------------------------------------------------------------------- server

INDEX = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>jar-treemap</title>
<style>
  :root{--bg:#0d1117;--panel:#11161d;--line:#232b36;--fg:#e6edf3;--dim:#8b949e;--accent:#58a6ff}
  *{box-sizing:border-box}
  body{margin:0;min-height:100vh;background:var(--bg);color:var(--fg);
       font:14px/1.5 ui-sans-serif,system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;
       display:grid;place-items:center;padding:24px}
  .wrap{width:min(660px,100%)}
  h1{font-size:16px;margin:0 0 4px;font-weight:600}
  p.sub{margin:0 0 22px;color:var(--dim);font-size:12.5px}
  #drop{border:1.5px dashed #30363d;border-radius:12px;background:var(--panel);
        padding:52px 24px;text-align:center;cursor:pointer;transition:.15s}
  #drop:hover,#drop.hot{border-color:var(--accent);background:#151c26}
  #drop .big{font-size:15px;font-weight:600;margin-bottom:6px}
  #drop .small{color:var(--dim);font-size:12.5px}
  #drop svg{opacity:.55;margin-bottom:12px}
  #prog{margin-top:18px;display:none}
  .track{height:6px;background:#1f2937;border-radius:4px;overflow:hidden}
  .track i{display:block;height:100%;width:0;background:var(--accent);
           border-radius:4px;transition:width .15s}
  #status{margin-top:9px;font-size:12.5px;color:var(--dim);font-variant-numeric:tabular-nums}
  #status.err{color:#f85149}
  .foot{margin-top:26px;color:#484f58;font-size:11.5px;text-align:center}
</style></head><body>
<div class="wrap">
  <h1>jar-treemap</h1>
  <p class="sub">Drop a JAR (or any zip) and get an interactive treemap of what is inside it.</p>
  <div id="drop">
    <svg width="34" height="34" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5">
      <path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4M17 8l-5-5-5 5M12 3v12"/></svg>
    <div class="big">Drop a jar here</div>
    <div class="small">or click to choose &middot; stays on this machine</div>
    <input id="file" type="file" accept=".jar,.zip,.war,.ear" hidden>
  </div>
  <div id="prog">
    <div class="track"><i id="bar"></i></div>
    <div id="status">uploading</div>
  </div>
  <div class="foot">reads the archive index only &middot; nothing is extracted or uploaded anywhere</div>
</div>
<script>
const drop = document.getElementById('drop'),
      file = document.getElementById('file'),
      prog = document.getElementById('prog'),
      bar  = document.getElementById('bar'),
      st   = document.getElementById('status');

drop.onclick = () => file.click();
file.onchange = () => file.files[0] && send(file.files[0]);
['dragenter','dragover'].forEach(e => drop.addEventListener(e, ev => {
  ev.preventDefault(); drop.classList.add('hot');
}));
['dragleave','drop'].forEach(e => drop.addEventListener(e, ev => {
  ev.preventDefault(); drop.classList.remove('hot');
}));
drop.addEventListener('drop', ev => {
  const f = ev.dataTransfer.files[0];
  if (f) send(f);
});

const mb = b => (b/1048576).toFixed(1) + ' MB';

function send(f){
  drop.style.display = 'none';
  prog.style.display = 'block';
  st.className = '';
  st.textContent = 'uploading 0 / ' + mb(f.size);
  const xhr = new XMLHttpRequest();
  xhr.open('PUT', '/build?name=' + encodeURIComponent(f.name));
  xhr.upload.onprogress = e => {
    if (!e.lengthComputable) return;
    const p = e.loaded / e.total;
    bar.style.width = (p*100).toFixed(1) + '%';
    st.textContent = p < 1 ? 'uploading ' + mb(e.loaded) + ' / ' + mb(e.total)
                           : 'reading archive, building treemap ...';
  };
  xhr.onload = () => {
    if (xhr.status !== 200){
      st.className = 'err';
      st.textContent = 'failed: ' + (xhr.responseText || xhr.status);
      bar.style.width = '100%'; bar.style.background = '#f85149';
      drop.style.display = '';
      return;
    }
    bar.style.width = '100%';
    st.textContent = 'done, opening ...';
    location.href = JSON.parse(xhr.responseText).url;
  };
  xhr.onerror = () => {
    st.className = 'err';
    st.textContent = 'upload failed, is the server still running?';
  };
  xhr.send(f);
}
</script></body></html>
"""


SPEEDTEST = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>jar-treemap - speed test</title>
<style>
  :root{--bg:#0d1117;--panel:#11161d;--line:#232b36;--fg:#e6edf3;--dim:#8b949e;--accent:#58a6ff}
  *{box-sizing:border-box}
  body{margin:0;min-height:100vh;background:var(--bg);color:var(--fg);
       font:14px/1.5 ui-sans-serif,system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;
       display:grid;place-items:center;padding:24px}
  .wrap{width:min(560px,100%)}
  h1{font-size:16px;margin:0 0 4px;font-weight:600}
  p.sub{margin:0 0 22px;color:var(--dim);font-size:12.5px}
  .card{background:var(--panel);border:1px solid var(--line);border-radius:12px;
        padding:18px 20px;margin-bottom:14px}
  .row{display:flex;justify-content:space-between;align-items:baseline;margin-bottom:10px}
  .lbl{font-size:13px;font-weight:600}
  .val{font-variant-numeric:tabular-nums;color:var(--dim);font-size:12.5px}
  .track{height:6px;background:#1f2937;border-radius:4px;overflow:hidden}
  .track i{display:block;height:100%;width:0;background:var(--accent);transition:width .2s}
  .big{font-size:26px;font-weight:600;font-variant-numeric:tabular-nums;margin-top:2px}
  .big small{font-size:12px;color:var(--dim);font-weight:400;margin-left:4px}
  button{margin-top:12px;background:#1f6feb;color:#fff;border:0;border-radius:7px;
         padding:8px 14px;font:inherit;font-size:12.5px;font-weight:600;cursor:pointer}
  button:disabled{opacity:.5;cursor:default}
  button.ghost{background:#21262d;color:var(--fg)}
  .note{color:#484f58;font-size:11.5px;margin-top:18px;text-align:center}
</style></head><body>
<div class="wrap">
  <h1>Speed test</h1>
  <p class="sub">Measures the actual link between this device and the jar-treemap server.</p>

  <div class="card">
    <div class="row"><span class="lbl">Download from server</span><span class="val" id="dv">-</span></div>
    <div class="track"><i id="db"></i></div>
    <div class="big" id="dr">-</div>
    <button id="dbtn">Test download (200 MB)</button>
  </div>

  <div class="card">
    <div class="row"><span class="lbl">Upload to server</span><span class="val" id="uv">-</span></div>
    <div class="track"><i id="ub"></i></div>
    <div class="big" id="ur">-</div>
    <button id="ubtn">Test upload (50 MB)</button>
  </div>

  <div class="note">If both numbers are low, the wifi path is the limit, not the tool.</div>
</div>
<script>
const MB = 1048576;
const el = id => document.getElementById(id);

async function download(){
  const btn = el('dbtn'); btn.disabled = true;
  el('dr').textContent = '...';
  const t0 = performance.now();
  let got = 0, last = t0;
  try{
    const res = await fetch('/speed?mb=200', {cache:'no-store'});
    const reader = res.body.getReader();
    for(;;){
      const {done, value} = await reader.read();
      if (done) break;
      got += value.length;
      const now = performance.now();
      if (now - last > 250){
        const rate = got / MB / ((now - t0) / 1000);
        el('db').style.width = Math.min(100, got / (200*MB) * 100) + '%';
        el('dv').textContent = rate.toFixed(1) + ' MB/s';
        last = now;
      }
    }
    const secs = (performance.now() - t0) / 1000;
    const rate = got / MB / secs;
    el('db').style.width = '100%';
    el('dr').innerHTML = rate.toFixed(1) + '<small>MB/s</small>';
    el('dv').textContent = (got/MB).toFixed(0) + ' MB in ' + secs.toFixed(1) + ' s';
  }catch(e){
    el('dr').textContent = 'failed'; el('dv').textContent = e.message;
  }
  btn.disabled = false;
}

async function upload(){
  const btn = el('ubtn'); btn.disabled = true;
  el('ur').textContent = '...';
  const bytes = new Uint8Array(50 * MB);
  const t0 = performance.now();
  try{
    await new Promise((res, rej) => {
      const xhr = new XMLHttpRequest();
      xhr.open('PUT', '/sink');
      xhr.upload.onprogress = e => {
        const now = performance.now();
        const rate = e.loaded / MB / ((now - t0) / 1000);
        el('ub').style.width = Math.min(100, e.loaded / (50*MB) * 100) + '%';
        el('uv').textContent = rate.toFixed(1) + ' MB/s';
      };
      xhr.onload = () => xhr.status === 200 ? res() : rej(new Error(xhr.status + ' ' + xhr.responseText));
      xhr.onerror = () => rej(new Error('network error'));
      xhr.send(bytes);
    });
    const secs = (performance.now() - t0) / 1000;
    const rate = 50 / secs;
    el('ub').style.width = '100%';
    el('ur').innerHTML = rate.toFixed(1) + '<small>MB/s</small>';
    el('uv').textContent = '50 MB in ' + secs.toFixed(1) + ' s';
  }catch(e){
    el('ur').textContent = 'failed'; el('uv').textContent = e.message;
  }
  btn.disabled = false;
}

el('dbtn').onclick = download;
el('ubtn').onclick = upload;
</script></body></html>
"""


def cmd_serve(a):
    import tempfile
    import uuid
    import zipfile
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from urllib.parse import parse_qs, urlparse

    workdir = tempfile.mkdtemp(prefix="jar-treemap-")
    results = {}
    order = []

    class Handler(BaseHTTPRequestHandler):
        server_version = "jar-treemap"
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt, *args):
            sys.stderr.write("  %s %s\n" % (self.client_address[0], fmt % args))

        def _send(self, code, body, ctype="text/html; charset=utf-8"):
            data = body.encode("utf-8") if isinstance(body, str) else body
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _json(self, code, obj):
            self._send(code, json.dumps(obj), "application/json")

        def do_GET(self):
            u = urlparse(self.path)
            path = u.path
            if path in ("/", "/index.html"):
                return self._send(200, INDEX)
            if path in ("/speedtest", "/speedtest.html"):
                return self._send(200, SPEEDTEST)
            if path.startswith("/view/"):
                page = results.get(path[6:])
                if page is None:
                    return self._send(404, "not found", "text/plain")
                return self._send(200, page)
            if path == "/speed":
                # raw throughput test: stream N MB of zeros, no compression
                try:
                    mb = int((parse_qs(u.query).get("mb") or ["200"])[0])
                except ValueError:
                    mb = 200
                mb = max(1, min(mb, 2000))
                chunk = b"\0" * (1 << 20)
                self.send_response(200)
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Content-Length", str(mb << 20))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                for _ in range(mb):
                    self.wfile.write(chunk)
                return
            if path == "/health":
                return self._json(200, {"ok": True, "builds": len(results)})
            self._send(404, "not found", "text/plain")

        def do_PUT(self):
            if urlparse(self.path).path == "/sink":
                return self._sink()
            self._upload()

        def do_POST(self):
            if urlparse(self.path).path == "/sink":
                return self._sink()
            self._upload()

        def _drain(self):
            """Read the request body to nowhere. Returns (bytes, seconds)."""
            import time
            length = self.headers.get("Content-Length")
            remaining = int(length) if length else None
            got = 0
            t0 = time.monotonic()
            while True:
                want = 1 << 20 if remaining is None else min(1 << 20, remaining)
                if want <= 0:
                    break
                chunk = self.rfile.read(want)
                if not chunk:
                    break
                got += len(chunk)
                if remaining is not None:
                    remaining -= len(chunk)
                    if remaining <= 0:
                        break
            return got, time.monotonic() - t0

        def _sink(self):
            got, secs = self._drain()
            rate = (got / 1048576) / secs if secs else 0
            print(f"  sink: {got/1048576:.1f} MB in {secs:.2f}s = {rate:.1f} MB/s",
                  file=sys.stderr)
            self._json(200, {"bytes": got, "seconds": round(secs, 3),
                             "mbps": round(rate, 2)})

        def _upload(self):
            q = parse_qs(urlparse(self.path).query)
            name = os.path.basename((q.get("name") or ["upload.jar"])[0]) or "upload.jar"
            if not name.lower().endswith((".jar", ".zip", ".war", ".ear")):
                return self._json(400, {"error": "not a jar or zip"})

            length = self.headers.get("Content-Length")
            remaining = int(length) if length else None
            tmp_path = os.path.join(workdir, f"up-{uuid.uuid4().hex}.jar")
            got = 0
            import time
            t0 = time.monotonic()
            try:
                with open(tmp_path, "wb") as fh:
                    while True:
                        want = 1 << 20 if remaining is None else min(1 << 20, remaining)
                        if want <= 0:
                            break
                        chunk = self.rfile.read(want)
                        if not chunk:
                            break
                        fh.write(chunk)
                        got += len(chunk)
                        if remaining is not None:
                            remaining -= len(chunk)
                            if remaining <= 0:
                                break
                if got == 0:
                    return self._json(400, {"error": "empty upload"})
                secs = time.monotonic() - t0
                if secs > 0:
                    print(f"  received {got/1048576:.1f} MB in {secs:.2f}s "
                          f"= {(got/1048576)/secs:.1f} MB/s", file=sys.stderr)
                page, tree, entries, nested = build_page(tmp_path, name)
            except zipfile.BadZipFile:
                return self._json(400, {"error": "not a valid jar/zip"})
            except Exception as exc:
                return self._json(500, {"error": f"{type(exc).__name__}: {exc}"})
            finally:
                try:
                    os.unlink(tmp_path)
                except OSError:
                    pass

            key = uuid.uuid4().hex[:12]
            results[key] = page
            order.append(key)
            while len(order) > 5:
                results.pop(order.pop(0), None)
            print(f"  {name}: {fmt_bytes(tree['value'])}, {entries} entries, "
                  f"{nested} nested jars -> /view/{key}", file=sys.stderr)
            self._json(200, {
                "url": f"/view/{key}",
                "name": name,
                "size": tree["value"],
                "entries": entries,
                "jars": nested,
            })

    httpd = ThreadingHTTPServer((a.host, a.port), Handler)
    url = f"http://{a.host if a.host not in ('0.0.0.0', '') else '127.0.0.1'}:{a.port}/"
    print(f"jar-treemap serving on {url}  (ctrl-c to stop)", file=sys.stderr)
    if a.open:
        os.system(f'xdg-open "{url}" >/dev/null 2>&1 &')
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nstopped", file=sys.stderr)
    finally:
        httpd.server_close()


def main():
    ap = argparse.ArgumentParser(
        prog="jar-treemap",
        description="Interactive treemap of a JAR/ZIP: build a file, or serve an upload page.")
    sub = ap.add_subparsers(dest="cmd")

    b = sub.add_parser("build", help="write a treemap html for a jar on disk")
    b.add_argument("jar")
    b.add_argument("-o", "--out")
    b.add_argument("--open", action="store_true")
    b.set_defaults(func=cmd_build)

    s = sub.add_parser("serve", help="web page: upload a jar, get the treemap")
    s.add_argument("--port", type=int, default=8904)
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--open", action="store_true")
    s.set_defaults(func=cmd_serve)

    # bare `jar-treemap app.jar` still works like `build app.jar`
    argv = sys.argv[1:]
    if argv and argv[0] not in ("build", "serve", "-h", "--help"):
        argv = ["build"] + argv
    a = ap.parse_args(argv)
    if not getattr(a, "func", None):
        ap.print_help()
        return
    a.func(a)


def fmt_bytes(b):
    return f"{b/1048576:.1f} MB" if b >= 1048576 else f"{b/1024:.0f} KB"


if __name__ == "__main__":
    main()

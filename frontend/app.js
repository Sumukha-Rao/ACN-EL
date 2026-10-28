'use strict';
const $ = id => document.getElementById(id);
const fmt = v => v === null || v === undefined ? '—' : typeof v === 'number' ? Number(v.toFixed(2)).toString() : String(v);
let selected = '', experiments = [], busy = false, charts = [];
async function api(path, data) {
  const response = await fetch(path, data === undefined ? {} : {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(data)});
  const result = await response.json();
  if (!response.ok) throw new Error(result.error || `HTTP ${response.status}`);
  return result;
}
function rows(id, values) {
  const body = $(id); body.replaceChildren();
  for (const valuesRow of values) {
    const tr = document.createElement('tr');
    for (const value of valuesRow) {const td = document.createElement('td'); td.textContent = fmt(value); tr.append(td);}
    body.append(tr);
  }
}
function svg(tag, attributes, text) {
  const el = document.createElementNS('http://www.w3.org/2000/svg',tag);
  for (const [key,value] of Object.entries(attributes)) el.setAttribute(key,value);
  if (text !== undefined) el.textContent = text;
  $('map').append(el); return el;
}
function topology(aps,nodes,events) {
  $('map').replaceChildren();
  for (const ap of aps) svg('circle',{cx:ap.x_position,cy:ap.y_position,r:ap.range_m,class:'coverage'});
  for (const node of nodes) {
    const ap = aps.find(a=>a.ap_id===node.ap_id);
    if (ap) svg('line',{x1:node.x_position,y1:node.y_position,x2:ap.x_position,y2:ap.y_position,class:'connection'});
  }
  for (const ap of aps) {
    svg('rect',{x:ap.x_position-2,y:ap.y_position-2,width:4,height:4,rx:.5,class:'ap'});
    svg('text',{x:ap.x_position+3,y:ap.y_position-2,class:'map-label'},ap.ap_id.toUpperCase());
  }
  for (const node of nodes) {
    const recent = events.some(e=>e.node_id===node.node_id && Date.now()-Date.parse(e.timestamp)<5000);
    svg('circle',{cx:node.x_position,cy:node.y_position,r:1.7,class:`station ${recent?'recent':''}`});
    svg('text',{x:node.x_position+2,y:node.y_position+4,class:'map-label'},node.name);
  }
  $('freshness').textContent = nodes.length ? `Last observation: ${nodes[0].timestamp}. ${nodes.length} stations. Historical runs retain their last positions.` : 'No station measurements for this experiment.';
}
function route() {
  const name = ['topology','nodes','history','comparison'].includes(location.hash.slice(1)) ? location.hash.slice(1) : 'topology';
  for (const page of document.querySelectorAll('.page')) page.hidden = page.id!==name;
  for (const link of document.querySelectorAll('nav a')) link.classList.toggle('active',link.hash===`#${name}`);
}
async function poll() {
  if (busy) return; busy = true;
  try {
    const [health,runs,comparison] = await Promise.all([api('/api/health'),api('/api/experiments'),api('/api/comparison')]);
    experiments = runs;
    $('health').textContent = health.worker_ready ? 'Emulator worker ready' : 'Dashboard ready · emulator worker offline';
    $('experiment').replaceChildren();
    for (const run of runs) {const option = document.createElement('option'); option.value=run.experiment_id; option.textContent=`#${run.experiment_id} · ${run.scenario} · ${run.algorithm} · ${run.status}`; $('experiment').append(option);}
    if (!selected && runs.length) selected=String(runs[0].experiment_id);
    $('experiment').value=selected;
    const run = runs.find(r=>String(r.experiment_id)===selected);
    const active = runs.find(r=>['queued','running','stop_requested'].includes(r.status));
    $('start').disabled = !health.worker_ready || Boolean(active);
    $('stop').disabled = !active;
    $('run-status').textContent = run ? `${run.status}${run.error?' · '+run.error:''} · ${run.evidence} evidence` : 'No experiments yet';
    const query = selected ? `?experiment_id=${selected}` : '';
    const [nodes,aps,events] = await Promise.all([api('/api/nodes'+query),api('/api/access-points'+query),api('/api/handovers'+query)]);
    topology(aps,nodes,events);
    rows('node-rows',nodes.map(n=>[n.name,n.ap_id,n.ip_address,n.rssi,n.latency_ms,n.run_packet_loss_pct,n.run_throughput_mbps,n.run_jitter_ms]));
    rows('event-rows',events.map(e=>[e.timestamp,e.experiment_id,e.algorithm,e.node_id,e.old_ap_id,e.new_ap_id,e.interruption_ms,e.reason]));
    const metrics = nodes.some(n=>n.node_id===$('node').value) ? await api(`/api/metrics/${$('node').value}${query}`) : [];
    for (const chart of charts) chart.destroy(); charts=[];
    if (window.Chart) charts.push(new Chart($('latency-chart'),{type:'line',data:{labels:metrics.map(m=>m.elapsed_s.toFixed(1)),datasets:[{label:'Actual mean RTT (ms)',data:metrics.map(m=>m.latency_ms),borderColor:'#087e8b',spanGaps:false}]},options:{responsive:true,maintainAspectRatio:false,animation:false}}));
    $('connectivity').textContent = metrics.slice(-15).map(m=>`${m.timestamp}: ${m.ap_id||'disconnected'}`).join(' | ');
    rows('comparison-rows',comparison.groups.map(r=>[r.scenario,r.algorithm,r.paired_runs,r.average_latency_ms,r.p95_latency_ms,r.packet_loss_pct,r.throughput_mbps,r.handover_count,r.ping_pong_count,r.interruption_ms]));
    $('comparison-status').textContent=`${comparison.paired_configurations} paired configurations; ${comparison.unpaired_configurations} unpaired. Five repetitions of every scenario: ${comparison.complete_design?'complete':'incomplete'}. Tables and charts show run means; exported graphs include standard deviations.`;
    $('comparison-charts').replaceChildren();
    const fields = [['average_latency_ms','Mean RTT (ms)'],['p95_latency_ms','P95 RTT (ms)'],['packet_loss_pct','Loss (%)'],['throughput_mbps','Receiver throughput (Mbps)'],['handover_count','Handovers'],['ping_pong_count','Ping-pong handovers'],['interruption_ms','Probe gap bound (ms)']];
    const scenarios = [...new Set(comparison.groups.map(r=>r.scenario))];
    if (window.Chart && scenarios.length) for (const [field,label] of fields) {
      const box=document.createElement('div'), canvas=document.createElement('canvas'); box.append(canvas); $('comparison-charts').append(box);
      charts.push(new Chart(canvas,{type:'bar',data:{labels:scenarios,datasets:['ssf','adaptive'].map((algorithm,index)=>({label:algorithm,data:scenarios.map(s=>comparison.groups.find(r=>r.scenario===s&&r.algorithm===algorithm)?.[field]??null),backgroundColor:index?'#087e8b':'#687e98'}))},options:{responsive:true,maintainAspectRatio:false,animation:false,plugins:{title:{display:true,text:label}}}}));
    }
  } catch(error) {$('message').textContent=error.message;} finally {busy=false;}
}
$('start').onclick=async()=>{try {const result=await api('/api/simulation/start',{algorithm:$('algorithm').value,scenario:$('scenario').value,random_seed:Number($('seed').value)});selected=String(result.experiment_id);$('message').textContent='';await poll();}catch(error){$('message').textContent=error.message;}};
$('stop').onclick=async()=>{const run=experiments.find(r=>['queued','running','stop_requested'].includes(r.status));if(run)try{await api('/api/simulation/stop',{experiment_id:run.experiment_id});await poll();}catch(error){$('message').textContent=error.message;}};
$('experiment').onchange=()=>{selected=$('experiment').value;poll();};$('node').onchange=poll;
window.addEventListener('hashchange',route);route();poll();setInterval(poll,2000);

'use strict';
const $ = id => document.getElementById(id);
const fmt = v => v === null || v === undefined ? '—' : typeof v === 'number' ? Number(v.toFixed(2)).toString() : String(v);
const activeStates = ['queued', 'running', 'stop_requested'];
let selected = '', experiments = [], busy = false, refreshAgain = false, starting = false;
let latencyChart = null, comparisonCharts = [], comparisonKey = null, workerReady = false, firstPoll = true, draftPositions = {}, draftApPositions = {}, drag = null, keyboardFocus = false;
let view = {nodes: [], aps: [], config: null, run: null};
const pendingMoves = new Map();

async function api(path, data) {
  const response = await fetch(path, data === undefined ? {} : {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(data)});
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
function option(value, label) {
  const element = document.createElement('option'); element.value = value; element.textContent = label; return element;
}
function draftConfig() {
  const count = Math.trunc(Number($('station-count').value)) || minimumNodes();
  return {station_count: Math.max(minimumNodes(), Math.min(20, count)), ap_count: 3, spacing_m: 40, range_m: 35};
}
function bounds(config) {
  return {left: -config.range_m, right: (config.ap_count - 1) * config.spacing_m + config.range_m,
    bottom: -config.range_m, top: config.range_m};
}
function bounded(x, y) {
  const box = bounds(view.config);
  return {x: Math.round(Math.max(box.left, Math.min(box.right, x)) * 100) / 100,
    y: Math.round(Math.max(box.bottom, Math.min(box.top, y)) * 100) / 100};
}
function minimumNodes() {return $('scenario').value === 'congested' ? 5 : 1;}
function viewingLiveRun() {
  return view.run?.status === 'running' && String(view.run.experiment_id) === selected && workerReady;
}
function canMove() {return !starting && (selected ? viewingLiveRun() : !view.run);}
function updateControls() {
  const active = experiments.some(run => activeStates.includes(run.status));
  for (const id of ['algorithm', 'scenario', 'seed', 'station-count', 'movement']) $(id).disabled = active || starting;
  $('station-count').min = minimumNodes();
  $('add-node').disabled = active || starting || Number($('station-count').value) >= 20;
  $('remove-node').disabled = active || starting || Number($('station-count').value) <= minimumNodes();
  $('start').disabled = !workerReady || active || starting || !$('station-count').checkValidity() || !$('seed').checkValidity();
  $('stop').disabled = !experiments.some(run => String(run.experiment_id) === selected && ['queued', 'running'].includes(run.status));
  $('resume-movement').disabled = !viewingLiveRun();
}
function preview() {
  const config = draftConfig();
  const nodes = Array.from({length: config.station_count}, (_, index) => {
    const id = `sta${index + 1}`;
    const fallback = $('scenario').value === 'congested' && index === 4 ? [40, 2] : [(index % 5) * 20, Math.floor(index / 5) * 8 + index % 5];
    const xy = $('movement').value === 'variable'
      ? [(index % 5) * config.spacing_m / 2, index]
      : draftPositions[id] || fallback;
    return {node_id: id, name: `STA${index + 1}`, x_position: xy[0], y_position: xy[1], ap_id: null};
  });
  const aps = Array.from({length: config.ap_count}, (_, index) => {
    const ap_id = `ap${index + 1}`;
    const [x, y] = draftApPositions[ap_id] || [index * config.spacing_m, 0];
    return {ap_id, x_position: x, y_position: y, range_m: config.range_m};
  });
  view = {nodes, aps, config, run: null};
  topology(aps, nodes, []);
  $('run-status').textContent = `New experiment · ${config.station_count} mobile nodes`;
  $('freshness').textContent = 'Topology preview. Measurements appear after you start an experiment.';
  $('map-help').textContent = 'Drag an access point by its square or label. Dragging a station before starting selects manual movement.';
}
function svg(tag, attributes, text, parent = $('map')) {
  const element = document.createElementNS('http://www.w3.org/2000/svg', tag);
  for (const [key, value] of Object.entries(attributes)) element.setAttribute(key, value);
  if (text !== undefined) element.textContent = text;
  parent.append(element); return element;
}
function topology(aps, nodes, events) {
  if (drag) return;
  const focusId = keyboardFocus ? document.activeElement?.getAttribute('data-node-id') : null;
  const map = $('map'), box = bounds(view.config);
  map.setAttribute('viewBox', `${box.left - 8} ${box.bottom - 8} ${box.right - box.left + 16} ${box.top - box.bottom + 16}`);
  map.replaceChildren();
  for (let x = Math.ceil(box.left / 20) * 20; x <= box.right; x += 20) {
    svg('line', {x1: x, y1: box.bottom, x2: x, y2: box.top, class: 'map-axis'});
    svg('text', {x, y: box.top + 5, class: 'map-scale', 'text-anchor': 'middle'}, `${x} m`);
  }
  for (const ap of aps) svg('circle', {cx: ap.x_position, cy: ap.y_position, r: ap.range_m, class: 'coverage', 'data-coverage': ap.ap_id});
  for (const node of nodes) {
    const ap = aps.find(a => a.ap_id === node.ap_id);
    if (ap) svg('line', {x1: node.x_position, y1: node.y_position, x2: ap.x_position, y2: ap.y_position,
      class: 'connection', 'data-link-node': node.node_id, 'data-link-ap': ap.ap_id});
  }
  const apMarkers = aps.map(ap => ({...ap, node_id: ap.ap_id, name: ap.ap_id.toUpperCase()}));
  for (const node of [...apMarkers, ...nodes]) {
    const isAp = node.node_id.startsWith('ap');
    const recent = events.some(e => e.node_id === node.node_id && Date.now() - Date.parse(e.timestamp) < 5000);
    const group = svg('g', {transform: `translate(${node.x_position} ${node.y_position})`, 'data-node-id': node.node_id,
      class: `${canMove() ? 'movable' : ''} ${!selected ? 'preview' : ''}`,
      tabindex: canMove() ? 0 : -1, role: 'button', 'aria-disabled': !canMove(),
      'aria-label': `${node.name} at ${fmt(node.x_position)}, ${fmt(node.y_position)} metres. ${canMove() ? 'Drag or use arrow keys to move.' : 'Recorded position.'}`});
    svg('title', {}, `${node.name} · ${fmt(node.x_position)}, ${fmt(node.y_position)} m`, group);
    svg('circle', {cx: 0, cy: 0, r: 4, class: 'node-hit'}, undefined, group);
    if (isAp) {
      svg('rect', {x: -2, y: -2, width: 4, height: 4, rx: .5, class: 'ap'}, undefined, group);
    } else {
      svg('circle', {cx: 0, cy: 0, r: 1.8, class: `station ${recent ? 'recent' : ''}`}, undefined, group);
    }
    svg('text', {x: 3, y: isAp ? -3 : 1, class: 'map-label'}, node.name, group);
    const key = `${selected}:${node.node_id}`, pending = pendingMoves.get(key);
    if (pending && Math.abs(node.x_position - pending.x) < .3 && Math.abs(node.y_position - pending.y) < .3) {
      pendingMoves.delete(key);
      $('movement-status').textContent = `${node.name} moved to ${fmt(node.x_position)}, ${fmt(node.y_position)} m.`;
    } else if (pending) {
      svg('circle', {cx: pending.x, cy: pending.y, r: 2.5, class: 'pending-target'});
      svg('text', {x: pending.x + 3, y: pending.y - 2, class: 'map-label'}, 'Requested position');
    }
  }
  if (focusId) map.querySelector(`[data-node-id="${focusId}"]`)?.focus({preventScroll: true});
}
function mapPoint(event) {
  const matrix = $('map').getScreenCTM();
  if (!matrix) return null;
  const point = new DOMPoint(event.clientX, event.clientY).matrixTransform(matrix.inverse());
  return point;
}
function cancelDrag() {
  if (!drag) return;
  const pointerId = drag.pointerId; drag = null;
  if ($('map').hasPointerCapture(pointerId)) $('map').releasePointerCapture(pointerId);
  topology(view.aps, view.nodes, []);
}
async function commitPosition(nodeId, xy, experimentId) {
  if (experimentId !== selected) return;
  if (!experimentId) {
    if (nodeId.startsWith('ap')) {
      draftApPositions[nodeId] = [xy.x, xy.y];
    } else {
      for (const node of view.nodes) draftPositions[node.node_id] = [node.x_position, node.y_position];
      draftPositions[nodeId] = [xy.x, xy.y];
      $('movement').value = 'manual';
    }
    $('movement-status').textContent = `${nodeId.toUpperCase()} placed at ${xy.x}, ${xy.y} m. Start the experiment to use this layout.`;
    preview(); return;
  }
  const key = `${experimentId}:${nodeId}`;
  pendingMoves.set(key, xy);
  topology(view.aps, view.nodes, []);
  try {
    await api('/api/simulation/move', {experiment_id: Number(experimentId), node_id: nodeId, x: xy.x, y: xy.y});
    $('message').textContent = '';
    $('movement-status').textContent = `Moving ${nodeId.toUpperCase()} to ${xy.x}, ${xy.y} m. Waiting for the next observation…`;
    poll();
  } catch (error) {
    pendingMoves.delete(key); $('message').textContent = error.message;
    topology(view.aps, view.nodes, []);
  }
}
$('map').addEventListener('pointerdown', event => {
  const group = event.target.closest('[data-node-id]');
  if (!group || !canMove() || event.button !== 0 || drag) return;
  const nodeId = group.dataset.nodeId;
  const node = view.nodes.find(n => n.node_id === nodeId) || view.aps.find(ap => ap.ap_id === nodeId);
  if (!node) return;
  event.preventDefault(); group.focus({preventScroll: true});
  drag = {nodeId, anchor: mapPoint(event), experimentId: selected, pointerId: event.pointerId, group,
    original: {x: node.x_position, y: node.y_position}, xy: {x: node.x_position, y: node.y_position}};
  group.classList.add('dragging'); $('map').setPointerCapture(event.pointerId);
});
$('map').addEventListener('pointermove', event => {
  if (!drag || drag.pointerId !== event.pointerId) return;
  const pointer = mapPoint(event); if (!pointer || !drag.anchor) return;
  const xy = bounded(drag.original.x + pointer.x - drag.anchor.x, drag.original.y + pointer.y - drag.anchor.y);
  drag.xy = xy; drag.group.setAttribute('transform', `translate(${xy.x} ${xy.y})`);
  const line = $('map').querySelector(`[data-link-node="${drag.nodeId}"]`);
  if (line) {line.setAttribute('x1', xy.x); line.setAttribute('y1', xy.y);}
  const coverage = $('map').querySelector(`[data-coverage="${drag.nodeId}"]`);
  if (coverage) {
    coverage.setAttribute('cx', xy.x); coverage.setAttribute('cy', xy.y);
    for (const link of $('map').querySelectorAll(`[data-link-ap="${drag.nodeId}"]`)) {
      link.setAttribute('x2', xy.x); link.setAttribute('y2', xy.y);
    }
  }
  $('movement-status').textContent = `${drag.nodeId.toUpperCase()} → ${xy.x}, ${xy.y} m. Release to move.`;
});
$('map').addEventListener('pointerup', event => {
  if (!drag || drag.pointerId !== event.pointerId) return;
  const completed = drag; drag = null;
  if ($('map').hasPointerCapture(event.pointerId)) $('map').releasePointerCapture(event.pointerId);
  if (Math.hypot(completed.xy.x - completed.original.x, completed.xy.y - completed.original.y) < .2) {
    topology(view.aps, view.nodes, []); return;
  }
  commitPosition(completed.nodeId, completed.xy, completed.experimentId);
});
$('map').addEventListener('pointercancel', cancelDrag);
$('map').addEventListener('keydown', event => {
  if (event.key === 'Escape') {cancelDrag(); return;}
  const delta = {ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1]}[event.key];
  const group = event.target.closest('[data-node-id]');
  if (!delta || !group || !canMove()) return;
  event.preventDefault();
  const nodeId = group.dataset.nodeId;
  const node = view.nodes.find(n => n.node_id === nodeId) || view.aps.find(ap => ap.ap_id === nodeId), step = event.shiftKey ? 10 : 2;
  const previous = pendingMoves.get(`${selected}:${nodeId}`) || {x: node.x_position, y: node.y_position};
  commitPosition(nodeId, bounded(previous.x + delta[0] * step, previous.y + delta[1] * step), selected);
});
function route() {
  const name = ['topology', 'nodes', 'history', 'comparison'].includes(location.hash.slice(1)) ? location.hash.slice(1) : 'topology';
  for (const page of document.querySelectorAll('.page')) page.hidden = page.id !== name;
  for (const link of document.querySelectorAll('nav a')) link.classList.toggle('active', link.hash === `#${name}`);
}
function loadRunSettings(run) {
  const config = JSON.parse(run.configuration);
  $('algorithm').value = run.algorithm; $('scenario').value = run.scenario; $('seed').value = run.random_seed;
  $('station-count').value = config.station_count; $('movement').value = config.mobility_mode || 'automatic';
  draftApPositions = structuredClone(config.ap_positions || {});
  draftPositions = structuredClone(config.initial_positions || {});
}
const comparisonFields = [
  ['average_latency_ms', 'Mean RTT (ms)'], ['p95_latency_ms', 'P95 RTT (ms)'],
  ['packet_loss_pct', 'Packet loss (%)'], ['throughput_mbps', 'Receiver throughput (Mbps)'],
  ['jitter_ms', 'Jitter (ms)'], ['handover_count', 'Handovers'],
  ['ping_pong_count', 'Ping-pong handovers'], ['interruption_ms', 'Probe gap bound (ms)'],
];

async function compareRuns(runs) {
  const selectors = ['ssf', 'adaptive'].map(algorithm => {
    const select = $('compare-' + algorithm);
    const eligible = runs.filter(run => run.algorithm === algorithm && run.status === 'completed' && run.evidence === 'emulator');
    const ids = eligible.map(run => String(run.experiment_id));
    if (select.dataset.ids !== ids.join(',')) {
      const previous = select.value;
      select.replaceChildren(...eligible.map(run => option(run.experiment_id,
        `#${run.experiment_id} · ${run.scenario} · seed ${run.random_seed} · ${JSON.parse(run.configuration).station_count} nodes${run.interactive ? ' · manual' : ''}`)));
      if (!ids.length) select.append(option('', 'No completed runs'));
      if (ids.includes(previous)) select.value = previous;
      select.disabled = !ids.length;
      select.dataset.ids = ids.join(',');
    }
    return select;
  });
  const ids = selectors.map(select => select.value);
  const key = ids.join('/');
  if (key === comparisonKey) return;
  rows('comparison-rows', []);
  for (const chart of comparisonCharts) chart.destroy();
  comparisonCharts = [];
  $('comparison-charts').replaceChildren();
  const labels = ['SSF', 'Adaptive'].map((name, i) => ids[i] ? `${name} #${ids[i]}` : name);
  $('ssf-heading').textContent = labels[0];
  $('adaptive-heading').textContent = labels[1];
  if (!ids.every(Boolean)) {
    $('comparison-status').textContent = 'Complete an SSF run and an Adaptive run to compare their results.';
    comparisonKey = key;
    return;
  }
  comparisonKey = null;
  $('comparison-status').textContent = 'Loading results…';
  const results = await Promise.all(ids.map(id => api('/api/results/' + id)));
  if (selectors.some((select, i) => select.value !== ids[i])) return;
  const [left, right] = results.map(r => r.experiment);
  $('comparison-status').textContent = left.interactive || right.interactive
    ? 'Manual movement can affect this comparison.'
    : left.configuration === right.configuration && left.random_seed === right.random_seed
      ? 'Both runs used the same settings and seed.'
      : 'These runs used different settings or seeds.';
  rows('comparison-rows', comparisonFields.map(([field, label]) => [label, ...results.map(r => r[field])]));
  if (window.Chart) for (const [field, label] of comparisonFields) {
    const box = document.createElement('div'), canvas = document.createElement('canvas');
    box.append(canvas); $('comparison-charts').append(box);
    comparisonCharts.push(new Chart(canvas, {type: 'bar', data: {labels,
      datasets: [{data: results.map(r => r[field]), backgroundColor: ['#687e98', '#087e8b']}]},
      options: {responsive: true, maintainAspectRatio: false, animation: false,
        plugins: {legend: {display: false}, title: {display: true, text: label}}}}));
  }
  comparisonKey = key;
}
for (const id of ['compare-ssf', 'compare-adaptive']) $(id).onchange = poll;

async function poll() {
  if (busy) {refreshAgain = true; return;} busy = true;
  try {
    const [health, runs] = await Promise.all([api('/api/health'), api('/api/experiments')]);
    if (experiments.some(run => String(run.experiment_id) === selected) &&
        !runs.some(run => String(run.experiment_id) === selected)) selected = '';
    experiments = runs; workerReady = health.worker_ready;
    const active = runs.find(run => activeStates.includes(run.status));
    if (firstPoll && active) {selected = String(active.experiment_id); loadRunSettings(active);}
    firstPoll = false;
    $('health').textContent = workerReady ? 'Emulator worker ready' : 'Dashboard ready · emulator worker offline';
    $('experiment').replaceChildren(option('', 'New experiment · arrange nodes'));
    for (const run of runs) $('experiment').append(option(run.experiment_id, `#${run.experiment_id} · ${run.scenario} · ${run.algorithm} · ${run.status}${run.interactive ? ' · manual' : ''}`));
    $('experiment').value = selected;
    const selection = selected, run = runs.find(r => String(r.experiment_id) === selection);
    let nodes = [], aps = [], events = [];
    if (run) {
      const query = `?experiment_id=${selection}`;
      [nodes, aps, events] = await Promise.all([api('/api/nodes' + query), api('/api/access-points' + query), api('/api/handovers' + query)]);
      if (selection !== selected) {refreshAgain = true; return;}
      view = {nodes, aps, config: JSON.parse(run.configuration), run};
      if (!activeStates.includes(run.status)) for (const key of pendingMoves.keys()) if (key.startsWith(`${selection}:`)) pendingMoves.delete(key);
      topology(aps, nodes, events);
      $('run-status').textContent = `${run.status}${run.error ? ' · ' + run.error : ''} · ${view.config.station_count} nodes${run.interactive ? ' · manual run' : ''}`;
      $('freshness').textContent = nodes.length ? `Last observation: ${nodes.map(n => n.timestamp).sort().at(-1)}. ${nodes.length} stations.` : activeStates.includes(run.status) ? 'Waiting for station measurements.' : 'This run recorded no station measurements.';
      $('map-help').textContent = run.status === 'running' ? 'Drag an access point or station, or focus it and use arrow keys. Resume movement restarts station routes and keeps access points in place.' : 'Recorded topology. Choose New experiment to add or arrange nodes. Live dragging is available while a run is running.';
    } else if (view.run || !view.config) {preview();}
    updateControls();
    rows('node-rows', nodes.map(n => [n.name, n.ap_id, n.ip_address, n.rssi, n.latency_ms, n.run_packet_loss_pct, n.run_throughput_mbps, n.run_jitter_ms]));
    if (run?.status === 'failed' && run.error) {
      const tr = document.createElement('tr'), td = document.createElement('td');
      td.colSpan = 8; td.className = 'run-error'; td.textContent = `Run failed: ${run.error}`;
      tr.append(td); $('node-rows').append(tr);
    }
    rows('event-rows', events.map(e => [e.timestamp, e.experiment_id, e.algorithm, e.node_id, e.old_ap_id, e.new_ap_id, e.interruption_ms, e.reason]));
    const previousNode = $('node').value;
    $('node').replaceChildren(...nodes.map(n => option(n.node_id, n.name)));
    if (nodes.some(n => n.node_id === previousNode)) $('node').value = previousNode;
    const metrics = $('node').value && run ? await api(`/api/metrics/${$('node').value}?experiment_id=${selection}`) : [];
    if (selection !== selected) {refreshAgain = true; return;}
    // Update charts in place; rebuilding them every poll flickers and drops hover state.
    if (window.Chart && !latencyChart) latencyChart = new Chart($('latency-chart'), {type: 'line', data: {labels: [], datasets: [{label: 'Actual mean RTT (ms)', data: [], borderColor: '#087e8b', spanGaps: false}]}, options: {responsive: true, maintainAspectRatio: false, animation: false}});
    if (latencyChart) {
      latencyChart.data.labels = metrics.map(m => m.elapsed_s.toFixed(1));
      latencyChart.data.datasets[0].data = metrics.map(m => m.latency_ms);
      latencyChart.update('none');
    }
    $('connectivity').textContent = metrics.slice(-15).map(m => `${m.timestamp}: ${m.ap_id || 'disconnected'}`).join(' | ');
    if (!$('comparison').hidden) await compareRuns(runs);
  } catch (error) {$('message').textContent = error.message;} finally {
    busy = false;
    if (refreshAgain) {refreshAgain = false; queueMicrotask(poll);}
  }
}
function editDraft() {
  if (experiments.some(run => activeStates.includes(run.status))) return;
  if (Number($('station-count').value) < minimumNodes()) $('station-count').value = minimumNodes();
  if (!$('station-count').reportValidity()) return;
  cancelDrag(); selected = ''; $('experiment').value = '';
  draftPositions = Object.fromEntries(Object.entries(draftPositions).filter(([name]) => Number(name.slice(3)) <= Number($('station-count').value)));
  preview(); updateControls(); poll();
}
$('add-node').onclick = () => {$('station-count').value = Math.min(20, Number($('station-count').value || 5) + 1); editDraft();};
$('remove-node').onclick = () => {$('station-count').value = Math.max(minimumNodes(), Number($('station-count').value || 5) - 1); editDraft();};
for (const id of ['station-count', 'scenario', 'movement', 'seed', 'algorithm']) $(id).onchange = editDraft;
$('start').onclick = async () => {
  if (!$('seed').reportValidity() || !$('station-count').reportValidity()) return;
  starting = true; updateControls();
  const data = {algorithm: $('algorithm').value, scenario: $('scenario').value, random_seed: Number($('seed').value), station_count: Number($('station-count').value), mobility_mode: $('movement').value};
  if (Object.keys(draftApPositions).length) data.ap_positions = draftApPositions;
  if (data.mobility_mode === 'manual') data.initial_positions = Object.fromEntries(Array.from({length: data.station_count}, (_, i) => {
    const id = `sta${i + 1}`; return [id, draftPositions[id] || ($('scenario').value === 'congested' && i === 4 ? [40, 2] : [(i % 5) * 20, Math.floor(i / 5) * 8 + i % 5])];
  }));
  try {
    const result = await api('/api/simulation/start', data); selected = String(result.experiment_id);
    $('message').textContent = ''; $('movement-status').textContent = 'Starting the network. Wait for the mobile nodes to appear.';
  } catch (error) {$('message').textContent = error.message;} finally {starting = false; updateControls(); poll();}
};
$('stop').onclick = async () => {
  const run = experiments.find(r => String(r.experiment_id) === selected && ['queued', 'running'].includes(r.status));
  if (run) try {await api('/api/simulation/stop', {experiment_id: run.experiment_id}); poll();} catch (error) {$('message').textContent = error.message;}
};
$('resume-movement').onclick = async () => {
  if (!viewingLiveRun()) return;
  $('resume-movement').disabled = true;
  try {
    await api('/api/simulation/resume', {experiment_id: Number(selected)});
    for (const key of pendingMoves.keys()) if (key.startsWith(`${selected}:`)) pendingMoves.delete(key);
    $('movement-status').textContent = 'Stations will follow their routes again.';
    $('message').textContent = ''; poll();
  } catch (error) {$('message').textContent = error.message; updateControls();}
};
$('experiment').onchange = () => {
  cancelDrag(); selected = $('experiment').value;
  const run = experiments.find(r => String(r.experiment_id) === selected);
  if (run) loadRunSettings(run);
  else preview();
  updateControls();
  $('movement-status').textContent = selected ? 'Showing the selected experiment.' : 'Preparing a new topology.';
  poll();
};
$('node').onchange = poll;
window.addEventListener('hashchange', () => {route(); poll();});
document.addEventListener('keydown', () => {keyboardFocus = true;}, true);
document.addEventListener('pointerdown', () => {keyboardFocus = false;}, true);
route(); preview(); updateControls(); poll(); setInterval(poll, 2000);

const $view = document.getElementById('view');
let stream = null, poll = null, filter = 'all', search = '';

const esc = v => String(v ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const money = (v, c) => v == null ? '—' : new Intl.NumberFormat('en-US', {style: 'currency', currency: c || 'USD'}).format(v);
const when = iso => iso ? new Date(iso).toLocaleString([], {month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit'}) : '—';
const shortModel = m => String(m || '').split('/').pop();
const LABEL = {APPROVED: 'Approved', NEEDS_REVIEW: 'Needs review', REJECTED: 'Rejected'};
const api = async (path, opts) => {
  const r = await fetch(path, opts);
  if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || `Request failed (${r.status})`);
  return r.json();
};
const post = (path, body) => api(path, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: body ? JSON.stringify(body) : undefined});

function toast(text) {
  const t = document.getElementById('toast');
  t.textContent = text; t.hidden = false;
  clearTimeout(t._t); t._t = setTimeout(() => t.hidden = true, 4500);
}

function badge(run) {
  if (run.state === 'queued' || run.state === 'running') return `<span class="status s-RUNNING">${run.state === 'queued' ? 'Queued' : 'Running'}</span>`;
  const s = run.final_status || 'NEEDS_REVIEW';
  return `<span class="status s-${s}">${LABEL[s]}</span>${run.final_status !== run.decision_status ? '<span class="by">by a reviewer</span>' : ''}`;
}

async function refreshQueue() {
  const runs = await api('/api/runs');
  const n = runs.filter(r => r.final_status === 'NEEDS_REVIEW').length;
  const el = document.getElementById('queue-count');
  el.hidden = !n; el.textContent = n;
  return runs;
}

function kpis(runs) {
  const done = runs.filter(r => r.final_status);
  const count = s => done.filter(r => r.final_status === s).length;
  const auto = done.filter(r => r.decision_status === 'APPROVED').length;
  const values = {};
  done.filter(r => r.final_status === 'APPROVED' && r.total != null).forEach(r => { const c = r.currency || 'USD'; values[c] = (values[c] || 0) + r.total; });
  const valueText = Object.entries(values).map(([c, v]) => money(v, c)).join(' + ') || '—';
  const held = done.filter(r => r.final_status === 'NEEDS_REVIEW' && r.total != null);
  const heldValues = {};
  held.forEach(r => { const c = r.currency || 'USD'; heldValues[c] = (heldValues[c] || 0) + r.total; });
  const timed = done.filter(r => r.duration_ms != null);
  const avg = timed.length ? timed.reduce((a, r) => a + r.duration_ms, 0) / timed.length / 1000 : null;
  return `<div class="kpis">
    <div class="kpi"><b>${done.length}</b><span>Invoices processed</span><small>${avg == null ? 'No runs yet' : `${avg.toFixed(1)}s average to decide`}</small></div>
    <div class="kpi"><b>${done.length ? Math.round(auto / done.length * 100) + '%' : '—'}</b><span>Approved with no person</span><small>${auto} of ${done.length}</small></div>
    <div class="kpi"><b>${count('NEEDS_REVIEW')}</b><span>Waiting for a person</span><small>${Object.entries(heldValues).map(([c, v]) => money(v, c)).join(' + ') || 'Queue is clear'}</small></div>
    <div class="kpi"><b>${count('REJECTED')}</b><span>Rejected</span><small>Not paid</small></div>
    <div class="kpi"><b style="font-size:${valueText.length > 14 ? '1.05' : '1.65'}rem;line-height:2.45rem">${valueText}</b><span>Approved value</span><small>Including tax</small></div>
  </div>`;
}

function tableRows(runs) {
  return runs.map(r => `<tr class="link" onclick="location.hash='#/run/${r.id}'">
    <td>${badge(r)}</td>
    <td><strong>${esc(r.vendor) || '<span class="dim">Unknown</span>'}</strong><span class="by">${esc(r.filename)}</span></td>
    <td class="mono">${esc(r.invoice_number) || '<span class="missing">Missing</span>'}</td>
    <td class="mono">${esc(r.po_number) || '<span class="dim">—</span>'}</td>
    <td class="num">${money(r.total, r.currency)}</td>
    <td>${esc(r.owner && r.final_status === 'NEEDS_REVIEW' ? r.owner : '') || '<span class="dim">—</span>'}</td>
    <td class="dim">${when(r.created_at)}</td>
  </tr>`).join('');
}
const TABLE_HEAD = `<thead><tr><th>Status</th><th>Vendor</th><th>Invoice</th><th>PO</th><th class="num">Total</th><th>Waiting on</th><th>Received</th></tr></thead>`;

async function dashboard() {
  const runs = await refreshQueue();
  if (location.hash.replace(/^#/, '') !== '/' && location.hash !== '') return;
  const q = search.toLowerCase();
  const shown = runs.filter(r => (filter === 'all' || r.final_status === filter) &&
    (!q || [r.vendor, r.invoice_number, r.po_number, r.filename].some(v => (v || '').toLowerCase().includes(q))));
  const focused = document.activeElement && document.activeElement.id === 'search';
  $view.innerHTML = `<div class="head"><div><h1>Invoice dashboard</h1>
      <p class="sub">Every invoice processed, what was decided, and who needs to act.</p></div>
      <div class="row"><button class="btn quiet" id="reset">Reset demo</button></div></div>
    ${kpis(runs)}
    <div class="tools"><div class="seg">${[['all','All'],['APPROVED','Approved'],['NEEDS_REVIEW','Needs review'],['REJECTED','Rejected']]
      .map(([k, l]) => `<button data-f="${k}" class="${filter === k ? 'on' : ''}">${l}</button>`).join('')}</div>
      <input id="search" type="search" aria-label="Search" placeholder="Search vendor, invoice or PO" value="${esc(search)}"></div>
    ${runs.length ? `<div class="tablewrap"><table>${TABLE_HEAD}<tbody>${tableRows(shown)}</tbody></table>
      ${shown.length ? '' : '<div class="empty">Nothing matches this filter.</div>'}</div>`
      : `<div class="card empty"><h3>No invoices yet</h3><p>Upload a PDF or run the prepared samples to fill this page.</p><a class="btn primary" href="#/new">Process invoices</a></div>`}`;
  $view.querySelectorAll('[data-f]').forEach(b => b.onclick = () => { filter = b.dataset.f; dashboard(); });
  const s = document.getElementById('search');
  s.oninput = () => { search = s.value; dashboard(); };
  if (focused) { s.focus(); s.setSelectionRange(s.value.length, s.value.length); }
  document.getElementById('reset').onclick = async () => {
    if (!confirm('Delete all runs and restore the starting data?')) return;
    await post('/api/reset'); toast('Demo data restored.'); dashboard();
  };
  if (runs.some(r => r.state === 'queued' || r.state === 'running')) poll = setTimeout(dashboard, 1000);
}

async function reviewQueue() {
  const runs = (await refreshQueue()).filter(r => r.final_status === 'NEEDS_REVIEW');
  const groups = {};
  runs.forEach(r => (groups[r.owner || 'AP team'] ||= []).push(r));
  $view.innerHTML = `<div class="head"><div><h1>Review queue</h1><p class="sub">Invoices the process would not decide alone, grouped by who should act.</p></div></div>
    ${runs.length ? Object.entries(groups).map(([owner, list]) => `<h2 class="tabs-title">${esc(owner)} · ${list.length}</h2>
      <div class="tablewrap"><table>${TABLE_HEAD}<tbody>${tableRows(list)}</tbody></table></div>`).join('')
      : `<div class="card empty"><h3>Queue is clear</h3><p>Nothing is waiting for a person.</p></div>`}`;
}

async function newRun() {
  const samples = await api('/api/samples');
  $view.innerHTML = `<div class="head"><div><h1>Process invoices</h1><p class="sub">Upload any invoice PDF, or run a prepared scenario. Nothing is paid or sent: this produces a decision and a draft reply.</p></div></div>
    <div class="stack">
    <label class="drop" id="drop"><input type="file" id="file" accept="application/pdf,.pdf" multiple>
      <b>Drop invoice PDFs here, or click to choose</b><div class="dim">Clean or scanned, up to 15 MB each. Several files run one after another.</div></label>
    <div class="card"><div class="head" style="margin-bottom:.8rem"><h2 style="margin:0">Prepared scenarios</h2>
      <button class="btn" id="runall">Run all ${samples.length} in order</button></div>
      ${samples.map(s => `<div class="sample"><div><span class="group">${esc(s.group)}</span><br><strong>${esc(s.title)}</strong></div>
        <p>${esc(s.why)}</p>
        <div class="acts"><span class="status s-${s.expected}">Expect: ${LABEL[s.expected]}</span>
          <a class="btn quiet" href="/api/samples/${s.key}/file" target="_blank" rel="noopener">View PDF</a>
          <button class="btn primary" data-run="${s.key}">Run</button></div></div>`).join('')}
    </div></div>`;
  $view.querySelectorAll('[data-run]').forEach(b => b.onclick = async () => {
    const {id} = await post(`/api/samples/${b.dataset.run}/run`);
    location.hash = `#/run/${id}`;
  });
  document.getElementById('runall').onclick = async () => { await post('/api/samples/run-all'); location.hash = '#/'; };
  const upload = async files => {
    if (!files.length) return;
    const form = new FormData();
    [...files].forEach(f => form.append('files', f));
    try {
      const {ids} = await api('/api/runs', {method: 'POST', body: form});
      location.hash = ids.length === 1 ? `#/run/${ids[0]}` : '#/';
    } catch (e) { toast(e.message); }
  };
  const drop = document.getElementById('drop');
  document.getElementById('file').onchange = e => upload(e.target.files);
  drop.ondragover = e => { e.preventDefault(); drop.classList.add('over'); };
  drop.ondragleave = () => drop.classList.remove('over');
  drop.ondrop = e => { e.preventDefault(); drop.classList.remove('over'); upload(e.dataTransfer.files); };
}

const MARK = {pass: '✓', note: '!', review: '!', reject: '✕', skipped: '–'};
const DOT = {done: '✓', warn: '!', fail: '✕'};

function stepHtml(s, open) {
  const checks = s.checks || [];
  const text = s.detail && s.detail.text;
  const notes = (s.detail && s.detail.notes) || [];
  const ai = s.key === 'extract' && s.detail && s.detail.ai;
  const hasMore = checks.length || text || notes.length;
  return `<li class="step ${s.status}"><span class="dot" aria-hidden="true">${DOT[s.status] || ''}</span>
    <div class="step-head"><span>${esc(s.label)}</span><span class="ms">${s.ms != null ? s.ms + ' ms' : ''}</span></div>
    ${s.summary ? `<div class="step-sum">${esc(s.summary)}</div>` : ''}
    ${ai && ai.used ? `<div class="chip">AI reader · ${esc(shortModel(ai.model))}${ai.saw_page_image ? ' · looked at the page image' : ''}${ai.flags ? ` · ${ai.flags} risk flag${ai.flags > 1 ? 's' : ''}` : ''}</div>` : ''}
    ${hasMore ? `<details data-k="${s.key}" ${open.has(s.key) ? 'open' : ''}><summary>Details</summary>
      ${checks.map(c => `<div class="chk ${c.outcome}"><i aria-label="${c.outcome}">${MARK[c.outcome]}</i><div><strong>${esc(c.title)}</strong><br>${esc(c.message)}</div></div>`).join('')}
      ${notes.map(n => `<div class="dim">${esc(n)}</div>`).join('')}
      ${text ? `<pre class="raw">${esc(text)}</pre>` : ''}</details>` : ''}</li>`;
}

function fieldsCard(run) {
  const ex = run.extracted;
  if (!ex || !ex.method) return '';
  const c = ex.confidence || {};
  const evidence = ex.evidence || {};
  const extract = (run.stages || []).find(s => s.key === 'extract');
  const ai = extract && extract.detail && extract.detail.ai;
  const notes = ex.notes || [];
  const row = (label, key, fmt) => {
    const v = ex[key];
    const low = v != null && c[key] != null && c[key] < 0.7;
    const byAi = v != null && String(evidence[key] || '').startsWith('model');
    return `<dt>${label}</dt><dd>${v == null ? '<span class="missing">Not found</span>' : esc(fmt ? fmt(v) : v)}${byAi ? '<span class="aitag" title="Read by the AI and found in the document">AI</span>' : ''}${low ? '<span class="lowc">check this</span>' : ''}</dd>`;
  };
  const cur = ex.currency;
  const m = v => money(v, cur);
  const tax = ex.tax_inclusive ? `Inside the total${ex.tax_rate != null ? ` at ${ex.tax_rate}%` : ''}` : (ex.tax_amount != null ? `Shown separately` : 'None shown');
  const lines = ex.line_items || [];
  const readBy = ai && ai.used
    ? `Rules and AI (${esc(shortModel(ai.model))})${ai.saw_page_image ? ', page image included' : ''}`
    : 'Rule parser only';
  const aiNote = ai && ai.used
    ? (notes.length
        ? `<div class="aibox"><b>How the AI was checked</b>${notes.map(n => `<div>${esc(n)}</div>`).join('')}</div>`
        : '<div class="aibox"><b>How the AI was checked</b><div>Every value the AI gave was found in the document, or matched the rules.</div></div>')
    : '';
  return `<div class="card"><h2>What we read from the invoice</h2>
    <dl class="fields">${row('Vendor', 'vendor_name')}${row('Invoice no.', 'invoice_number')}${row('Invoice date', 'invoice_date')}
    <dt>PO reference</dt><dd>${ex.po_number ? esc(ex.po_number) : '<span class="dim">None quoted</span>'}</dd>
    ${ex.subtotal != null ? row('Subtotal', 'subtotal', m) : ''}${ex.tax_amount != null ? row('Tax', 'tax_amount', m) : ''}${row('Total', 'total', m)}
    <dt>Tax treatment</dt><dd>${tax}</dd>
    ${ex.bank_account ? `<dt>Bank account</dt><dd class="mono">…${esc(String(ex.bank_account).slice(-4))}</dd>` : ''}
    <dt>Read by</dt><dd>${readBy}</dd></dl>
    ${aiNote}
    ${lines.length ? `<table style="margin-top:.8rem"><thead><tr><th style="padding-left:0">Line item</th><th class="num">Qty</th><th class="num">Unit</th><th class="num">Amount</th></tr></thead><tbody>
      ${lines.map(l => `<tr><td style="padding-left:0">${esc(l.description)}</td><td class="num">${l.qty}</td><td class="num">${m(l.unit_price)}</td><td class="num">${m(l.amount)}</td></tr>`).join('')}</tbody></table>` : ''}
  </div>`;
}

function poCard(v) {
  if (!v) return '';
  const cur = v.currency, m = x => money(x, cur);
  const net = v.this_invoice || 0;
  const scale = Math.max(v.po_net, v.billed + v.pending + net) || 1;
  const pct = x => (x / scale * 100).toFixed(2);
  const over = v.billed + net - v.po_net > v.tolerance;
  return `<div class="card"><h2>Purchase order</h2>
    <div><strong class="mono">${esc(v.po_number)}</strong>${v.source === 'suggested' ? ' <span class="status s-NEEDS_REVIEW">Suggested, not quoted</span>' : ''}</div>
    <div class="dim">${esc(v.description)} · Buyer: ${esc(v.buyer_owner)}</div>
    <div class="bar" role="img" aria-label="PO use"><span class="b1" style="width:${pct(v.billed)}%"></span><span class="b2" style="width:${pct(v.pending)}%"></span><span class="b3 ${over ? 'over' : ''}" style="width:${pct(net)}%"></span></div>
    <div class="legend">
      <span><i class="key" style="background:#7c8b92"></i>Already billed <b>${m(v.billed)}</b></span>
      ${v.pending ? `<span><i class="key" style="background:#d5ab63"></i>On hold <b>${m(v.pending)}</b></span>` : ''}
      <span><i class="key" style="background:${over ? 'var(--bad)' : 'var(--accent)'}"></i>This invoice <b>${v.this_invoice == null ? '—' : m(net)}</b></span>
      <span>PO amount <b>${m(v.po_net)}</b></span><span>Allowed over <b>${m(v.tolerance)}</b></span></div>
    ${v.tax_note ? `<p class="dim" style="margin:.6rem 0 0;font-size:.87rem">Amounts are before tax. ${esc(v.tax_note)}</p>` : ''}
  </div>`;
}

function verdict(run) {
  const d = run.decision;
  if (!d) {
    if (run.state === 'failed') return `<div class="verdict NEEDS_REVIEW"><h1>Held: run was interrupted</h1><p>The server restarted during this run. Nothing was approved. Please process the file again.</p></div>`;
    return `<div class="verdict"><h2>Decision</h2><p class="waiting">${run.state === 'queued' ? 'Waiting for earlier invoices to finish.' : 'Working through the checks…'}</p></div>`;
  }
  const r = run.review;
  const final = run.final_status;
  const x = d.explanation;
  // One summary only. When the AI wrote it (and passed the guards) it is tagged, and the rule wording is one click away.
  const note = !r && x && x.source === 'llm'
    ? `<div class="aisum"><span class="aitag">AI</span> Summary written by AI from the rule results. The rules made the decision.
        <details><summary>Show the rule wording</summary>${esc(d.summary_rules || '')}</details></div>`
    : '';
  return `<div class="verdict ${final}">
    <h1>${r ? (r.action === 'approve' ? 'Approved by reviewer' : 'Rejected by reviewer') : esc(d.headline)}</h1>
    <p>${r ? 'The process held this invoice for the reason below. A person then made the final decision.' : esc(d.summary)}</p>
    ${note}
    ${d.reasons.length ? `<ul class="reasons">${d.reasons.map(x => `<li><small>${esc(x.title)}${x.owner ? ' · ' + esc(x.owner) : ''}</small>${esc(x.message)}</li>`).join('')}</ul>` : ''}
    ${r ? `<div class="next"><b>${esc(r.reviewer)}</b> decided on ${when(r.at)}: “${esc(r.note)}”</div>` : `<div class="next"><b>Next step:</b> ${esc(d.next_action)}</div>`}
  </div>`;
}

function reviewCard(run) {
  if (run.final_status !== 'NEEDS_REVIEW' || run.review || !run.decision) return '';
  return `<div class="card"><h2>Your decision</h2><form class="form" id="review">
    <div class="grid2"><label>Your name<input name="reviewer" required autocomplete="name" value="${esc(localStorage.reviewer || '')}"></label>
    <label>Reason (saved to the audit trail)<input name="note" required placeholder="For example: called vendor, confirmed new account"></label></div>
    <div class="row"><button class="btn good" name="action" value="approve">Approve for payment</button>
    <button class="btn danger" name="action" value="reject">Reject</button></div></form></div>`;
}

function emailCard(run) {
  const e = run.decision && run.decision.email;
  if (!e || run.review) return '';
  return `<div class="card"><h2>Draft reply to vendor · not sent</h2>
    <div><span class="dim">To:</span> ${esc(e.to)}<br><span class="dim">Subject:</span> ${esc(e.subject)}</div>
    <div class="mail">${esc(e.body)}</div>
    <button class="btn" id="copy">Copy text</button></div>`;
}

function renderRun(run) {
  if (location.hash !== `#/run/${run.id}`) return;
  const open = new Set([...$view.querySelectorAll('details[open]')].map(d => d.dataset.k));
  const y = window.scrollY;
  const pipe = document.getElementById('steps');
  if (pipe) {
    pipe.innerHTML = run.stages.map(s => stepHtml(s, open)).join('');
    document.getElementById('main-col').innerHTML = mainCol(run);
    document.getElementById('run-sub').textContent = runSub(run);
  } else {
    $view.innerHTML = `<div class="head"><div><h1 style="overflow-wrap:anywhere">${esc(run.filename)}</h1><p class="sub" id="run-sub">${esc(runSub(run))}</p></div>
      <a class="btn" href="#/">Back to dashboard</a></div>
      <div class="run"><div class="card pipe"><h2>Live run</h2><ol class="steps" id="steps">${run.stages.map(s => stepHtml(s, open)).join('')}</ol></div>
      <div class="stack" id="main-col">${mainCol(run)}</div></div>`;
  }
  wire(run);
  window.scrollTo(0, y);
}

const runSub = run => `Received ${when(run.created_at)}${run.duration_ms != null ? ` · decided in ${(run.duration_ms / 1000).toFixed(2)}s` : ''}`;

function mainCol(run) {
  return `${verdict(run)}${reviewCard(run)}
    <div class="grid2">${fieldsCard(run)}<div class="stack">${poCard(run.decision && run.decision.po_view)}${emailCard(run)}</div></div>
    <details class="card" id="doc"><summary style="cursor:pointer;font-weight:600">Original invoice</summary><iframe class="pdf" title="Invoice PDF" loading="lazy" src="/api/runs/${run.id}/file"></iframe></details>`;
}

function wire(run) {
  const form = document.getElementById('review');
  if (form) form.onsubmit = async e => {
    e.preventDefault();
    const data = new FormData(form);
    localStorage.reviewer = data.get('reviewer');
    try {
      const updated = await post(`/api/runs/${run.id}/review`, {action: e.submitter.value, reviewer: data.get('reviewer'), note: data.get('note')});
      renderRun(updated); refreshQueue();
    } catch (err) { toast(err.message); }
  };
  const copy = document.getElementById('copy');
  if (copy) copy.onclick = async () => {
    const m = run.decision.email;
    await navigator.clipboard.writeText(`To: ${m.to}\nSubject: ${m.subject}\n\n${m.body}`);
    toast('Copied.');
  };
}

function runView(id) {
  stream = new EventSource(`/api/runs/${id}/stream`);
  stream.onmessage = e => renderRun(JSON.parse(e.data));
  stream.addEventListener('end', () => { stream.close(); refreshQueue(); });
  stream.onerror = () => { stream.close(); $view.querySelector('#steps') || ($view.innerHTML = '<div class="card empty"><h3>Run not found</h3><a class="btn" href="#/">Back to dashboard</a></div>'); };
}

async function dataView() {
  const d = await api('/api/reference');
  const p = d.policy;
  const aiOn = d.ai_enabled ?? d.claude_enabled;
  const models = d.ai_models ? `${shortModel(d.ai_models.text)} for text, ${shortModel(d.ai_models.vision)} for page images` : '';
  const rules = [
    ['Allowed over PO', `The smaller of ${p.tolerance_pct}% or ${money(p.tolerance_abs)}`],
    ['Automatic approval limit', `Under ${money(p.auto_approve_limit)}`],
    ['Possible duplicate', `Same vendor and amount, and within ${p.duplicate_window_days} days or the number is extended`],
    ['Tax rate difference allowed', `${p.tax_rate_tolerance_pts} points`],
    ['Lowest confidence to trust a key field', `${Math.round(p.min_field_confidence * 100)}%`],
    ['Suggest a PO from', `${Math.round(p.implied_po_min_score * 100)}% fit. Always needs a person`],
    ['Invoice age limit', `${p.max_invoice_age_days} days`],
  ];
  $view.innerHTML = `<div class="head"><div><h1>Vendors, POs &amp; rules</h1><p class="sub">The procurement data and policy each invoice is checked against. Sample data for ${esc(p.buyer_name)}.</p></div></div>
    <div class="grid2" style="margin-bottom:1rem"><div class="card"><h2>Approval rules</h2><dl class="fields">${rules.map(([a, b]) => `<dt>${a}</dt><dd>${esc(b)}</dd>`).join('')}</dl></div>
    <div class="card"><h2>Who decides</h2><p style="margin-top:0"><b>Rules decide.</b> The AI reads messy invoices, raises fraud warnings and explains each decision in plain words. Anything it reads must be found in the document, and a warning can only add a hold, never remove one.</p>
      <p class="dim" style="margin-bottom:0">AI reader: ${aiOn ? `on${models ? ' (' + esc(models) + ')' : ''}` : 'off, using the rule parser only'}. The worst check sets the outcome: any reject rejects; any review holds; otherwise approve.</p></div></div>
    <h2 class="tabs-title">Purchase orders</h2><div class="tablewrap"><table><thead><tr><th>PO</th><th>Vendor</th><th>For</th><th>Status</th><th class="num">PO amount</th><th class="num">Billed</th><th class="num">On hold</th><th class="num">Left</th></tr></thead><tbody>
    ${d.pos.map(x => `<tr><td class="mono">${esc(x.po_number)}</td><td>${esc(x.vendor)}</td><td class="dim">${esc(x.description)}</td><td>${esc(x.status)}</td>
      <td class="num">${money(x.net_amount, x.currency)}</td><td class="num">${money(x.billed, x.currency)}</td><td class="num">${money(x.pending, x.currency)}</td><td class="num">${money(x.net_amount - x.billed, x.currency)}</td></tr>`).join('')}</tbody></table></div>
    <h2 class="tabs-title">Approved vendors</h2><div class="tablewrap"><table><thead><tr><th>ID</th><th>Name</th><th>Status</th><th>Country</th><th>Bank account on file</th><th>Contact</th></tr></thead><tbody>
    ${d.vendors.map(v => `<tr><td class="mono">${esc(v.vendor_id)}</td><td>${esc(v.name)}</td><td>${esc(v.status)}</td><td>${esc(v.country)}</td><td class="mono">…${esc(v.bank_account.slice(-4))}</td><td class="dim">${esc(v.contact_email)}</td></tr>`).join('')}</tbody></table></div>`;
}

function route() {
  if (stream) { stream.close(); stream = null; }
  clearTimeout(poll);
  const hash = location.hash.replace(/^#/, '') || '/';
  const section = hash.startsWith('/review') ? 'review' : hash.startsWith('/data') ? 'data' : hash === '/' ? 'dashboard' : '';
  document.querySelectorAll('[data-nav]').forEach(a => a.classList.toggle('on', a.dataset.nav === section));
  $view.innerHTML = '';
  window.scrollTo(0, 0);
  refreshQueue();
  const fail = e => { $view.innerHTML = `<div class="card empty"><h3>Something went wrong</h3><p>${esc(e.message)}</p></div>`; };
  if (hash.startsWith('/run/')) runView(hash.slice(5));
  else if (hash === '/new') newRun().catch(fail);
  else if (hash === '/review') reviewQueue().catch(fail);
  else if (hash === '/data') dataView().catch(fail);
  else dashboard().catch(fail);
}
window.addEventListener('hashchange', route);
route();
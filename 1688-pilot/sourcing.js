'use strict';
const $ = id => document.getElementById(id);
let categories = [], run = null, editing = null, busy = false, ready = false, pollDelay = 1500, revision = 0;
let page = 1, lastPage = 1;
const active = () => ['starting', 'waiting', 'working', 'stopping'].includes(run?.phase);
const selected = () => categories.find(c => c.id === Number($('category').value));
const say = text => { $('notice').textContent = text; };
async function api(path, method = 'GET', body) {
  const res = await fetch(path, {method, cache:'no-store', headers: method === 'GET' ? {} : {'Content-Type':'application/json', 'X-Pilot-Action':'1'}, body: body === undefined ? undefined : JSON.stringify(body)});
  const value = await res.json();
  if (!res.ok || value.code !== 0) throw Object.assign(new Error(value.msg || '请求失败'), {status: res.status});
  return value.data;
}
function controls() {
  const c = selected();
  $('start').disabled = !ready || busy || active() || !c;
  $('browser').disabled = busy || active();
  $('edit').disabled = !c;
  $('confirm').hidden = run?.phase !== 'waiting';
  $('skip').hidden = run?.phase !== 'waiting' || !run.can_skip;
  $('prev').disabled = busy || page <= 1;
  $('next').disabled = busy || page >= lastPage;
  $('stop').hidden = !active() || run?.phase === 'stopping';
  $('confirm').disabled = $('skip').disabled = $('stop').disabled = busy || !ready;
  $('plan').textContent = c ? `搜索：${c.keywords.join('、')} · 最多新增 ${c.limit} 条 · 价格 ${c.low}–${c.high ?? '不限'} 元 · 起批上限 ${c.max_moq ?? '不限'} · 排除词 ${c.exclude.join('、') || '无'}` : '暂无品类，请先新增。';
}
async function loadCategories(keep = $('category').value) {
  categories = (await api('/api/categories')).items;
  $('category').replaceChildren(...categories.map(c => new Option(c.name, c.id)));
  if (categories.some(c => String(c.id) === String(keep))) $('category').value = keep;
  controls();
}
function editor(c) {
  editing = c?.id ?? null;
  $('editor-title').textContent = c ? '编辑品类' : '新增品类';
  $('remove').hidden = !c;
  for (const [key, val] of Object.entries({name:c?.name, keywords:c?.keywords.join('，'), low:c?.low ?? '0', high:c?.high, max_moq:c?.max_moq, limit:c?.limit ?? 5, exclude:c?.exclude.join('，')})) $('form').elements[key].value = val ?? '';
  $('editor').hidden = false;
  $('form').elements.name.focus();
}
function node(tag, text, className) {
  const el = document.createElement(tag);
  if (text != null) el.textContent = text;
  if (className) el.className = className;
  return el;
}
const states = {starting:'启动中', waiting:'等待确认', working:'采集中', stopping:'停止中', stopped:'已停止', finished:'已完成', failed:'失败', history:'历史结果'};
const browsers = {safari:'Safari', edge:'Microsoft Edge'};
const details = {accessible:'详情可访问', unavailable:'详情失效', timeout:'访问超时', unconfirmed:'未确认'};
function show(data) {
  run = data.run;
  $('state').textContent = states[run?.phase] ?? '未启动';
  $('message').textContent = run ? `${run.category.name} · ${browsers[run.browser] ?? 'Safari'}：${run.message}` : '选择品类和浏览器后点击「开始采集」。';
  $('logs').textContent = run?.logs.join('\n') ?? '';
  $('log-panel').hidden = !run?.logs.length;
  page = Number.isSafeInteger(data.page) && data.page > 0 ? data.page : 1;
  lastPage = data.page_size > 0 ? Math.max(1, Math.ceil(data.total / data.page_size)) : 1;
  $('pager').hidden = lastPage === 1;
  $('page-info').textContent = `第 ${page} / ${lastPage} 页`;
  $('total').textContent = `${data.total} 条`;
  const rows = data.items.map(item => {
    const row = node('tr'), cell = node('td'), product = node('div', null, 'product'), pic = node('div', null, 'picture'), descr = node('div');
    if (/^https:\/\/(?:[\w-]+\.)*alicdn\.com\//i.test(item.image_url ?? '')) {
      const img = node('img'); img.src = item.image_url; img.alt = ''; img.loading = 'lazy'; img.referrerPolicy = 'no-referrer'; pic.append(img);
    } else pic.textContent = '无图';
    descr.append(node('b', item.title), node('small', `${item.offer_id} · ${item.keyword}`));
    if (/^[1-9]\d{4,19}$/.test(item.offer_id) && item.url === `https://detail.1688.com/offer/${item.offer_id}.html`) {
      const link = node('a','打开 1688 ↗','source'); link.href = item.url; link.target = '_blank'; link.rel = 'noopener noreferrer'; descr.append(link);
    }
    if (pic.querySelector('img') && /^[1-9]\d{4,19}$/.test(item.offer_id)) {
      const link = node('a', '商品图片', 'source');
      link.href = `/product-image/${item.offer_id}`;
      descr.append(document.createTextNode(' '), link);
    }
    product.append(pic, descr); cell.append(product);
    row.append(cell, node('td', item.card_price ?? '—'), node('td', item.card_moq == null ? '—' : `${item.card_moq}${item.card_moq_unit ?? ''}`), node('td', `${details[item.detail_state] ?? '未确认'} · ${item.decision === 'excluded' ? '已排除' : '待复核'}`));
    return row;
  });
  $('rows').replaceChildren(...rows);
  controls();
}
async function refresh() {
  const token = ++revision;
  try {
    const requestedPage = Number.isSafeInteger(page) && page > 0 ? page : 1;
    const data = await api(`/api/sourcing/status?page=${requestedPage}`);
    if (token === revision) { ready = true; show(data); }
  } catch (err) {
    if (token !== revision) return;
    ready = false;
    $('state').textContent = '状态暂不可用';
    controls();
    throw err;
  }
}
async function poll() {
  try { if (!busy) await refresh(); pollDelay = 1500; }
  catch (err) { ready = false; controls(); $('message').textContent = `读取采集状态失败：${err.message}。将自动重试。`; pollDelay = 4000; }
  setTimeout(poll, pollDelay);
}
async function action(fn) {
  if (busy) return;
  ++revision; busy = true; controls(); say('');
  try { await fn(); } catch (err) { say(err.message); } finally { busy = false; controls(); }
}
$('category').onchange = controls;
$('new').onclick = () => editor(null);
$('edit').onclick = () => { if (selected()) editor(selected()); };
$('cancel').onclick = () => { $('editor').hidden = true; };
$('form').onsubmit = e => {
  e.preventDefault();
  const fields = new FormData(e.target), id = editing;
  const words = key => fields.get(key).split(/[,，\n]+/).map(w => w.trim()).filter(Boolean);
  const body = {name:fields.get('name').trim(), keywords:words('keywords'), low:fields.get('low'), high:fields.get('high') || null, max_moq:Number(fields.get('max_moq')) || null, limit:Number(fields.get('limit')), exclude:words('exclude')};
  action(async () => {
    const saved = await api(id ? `/api/categories/${id}` : '/api/categories', id ? 'PUT' : 'POST', body);
    await loadCategories(saved.id); $('editor').hidden = true; say('品类已保存。');
  });
};
$('remove').onclick = () => {
  const id = editing;
  if (id && window.confirm('删除这个品类？已采集的商品会保留。')) action(async () => { await api(`/api/categories/${id}`, 'DELETE'); await loadCategories(); $('editor').hidden = true; say('品类已删除。'); });
};
$('start').onclick = () => action(async () => { await api('/api/sourcing/start', 'POST', {category_id:selected().id, browser:$('browser').value}); page = 1; await refresh(); });
$('confirm').onclick = () => action(async () => { await api(`/api/sourcing/${run.run_id}/confirm`, 'POST'); await refresh(); });
$('prev').onclick = () => action(async () => { --page; await refresh(); });
$('next').onclick = () => action(async () => { ++page; await refresh(); });
$('skip').onclick = () => action(async () => { await api(`/api/sourcing/${run.run_id}/confirm?skip=true`, 'POST'); await refresh(); });
$('stop').onclick = () => action(async () => {
  const id = run.run_id;
  try {
    const state = await api(`/api/sourcing/${id}/stop`, 'POST');
    await refresh();
    if (!state.run_id && !active()) say('当前没有运行中的采集任务。');
  } catch (err) {
    if (err.status === 409) {
      await refresh();
      if (!active()) { say('当前没有运行中的采集任务。'); return; }
    }
    throw err;
  }
});
loadCategories().catch(err => say(`读取品类失败：${err.message}`));
poll();

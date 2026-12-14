'use strict';
const $ = id => document.getElementById(id);
const form = $('form');
let editing = null, busy = false;
const notice = message => { $('notice').textContent = message; };
function element(tag, text) {
  const el = document.createElement(tag);
  el.textContent = text;
  return el;
}
async function api(path = '', method = 'GET', body) {
  const response = await fetch(`/api/categories${path}`, {
    method, cache: 'no-store', headers: method === 'GET' ? {} : {'Content-Type':'application/json', 'X-Pilot-Action':'1'},
    body: body === undefined ? undefined : JSON.stringify(body)
  });
  const result = await response.json();
  if (!response.ok || result.code !== 0) {
    const fields = {name:'品类名称',keywords:'搜索词',low:'最低价',high:'最高价',max_moq:'最大起批量',limit:'新增上限',exclude:'排除词'};
    const names = [...new Set((result.data?.fields ?? []).map(path => fields[path.split('.')[1]]).filter(Boolean))];
    throw new Error(names.length ? `请检查：${names.join('、')}` : response.status === 422 ? '请检查配置，最高价不能低于最低价。' : result.msg || '操作失败');
  }
  return result.data;
}
function edit(item) {
  editing = item?.id ?? null;
  $('editor-title').textContent = item ? '编辑品类' : '新增品类';
  for (const [key, value] of Object.entries({name:item?.name, keywords:item?.keywords.join('，'), low:item?.low ?? '0', high:item?.high, max_moq:item?.max_moq, limit:item?.limit ?? 5, exclude:item?.exclude.join('，')})) {
    form.elements[key].value = value ?? '';
  }
  $('editor').hidden = false;
  $('editor').scrollIntoView({block:'nearest'});
  form.elements.name.focus();
}
async function load() {
  const {items} = await api();
  $('count').textContent = `${items.length} 个`;
  $('rows').replaceChildren(...items.map(item => {
    const row = element('tr', ''), name = element('td', '');
    name.append(element('b', item.name), element('small', item.keywords.join('、')));
    const controls = element('td', ''), buttons = element('div', '');
    buttons.className = 'actions';
    for (const [label, click] of [['编辑', () => action(async () => edit(await api(`/${item.id}`)))], ['删除', () => remove(item)]]) {
      const button = element('button', label);
      button.className = 'secondary';
      button.onclick = click;
      buttons.append(button);
    }
    controls.append(buttons);
    row.append(name, element('td', `${item.low}–${item.high ?? '不限'} 元 · 起批 ${item.max_moq ?? '不限'}`), element('td', item.exclude.join('、') || '—'), element('td', item.limit), controls);
    return row;
  }));
  if (!items.length) {
    const row = element('tr', ''), cell = element('td', '暂无品类。点击「新增品类」开始配置。');
    cell.colSpan = 5;
    row.append(cell);
    $('rows').append(row);
  }
}
async function action(fn) {
  if (busy) return;
  busy = true;
  notice('');
  try { await fn(); } catch (error) { notice(error.message); } finally { busy = false; }
}
function remove(item) {
  if (busy || !window.confirm(`删除「${item.name}」？已采集的商品和历史批次会保留。`)) return;
  action(async () => {
    await api(`/${item.id}`, 'DELETE');
    if (editing === item.id) $('editor').hidden = true;
    await load();
    notice('品类已删除。');
  });
}
$('new').onclick = () => { if (!busy) edit(null); };
$('cancel').onclick = () => { if (!busy) $('editor').hidden = true; };
form.onsubmit = event => {
  event.preventDefault();
  const fields = new FormData(form), id = editing;
  const words = key => fields.get(key).split(/[,，\n]+/).map(word => word.trim()).filter(Boolean);
  action(async () => {
    await api(id ? `/${id}` : '', id ? 'PUT' : 'POST', {
      name:fields.get('name').trim(), keywords:words('keywords'), low:fields.get('low'), high:fields.get('high') || null,
      max_moq:Number(fields.get('max_moq')) || null, limit:Number(fields.get('limit')), exclude:words('exclude')
    });
    $('editor').hidden = true;
    await load();
    notice('品类已保存。');
  });
};
action(load);

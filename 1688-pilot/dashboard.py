from datetime import date, timedelta
from html import escape
from pathlib import Path
import re
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener
from urllib.error import URLError

from fastapi import HTTPException, Query
from fastapi.responses import HTMLResponse, FileResponse, Response
import pymysql

STATES = {'pending': '待复核', 'approved': '已通过', 'excluded': '已排除'}
DETAIL = {'accessible': '详情可访问', 'unconfirmed': '未确认', 'unavailable': '详情失效', 'timeout': '访问超时'}
SIZE = 24
IMAGE_LIMIT = 10 * 1024 * 1024
OFFER_ID = re.compile(r'[1-9][0-9]{4,19}')
CANDIDATES = ''' FROM pilot_candidates AS p
    LEFT JOIN pilot_sourcing_runs AS r ON r.run_id = p.run_id
    LEFT JOIN pilot_categories AS c ON c.id = r.category_id'''
CATEGORY_NAME = "COALESCE(c.name, NULLIF(JSON_UNQUOTE(JSON_EXTRACT(r.config_json, '$.name')), 'null'))"


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def fetch_image(url):
    opener = build_opener(ProxyHandler({}), NoRedirect())
    try:
        with opener.open(Request(url, headers={'Accept': 'image/*'}), timeout=8) as remote:
            data = remote.read(IMAGE_LIMIT + 1)
    except (URLError, OSError, ValueError) as exc:
        raise HTTPException(502, '主图暂时无法下载，原链接可能已失效。') from exc
    if len(data) > IMAGE_LIMIT:
        raise HTTPException(502, '主图超过 10 MB，无法下载。')
    return data


def image_format(data):
    if data.startswith(b'\xff\xd8\xff'):
        kind, ext = 'jpeg', 'jpg'
    elif data.startswith(b'\x89PNG\r\n\x1a\n'):
        kind = ext = 'png'
    elif data.startswith((b'GIF87a', b'GIF89a')):
        kind = ext = 'gif'
    elif data[:4] == b'RIFF' and data[8:12] == b'WEBP':
        kind = ext = 'webp'
    elif data[4:12] in (b'ftypavif', b'ftypavis'):
        kind = ext = 'avif'
    else:
        raise HTTPException(502, '原链接没有返回支持的图片文件。')
    return kind, ext


def image_response(data, filename, *, attachment=False):
    kind, ext = image_format(data)
    disposition = 'attachment' if attachment else 'inline'
    return Response(data, media_type=f'image/{kind}', headers={
        'Content-Disposition': f'{disposition}; filename="{filename}.{ext}"',
        'X-Content-Type-Options': 'nosniff', 'Cache-Control': 'no-store',
    })


def text(value):
    return escape('—' if value is None or value == '' else str(value), quote=True)


def select_options(choices, selected):
    choices = dict(choices)
    if selected not in choices:
        choices[selected] = '当前条件（无可选记录）'
    return ''.join(f'<option value="{escape(key, quote=True)}"'
                   f'{" selected" if key == selected else ""}>{text(label)}</option>'
                   for key, label in choices.items())


def build_page(db, q, decision, page, product_id, clean_image, *, day=None, run_id='', category_id=''):
    day_value = day.isoformat() if day else ''

    def href(state=decision, target_page=1):
        params = dict(q=q, decision=state, day=day_value, run_id=run_id, category_id=category_id)
        params = {key: value for key, value in params.items() if value}
        if target_page > 1:
            params['page'] = target_page
        return text('/dashboard' + ('?' + urlencode(params) if params else ''))

    conditions, args = [], []
    if q:
        conditions.append('(LOCATE(%s, p.title) > 0 OR LOCATE(%s, p.keyword) > 0 OR LOCATE(%s, p.offer_id) > 0)')
        args.extend([q] * 3)
    if day:
        conditions.append('p.captured_at >= %s')
        args.append(day)
        if day < date.max:
            conditions.append('p.captured_at < %s')
            args.append(day + timedelta(days=1))
    if run_id:
        conditions.append('p.run_id = %s')
        args.append(run_id)
    if category_id == 'unclassified':
        conditions.append('r.category_id IS NULL')
    elif category_id:
        conditions.append('r.category_id = %s')
        args.append(int(category_id))
    where = ' WHERE ' + ' AND '.join(conditions) if conditions else ''
    with db() as cur:
        cur.execute('SELECT p.decision, COUNT(*) AS count' + CANDIDATES + where + ' GROUP BY p.decision', args)
        counts = {r['decision']: r['count'] for r in cur.fetchall()}
        count = counts.get(decision, 0) if decision else sum(counts.values())
        last = max(1, (count + SIZE - 1) // SIZE)
        page = min(page, last)
        if decision:
            where += (' AND ' if where else ' WHERE ') + 'p.decision = %s'
            args.append(decision)
        cur.execute('SELECT p.*, ' + CATEGORY_NAME + ' AS category_name' + CANDIDATES + where +
            ' ORDER BY p.captured_at DESC, p.offer_id DESC LIMIT %s OFFSET %s', [*args, SIZE, (page - 1) * SIZE])
        rows = cur.fetchall()
        cur.execute('SELECT id, name FROM pilot_categories ORDER BY name, id')
        categories = {'': '全部品类', **{str(row['id']): row['name'] for row in cur.fetchall()}}
        cur.execute('''SELECT b.run_id, r.category_id, ''' + CATEGORY_NAME + ''' AS category_name,
            COALESCE(r.started_at, b.first_capture) AS batch_time
            FROM (SELECT run_id, MIN(captured_at) AS first_capture FROM pilot_candidates GROUP BY run_id) AS b
            LEFT JOIN pilot_sourcing_runs AS r ON r.run_id = b.run_id
            LEFT JOIN pilot_categories AS c ON c.id = r.category_id
            ORDER BY batch_time DESC, b.run_id DESC''')
        batches = {'': '全部批次'}
        for batch in cur.fetchall():
            batch_id = batch['run_id']
            cid = batch['category_id']
            name = batch['category_name'] or (f'历史品类 #{cid}' if cid is not None else '未关联品类')
            if cid is not None:
                categories.setdefault(str(cid), f'{name}（历史）' if batch['category_name'] else name)
            batches[batch_id] = f'{batch["batch_time"]} · {name} · {batch_id[:8]}'
        categories['unclassified'] = '未关联品类'
    stats = [('全部商品', sum(counts.values()), ''), *((label, counts.get(k, 0), k) for k, label in STATES.items())]
    current_attr = ' aria-current="true"'
    cards = ''.join(f'<a class="stat {"active" if key == decision else ""}" href="{href(key)}"'
                    f'{current_attr if key == decision else ""}><span>{label}</span><strong>{n}</strong></a>'
                    for label, n, key in stats)
    body = []
    for row in rows:
        try:
            image = clean_image(row['image_url'])
            url = row['url'] if product_id(row['url']) == row['offer_id'] else None
        except ValueError:
            image = url = None
        picture = f'<img src="{text(image)}" loading="lazy" referrerpolicy="no-referrer" alt="">' if image else '<span>无图</span>'
        link = f'<a class="source" href="{text(url)}" target="_blank" rel="noopener noreferrer">打开 1688 ↗</a>' if url else ''
        image_tools = ''
        if image and OFFER_ID.fullmatch(row['offer_id']):
            image_page = f'/product-image/{row["offer_id"]}'
            picture = f'<a href="{image_page}" aria-label="查看商品图片">{picture}</a>'
            image_tools = f' <a class="source" href="{image_page}">商品图片</a>'
        key = row['decision']
        label = STATES.get(key, '未知')
        color = key if key in STATES else ''
        note = f'<small>{text(row["note"])}</small>' if row['note'] else ''
        confirmed = row['verified_price']
        shown = row['card_price']
        price = f'¥{text(confirmed)} <small>人工确认</small>' if confirmed is not None else (f'¥{text(shown)} <small>搜索展示价</small>' if shown else '—')
        moq = row['verified_moq'] if row['verified_moq'] is not None else row['card_moq']
        body.append(f'''<tr><td><div class="product"><div class="picture">{picture}</div><div><b>{text(row['title'])}</b>
            <small>{text(row['offer_id'])} · {text(row['keyword'])} · {text(row['category_name'] or '未关联品类')}</small>{link}{image_tools}</div></div></td>
            <td>{price}<small>起批量：{text(moq)}</small></td><td><span class="badge {color}">{label}</span>
            <small>{text(DETAIL.get(row['detail_state'], '未知'))}</small>{note}</td><td class="date">{text(row['captured_at'])}</td></tr>''')
    options = select_options({'': '全部状态', **STATES}, decision)
    if body:
        content = '<div class="table"><table><thead><tr><th>商品</th><th>价格与起批</th><th>复核状态</th><th>采集时间</th></tr></thead><tbody>' + ''.join(body) + '</tbody></table></div>'
    else:
        filtered = any((q, decision, day, run_id, category_id))
        title = '没有符合条件的商品' if filtered else '还没有采集记录'
        hint = '试试调整或清除筛选条件。' if filtered else '运行试点采集并完成 Safari 确认后，入库商品会显示在这里。'
        content = f'<div class="empty"><strong>{title}</strong><p>{hint}</p><a href="{href(target_page=page)}">刷新列表</a></div>'
    prev = f'<a href="{href(target_page=page - 1)}">上一页</a>' if page > 1 else ''
    nxt = f'<a href="{href(target_page=page + 1)}">下一页</a>' if page < last else ''
    return f'''<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
    <title>1688 商品后台</title><link rel="stylesheet" href="/dashboard.css"></head><body>
    <header><div class="wrap nav"><a href="/dashboard" class="brand"><span>1688</span> 货源工作台</a><nav><a href="/sourcing">货源采集</a> · <a href="/categories">品类管理</a> · <a href="/docs">接口文档 ↗</a></nav></div></header>
    <main class="wrap"><div class="intro"><div><p class="eyebrow">本地采集试点</p><h1>商品后台</h1><p>按 1688 商品编号自动去重，日期、批次和品类以商品入库记录为准。</p></div><a class="refresh" href="{href(target_page=page)}">刷新数据</a></div>
    <nav aria-label="按复核状态浏览" class="stats">{cards}</nav><section class="panel" aria-label="商品列表">
    <form class="filters" method="get" action="/dashboard"><label>搜索商品<input name="q" value="{text(q) if q else ''}" maxlength="120" placeholder="名称、采购词或商品编号"></label>
    <label>采集日期<input type="date" name="day" value="{day_value}"></label>
    <label class="batch-filter">采集批次<select name="run_id">{select_options(batches, run_id)}</select></label>
    <label>品类<select name="category_id">{select_options(categories, category_id)}</select></label>
    <label>复核状态<select name="decision">{options}</select></label><button type="submit">查询</button><a href="/dashboard">清除</a></form>
    {content}<footer><span>共 {count} 条 · 第 {page} / {last} 页</span><nav aria-label="分页">{prev}{nxt}</nav></footer></section></main></body></html>'''


def mount_dashboard(app, db, product_id, clean_image):
    @app.get('/dashboard.css', include_in_schema=False)
    def dashboard_css():
        return FileResponse(Path(__file__).with_name('dashboard.css'), media_type='text/css')

    @app.get('/dashboard', response_class=HTMLResponse, include_in_schema=False)
    def dashboard(q: str = Query('', max_length=120),
                  decision: str = Query('', pattern=r'^(|pending|approved|excluded)$'),
                  page: int = Query(1, ge=1),
                  day: str = Query('', pattern=r'^(|[0-9]{4}-[0-9]{2}-[0-9]{2})$'),
                  run_id: str = Query('', pattern=r'^(|[a-f0-9]{32})$'),
                  category_id: str = Query('', pattern=r'^(|unclassified|[1-9][0-9]{0,9})$')):
        headers = {'Cache-Control': 'no-store', 'Referrer-Policy': 'no-referrer',
                   'Content-Security-Policy': "default-src 'none'; style-src 'self'; img-src https://alicdn.com https://*.alicdn.com; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"}
        try:
            capture_day = date.fromisoformat(day) if day else None
        except ValueError as exc:
            raise HTTPException(422, '采集日期无效。') from exc
        try:
            return HTMLResponse(build_page(db, q.strip(), decision, page, product_id, clean_image,
                                           day=capture_day, run_id=run_id, category_id=category_id), headers=headers)
        except (pymysql.MySQLError, KeyError):
            return HTMLResponse('<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>数据库暂不可用</title><link rel="stylesheet" href="/dashboard.css"><main class="wrap intro"><div><h1>暂时无法读取商品</h1><p>请确认本地 MySQL 已启动，再刷新页面。</p><a href="/dashboard">重试</a></div></main></html>', status_code=503, headers=headers)

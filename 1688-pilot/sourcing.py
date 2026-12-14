"""Local category CRUD and an operator-controlled collection process."""
import json
import signal
import subprocess
import sys
import uuid
from collections import deque
from pathlib import Path
from threading import Lock, Thread
from typing import Annotated, Literal

import pymysql
from fastapi import HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, StringConstraints, field_validator, model_validator

from edge_session import BROWSER_NAMES
from sourcing_store import MAX_ITEMS

ROOT = Path(__file__).resolve().parent
Word = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
ACTIVE = {'starting', 'waiting', 'working', 'stopping'}


def mount_sourcing(app, db, result, Rules):
    lock = Lock()
    run = None
    child = None

    class Category(Rules):
        name: Name
        keywords: list[Word] = Field(min_length=1, max_length=3)
        exclude: list[Word] = Field(default_factory=list, max_length=30)
        limit: int = Field(default=5, ge=1, le=MAX_ITEMS)

        @field_validator('keywords', 'exclude')
        @classmethod
        def unique(cls, words):
            return list(dict.fromkeys(words))

        @model_validator(mode='after')
        def valid_range(self):
            if self.high is not None and self.high < self.low:
                raise ValueError('最高价不能低于最低价')
            return self

    class Start(BaseModel):
        category_id: int = Field(gt=0)
        browser: Literal['safari', 'edge'] = 'safari'

    def local_write(request):
        if request.url.hostname not in {'127.0.0.1', 'localhost'} or request.headers.get('x-pilot-action') != '1':
            raise HTTPException(403, '请从本机货源工作台操作')

    def category(row):
        return {'id': row['id'], 'name': row['name'], 'keywords': json.loads(row['keywords']),
                'low': str(row['min_price']), 'high': str(row['max_price']) if row['max_price'] is not None else None,
                'max_moq': row['max_moq'], 'exclude': json.loads(row['exclude_words']), 'limit': row['item_limit']}

    def get_category(cur, category_id):
        cur.execute('SELECT * FROM pilot_categories WHERE id=%s', (category_id,))
        row = cur.fetchone()
        if not row:
            raise HTTPException(404, '货源品类不存在')
        return category(row)

    def read_output(process, state):
        try:
            with process.stdout as stdout:
                for line in stdout:
                    line = line.rstrip()
                    with lock:
                        if line.startswith('PILOT_EVENT '):
                            event = json.loads(line[len('PILOT_EVENT '):])
                            if state['phase'] != 'stopping':
                                state.update(phase=event['phase'], message=event['message'], can_skip=event.get('can_skip', False))
                        elif line:
                            state['logs'].append(line[:500])
        finally:
            code = process.wait()
            with lock:
                stopped = state['phase'] == 'stopping'
                state.update(phase='stopped' if stopped else 'finished' if code == 0 else 'failed',
                             message='采集已停止。' if stopped else '采集已结束，请查看实际入库结果。' if code == 0 else '采集未完成，请查看日志。')
                process.stdin.close()

    def state_copy():
        return {**run, 'logs': list(run['logs'])} if run else None

    @app.get('/categories', include_in_schema=False)
    def categories_page():
        return FileResponse(ROOT / 'categories.html', headers={'Cache-Control': 'no-store',
            'Content-Security-Policy': "default-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'"})

    @app.get('/categories.js', include_in_schema=False)
    def categories_script():
        return FileResponse(ROOT / 'categories.js', media_type='application/javascript', headers={'Cache-Control': 'no-store'})

    @app.get('/sourcing', include_in_schema=False)
    def sourcing_page():
        return FileResponse(ROOT / 'sourcing.html', headers={'Cache-Control': 'no-store', 'Referrer-Policy': 'no-referrer',
            'Content-Security-Policy': "default-src 'self'; img-src https://alicdn.com https://*.alicdn.com; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'"})

    @app.get('/sourcing.js', include_in_schema=False)
    def sourcing_script():
        return FileResponse(ROOT / 'sourcing.js', media_type='application/javascript', headers={'Cache-Control': 'no-store'})

    @app.get('/api/categories')
    def list_categories():
        with db() as cur:
            cur.execute('SELECT * FROM pilot_categories ORDER BY id')
            return result({'items': [category(row) for row in cur.fetchall()]})

    @app.get('/api/categories/{category_id}')
    def read_category(category_id: int):
        with db() as cur:
            return result(get_category(cur, category_id))

    def store(values, category_id=None):
        args = (values.name, json.dumps(values.keywords, ensure_ascii=False), values.low, values.high,
                values.max_moq, json.dumps(values.exclude, ensure_ascii=False), values.limit)
        try:
            with db() as cur:
                if category_id is None:
                    cur.execute('''INSERT INTO pilot_categories
                        (name,keywords,min_price,max_price,max_moq,exclude_words,item_limit) VALUES (%s,%s,%s,%s,%s,%s,%s)''', args)
                    category_id = cur.lastrowid
                else:
                    cur.execute('''UPDATE pilot_categories SET name=%s,keywords=%s,min_price=%s,max_price=%s,
                        max_moq=%s,exclude_words=%s,item_limit=%s WHERE id=%s''', (*args, category_id))
                return result(get_category(cur, category_id), '品类已保存')
        except pymysql.IntegrityError as exc:
            if exc.args[0] == 1062:
                raise HTTPException(409, '已有同名品类') from exc
            raise

    @app.post('/api/categories', status_code=201)
    def create_category(values: Category, request: Request):
        local_write(request)
        return store(values)

    @app.put('/api/categories/{category_id}')
    def update_category(category_id: int, values: Category, request: Request):
        local_write(request)
        return store(values, category_id)

    @app.delete('/api/categories/{category_id}')
    def delete_category(category_id: int, request: Request):
        local_write(request)
        with db() as cur:
            cur.execute('DELETE FROM pilot_categories WHERE id=%s', (category_id,))
            if not cur.rowcount:
                raise HTTPException(404, '货源品类不存在')
        return result({'id': category_id}, '品类已删除，历史商品保留')

    @app.post('/api/sourcing/start', status_code=202)
    def start(values: Start, request: Request):
        nonlocal child, run
        local_write(request)
        with lock:
            if run and run['phase'] in ACTIVE:
                raise HTTPException(409, '已有网页采集任务，请先结束它')
            run_id = uuid.uuid4().hex
            with db() as cur:
                config = get_category(cur, values.category_id)
                cur.execute('INSERT INTO pilot_sourcing_runs (run_id,category_id,config_json) VALUES (%s,%s,%s)',
                            (run_id, values.category_id, json.dumps({**config, 'browser': values.browser}, ensure_ascii=False)))
            args = [sys.executable, '-u', str(ROOT / 'run_collect.py'), '--web-run', run_id,
                    '--browser', values.browser, '--limit', str(config['limit']), '--min-price', config['low']]
            args += ['--keyword=' + word for word in config['keywords']]
            args += ['--exclude=' + word for word in config['exclude']]
            if config['high'] is not None:
                args += ['--max-price', config['high']]
            if config['max_moq'] is not None:
                args += ['--max-moq', str(config['max_moq'])]
            run = {'run_id': run_id, 'category': config, 'browser': values.browser, 'phase': 'starting',
                   'message': f'正在打开 {BROWSER_NAMES[values.browser]}…', 'logs': deque(maxlen=30)}
            try:
                child = subprocess.Popen(args, cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                         stderr=subprocess.STDOUT, text=True, encoding='utf-8', errors='replace', bufsize=1)
            except OSError as exc:
                run.update(phase='failed', message='无法启动采集脚本，请检查 Python 环境。')
                raise HTTPException(500, run['message']) from exc
            Thread(target=read_output, args=(child, run), daemon=True).start()
            return result(state_copy(), '采集任务已启动')

    @app.get('/api/sourcing/status')
    def status(page: str = '1'):
        # Older tabs could keep sending page=undefined after a server update.
        try:
            page = max(1, int(page))
        except ValueError:
            page = 1
        page_size = 25
        with lock:
            state = state_copy()
        with db() as cur:
            if state is None:
                cur.execute('SELECT run_id,config_json FROM pilot_sourcing_runs ORDER BY started_at DESC, run_id DESC LIMIT 1')
                previous = cur.fetchone()
                if previous:
                    config = json.loads(previous['config_json'])
                    state = {'run_id': previous['run_id'], 'browser': config.pop('browser', 'safari'), 'category': config,
                             'phase': 'history', 'message': '最近一轮的已入库结果。', 'logs': []}
            items, total = [], 0
            if state:
                cur.execute('SELECT COUNT(*) AS total FROM pilot_sourcing_items WHERE run_id=%s', (state['run_id'],))
                total = cur.fetchone()['total']
                page = min(page, max(1, (total + page_size - 1) // page_size))
                cur.execute('SELECT * FROM pilot_sourcing_items WHERE run_id=%s ORDER BY captured_at,offer_id LIMIT %s OFFSET %s',
                            (state['run_id'], page_size, (page - 1) * page_size))
                items = cur.fetchall()
        return result({'run': state, 'items': items, 'total': total, 'page': page, 'page_size': page_size})

    @app.post('/api/sourcing/{run_id}/confirm')
    def confirm(run_id: str, request: Request, skip: bool = False):
        local_write(request)
        with lock:
            if not run or run['run_id'] != run_id or run['phase'] != 'waiting' or child.poll() is not None:
                raise HTTPException(409, '当前没有等待确认的采集步骤')
            if skip and not run.get('can_skip'):
                raise HTTPException(409, '当前步骤不支持跳过关键词')
            try:
                child.stdin.write('s\n' if skip else '\n')
                child.stdin.flush()
            except OSError as exc:
                raise HTTPException(409, '采集已结束，请刷新任务状态') from exc
            run.update(phase='working', message='已确认，正在继续采集。')
            return result(state_copy())

    @app.post('/api/sourcing/{run_id}/stop')
    def stop(run_id: str, request: Request):
        local_write(request)
        with lock:
            if not run or run['phase'] not in ACTIVE or child is None or child.poll() is not None:
                return result({}, '当前没有运行中的采集任务')
            if run['run_id'] != run_id:
                raise HTTPException(409, '采集任务已切换，请确认当前任务后再停止')
            if run['phase'] == 'stopping':
                return result(state_copy())
            run.update(phase='stopping', message='正在停止，已经入库的数据会保留。')
            try:
                child.send_signal(signal.SIGINT)
            except ProcessLookupError:
                pass
            return result(state_copy())

    @app.on_event('shutdown')
    def stop_on_shutdown():
        with lock:
            if child and child.poll() is None:
                try:
                    child.send_signal(signal.SIGINT)
                except ProcessLookupError:
                    pass

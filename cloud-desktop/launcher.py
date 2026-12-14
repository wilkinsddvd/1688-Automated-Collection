import json
import os
from pathlib import Path
import queue
import subprocess
import sys
import threading
import webbrowser
import tkinter as tk
from tkinter import ttk, messagebox
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen
from urllib.error import HTTPError

ROOT = Path(__file__).resolve().parent


def collector_command():
    if getattr(sys, 'frozen', False):
        executable = Path(sys.executable).with_name('1688-collector.exe')
        if not executable.is_file():
            raise FileNotFoundError(f'找不到采集器：{executable}，请重新安装。')
        return [str(executable)]
    return [sys.executable, '-u', str(ROOT / 'collector/sourcing_collector.py')]


def start_worker(*, diagnostics=False):
    command = collector_command()
    environment = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYINSTALLER_RESET_ENVIRONMENT": "1"}
    return subprocess.Popen(command, cwd=Path(command[-1]).parent, stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT if diagnostics else subprocess.DEVNULL, text=True,
                            encoding='utf-8', env=environment,
                            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))


def main():
    if '--self-test' in sys.argv:
        try:
            with start_worker(diagnostics=True) as worker:
                try:
                    output, _ = worker.communicate('{"action":"shutdown"}\n', timeout=25)
                except subprocess.TimeoutExpired:
                    worker.kill()
                    raise
                if worker.returncode or not any(json.loads(line).get('event') == 'ready' for line in output.splitlines()):
                    raise RuntimeError(f'采集器启动检查失败：退出码 {worker.returncode}，输出 {output[:300]!r}')
        except Exception as exc:
            Path(sys.executable).with_name('self-test-error.txt').write_text(repr(exc), encoding='utf-8')
            raise SystemExit(1)
        return
    app = tk.Tk()
    app.title('1688 智能选品工作台 · Windows')
    app.geometry('1120x760')
    status = tk.StringVar(value='请登录软件')
    fields = {}
    token = ''
    worker = None
    events = queue.Queue()
    product_cache = {}
    category_cache = {}
    delay = 3.0
    product_page = 1
    product_total = 0
    run_cache = {}

    def api_request(path, method='GET', body=None):
        if not token:
            raise RuntimeError('请先登录软件')
        payload = None if body is None else json.dumps(body, ensure_ascii=False).encode()
        headers = {'Authorization': 'Bearer ' + token}
        if payload is not None:
            headers['Content-Type'] = 'application/json'
        req = Request('https://ozon.fengcv.cn/sourcing-api' + path, payload, headers, method=method)
        with urlopen(req, timeout=20) as response:
            return json.load(response)

    def login():
        payload = json.dumps({'username': fields['软件账号'].get(), 'password': fields['软件密码'].get()}).encode()
        fields['软件密码'].set('')
        def request():
            nonlocal token
            try:
                req = Request('https://ozon.fengcv.cn/sourcing-api/auth/login', payload, {'Content-Type': 'application/json'})
                with urlopen(req, timeout=15) as response:
                    result = json.load(response)
                token = result['data']['token']
                events.put(('login', '软件登录成功。可管理品类、查看商品或启动 Edge 采集。'))
            except Exception as exc:
                events.put(('status', f'软件登录失败：{exc}'))
        threading.Thread(target=request, daemon=True).start()

    def start_worker(diagnostics=False):
        nonlocal worker
        if worker is None or worker.poll() is not None:
            worker = globals()['start_worker'](diagnostics=diagnostics)
            def read(process):
                for line in process.stdout:
                    try:
                        event = json.loads(line)
                        events.put(('status', event.get('message') or {'completed': f"采集完成：{event.get('received', 0)} 件", 'stopped': '采集已停止'}.get(event.get('event'), '正在采集…')))
                    except (ValueError, TypeError):
                        continue
                events.put(('status', '采集器已退出'))
            threading.Thread(target=read, args=(worker,), daemon=True).start()
        return worker

    def send(action, **params):
        try:
            if not token: raise RuntimeError('请先登录软件')
            process = start_worker()
            process.stdin.write(json.dumps({'action': action, **params}, ensure_ascii=False) + '\n')
            process.stdin.flush()
        except Exception as exc: status.set(str(exc))

    def collect():
        try: pages = int(fields['页数'].get())
        except ValueError: status.set('请输入整数页数'); return
        selected = category_cache.get(category_box.get().split(' · ', 1)[0]) if category_box.get() else None
        send('collect', keyword=fields['搜索关键词'].get(), pages=pages, delay=delay, token=token,
             category_id=selected.get('id') if selected else None,
             category_name=selected.get('name', '') if selected else '')

    def selected_filters():
        params = {'q': fields['商品搜索'].get(), 'page': product_page}
        if fields['日期起'].get().strip(): params['date_from'] = fields['日期起'].get().strip()
        if fields['日期止'].get().strip(): params['date_to'] = fields['日期止'].get().strip()
        if fields['记录批次'].get().strip(): params['run_id'] = fields['记录批次'].get().strip()
        category = category_cache.get(fields['商品品类'].get().split(' · ', 1)[0]) if fields['商品品类'].get() else None
        if category: params['category_id'] = category['id']
        return params

    def refresh_products():
        nonlocal product_total
        try:
            result = api_request('/products?' + urlencode(selected_filters()))
            product_cache.clear()
            rows.delete(*rows.get_children())
            for item in result.get('data', {}).get('items', []):
                product_cache[str(item['offer_id'])] = item
                rows.insert('', 'end', values=(item.get('offer_id',''), item.get('title',''), item.get('price',''), item.get('source',''), item.get('offer_url') or item.get('url','')))
            product_total = result['data']['total']
            product_count.set(f"第 {product_page} 页 · 共 {product_total} 条")
        except Exception as exc: status.set(f'商品加载失败：{exc}')

    def refresh_runs():
        try:
            params = {}
            if fields['日期起'].get().strip(): params['date_from'] = fields['日期起'].get().strip()
            if fields['日期止'].get().strip(): params['date_to'] = fields['日期止'].get().strip()
            category = category_cache.get(fields['商品品类'].get().split(' · ', 1)[0]) if fields['商品品类'].get() else None
            if category: params['category_id'] = category['id']
            result = api_request('/collection-runs?' + urlencode(params))
            run_cache.clear(); run_rows.delete(*run_rows.get_children())
            for item in result.get('data', {}).get('items', []):
                run_cache[item['run_id']] = item
                run_rows.insert('', 'end', values=(item.get('run_id',''), item.get('started_at',''), item.get('category_name') or '未分类', item.get('keyword',''), item.get('product_count',0)))
            run_count.set(f"共 {result.get('data', {}).get('total', 0)} 次采集")
        except Exception as exc: status.set(f'采集记录加载失败：{exc}')

    def filter_by_run():
        selected = run_rows.selection()
        if not selected: return
        run_id = str(run_rows.item(selected[0], 'values')[0])
        fields['记录批次'].set(run_id)
        notebook.select(product_tab)
        change_product_page(0)

    def show_detail():
        selected = rows.selection()
        if not selected: return
        offer_id = rows.item(selected[0], 'values')[0]
        try: item = api_request('/products/' + offer_id).get('data', {})
        except HTTPError as exc:
            if exc.code != 404 or str(offer_id) not in product_cache:
                status.set(str(exc)); return
            item = product_cache[str(offer_id)]
        except Exception as exc: status.set(str(exc)); return
        win = tk.Toplevel(app); win.title('商品详情'); win.geometry('760x620')
        toolbar = ttk.Frame(win)
        toolbar.pack(fill='x', padx=8, pady=8)
        ttk.Button(toolbar, text='打开 1688 商品页', command=lambda: webbrowser.open(
            f'https://detail.1688.com/offer/{offer_id}.html')).pack(side='left')
        images = []
        for value in [item.get('image_url'), *(item.get('detail_images') or [])]:
            if not isinstance(value, str):
                continue
            try:
                url = urlsplit(value)
                host = url.hostname or ''
            except ValueError:
                continue
            if url.scheme == 'https' and (host == 'alicdn.com' or host.endswith('.alicdn.com')) and value not in images:
                images.append(value)
        if images:
            gallery = ttk.Combobox(toolbar, state='readonly', values=[f'图片 {i+1}' for i in range(len(images))])
            gallery.current(0)
            gallery.pack(side='left', padx=8)
            ttk.Button(toolbar, text='查看原图', command=lambda: webbrowser.open(images[gallery.current()])).pack(side='left')
        body = ttk.Frame(win)
        body.pack(fill='both', expand=True, padx=8, pady=8)
        scroll = ttk.Scrollbar(body)
        scroll.pack(side='right', fill='y')
        text = tk.Text(body, wrap='word', yscrollcommand=scroll.set)
        text.pack(fill='both', expand=True)
        scroll.config(command=text.yview)
        for key, label in [('title','商品名称'), ('price','价格'), ('source','货源'), ('moq','起批量'),
                           ('description','商品详情'), ('attributes','商品属性'), ('skus','商品规格'),
                           ('measurements','尺寸、体积和重量')]:
            value = item.get(key)
            if isinstance(value, list):
                value = '\n'.join(' · '.join(f'{name}：{entry}' for name, entry in row.items())
                                  for row in value if isinstance(row, dict))
            text.insert('end', f'{label}\n{value or "暂无数据"}\n\n')
        text.configure(state='disabled')

    def change_product_page(step):
        nonlocal product_page
        target = 1 if step == 0 else product_page + step
        if 1 <= target <= max(1, (product_total + 49) // 50):
            product_page = target
            refresh_products()

    def delete_product():
        selected = rows.selection()
        if not selected: return
        offer_id = rows.item(selected[0], 'values')[0]
        if not messagebox.askyesno('删除商品', f'确定删除商品 {offer_id}？'):
            return
        try: api_request('/products/' + offer_id, 'DELETE'); refresh_products()
        except Exception as exc: status.set(f'删除失败：{exc}')

    def refresh_categories():
        try:
            result = api_request('/categories').get('data', {}).get('items', [])
            category_cache.clear()
            category_cache.update({str(x['id']): x for x in result})
            category_box.set('')
            options = [''] + [f"{x['id']} · {x['name']}" for x in result]
            category_box['values'] = options
            fields['商品品类_box']['values'] = options
            category_rows.delete(*category_rows.get_children())
            for x in result: category_rows.insert('', 'end', values=(x['id'], x['name'], x['keyword'], x.get('default_pages', 1), x.get('description','')))
        except Exception as exc: status.set(f'品类加载失败：{exc}')

    def poll():
        nonlocal token
        while not events.empty():
            key, value = events.get_nowait(); status.set(value)
            if key == 'login': refresh_categories(); refresh_products(); refresh_runs()
        app.after(100, poll)

    for index, (label, default) in enumerate([('软件账号', ''), ('软件密码', ''), ('搜索关键词', ''), ('页数', '1')]):
        fields[label] = tk.StringVar(value=default)
    fields['商品品类'] = tk.StringVar()
    fields['商品品类_box'] = None
    fields['日期起'] = tk.StringVar()
    fields['日期止'] = tk.StringVar()
    fields['记录批次'] = tk.StringVar()
    fields['商品搜索'] = tk.StringVar()

    notebook = ttk.Notebook(app); notebook.pack(fill='both', expand=True, padx=10, pady=8)
    collect_tab = ttk.Frame(notebook); product_tab = ttk.Frame(notebook); category_tab = ttk.Frame(notebook); runs_tab = ttk.Frame(notebook)
    notebook.add(collect_tab, text='货源采集'); notebook.add(product_tab, text='商品后台'); notebook.add(category_tab, text='品类管理'); notebook.add(runs_tab, text='采集记录')
    for index, label in enumerate(['软件账号','软件密码','搜索关键词','页数']):
        ttk.Label(collect_tab, text=label).grid(row=index, column=0, padx=10, pady=8, sticky='w')
        ttk.Entry(collect_tab, textvariable=fields[label], show='*' if label == '软件密码' else '', width=48).grid(row=index, column=1, padx=10, pady=8, sticky='w')
    ttk.Button(collect_tab, text='登录软件', command=login).grid(row=4, column=0, padx=10, pady=12)
    ttk.Button(collect_tab, text='启动 Edge 并登录 1688', command=lambda: send('start_login')).grid(row=4, column=1, sticky='w')
    ttk.Button(collect_tab, text='我已登录，开始采集', command=collect).grid(row=5, column=0, padx=10, pady=8)
    ttk.Button(collect_tab, text='停止采集', command=lambda: send('stop')).grid(row=5, column=1, sticky='w')
    ttk.Label(collect_tab, textvariable=status, wraplength=850).grid(row=6, columnspan=3, padx=10, pady=20, sticky='w')

    product_count = tk.StringVar(value='未加载')
    product_toolbar = ttk.Frame(product_tab); product_toolbar.pack(fill='x', padx=8, pady=8)
    ttk.Label(product_toolbar, text='名称').pack(side='left'); ttk.Entry(product_toolbar, textvariable=fields['商品搜索'], width=20).pack(side='left', padx=4)
    ttk.Label(product_toolbar, text='品类').pack(side='left'); fields['商品品类_box'] = ttk.Combobox(product_toolbar, textvariable=fields['商品品类'], state='readonly', width=18); fields['商品品类_box'].pack(side='left', padx=4)
    ttk.Label(product_toolbar, text='起始日').pack(side='left'); ttk.Entry(product_toolbar, textvariable=fields['日期起'], width=11).pack(side='left', padx=3)
    ttk.Label(product_toolbar, text='结束日').pack(side='left'); ttk.Entry(product_toolbar, textvariable=fields['日期止'], width=11).pack(side='left', padx=3)
    ttk.Entry(product_toolbar, textvariable=fields['记录批次'], width=18).pack(side='left', padx=3)
    ttk.Button(product_toolbar, text='查询', command=lambda: change_product_page(0)).pack(side='left'); ttk.Button(product_toolbar, text='详情', command=show_detail).pack(side='left', padx=5); ttk.Button(product_toolbar, text='删除', command=delete_product).pack(side='left'); ttk.Label(product_toolbar, textvariable=product_count).pack(side='right')
    rows = ttk.Treeview(product_tab, columns=('id','title','price','source','url'), show='headings')
    for col, title, width in [('id','商品编号',110),('title','商品名称',300),('price','价格',100),('source','货源',160),('url','商品链接',360)]: rows.heading(col, text=title); rows.column(col, width=width)
    rows.pack(fill='both', expand=True, padx=8, pady=8)
    pager = ttk.Frame(product_tab); pager.pack(pady=5)
    ttk.Button(pager, text='上一页', command=lambda: change_product_page(-1)).pack(side='left')
    ttk.Button(pager, text='下一页', command=lambda: change_product_page(1)).pack(side='left')

    runs_toolbar = ttk.Frame(runs_tab); runs_toolbar.pack(fill='x', padx=8, pady=8)
    ttk.Button(runs_toolbar, text='刷新采集记录', command=refresh_runs).pack(side='left')
    ttk.Button(runs_toolbar, text='查看该批商品', command=filter_by_run).pack(side='left', padx=6)
    run_count = tk.StringVar(value='未加载'); ttk.Label(runs_toolbar, textvariable=run_count).pack(side='right')
    run_rows = ttk.Treeview(runs_tab, columns=('run_id','started','category','keyword','count'), show='headings')
    for col, title, width in [('run_id','采集批次',270),('started','时间',190),('category','品类',150),('keyword','关键词',240),('count','商品数',80)]: run_rows.heading(col, text=title); run_rows.column(col, width=width)
    run_rows.pack(fill='both', expand=True, padx=8, pady=8)

    category_rows = ttk.Treeview(category_tab, columns=('id','name','keyword','pages','desc'), show='headings')
    for col, title, width in [('id','ID',60),('name','品类',180),('keyword','搜索关键词',280),('pages','页数',80),('desc','说明',320)]: category_rows.heading(col, text=title); category_rows.column(col, width=width)
    category_rows.pack(fill='both', expand=True, padx=8, pady=8)
    ttk.Button(category_tab, text='刷新品类', command=refresh_categories).pack(anchor='w', padx=8, pady=5)
    def category_form(existing=None):
        win = tk.Toplevel(app); win.title('编辑品类' if existing else '新增品类'); win.geometry('480x360')
        values = existing or {'name':'','keyword':'','default_pages':1,'default_delay':3,'description':''}
        vars_ = {key: tk.StringVar(value=str(values.get(key, ''))) for key in ('name','keyword','default_pages','default_delay','description')}
        for i, key in enumerate(('name','keyword','default_pages','default_delay','description')):
            ttk.Label(win, text={'name':'品类名称','keyword':'关键词','default_pages':'默认页数','default_delay':'翻页间隔','description':'说明'}[key]).grid(row=i,column=0,padx=10,pady=8,sticky='w')
            ttk.Entry(win, textvariable=vars_[key], width=42).grid(row=i,column=1,padx=10,pady=8)
        def save():
            try:
                body = {'name': vars_['name'].get(), 'keyword': vars_['keyword'].get(), 'default_pages': int(vars_['default_pages'].get()), 'default_delay': float(vars_['default_delay'].get()), 'description': vars_['description'].get()}
                path = '/categories' + (f"/{existing['id']}" if existing else '')
                api_request(path, 'PUT' if existing else 'POST', body); win.destroy(); refresh_categories()
            except Exception as exc: status.set(f'品类保存失败：{exc}')
        ttk.Button(win,text='保存',command=save).grid(row=6,column=1,pady=12,sticky='e')

    def selected_category():
        chosen = category_rows.selection()
        if not chosen: return None
        vals = category_rows.item(chosen[0], 'values')
        return category_cache.get(str(vals[0]))

    def edit_category():
        item = selected_category()
        if item: category_form(item)

    def delete_category():
        item = selected_category()
        if not item: return
        if not messagebox.askyesno('删除品类', f"确定删除品类 {item['name']}？"):
            return
        try: api_request('/categories/' + str(item['id']), 'DELETE'); refresh_categories()
        except Exception as exc: status.set(f'品类删除失败：{exc}')

    category_actions = ttk.Frame(category_tab); category_actions.pack(fill='x', padx=8, pady=5)
    ttk.Button(category_actions, text='新增品类', command=category_form).pack(side='left')
    ttk.Button(category_actions, text='编辑品类', command=edit_category).pack(side='left', padx=5)
    ttk.Button(category_actions, text='删除品类', command=delete_category).pack(side='left')
    category_box = ttk.Combobox(collect_tab, state='readonly', width=34); category_box.grid(row=2, column=2, padx=10, pady=8)
    ttk.Label(collect_tab, text='云端品类').grid(row=2, column=3, padx=5)

    def apply_category(_event):
        nonlocal delay
        item = category_cache.get(category_box.get().split(' · ', 1)[0])
        if item:
            fields['搜索关键词'].set(item['keyword'])
            fields['页数'].set(str(item['default_pages']))
            delay = float(item['default_delay'])

    category_box.bind('<<ComboboxSelected>>', apply_category)
    ttk.Label(app, textvariable=status, wraplength=950).pack(fill='x', padx=10, pady=5)

    def close():
        if worker is not None and worker.poll() is None:
            try: worker.stdin.write('{"action":"shutdown"}\n'); worker.stdin.flush()
            except Exception: pass
        app.destroy()
    app.protocol('WM_DELETE_WINDOW', close); poll(); app.mainloop()


if __name__ == '__main__':
    main()

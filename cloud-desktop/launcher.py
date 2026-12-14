import json
import os
from pathlib import Path
import queue
import subprocess
import sys
import threading
import tkinter as tk
from tkinter import ttk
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
    app.title('1688 云端货源 · Windows')
    status = tk.StringVar(value='请登录软件')
    fields = {}
    for index, (label, default) in enumerate([('软件账号', ''), ('软件密码', ''), ('搜索关键词', ''), ('页数', '1')]):
        ttk.Label(app, text=label).grid(row=index, column=0, padx=8, pady=5)
        fields[label] = tk.StringVar(value=default)
        ttk.Entry(app, textvariable=fields[label], show='*' if index == 1 else '', width=42).grid(row=index, column=1, padx=8)
    worker = None
    token = ''
    events = queue.Queue()

    def login():
        payload = json.dumps({'username': fields['软件账号'].get(), 'password': fields['软件密码'].get()}).encode()
        fields['软件密码'].set('')
        def request():
            try:
                req = Request('https://ozon.fengcv.cn/sourcing-api/auth/login', payload, {'Content-Type': 'application/json'})
                try:
                    with urlopen(req, timeout=15) as response:
                        result = json.load(response)
                except HTTPError as exc:
                    if exc.code != 404:
                        raise
                    reply = subprocess.run(
                        [str(Path(os.environ.get('SystemRoot', r'C:\Windows')) / 'System32/curl.exe'), '-q', '--silent', '--fail', '--noproxy',
                         'ozon.fengcv.cn', '--resolve', 'ozon.fengcv.cn:443:211.101.247.7',
                         '--max-time', '20', '-H', 'Content-Type: application/json', '--data-binary', '@-', req.full_url],
                        input=payload, capture_output=True, check=True, timeout=25,
                        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
                    result = json.loads(reply.stdout)
                events.put(('login', result['data']['token']))
            except Exception as exc:
                events.put(('status', f'软件登录失败：{exc}'))
        threading.Thread(target=request, daemon=True).start()

    def send(action, **params):
        nonlocal worker
        try:
            if not token:
                raise RuntimeError('请先登录软件')
            if worker is None or worker.poll() is not None:
                worker = start_worker()
                def read(process):
                    for line in process.stdout:
                        try:
                            event = json.loads(line)
                            events.put(('status', event.get('message') or {
                                'detail_started': f"正在读取：{event.get('title', '')}",
                                'uploaded': f"已上传 {event.get('total', 0)} 件",
                                'completed': f"采集完成：{event.get('received', 0)} 件",
                                'stopped': '采集已停止',
                            }.get(event['event'], '正在采集…')))
                        except (ValueError, KeyError):
                            continue
                    events.put(('status', '采集器已退出'))
                threading.Thread(target=read, args=(worker,), daemon=True).start()
            worker.stdin.write(json.dumps({'action': action, **params}) + '\n')
            worker.stdin.flush()
        except Exception as exc:
            status.set(str(exc))

    def collect():
        try:
            pages = int(fields['页数'].get())
        except ValueError:
            status.set('请输入整数页数')
            return
        send('collect', keyword=fields['搜索关键词'].get(), pages=pages, token=token)

    def poll():
        nonlocal token
        while not events.empty():
            key, value = events.get_nowait()
            if key == 'login':
                token = value
                status.set('软件登录成功，请启动 Edge')
            else:
                status.set(value)
        app.after(100, poll)

    def close():
        if worker is not None and worker.poll() is None:
            send('shutdown')
        app.destroy()

    buttons = ttk.Frame(app)
    buttons.grid(row=4, columnspan=2, pady=12)
    for label, command in [('登录软件', login), ('启动 Edge', lambda: send('start_login')),
                           ('已登录，开始采集', collect), ('停止', lambda: send('stop'))]:
        ttk.Button(buttons, text=label, command=command).pack(side='left', padx=3)
    ttk.Label(app, textvariable=status, wraplength=450).grid(row=5, columnspan=2, pady=8)
    app.protocol('WM_DELETE_WINDOW', close)
    poll()
    app.mainloop()


if __name__ == '__main__':
    main()

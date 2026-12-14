"""Safe Edge controller for the packaged 1688 collector."""
from __future__ import annotations
import os, socket, subprocess, tempfile, time
from pathlib import Path
from selenium import webdriver
from selenium.common.exceptions import WebDriverException
from selenium.webdriver.edge.options import Options

class EdgeController:
    def __init__(self, start_url: str, profile_dir: str|None=None):
        self.profile_dir=Path(profile_dir or (Path.home()/'.1688-pilot-edge')).expanduser()
        self.profile_dir.mkdir(parents=True,exist_ok=True)
        self.port=self._free_port(); self.process=None; self.driver=None
        try: self.driver=self._connect()
        except WebDriverException:
            self._launch(start_url)
            for _ in range(40):
                try: self.driver=self._connect(); break
                except WebDriverException: time.sleep(.25)
            if self.driver is None: raise RuntimeError('无法连接 Edge，请确认已安装 Microsoft Edge')
        self.driver.get(start_url)
    @staticmethod
    def _free_port():
        with socket.socket() as s:
            s.bind(('127.0.0.1',0)); return s.getsockname()[1]
    def _connect(self):
        o=Options(); o.add_experimental_option('debuggerAddress',f'127.0.0.1:{self.port}')
        return webdriver.Edge(options=o)
    def _launch(self,url):
        binary=os.getenv('EDGE_BINARY')
        candidates=[binary] if binary else []
        candidates += [r'C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe',r'C:\\Program Files\\Microsoft\\Edge\\Application\\msedge.exe']
        binary=next((p for p in candidates if p and Path(p).exists()),None)
        if not binary: raise RuntimeError('未找到 Microsoft Edge')
        self.process=subprocess.Popen([binary,f'--remote-debugging-port={self.port}',f'--user-data-dir={self.profile_dir}','--no-first-run',url],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    @property
    def current_url(self): return self.driver.current_url
    def navigate(self,url): self.driver.get(url)
    def read(self,script): return self.driver.execute_script(script)
    def close(self):
        if self.driver:
            try:self.driver.quit()
            except WebDriverException:pass

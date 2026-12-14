"""Start and close a dedicated Edge session via WebDriver."""
import os
from pathlib import Path
from typing import Iterable

from selenium import webdriver
from selenium.webdriver.edge.options import Options


def filter_edge_driver_path(paths: Iterable[str]) -> list[str]:
    """Remove directories that contain an EdgeDriver executable."""
    filtered = []
    for entry in paths:
        if not entry:
            continue
        directory = Path(entry)
        if (directory / "msedgedriver.exe").exists() or (
            directory / "msedgedriver"
        ).exists():
            continue
        filtered.append(entry)
    return filtered


def start_edge(options):
    """Let Selenium Manager choose a driver instead of a stale PATH copy."""
    old_path = os.environ.get("PATH")
    entries = old_path.split(os.pathsep) if old_path else []
    os.environ["PATH"] = os.pathsep.join(filter_edge_driver_path(entries))
    try:
        return webdriver.Edge(options=options)
    finally:
        if old_path is None:
            os.environ.pop("PATH", None)
        else:
            os.environ["PATH"] = old_path


class EdgeController:
    def __init__(self, start_url):
        profile = Path.home() / '.1688-pilot-edge'
        profile.mkdir(parents=True, exist_ok=True)
        options = Options()
        options.add_argument(f'--user-data-dir={profile}')
        options.add_argument('--remote-debugging-pipe')
        self.driver = start_edge(options)
        try:
            self.driver.set_page_load_timeout(45)
            self.navigate(start_url)
        except BaseException:
            self.close()
            raise

    @property
    def current_url(self):
        return self.driver.current_url

    def navigate(self, url):
        self.driver.get(url)

    def read(self, script):
        return self.driver.execute_script(script)

    def close(self):
        self.driver.quit()

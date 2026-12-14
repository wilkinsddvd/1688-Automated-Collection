"""Start and close a dedicated Edge session via WebDriver."""
from pathlib import Path
from selenium import webdriver
from selenium.webdriver.edge.options import Options


class EdgeController:
    def __init__(self, start_url):
        profile = Path.home() / '.1688-pilot-edge'
        profile.mkdir(parents=True, exist_ok=True)
        options = Options()
        options.add_argument(f'--user-data-dir={profile}')
        options.add_argument('--remote-debugging-pipe')
        self.driver = webdriver.Edge(options=options)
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

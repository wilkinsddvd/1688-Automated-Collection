"""Read confirmed pages in a dedicated, ordinary Safari window."""
import json
import subprocess


class BrowserError(Exception):
    pass


class SafariError(BrowserError):
    pass


class BrowserWindowMissing(BrowserError):
    pass


class BrowserPermissionError(BrowserError):
    pass


def page_script(url, script):
    return f'''JSON.stringify((() => {{
        if (location.href !== {json.dumps(url)}) return null;
        return {{title: document.title, text: (document.body?.innerText || '').slice(0,1800),
                 data: (() => {{ {script} }})()}};
    }})())'''


SCRIPT = '''
on run argv
    with timeout of 8 seconds
        tell application id "com.apple.Safari"
            set actionName to item 1 of argv
            if actionName is "tabs" then
                set entries to {}
                repeat with browserWindow in windows
                    set windowID to id of browserWindow as text
                    set tabURLs to URL of every tab of browserWindow
                    repeat with tabIndex from 1 to count of tabURLs
                        set tabURL to item tabIndex of tabURLs
                        if tabURL is not missing value then set end of entries to (windowID & "|" & (tabIndex as text) & "|" & tabURL)
                    end repeat
                end repeat
                set AppleScript's text item delimiters to linefeed
                return entries as text
            end if
            if actionName is "open" then
                make new document with properties {URL:(item 2 of argv)}
                set windowID to id of front window
                activate
                return windowID as text
            end if
            set targetWindow to window id ((item 2 of argv) as integer)
            if actionName is "select" then
                set candidate to tab ((item 3 of argv) as integer) of targetWindow
                considering case
                    if URL of candidate is not equal to item 4 of argv then return ""
                end considering
                set current tab of targetWindow to candidate
                return "ok"
            end if
            if actionName is "url" then return URL of current tab of targetWindow
            if actionName is "navigate" then
                set URL of current tab of targetWindow to item 3 of argv
                return ""
            end if
            return do JavaScript (item 3 of argv) in current tab of targetWindow
        end tell
    end timeout
end run
'''


def safari_command(action, *args):
    try:
        return subprocess.run(['/usr/bin/osascript', '-e', SCRIPT, action, *args],
                              check=True, capture_output=True, text=True, timeout=12).stdout.strip()
    except subprocess.TimeoutExpired as exc:
        raise SafariError('Safari 没有响应。若 macOS 弹出了控制 Safari 的请求，请允许后重试。') from exc
    except subprocess.CalledProcessError as exc:
        error = exc.stderr.casefold()
        if '(-1743)' in error:
            raise SafariError('macOS 未允许控制 Safari。请在「系统设置 → 隐私与安全性 → 自动化」里允许启动后端的应用控制 Safari。') from exc
        if 'javascript' in error or '(-10004)' in error:
            raise SafariError('请在 Safari 的「开发 → 允许来自 Apple 事件的 JavaScript」启用页面读取，然后重试。') from exc
        if '(-1728)' in error:
            raise BrowserWindowMissing('找不到本轮 Safari 窗口。请保留采集时打开的窗口，再开始一轮。') from exc
        raise SafariError('无法读取 Safari 窗口。请检查 Safari 中是否有权限提示或登录弹窗。') from exc


class SafariSession:
    def __init__(self, url):
        self.window_id = safari_command('open', url)

    @property
    def current_url(self):
        return safari_command('url', self.window_id)

    def navigate(self, url):
        safari_command('navigate', self.window_id, url)

    def select_matching_tab(self, matches):
        candidates = []
        for line in safari_command('tabs').splitlines():
            fields = line.split('|', 2)
            if len(fields) == 3 and matches(fields[2]):
                candidates.append(fields)
        # Safari lists windows front to back. Prefer the tab the operator
        # brought forward, even when an older copy of the results is open.
        for window, index, url in candidates:
            if safari_command('select', window, index, url) == 'ok':
                self.window_id = window
                return True
        return False

    def read(self, url, script):
        # Recheck the page inside the browser in case it changes before execution.
        output = safari_command('read', self.window_id, page_script(url, script))
        try:
            return json.loads(output)
        except ValueError as exc:
            raise SafariError('Safari 未返回可读页面。请检查「开发 → 允许来自 Apple 事件的 JavaScript」。') from exc

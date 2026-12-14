"""Read confirmed pages in a dedicated Microsoft Edge window on macOS."""
import json
import subprocess

from safari_session import BrowserError, BrowserPermissionError, BrowserWindowMissing, page_script

BROWSER_NAMES = {'safari': 'Safari', 'edge': 'Microsoft Edge'}


SCRIPT = '''
on run argv
    with timeout of 8 seconds
        tell application id "com.microsoft.edgemac"
            set actionName to item 1 of argv
            if actionName is "open" then
                set targetWindow to make new window
                set URL of active tab of targetWindow to item 2 of argv
                activate
                return id of targetWindow as text
            end if
            set targetWindow to window id ((item 2 of argv) as integer)
            if actionName is "tabs" then
                set entries to {}
                set tabURLs to URL of every tab of targetWindow
                repeat with tabIndex from 1 to count of tabURLs
                    set tabURL to item tabIndex of tabURLs
                    if tabURL is not missing value then set end of entries to ((tabIndex as text) & "|" & tabURL)
                end repeat
                set AppleScript's text item delimiters to linefeed
                return entries as text
            end if
            if actionName is "select" then
                set tabIndex to (item 3 of argv) as integer
                if tabIndex > (count of tabs of targetWindow) then return ""
                considering case
                    if URL of tab tabIndex of targetWindow is not equal to item 4 of argv then return ""
                end considering
                set active tab index of targetWindow to tabIndex
                return "ok"
            end if
            if actionName is "url" then return URL of active tab of targetWindow
            if actionName is "navigate" then
                set URL of active tab of targetWindow to item 3 of argv
                return ""
            end if
            return execute (active tab of targetWindow) javascript (item 3 of argv)
        end tell
    end timeout
end run
'''


def edge_command(action, *args):
    try:
        return subprocess.run(['/usr/bin/osascript', '-e', SCRIPT, action, *args],
                              check=True, capture_output=True, text=True, timeout=12).stdout.strip()
    except subprocess.TimeoutExpired as exc:
        raise BrowserError('Edge 没有响应。若 macOS 弹出了控制 Edge 的请求，请允许后重试。') from exc
    except subprocess.CalledProcessError as exc:
        error = exc.stderr.casefold()
        if '(-1743)' in error:
            raise BrowserPermissionError('请在「系统设置 → 隐私与安全性 → 自动化」里允许启动后端的应用控制 Microsoft Edge。') from exc
        elif '(-1728)' in error or '(-1719)' in error:
            raise BrowserWindowMissing('找不到本轮 Edge 窗口。请保留采集时打开的窗口，再开始一轮。') from exc
        elif 'javascript' in error and ('apple event' in error or 'disabled' in error or '关闭' in error or '停用' in error or '禁用' in error):
            raise BrowserPermissionError('请在 Edge 的 macOS 菜单「视图（View）→ 开发人员（Developer）→ 允许 Apple 活动中的 JavaScript」启用页面读取，然后回工作台点击「已确认，继续采集」。') from exc
        elif '(-10814)' in error or 'can\'t get application id' in error:
            message = '没有找到 Microsoft Edge，请安装并打开一次，再开始采集。'
        else:
            message = '无法操作 Edge 窗口。请检查 Edge 是否已安装，以及是否有 macOS 自动化权限提示。'
        raise BrowserError(message) from exc


class EdgeSession:
    def __init__(self, url):
        self.window_id = edge_command('open', url)

    @property
    def current_url(self):
        return edge_command('url', self.window_id)

    def navigate(self, url):
        edge_command('navigate', self.window_id, url)

    def check_read_permission(self):
        edge_command('read', self.window_id, 'JSON.stringify({readable: true})')

    def select_matching_tab(self, matches):
        for line in edge_command('tabs', self.window_id).splitlines():
            index, sep, url = line.partition('|')
            if sep and matches(url) and edge_command('select', self.window_id, index, url) == 'ok':
                return True
        return False

    def read(self, url, script):
        try:
            return json.loads(edge_command('read', self.window_id, page_script(url, script)))
        except ValueError as exc:
            raise BrowserError('Edge 未返回可读页面，请检查 JavaScript 权限以及采集标签页。') from exc

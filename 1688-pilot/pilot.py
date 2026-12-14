import argparse
import getpass
import json
import select
import os
import re
import sys
import uuid
from contextlib import contextmanager
from decimal import Decimal
from pathlib import Path
from time import monotonic, sleep
from urllib.parse import parse_qs, urlencode, urlsplit

import pymysql
from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, RedirectResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from dashboard import mount_dashboard
from product_images import mount_product_images
from sourcing_store import MAX_ITEMS, init_sourcing
from sourcing import mount_sourcing
from edge_session import BROWSER_NAMES, EdgeSession
from safari_session import BrowserError, BrowserPermissionError, BrowserWindowMissing, SafariSession
from pydantic import BaseModel, Field
from selenium import webdriver
from selenium.common.exceptions import WebDriverException
from selenium.webdriver.support.ui import WebDriverWait

DB = 'sourcing1688_pilot'
DEFAULT_TERMS = ['自粘毛毡家具脚垫', '窄缝清洁刷', '自粘理线夹']
OFFER = re.compile(r'/offer/([1-9][0-9]{4,19})\.html/?')
AMOUNT = r'(?:\d{1,3}(?:,\d{3}){1,2}|\d{1,8})(?:\s*\.\s*\d{1,4})?(?![\d.,]|\s*[.,]\s*\d)'
PRICE = re.compile(rf'[¥￥]\s*({AMOUNT}(?:\s*[-~～至–—－]\s*[¥￥]?\s*{AMOUNT})?\s*起?)')
MOQ = re.compile(r'(?:起批量|起订量)\s*[:：]?\s*(\d{1,8})(?![\d.])\s*(件|个|套|条|包|只|双|张|米)?')


def product_id(url, *, from_card=False):
    p = urlsplit(url)
    schemes = {'http', 'https'} if from_card else {'https'}
    if p.scheme not in schemes or p.netloc.lower() != 'detail.1688.com':
        return None
    m = OFFER.fullmatch(p.path)
    return m[1] if m else None


def clean_image(url):
    p = urlsplit(url or '')
    return url if p.scheme == 'https' and re.fullmatch(r'(?:[\w-]+\.)*alicdn\.com', p.netloc.lower()) and len(url) <= 2000 else None


class Rules(BaseModel):
    low: Decimal = Field(default=Decimal('0'), ge=0, max_digits=12, decimal_places=4)
    high: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=4)
    max_moq: int | None = Field(default=None, gt=0, le=99999999)
    exclude: list[str] = Field(default_factory=list, max_length=30)


def verdict(row, rules):
    if any(w.strip().casefold() in row['title'].casefold() for w in rules.exclude if w.strip()):
        return 'excluded'
    # Search card values are observations, never a quote for a specified quantity.
    return 'pending'


class Review(BaseModel):
    decision: str = Field(pattern=r'^(approved|excluded|pending)$')
    price: Decimal | None = Field(default=None, gt=0, max_digits=12, decimal_places=4)
    moq: int | None = Field(default=None, gt=0, le=99999999)
    note: str = Field(min_length=1, max_length=500)


def validation(row, review):
    if review.decision != 'approved':
        return
    rules = Rules.model_validate_json(row['rules_json'])
    if row['detail_state'] != 'accessible' or review.price is None or review.moq is None or not review.note.strip():
        raise ValueError('通过前需要核对详情页、对应采购量的单价和起批量，并填写人工在售核对说明。')
    if verdict(row, rules) == 'excluded' or review.price < rules.low or (rules.high is not None and review.price > rules.high) or (rules.max_moq is not None and review.moq > rules.max_moq):
        raise ValueError('该商品不符合本轮规则。')


@contextmanager
def db(password=None, *, schema=DB):
    connection = pymysql.connect(host='127.0.0.1', port=3306, database=schema,
        user=os.getenv('PILOT_MYSQL_USER', 'root'), password=os.environ['PILOT_MYSQL_PASSWORD'] if password is None else password,
        charset='utf8mb4', cursorclass=pymysql.cursors.DictCursor, connect_timeout=4, read_timeout=8, write_timeout=8)
    try:
        with connection.cursor() as cur:
            yield cur
        connection.commit()
    finally:
        connection.close()


def init(password):
    with db(password) as cur:
        cur.execute('''CREATE TABLE IF NOT EXISTS pilot_candidates (
            offer_id VARCHAR(20) PRIMARY KEY, run_id CHAR(32) NOT NULL, keyword VARCHAR(120) NOT NULL,
            url VARCHAR(255) NOT NULL, title VARCHAR(500) NOT NULL, image_url VARCHAR(2000), card_price VARCHAR(80),
            card_moq INT, detail_state VARCHAR(24) NOT NULL, decision VARCHAR(15) NOT NULL,
            rules_json JSON NOT NULL, verified_price DECIMAL(12,4), verified_moq INT, note VARCHAR(500),
            captured_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP, reviewed_at TIMESTAMP NULL
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4''')


def save(password, row, *, snapshot=False, detail_only=False):
    with db(password) as cur:
        if detail_only:
            cur.execute('''UPDATE pilot_candidates SET detail_state=%(detail_state)s
                WHERE offer_id=%(offer_id)s AND run_id=%(run_id)s AND reviewed_at IS NULL''', row)
            if snapshot:
                cur.execute('''UPDATE pilot_sourcing_items SET detail_state=%(detail_state)s
                    WHERE run_id=%(run_id)s AND offer_id=%(offer_id)s''', row)
            return
        # MySQL's primary key also protects against a concurrent insert.
        try:
            cur.execute('''INSERT INTO pilot_candidates (offer_id,run_id,keyword,url,title,image_url,card_price,card_moq,detail_state,decision,rules_json)
                VALUES (%(offer_id)s,%(run_id)s,%(keyword)s,%(url)s,%(title)s,%(image_url)s,%(card_price)s,%(card_moq)s,%(detail_state)s,%(decision)s,%(rules_json)s)''', row)
        except pymysql.err.IntegrityError as exc:
            if exc.args[0] == 1062:
                return False
            raise
        if snapshot:
            cur.execute('''INSERT INTO pilot_sourcing_items
                (run_id,offer_id,keyword,url,title,image_url,card_price,card_moq,card_moq_unit,detail_state,decision)
                VALUES (%(run_id)s,%(offer_id)s,%(keyword)s,%(url)s,%(title)s,%(image_url)s,%(card_price)s,
                        %(card_moq)s,%(card_moq_unit)s,%(detail_state)s,%(decision)s)''', row)
        return True



app = FastAPI(title='1688 小批量采集试点')
mount_dashboard(app, db, product_id, clean_image)


def result(data, msg='成功', code=0):
    return {'msg': msg, 'data': data, 'code': code}


mount_sourcing(app, db, result, Rules)
mount_product_images(app, db, clean_image)


@app.exception_handler(StarletteHTTPException)
async def http_error(_: Request, exc: StarletteHTTPException):
    return JSONResponse(result({}, str(exc.detail), exc.status_code), status_code=exc.status_code, headers=exc.headers)


@app.exception_handler(RequestValidationError)
async def bad_request(_: Request, exc: RequestValidationError):
    fields = ['.'.join(map(str, err['loc'])) for err in exc.errors()]
    return JSONResponse(result({'fields': fields}, '请求参数无效', 422), status_code=422)


@app.exception_handler(pymysql.MySQLError)
async def database_error(_: Request, exc: pymysql.MySQLError):
    return JSONResponse(result({}, '暂时无法访问试点数据库', 503), status_code=503)


@app.get('/', include_in_schema=False)
def home():
    return RedirectResponse('/dashboard')


@app.get('/health')
def health():
    with db() as cur:
        cur.execute('SELECT DATABASE() AS `database`, COUNT(*) AS candidates FROM pilot_candidates')
        return result(cur.fetchone())


@app.get('/candidates')
def candidates(decision: str | None = None):
    if decision not in (None, '', 'pending', 'approved', 'excluded'):
        raise HTTPException(422, '无效的复核状态')
    decision = decision or None
    with db() as cur:
        cur.execute('SELECT COUNT(*) AS total FROM pilot_candidates WHERE (%s IS NULL OR decision=%s)', (decision, decision))
        total = cur.fetchone()['total']
        cur.execute('SELECT * FROM pilot_candidates WHERE (%s IS NULL OR decision=%s) ORDER BY captured_at DESC, offer_id LIMIT 100', (decision, decision))
        items = cur.fetchall()
    return result({'items': items, 'total': total}, '成功' if items else '暂无采集记录')


@app.put('/candidates/{offer_id}/review')
def review_candidate(offer_id: str, review: Review):
    with db() as cur:
        cur.execute('SELECT * FROM pilot_candidates WHERE offer_id=%s FOR UPDATE', (offer_id,))
        row = cur.fetchone()
        if row is None:
            raise HTTPException(404, '未找到候选商品')
        try:
            validation(row, review)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        cur.execute('UPDATE pilot_candidates SET decision=%s, verified_price=%s, verified_moq=%s, note=%s, reviewed_at=CURRENT_TIMESTAMP WHERE offer_id=%s',
                    (review.decision, review.price, review.moq, review.note, offer_id))
    return result({'offer_id': offer_id, 'decision': review.decision}, '复核已保存')


CARD_JS = r'''
return Array.from(document.querySelectorAll('a[href*="/offer/"]')).filter(a => a.getClientRects().length).slice(0,200).map(a => {
  const norm = s => (s || '').replace(/\s+/g,' ').trim();
  let card = a;
  for(let i=0;i<5 && card.parentElement && card.parentElement!==document.body;i++) {
    if (card.querySelector('img') && /[¥￥]/.test(card.innerText || '')) break;
    const parent=card.parentElement;
    if ((parent.innerText || '').length > 1200 || new Set(Array.from(parent.querySelectorAll('a[href*="/offer/"]')).map(e=>e.pathname)).size > 1) break;
    card=parent;
  }
  const img=card.querySelector('img');
  const title=card.querySelector('[class*="title" i], [class*="subject" i], h2, h3');
  return {url:a.href,title:norm(title?.innerText || a.title || img?.alt || a.innerText).slice(0,500),
          text:norm(card.innerText).slice(0,1200),
          images:[img?.currentSrc,img?.getAttribute('data-src'),img?.src].filter(Boolean)};
});
'''


def row_from_card(card, term, run_id, rules):
    try:
        pid = product_id(card['url'], from_card=True)
    except ValueError:
        return None
    title = card['title'].strip()
    if not pid or len(title) < 2:
        return None
    image = None
    for url in card.get('images', [card.get('image')]):
        try:
            image = clean_image('https:' + url if url and url.startswith('//') else url)
        except ValueError:
            continue
        if image:
            break
    prices = ' / '.join(dict.fromkeys(re.sub(r'\s*\.\s*', '.', re.sub(r'[¥￥]\s*', '', price.strip()))
                                    for price in PRICE.findall(card['text'])))
    match = MOQ.search(card['text'])
    row = dict(offer_id=pid, run_id=run_id, keyword=term, url=f'https://detail.1688.com/offer/{pid}.html',
               title=title[:500], image_url=image, card_price=prices[:80] or None,
               card_moq=int(match[1]) if match else None, card_moq_unit=match[2] if match else None,
               detail_state='unconfirmed', rules_json=rules.model_dump_json())
    row['decision'] = verdict(row, rules)
    return row


class Restricted(Exception):
    pass


def is_search_page(url, term):
    page = urlsplit(url)
    return (page.scheme == 'https' and page.netloc == 's.1688.com'
            and page.path.rstrip('/') == '/selloffer/offer_search.htm'
            and parse_qs(page.query).get('keywords') == [term])


def ensure_page_allowed(page):
    if any(word in page['title'] for word in ('安全验证', '访问受限', '人机验证', '滑动验证')) or any(
            word in page['text'] for word in ('请完成安全验证', '请拖动滑块', '请完成下方验证', '访问被限制')):
        raise Restricted('1688 页面显示访问验证，已停止读取。')


def visible_cards(driver, term, browser_name):
    deadline = monotonic() + 10
    tried_matching_tab = False
    while True:
        try:
            url = driver.current_url
        except BrowserWindowMissing:
            url = ''
        if not is_search_page(url, term):
            if not tried_matching_tab:
                tried_matching_tab = True
                if driver.select_matching_tab(lambda candidate: is_search_page(candidate, term)):
                    print(f'已找到「{term}」对应的 {browser_name} 标签页。', flush=True)
                    continue
            return None
        page = driver.read(url, CARD_JS)
        if page:
            ensure_page_allowed(page)
            if page['data']:
                return page['data']
        if monotonic() >= deadline:
            return [] if page else None
        sleep(.5)


def wait_operator(prompt, web_run, *, can_skip=False):
    if not web_run:
        suffix = '；输入 s 跳过此关键词' if can_skip else ''
        return not (input(prompt + '，然后按回车' + suffix + '；Ctrl+C 停止：').strip() == 's' and can_skip)
    print('PILOT_EVENT ' + json.dumps({'phase': 'waiting', 'message': prompt, 'can_skip': can_skip}, ensure_ascii=False), flush=True)
    if not select.select([sys.stdin], [], [], 600)[0]:
        raise Restricted('等待确认超过 10 分钟，已结束本轮。')
    answer = sys.stdin.readline()
    if answer != '\n' and not (can_skip and answer == 's\n'):
        raise Restricted('网页任务已断开。')
    print('PILOT_EVENT ' + json.dumps({'phase': 'working', 'message': '正在继续采集。'}, ensure_ascii=False), flush=True)
    return answer == '\n'


def collect(args, password):
    # Serialize collection, including terminal runs.
    with db(password) as cur:
        cur.execute("SELECT GET_LOCK('sourcing1688_pilot.safari', 0) AS acquired")
        if cur.fetchone()['acquired'] != 1:
            raise Restricted('已有采集任务正在运行，请先结束该任务。')
        # The connection owns the lock until this context exits.
        collect_locked(args, password)


def collect_locked(args, password):
    terms = list(dict.fromkeys(x.strip() for x in (args.keyword or DEFAULT_TERMS) if x.strip()))
    if not 1 <= len(terms) <= 3 or any(len(x) > 120 for x in terms):
        raise ValueError('每轮输入 1–3 个关键词，每词至多 120 字。')
    rules = Rules(low=args.min_price, high=args.max_price, max_moq=args.max_moq, exclude=args.exclude or [])
    if rules.high is not None and rules.high < rules.low:
        raise ValueError('最高价不能低于最低价。')
    init(password)
    browser_name = BROWSER_NAMES[args.browser]
    session_class = EdgeSession if args.browser == 'edge' else SafariSession
    print(f'MySQL 已连接：{DB}。正在打开 {browser_name} 窗口。', flush=True)
    run_id = args.web_run or uuid.uuid4().hex
    seen = set()
    saved = skipped = 0
    driver = None
    try:
        for index, term in enumerate(terms):
            if saved >= args.limit:
                break
            quota = (args.limit - saved + len(terms) - index - 1) // (len(terms) - index)
            term_end = saved + quota
            search_url = 'https://s.1688.com/selloffer/offer_search.htm?' + urlencode(dict(keywords=term, charset='utf8'))
            if driver is None:
                driver = session_class(search_url)
            else:
                driver.navigate(search_url)
            if args.browser == 'edge':
                while True:
                    try:
                        driver.check_read_permission()
                        break
                    except BrowserPermissionError as exc:
                        wait_operator(str(exc), args.web_run)
            prompt = (f'请在本轮 {browser_name} 窗口操作。如出现登录页，请手动登录；看到「{term}」商品列表后再确认。'
                      '若登录后未返回列表，请在该窗口用 1688 搜索此关键词。')
            batch = args.limit > 20
            if batch and index == len(terms) - 1:
                term_end = args.limit
            accepted = []
            pages = 0
            while saved < term_end:
                if not wait_operator(prompt, args.web_run, can_skip=batch):
                    break
                try:
                    cards = visible_cards(driver, term, browser_name)
                except BrowserPermissionError as exc:
                    prompt = str(exc)
                    continue
                if cards is None:
                    prompt = f'还没看到「{term}」的搜索页。请在本轮 {browser_name} 窗口打开对应商品列表，再回来确认。'
                    continue
                pages += 1
                invalid_link = invalid_title = duplicate = page_count = 0
                for card in cards:
                    if saved >= term_end:
                        break
                    row = row_from_card(card, term, run_id, rules)
                    if not row:
                        try:
                            has_id = product_id(card['url'], from_card=True) is not None
                        except ValueError:
                            has_id = False
                        if has_id:
                            invalid_title += 1
                        else:
                            invalid_link += 1
                        continue
                    if row['offer_id'] in seen:
                        duplicate += 1
                        continue
                    seen.add(row['offer_id'])
                    if not save(password, row, snapshot=bool(args.web_run)):
                        duplicate += 1
                        continue
                    saved += 1
                    page_count += 1
                    if not batch:
                        accepted.append(row)
                skipped += duplicate
                print(f'「{term}」第 {pages} 次读取：本次入库 {page_count} 条，跳过 {duplicate} 条重复链接、'
                      f'{invalid_link} 条无法识别的链接、{invalid_title} 条缺标题；累计 {saved}/{args.limit} 条。', flush=True)
                if not batch:
                    break
                prompt = (f'「{term}」本页新增 {page_count} 条，累计 {saved}/{args.limit} 条。'
                          f'请在 {browser_name} 点下一页，看到新的商品列表后再确认；没有下一页可选「结束此关键词」。')
            for row in accepted:
                if row['decision'] != 'pending':
                    continue
                driver.navigate(row['url'])
                deadline = monotonic() + 8
                while monotonic() < deadline:
                    current = driver.current_url
                    if product_id(current) == row['offer_id']:
                        page = driver.read(current, 'return document.readyState;')
                        if page and page['data'] == 'complete':
                            ensure_page_allowed(page)
                            text = page['text']
                            if any(x in text for x in ('该商品已下架', '该商品不存在', '该商品已过期')):
                                row['detail_state'] = 'unavailable'
                            elif re.sub(r'\s+', '', row['title']) in re.sub(r'\s+', '', page['title'] + ' ' + text):
                                row['detail_state'] = 'accessible'
                            break
                    elif current != search_url and not is_search_page(current, term):
                        print('详情页未打开，保留已采集商品，结束本轮。', flush=True)
                        return
                    sleep(.5)
                else:
                    row['detail_state'] = 'timeout'
                if row['detail_state'] != 'unconfirmed':
                    save(password, row, snapshot=bool(args.web_run), detail_only=True)
                print(row['offer_id'], row['decision'], row['detail_state'], row['title'], flush=True)
    finally:
        print(f'本轮 {run_id}：新增 {saved}/{args.limit} 条，跳过 {skipped} 条重复记录。')


def load_mysql_env():
    try:
        lines = Path(__file__).with_name('.env').read_text(encoding='utf-8').splitlines()
    except FileNotFoundError:
        return
    for line in lines:
        key, sep, value = line.partition('=')
        key = key.strip()
        if sep and key in ('PILOT_MYSQL_USER', 'PILOT_MYSQL_PASSWORD', 'BINBOX_API_KEY'):
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in ('"', "'"):
                value = value[1:-1]
            os.environ.setdefault(key, value)


def main(argv=None):
    p = argparse.ArgumentParser(description='1688 有人值守的本地采集试点（不传参数时检查 MySQL 连接）')
    sub = p.add_subparsers(dest='command', required=True)
    server = sub.add_parser('serve')
    server.add_argument('--port', type=int, default=18765)
    sub.add_parser('check-browser')
    sub.add_parser('check-db', help='检查 MySQL 连接和候选表')
    sub.add_parser('init-db')
    c = sub.add_parser('collect')
    c.add_argument('--browser', choices=BROWSER_NAMES, default='safari', help='采集使用的浏览器')
    c.add_argument('--web-run', type=lambda value: uuid.UUID(value).hex, help=argparse.SUPPRESS)
    c.add_argument('--keyword', action='append')
    c.add_argument('--exclude', action='append')
    c.add_argument('--min-price', default='0')
    c.add_argument('--max-price')
    c.add_argument('--max-moq', type=int)
    c.add_argument('--limit', type=int, default=20, choices=range(1, MAX_ITEMS + 1), metavar=f'1–{MAX_ITEMS}')
    args = sys.argv[1:] if argv is None else argv
    a = p.parse_args(args or ['check-db'])
    try:
        if a.command == 'check-browser':
            with webdriver.Safari() as browser:
                browser.get('data:text/html,<title>Pilot OK</title>')
                WebDriverWait(browser, 5).until(lambda b: b.title == 'Pilot OK')
                print('Safari WebDriver 可用。采集现使用普通 Safari 窗口。')
            return
        load_mysql_env()
        password = os.environ.get('PILOT_MYSQL_PASSWORD')
        if password is None:
            password = getpass.getpass('本地 MySQL 密码：')
        if a.command == 'check-db':
            with db(password) as cur:
                cur.execute('SELECT DATABASE() AS db_name, COUNT(*) AS candidates FROM pilot_candidates')
                status = cur.fetchone()
            print(f"MySQL 连接成功：{status['db_name']}，候选商品 {status['candidates']} 条。")
        elif a.command == 'init-db':
            with db(password, schema=None) as cur:
                cur.execute('CREATE DATABASE IF NOT EXISTS `sourcing1688_pilot` CHARACTER SET utf8mb4')
            init(password)
            with db(password) as cur:
                init_sourcing(cur)
            print(f'已初始化独立数据库 {DB}。')
        elif a.command == 'collect':
            collect(a, password)
        else:
            import uvicorn
            os.environ['PILOT_MYSQL_PASSWORD'] = password
            init(password)
            with db(password) as cur:
                init_sourcing(cur)
            uvicorn.run(app, host='127.0.0.1', port=a.port)
    except pymysql.MySQLError as exc:
        if getattr(a, 'web_run', None):
            print(f'MySQL 采集写入失败（错误编号 {exc.args[0]}）。', file=sys.stderr, flush=True)
            p.exit(1, 'MySQL 采集写入失败，请检查后端日志。\n')
        p.exit(1, f'{exc}\n')
    except WebDriverException as exc:
        if getattr(a, 'web_run', None):
            p.exit(1, 'Safari 自动化失败，请检查「开发 → 允许远程自动化」及 Safari 窗口状态。\n')
        p.exit(1, f'{exc}\n')
    except (ValueError, OSError, Restricted, BrowserError, EOFError) as exc:
        p.exit(1, f'{exc}\n')
    except KeyboardInterrupt:
        p.exit(130, '\n已停止。\n')


if __name__ == '__main__':
    main()

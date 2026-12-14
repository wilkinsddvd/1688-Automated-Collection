import base64
import binascii
import os
from pathlib import Path
from threading import Lock
from typing import Annotated

import httpx
from fastapi import HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, StringConstraints

from dashboard import IMAGE_LIMIT, OFFER_ID, fetch_image, image_format, image_response

ROOT = Path(__file__).parent
MODEL = 'gpt-image-2.5-flare'
EDIT_URL = 'https://api.binbox.vip/v1/images/edits'
edit_lock = Lock()


class ImageEdit(BaseModel):
    prompt: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]


def generate(key, original, prompt):
    kind, ext = image_format(original)
    if kind not in {'jpeg', 'png', 'webp'}:
        raise HTTPException(422, 'AI 改图支持 JPG、PNG 和 WebP 主图。')
    try:
        response = httpx.post(EDIT_URL, headers={'Authorization': f'Bearer {key}'},
                             data={'model': MODEL, 'prompt': prompt, 'n': '1'},
                             files={'image': (f'original.{ext}', original, f'image/{kind}')},
                             timeout=httpx.Timeout(180, connect=10), follow_redirects=False, trust_env=False)
    except httpx.TimeoutException as exc:
        raise HTTPException(504, 'Binbox 处理超时。请稍后再试。') from exc
    except httpx.HTTPError as exc:
        raise HTTPException(502, '暂时无法连接 Binbox。') from exc
    if not response.is_success:
        try:
            code = response.json().get('error', {}).get('code')
        except (ValueError, AttributeError):
            code = None
        if code == 'model_not_found':
            raise HTTPException(503, f'Binbox 当前没有可用的 {MODEL} 改图渠道，请稍后重试或检查令牌分组。')
        message = {401: 'Binbox 密钥无效。', 402: 'Binbox 余额不足。', 403: '当前密钥没有改图权限。',
                   429: 'Binbox 请求过多或额度不足，请稍后再试。'}.get(response.status_code)
        raise HTTPException(502, message or f'Binbox 未能完成改图（HTTP {response.status_code}）。')
    try:
        encoded = response.json()['data'][0]['b64_json']
        if not isinstance(encoded, str) or len(encoded) > 4 * ((IMAGE_LIMIT + 2) // 3):
            raise ValueError
        output = base64.b64decode(encoded, validate=True)
        if len(output) > IMAGE_LIMIT:
            raise ValueError
        image_format(output)
        return output
    except (KeyError, IndexError, TypeError, ValueError, binascii.Error, HTTPException) as exc:
        raise HTTPException(502, 'Binbox 没有返回可预览的图片。') from exc


def mount_product_images(app, db, clean_image):
    def product_url(offer_id):
        if not OFFER_ID.fullmatch(offer_id):
            raise HTTPException(404, '商品图片不存在。')
        with db() as cur:
            cur.execute('SELECT image_url FROM pilot_candidates WHERE offer_id=%s', (offer_id,))
            row = cur.fetchone()
        try:
            url = clean_image(row['image_url']) if row else None
        except ValueError:
            url = None
        if not url:
            raise HTTPException(404, '该商品没有可用的主图链接。')
        return url

    @app.get('/product-image/{offer_id}', include_in_schema=False)
    def image_page(offer_id: str):
        product_url(offer_id)
        return FileResponse(ROOT / 'product_image.html', headers={'Cache-Control':'no-store',
            'Content-Security-Policy': "default-src 'self'; img-src 'self' blob:; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'"})

    @app.get('/product-image.js', include_in_schema=False)
    def image_script():
        return FileResponse(ROOT / 'product_image.js', media_type='application/javascript')

    @app.get('/preview-image/{offer_id}', include_in_schema=False)
    @app.get('/download-image/{offer_id}', include_in_schema=False)
    def original_image(offer_id: str, request: Request):
        return image_response(fetch_image(product_url(offer_id)), f'1688-{offer_id}',
                              attachment=request.url.path.startswith('/download-image/'))

    @app.post('/api/product-images/{offer_id}/edit')
    def edit_image(offer_id: str, values: ImageEdit, request: Request):
        if request.url.hostname not in {'127.0.0.1', 'localhost'} or request.headers.get('x-pilot-action') != '1':
            raise HTTPException(403, '请在本机商品图片页面操作。')
        key = os.getenv('BINBOX_API_KEY')
        if not key:
            raise HTTPException(503, '后端尚未配置 Binbox API 密钥。')
        if not edit_lock.acquire(blocking=False):
            raise HTTPException(409, '已有图片正在处理，请稍后再试。')
        try:
            output = generate(key, fetch_image(product_url(offer_id)), values.prompt)
            return image_response(output, f'1688-{offer_id}-ai')
        finally:
            edit_lock.release()

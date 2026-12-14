'use strict';
const el = id => document.getElementById(id);
const offer = location.pathname.split('/').pop();
const original = el('original');
let outputUrl;
el('product-id').textContent = `1688 商品编号：${offer}`;
el('original-download').href = `/download-image/${offer}`;
el('original-download').download = '';
original.onload = () => {
  original.hidden = false;
  el('original-status').textContent = '';
  el('submit').disabled = false;
};
original.onerror = () => { el('original-status').textContent = '主图暂时无法加载，请刷新重试。'; };
original.src = `/preview-image/${offer}`;
el('edit-form').onsubmit = async event => {
  event.preventDefault();
  const prompt = el('prompt').value.trim();
  if (!prompt || el('submit').disabled) return;
  el('submit').disabled = true;
  el('edit-status').textContent = '正在生成，请保持此页面打开…';
  try {
    const response = await fetch(`/api/product-images/${offer}/edit`, {
      method:'POST', headers:{'Content-Type':'application/json','X-Pilot-Action':'1'}, body:JSON.stringify({prompt})
    });
    if (!response.ok) {
      const payload = await response.json().catch(() => ({}));
      throw new Error(payload.msg || '改图请求失败，请稍后重试。');
    }
    const image = await response.blob();
    const ext = {'image/jpeg':'jpg','image/png':'png','image/webp':'webp','image/gif':'gif','image/avif':'avif'}[image.type];
    if (!ext) throw new Error('服务没有返回可预览的图片。');
    if (outputUrl) URL.revokeObjectURL(outputUrl);
    outputUrl = URL.createObjectURL(image);
    el('edited').src = outputUrl;
    el('edited-download').href = outputUrl;
    el('edited-download').download = `1688-${offer}-ai.${ext}`;
    el('result').hidden = false;
    el('edit-status').textContent = '改图完成。离开页面前请下载需要保留的结果。';
  } catch (error) {
    el('edit-status').textContent = error.message;
  } finally {
    el('submit').disabled = false;
  }
};

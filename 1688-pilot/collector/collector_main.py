"""Packaged Selenium collector with durable cloud upload retry."""
import argparse,json,time,os,urllib.request,urllib.error
from pathlib import Path
from urllib.parse import quote
from edge_controller import EdgeController

def emit(x):print(json.dumps(x,ensure_ascii=False),flush=True)
def try_upload(url,token,payload):
 req=urllib.request.Request(url.rstrip('/')+'/v1/1688/observations',data=json.dumps(payload,ensure_ascii=False).encode(),headers={'Content-Type':'application/json','Authorization':'Bearer '+token},method='POST')
 with urllib.request.urlopen(req,timeout=25) as r:return r.status

def main():
 p=argparse.ArgumentParser();p.add_argument('--rules',required=True);p.add_argument('--cloud-url',default=os.getenv('CLOUD_API_URL',''));p.add_argument('--cloud-token',default=os.getenv('CLOUD_API_TOKEN',''));a=p.parse_args();rules=json.load(open(a.rules,encoding='utf-8'));terms=rules.get('keywords',[])
 if not terms:raise SystemExit('至少配置一个关键词')
 data_dir=Path(a.rules).parent;spool=data_dir/'upload-retry';spool.mkdir(exist_ok=True);items=[];ctl=None
 try:
  ctl=EdgeController('https://s.1688.com/selloffer/offer_search.htm?keywords='+quote(terms[0]))
  for term in terms:
   target='https://s.1688.com/selloffer/offer_search.htm?keywords='+quote(term);ctl.navigate(target);deadline=time.time()+180;cards=[]
   while time.time()<deadline:
    try:
     cards=ctl.read("""return [...document.querySelectorAll('a[href*=\"/offer/\"]')].map(a=>{let c=a.closest('[class*=offer], [class*=card]')||a;return {title:(a.innerText||a.title||c.querySelector('img')?.alt||'').trim(),url:a.href,image:c.querySelector('img')?.currentSrc||null,text:(c.innerText||'').trim().slice(0,1000)}}).filter(x=>x.title&&x.url.includes('detail.1688.com/offer/')).slice(0,500)""") or []
    except Exception:cards=[]
    if cards:break
    emit({'event':'waiting_for_login','keyword':term});time.sleep(3)
   if not cards:emit({'event':'empty_or_timeout','keyword':term,'message':'登录或页面超时，此关键词跳过'})
   items.extend([{**x,'keyword':term,'observed_at':time.strftime('%Y-%m-%dT%H:%M:%SZ')} for x in cards]);emit({'event':'cards','keyword':term,'count':len(cards)})
  if a.cloud_url and a.cloud_token:
   for pending in sorted(spool.glob('*.json')):
    try:try_upload(a.cloud_url,a.cloud_token,json.loads(pending.read_text(encoding='utf-8')));pending.unlink(missing_ok=True);emit({'event':'retry_uploaded','file':pending.name})
    except Exception as e:emit({'event':'retry_pending','file':pending.name,'error':str(e)})
  payload={'source':'selenium_edge','rules':rules,'items':items};batch=spool/(str(int(time.time()))+'.json');batch.write_text(json.dumps(payload,ensure_ascii=False),encoding='utf-8')
  if a.cloud_url and a.cloud_token:
   for attempt in range(1,6):
    try:try_upload(a.cloud_url,a.cloud_token,payload);batch.unlink(missing_ok=True);emit({'event':'uploaded','count':len(items)});break
    except Exception as e:emit({'event':'upload_retry','attempt':attempt,'error':str(e)});time.sleep(min(2**attempt*5,120))
   if batch.exists():emit({'event':'upload_pending','file':str(batch),'message':'上传暂未成功，批次已保存，后续启动可重试'})
  else:emit({'event':'upload_pending','file':str(batch),'message':'未配置云端服务，批次已暂存'})
 finally:
  if ctl:ctl.close()
if __name__=='__main__':main()

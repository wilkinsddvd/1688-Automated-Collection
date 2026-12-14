"""Packaged entrypoint. The desktop app starts this executable with a JSON rules file."""
import argparse, json, sys, time
from urllib.parse import quote
from edge_controller import EdgeController

def main():
 p=argparse.ArgumentParser(); p.add_argument('--rules',required=True); p.add_argument('--cloud-url'); p.add_argument('--cloud-token'); a=p.parse_args()
 rules=json.load(open(a.rules,encoding='utf-8')); terms=rules.get('keywords',[])
 if not terms: raise SystemExit('至少配置一个关键词')
 controller=None
 try:
  controller=EdgeController('https://s.1688.com/selloffer/offer_search.htm?keywords='+quote(terms[0]))
  for term in terms:
   controller.navigate('https://s.1688.com/selloffer/offer_search.htm?keywords='+quote(term))
   print(json.dumps({'event':'waiting','keyword':term},ensure_ascii=False),flush=True)
   time.sleep(2)
   cards=controller.read("""return [...document.querySelectorAll('a[href*='/offer/']')].map(a=>({title:(a.innerText||a.title||'').trim(),url:a.href})).filter(x=>x.title).slice(0,500)""")
   print(json.dumps({'event':'cards','keyword':term,'count':len(cards),'items':cards},ensure_ascii=False),flush=True)
 finally:
  if controller: controller.close()
if __name__=='__main__':main()

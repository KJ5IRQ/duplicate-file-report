import argparse,hashlib,json
from pathlib import Path
def main():
 p=argparse.ArgumentParser(prog='duplicate-file-report');p.add_argument('root',nargs='?',default='.');p.add_argument('--format',choices=('text','json'),default='text');a=p.parse_args();groups={}
 for f in Path(a.root).rglob('*'):
  if f.is_file() and '.git' not in f.parts:
   h=hashlib.sha256(f.read_bytes()).hexdigest();groups.setdefault(h,[]).append(str(f))
 out=[{'sha256':h,'paths':v} for h,v in sorted(groups.items()) if len(v)>1]
 if a.format=='json':print(json.dumps({'duplicates':out}))
 else:
  for x in out:print(x['sha256'],*x['paths'],sep='\n  ')
 return 1 if out else 0
if __name__=='__main__':raise SystemExit(main())

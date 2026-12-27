"""Data-only inventory for split weights and very small quantizations.
Do not put these extensions in the legacy client's execution pool.
"""
import re
DAY=86400
MICRO={'bonsai17':'1.7','bonsai4':'4','bonsai8':'8'}
FLASH='unsloth/Qwen3.8-Flash-Next-GGUF'

def inspect(repo,get):
    d=get('https://huggingface.co/api/models/'+repo+'?blobs=true')
    if d.get('id','').lower()!=repo.lower() or d.get('gated') or d.get('private'):return {}
    rev=d['sha']
    if not re.fullmatch('[a-f0-9]{40}',rev):return {}
    entries=[]
    for f in d.get('siblings',[]):
        sha=(f.get('lfs') or {}).get('sha256')
        n=f.get('size')
        path=f.get('rfilename','')
        if not re.fullmatch('[a-f0-9]{64}',sha or '') or type(n)!=int or not 0<n<2**39:continue
        if not re.fullmatch(r'[\w.-]+(?:/[\w.-]+)?\.gguf',path,re.I) or '..' in path:continue
        entries.append((path,n,sha))
    return dict(repo=repo,files=entries,rev=rev,license=(d.get('cardData') or {}).get('license'))

def shards(files):
    buckets={}
    for path,n,sha in files:
        if re.search('mmproj|mtp|draft|vision',path,re.I):continue
        m=re.fullmatch(r'(.+?)[-_.]((?:UD-)?(?:I?Q|BF|F)\d[\w_]*?)-(\d{5})-of-(\d{5})\.gguf',path,re.I)
        if not m:continue
        base,q,i,total=m.groups()
        group=buckets.setdefault((base,q,int(total)),{})
        group[int(i)]=(n,sha)
    result=[]
    for (base,q,total),group in buckets.items():
        if not 2<=total<=128 or set(group)!=set(range(1,total+1)):continue
        if len(set(x[1] for x in group.values()))!=total:continue
        result.append(dict(quant=q,size=sum(v[0] for v in group.values()),parts=total))
    return sorted(result,key=lambda v:v['size'])[:18]

def collect(get,group,inventory,prior,cases,now):
    aliases={k:'prism-ml/Bonsai-'+size+'B-gguf' for k,size in MICRO.items()}
    remote=group([FLASH,*aliases.values()],lambda repo:inspect(repo,get))
    cards={}
    for key,repo in aliases.items():
        data=remote.get(repo)
        if not data or data.get('license')!='apache-2.0':continue
        for f,size,sha in data['files']:
            if f.lower()!=('Bonsai-'+MICRO[key]+'B-Q1_0.gguf').lower() or size>2**31:continue
            m=dict(id='live-'+sha[:16],repo=repo,sha=sha,file=f,size=size,rev=data['rev'],license='apache-2.0',quant='Q1_0',name='Bonsai '+MICRO[key]+'B',format='gguf',
                urls=['https://modelscope.cn/models/'+repo+'/resolve/master/'+f,'https://huggingface.co/'+repo+'/resolve/'+data['rev']+'/'+f])
            inventory[key]=m
            cards[key]=dict(repo=repo,size=size,quant=m['quant'],checked=now,sha=sha)
            last=prior.get(key,{})
            if last.get('model')!=sha or now-last.get('stamp',0)>3*DAY:cases.append(key)
            break
    variants=shards((remote.get(FLASH) or {}).get('files',[]))
    if variants:cards['flashnext']=dict(repo=FLASH,variants=variants,checked=now)
    inventory['special_cards']=cards

def publish(inventory,old,tests,tracking,engine,now):
    cards={k:v for k,v in old.get('special_cards',{}).items() if 0<=now-v['checked']<14*DAY}
    cards.update(inventory.get('special_cards',{}))
    previous={v['model']['sha']:v for v in old.get('micro',[])}
    approved=[]
    for key,sz in MICRO.items():
        x=tests.get(key,{})
        sha=cards.get(key,{}).get('sha')
        if not sha or sha!=x.get('model') or x.get('engine')!=engine['sha']:continue
        if not 0<=now-x['stamp']<14*DAY:continue
        state=tracking.get('combo/'+sha+'/'+engine['sha'],{}).get('state')
        cards[key]['state']=state
        s=x.get('sample') or {}
        m=inventory.get(key) or previous.get(sha,{}).get('model')
        if not m or state!='verified' or s.get('correct')!=2 or not s.get('stream') or s.get('state')!='passed':continue
        if m['sha']!=sha or m['repo']!='prism-ml/Bonsai-'+sz+'B-gguf' or m['quant']!='Q1_0' or m['size']!=cards[key]['size']:continue
        approved.append(dict(model=m,engine=engine,sample=s,tested=x['stamp'],preview=False,context=65536 if sz=='8' else 32768,architecture=dict(name='qwen3',moe=False)))
    return cards,approved

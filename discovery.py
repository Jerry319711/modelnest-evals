"""Refresh public inventories. Nothing from these responses is interpreted as code."""
import urllib.request as u,urllib.parse as parse,json,os,re,hashlib,concurrent.futures,time
from pathlib import Path

SUITE=json.loads(Path("suite.json").read_bytes())
NOW=int(time.time())
DAY=86400
OWNERS={'openbmb','qwen','google','microsoft','ibm-granite','huggingfacetb','liquidai','mistralai','deepseek-ai','unsloth','bartowski','lmstudio-community','openai','nvidia','ista-daslab'}
BLOCK=re.compile(r'embed|rerank|draft|vision|clip|guard|mmproj|music|audio|uncensored|abliterat|mtp|whisper|base\b|dflash|[-_]vl[-_]|diffusion|image|ocr|dspark|ngram|flash[-_]next',re.I)
LICENSE={'apache-2.0','mit','bsd-3-clause','bsd-2-clause','isc'}
def digest(obj):return hashlib.sha256(json.dumps(obj,sort_keys=True,separators=(',',':')).encode()).hexdigest()
def get(url):
    headers={'User-Agent':'ModelNest-integration/1'}
    if url.startswith('https://api.github.com/'):
        headers['Authorization']='Bearer '+os.environ['GH_TOKEN']
    req=u.Request(url)
    for k,v in headers.items():req.add_unredirected_header(k,v)
    with u.urlopen(req,timeout=15) as res:buf=res.read(12*2**20)
    return json.loads(buf)

def community(site,sort):
    search=""
    if sort.startswith("owner-"):
        search="&author="+sort[6:]
        sort='createdAt'
    if sort.startswith("size-"):
        search="&search="+sort[5:]
        sort='downloads'
    if site=='hf':
        rows=get('https://huggingface.co/api/models?filter=gguf&direction=-1&limit=60&sort='+sort+search)
    else:
        rows=get('https://www.modelscope.cn/openapi/v1/models?search=GGUF&page_number=1&page_size=40&sort='+('last_modified' if sort=='lastModified' else sort))['data']['models']
    out=[]
    for x in rows:
        repo=x.get('id','')
        if not re.fullmatch(r'[\w.-]+/[\w.-]+',repo) or '..' in repo or repo.split('/')[0].lower() not in OWNERS:continue
        if 'gguf' not in repo.lower() or BLOCK.search(repo) or x.get('gated') or x.get('private'):continue
        out.append(dict(repo=repo,site=site,likes=int(x.get("likes") or 0),downloads=int(x.get("downloads") or 0),
            date=str(x.get('createdAt') or x.get('created_at') or '')[:10],license=x.get("license")))
    return out[:(7 if search.startswith("&author=") else 10)]

def weights(row):
    repo=row['repo'];site=row['site'];hf=site=="hf"
    if hf:
        data=get('https://huggingface.co/api/models/'+repo+'?blobs=true')
        if data.get('private') or data.get('gated'):return []
        files=data["siblings"];license=(data.get('cardData') or {}).get("license")
    else:
        data=get('https://www.modelscope.cn/api/v1/models/'+repo+'/repo/files?Revision=master&Recursive=true')
        files=data['Data']['Files'];license=row["license"]
    license=str(license).lower()
    if license not in LICENSE:return []
    card=data.get('cardData') or {}
    parent=card.get('base_model') or ''
    if isinstance(parent,list):parent=parent[0] if len(parent)==1 else ''
    if not isinstance(parent,str) or not re.fullmatch(r'[\w.-]+/[\w.-]+',parent) or '..' in parent:parent=''
    created=str(data.get('createdAt') or row['date'])[:10]
    found=[]
    for item in files:
        if hf:
            file=item.get('rfilename');sha=(item.get('lfs') or {}).get("sha256");size=item.get('size');rev=data.get('sha')
        else:
            file=item.get('Path');sha=item.get('Sha256');size=item.get('Size');rev=item.get('Revision')
        if not file or not re.fullmatch(r'[\w.-]+\.gguf',file,re.I) or ".." in file or BLOCK.search(file) or '-of-' in file:continue
        quant=re.search(r'(?:[-_.])(IQ[34]_(?:XXS|XS|S|M|NL)|Q[345]_K_[SM]|Q6_K|Q8_0)\.gguf$',file,re.I)
        if not quant or not re.fullmatch('[a-f0-9]{64}',sha or '') or not re.fullmatch('[a-f0-9]{40}',rev or ''):continue
        if not isinstance(size,int) or not 100*2**20<size<160*2**30:continue
        w=dict(site=site,repo=repo,file=file,rev=rev,sha=sha,size=size,license=license)
        context=(data.get("gguf") or {}).get("context_length")
        if type(context)==int and 512<=context<=2**24:w['context']=context
        found.append(dict(kind='weight',id=digest(['weight',site,repo,sha]),file=w,repo=repo,site=site,version=quant[1].upper(),
           downloads=row["downloads"],likes=row["likes"],date='',parent=parent,uploaded=created,record=None,status='active',seen=NOW))
    return found

def release(repo):
    arr=get("https://api.github.com/repos/"+repo+"/releases?per_page=6")
    v=next((r for r in arr if not r['draft'] and not r['prerelease']),None) or next((r for r in arr if not r['draft']),None)
    if not v:return dict(repo=repo,state='tracking')
    d=dict(repo=repo,state='candidate',tag=v['tag_name'][:80],published=v['published_at'],preview=v['prerelease'])
    if repo=='ggml-org/llama.cpp':
        for rev in arr:
            ver=rev['tag_name']
            if rev['draft'] or not re.fullmatch('b[0-9]+',ver):continue
            name='llama-'+ver+'-bin-win-cpu-x64.zip'
            f=next((a for a in rev['assets'] if a['name']==name),None)
            if not f or not re.fullmatch('sha256:[a-f0-9]{64}',f.get('digest') or '') or not 2**20<f['size']<220*2**20:continue
            record=dict(SUITE['engine'],version=ver,urls=['https://github.com/'+repo+'/releases/download/'+ver+'/'+name],size=f['size'],sha=f['digest'][7:])
            d.update(build=dict(id=digest([repo,ver,name]),version=ver,kind='engine',repo=repo,status="active",seen=NOW,
               record=record,asset_id=f['id'],released=rev['published_at'],preview=rev['prerelease']))
            break
    return d

def attestation(k):
    w=SUITE['models'][k]
    info=get('https://huggingface.co/api/models/'+w['repo']+'/revision/'+w['rev']+'?blobs=true')
    f=next(x for x in info['siblings'] if x['rfilename']==w['file'])
    return dict(key=k,engine=w['engine'],sha=w['sha'],size=w['size'],repo=w['repo'],checked=NOW,
        state='pinned' if f['size']==w['size'] and f['lfs']['sha256']==w['sha'] and info['sha']==w['rev'] else 'mismatch')

def group(items,fn):
    out={}
    with concurrent.futures.ThreadPoolExecutor(5) as pool:
        jobs={pool.submit(fn,k):k for k in items}
        for job in concurrent.futures.as_completed(jobs):
            try:out[jobs[job]]=job.result()
            except Exception as e:print("missing",jobs[job],type(e).__name__,getattr(e,'code',''))
    return out

def challenge(pool,prior):
    history=prior.get('ci',{})
    seen={k.split('/')[1] for k in history.get('tracking',{}) if k.startswith('combo/')}
    if history.get('policy')!=2:seen=set()
    models=[x for x in pool if x['kind']=='weight' and x['site']=='hf' and x['file']['size']<=3*2**30 and
        x['repo'].split('/')[0].lower() in {'qwen','openbmb','microsoft','ibm-granite','liquidai','huggingfacetb','deepseek-ai'} and
        x['file']['sha'] not in {m['sha'] for m in SUITE['models'].values()} and x['file'].get("context",8192)>=8192]
    if not models:return
    x=max(models,key=lambda x:(x["file"]["sha"] not in seen,x["date"],x["version"]=='Q4_K_M',x["downloads"]))
    w=x["file"];repo=x["repo"];f=w["file"]
    return dict(id='live-'+w['sha'][:16],name=repo.split('/')[-1][:-5][:95],quant=x['version'],format='gguf',
        urls=['https://modelscope.cn/models/'+repo+'/resolve/master/'+f,'https://huggingface.co/'+repo+'/resolve/'+w['rev']+'/'+f],
        **{k:w[k] for k in ('file','license','repo','size','sha','rev')})

def origin(repo):
    data=get('https://huggingface.co/api/models/'+repo)
    if data['id'].casefold()!=repo.casefold():return {}
    return dict(date=data.get('createdAt','')[:10],downloads=data.get('downloads',0))

def annotate(pool):
    parents={x['parent'] for x in pool.values() if x['parent']}
    sources=group(sorted(parents)[:95],origin)
    by_sha={}
    for x in pool.values():
        when=sources.get(x['parent'],{}).get('date','')
        if re.fullmatch(r'20\d\d-\d\d-\d\d',when):
            x['date']=when
            by_sha[x['file']['sha']]=x
    for x in pool.values():
        source=by_sha.get(x['file']['sha'])
        if source and not x["date"]:
            x.update(date=source['date'],parent=source['parent'])

def main():
    previous=get("https://raw.githubusercontent.com/Jerry319711/modelnest-catalog/main/index.json?t="+str(NOW))['doc']
    gh=group(SUITE['projects'],release)
    hubs=group([(s,o) for s in ('hf','ms') for o in ('downloads','lastModified','likes')]+[('hf',s) for s in ['createdAt','trendingScore','size-1B','size-2B','size-4B','size-Flash','size-Inkling','size-35B']]+[('hf','owner-'+author) for author in ('Qwen','unsloth','bartowski','OpenBMB','lmstudio-community','LiquidAI','microsoft','HuggingFaceTB','ibm-granite','ggml-org','deepseek-ai')],lambda p:community(*p))
    repos={(x['site'],x['repo']):x for page in hubs.values() for x in page}
    details=group(repos,lambda k:weights(repos[k]))
    pool={x['id']:x for files in details.values() for x in files}
    annotate(pool)
    models=group(['strata','basalt','qwen4','mistral5','gemma'],attestation)
    build=gh.get('ggml-org/llama.cpp',{}).pop('build',None)
    if build:pool[build['id']]=build
    inventory=dict(checked=NOW,projects=gh,artifacts=models,pool=sorted(pool.values(),key=lambda x:x.get('date',''),reverse=True)[:900],
        sources=[dict(source=label,last=NOW,available=any(s==site and entries for (s,_),entries in details.items())) for site,label in [('hf','Hugging Face'),('ms','魔搭')]]
            +[dict(source='GitHub',last=NOW,available=bool(gh)),dict(source='ggml-org/llama.cpp',last=NOW,available=bool(build))])
    prior=previous.get("ci",{}).get("tests",{})
    cases=[]
    for k in ["mini","qwen","strata","basalt","q8","q14","mini15","glimmer30"]:
        last=prior.get(k,{})
        due=7*DAY if k in ("glimmer30","mini15","q8") else DAY
        repo={"strata":"Niko1221/Strata","basalt":"jesdga95/basalt"}.get(k)
        if (k=='mini15' and not prior.get('glimmer30')) or NOW-last.get("stamp",0)>=due or (repo and gh.get(repo,{}).get('tag')!=last.get('tag')):cases.append(k)
    inventory["challenge"]=challenge(inventory["pool"],previous)
    if inventory["challenge"] and (previous.get("ci",{}).get("policy")!=2 or NOW-prior.get("challenge",{}).get("stamp",0)>=DAY):cases.append("challenge")
    if build and int(build['version'][1:])>int(SUITE['engine']['version'][1:]):
        inventory['upgrade']=build
        if prior.get("upgrade",{}).get("engine")!=build["record"]["sha"] or NOW-prior.get("upgrade",{}).get("stamp",0)>7*DAY:
            cases.append("upgrade")
            if "mini" not in cases:cases.append("mini")
    if not cases:cases.append('mini')
    print("community",len(details),"repos",len(pool),"records",inventory["sources"])
    print("tracked",len(gh),"model checks",[(k,x['state']) for k,x in models.items()],"matrix",cases)
    Path('inventory.json').write_text(json.dumps(inventory),'utf8')
    with open(os.environ['GITHUB_OUTPUT'],'a') as output:print('cases='+json.dumps(cases),file=output)
if __name__=="__main__":main()

"""Refresh public inventories. Nothing from these responses is interpreted as code."""
import urllib.request as u,urllib.parse as parse,json,os,re,hashlib,concurrent.futures,time
from pathlib import Path

SUITE=json.loads(Path("suite.json").read_bytes())
NOW=int(time.time())
DAY=86400
OWNERS={'openbmb','qwen','google','microsoft','ibm-granite','huggingfacetb','liquidai','mistralai','deepseek-ai','unsloth','bartowski','lmstudio-community','openai','nvidia','ista-daslab'}
BLOCK=re.compile(r'embed|rerank|draft|vision|clip|guard|mmproj|music|audio|uncensored|abliterat|mtp|whisper|base\b|dflash|[-_]vl[-_]|diffusion|image|ocr|dspark|ngram|speech|parser|ground|medai|[-_]v[-_]|whisper|wav2|sideload|radiance|decision|flux|sdxl|heretic|tts|abliterat|draft|[-_]vl[-_]|[-_]v[-_]|[-_]base\b',re.I)
LICENSE={'apache-2.0','mit','bsd-3-clause','bsd-2-clause','isc'}
def digest(obj):return hashlib.sha256(json.dumps(obj,sort_keys=True,separators=(',',':')).encode()).hexdigest()
def get(url):
    headers={'User-Agent':'ModelNest-integration/1'}
    if url.startswith('https://api.github.com/') and not url.startswith('https://api.github.com/gists/'):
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
    if not parent and hf and repo.split('/')[0].lower() not in ('unsloth','bartowski','lmstudio-community','ista-daslab'):
        parent=re.sub(r'[-_.]gguf$','',repo,flags=re.I)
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
    from adapters import detect_assets
    d=dict(platforms=detect_assets(v),repo=repo,state='candidate',tag=v['tag_name'][:80],published=v['published_at'],preview=v['prerelease'])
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

TRACKS=json.loads(Path("tracks.json").read_bytes())

def inspect_release(pair):
    repo,tag=pair
    rel=get(f"https://api.github.com/repos/{repo}/releases/tags/{tag}")
    if rel.get('draft') or rel.get('tag_name')!=tag:return {}
    return {x['name']:x.get('digest') for x in rel['assets']}

def group(items,fn):
    out={}
    with concurrent.futures.ThreadPoolExecutor(5) as pool:
        jobs={pool.submit(fn,k):k for k in items}
        for job in concurrent.futures.as_completed(jobs):
            try:out[jobs[job]]=job.result()
            except Exception as e:print("missing",jobs[job],type(e).__name__,getattr(e,'code',''))
    return out

def architecture(cfg):
    name=cfg.get('model_type','')
    if not isinstance(name,str) or not re.fullmatch(r'[\w.-]{1,55}',name):name='unknown'
    layers=cfg.get('layer_types') or []
    if cfg.get('kv_lora_rank'):cache='latent'
    elif any('linear' in str(l) or 'mamba' in str(l) for l in layers):cache='hybrid'
    elif cfg.get('num_key_value_heads',0) and cfg.get('num_key_value_heads')!=cfg.get('num_attention_heads'):cache='gqa'
    else:cache='standard'
    return dict(name=name,cache=cache,moe=bool(cfg.get('num_experts_per_tok') or cfg.get('num_local_experts') or cfg.get('n_routed_experts')))

def origin(repo):
    data=get('https://huggingface.co/api/models/'+repo)
    if data['id'].casefold()!=repo.casefold():return {}
    info=dict(date=data.get('createdAt','')[:10],downloads=data.get('downloads',0))
    # Read only data, never run repository code. Bound FP16 KV with full attention on every layer.
    try:
        cfg=get('https://huggingface.co/'+repo+'/resolve/'+data['sha']+'/config.json')
        cfg=cfg.get('text_config') or cfg
        info['arch']=architecture(cfg)
        count=(data.get('safetensors') or {}).get('total')
        if type(count)==int and 1e6<=count<=1e13:info['arch']['parameters']=count
        for field,label in [('num_experts','experts'),('num_experts_per_tok','active_experts')]:
            if type(cfg.get(field))==int and 0<cfg[field]<=65536:info['arch'][label]=cfg[field]
        layers=cfg['num_hidden_layers'];heads=cfg['num_attention_heads']
        width=cfg.get('head_dim') or cfg['hidden_size']//heads
        n=cfg.get('num_key_value_heads') or heads
        b=4*layers*width*n
        if type(b)==int and 8192<=b<=4194304 and not cfg.get('kv_lora_rank'):info['kvbytes']=b
        cap=cfg.get('max_position_embeddings')
        if type(cap)==int and 2048<=cap<=2**24:info['cap']=cap
    except Exception:pass
    return info

def annotate(pool):
    parents={x['parent'] for x in pool.values() if x['parent']}
    sources=group(sorted(parents)[:95],origin)
    by_sha={}
    for x in pool.values():
        when=sources.get(x['parent'],{}).get('date','')
        if re.fullmatch(r'20\d\d-\d\d-\d\d',when):
            x['date']=when
            info=sources[x['parent']]
            if 'arch' in info:x['architecture']=info['arch']
            if 'kvbytes' in info:x['kvbytes']=info['kvbytes']
            if 'cap' in info:x['file']['context']=min(info['cap'],x['file'].get('context',2**24))
            by_sha[x['file']['sha']]=x
    for x in pool.values():
        source=by_sha.get(x['file']['sha'])
        if source and not x["date"]:
            x.update(date=source['date'],parent=source['parent'])
            if 'architecture' in source:x['architecture']=source['architecture']
            if 'kvbytes' in source:x['kvbytes']=source['kvbytes']
            if 'context' in source['file']:x['file']['context']=source['file']['context']

def frontier(pool,previous,lo,hi):
    # Give every resource tier a chance. Recency precedes popularity and rotation.
    from policy import valid_file,pilot_engine
    pilot=pilot_engine(previous,NOW)
    from datetime import datetime,timezone
    boundary=datetime.fromtimestamp(NOW-365*DAY,timezone.utc).date().isoformat()
    tested=previous.get('ci',{}).get('tracking',{})
    trust={'qwen','openbmb','microsoft','ibm-granite','liquidai','huggingfacetb','deepseek-ai','google','thinkingmachines','meta-models','mistralai'}
    candidates=[]
    for x in pool:
        if x.get('kind')!='weight' or x['site']!='hf' or not valid_file(x):continue
        w=x['file']
        if x.get('parent','').split('/')[0].lower() not in trust or not boundary<=x['date']<=time.strftime('%Y-%m-%d',time.gmtime(NOW)):continue
        if not lo*2**30<w['size']<=hi*2**30 or w.get('context',0)<8192:continue
        if x['version'] not in ('Q4_K_M','Q5_K_M','Q6_K','Q8_0') and hi<=3:continue
        if w['sha'] in {m['sha'] for m in SUITE['models'].values()}:continue
        slot='combo/'+w['sha']+'/'+pilot['sha']
        if NOW-tested.get(slot,{}).get('last',0)<14*DAY:continue
        if tested.get(slot,{}).get("state")=="retired" and previous.get("ci",{}).get("profile_revision")==2:continue
        candidates.append(x)
    if not candidates:return
    # Rotate different architectures ahead of re-quantizations within the same month.
    tested_arch={x.get("architecture",{}).get("name") for x in previous.get("pool",[]) if x.get("kind")=="weight" and
                 tested.get('combo/'+x['file']['sha']+'/'+pilot['sha'],{}).get('state')=='verified'}
    x=max(candidates,key=lambda x:(x["date"][:7],x.get('architecture',{}).get('name') not in tested_arch,x["date"],x["version"]=='Q4_K_M',x['version']=='Q5_K_M',x['downloads'],-x['file']['size']))
    w=x["file"];repo=x["repo"];f=w["file"]
    return dict(id='live-'+w['sha'][:16],name=repo.split('/')[-1][:-5][:95],quant=x['version'],format='gguf',
        urls=['https://modelscope.cn/models/'+repo+'/resolve/master/'+f,'https://huggingface.co/'+repo+'/resolve/'+w['rev']+'/'+f],
        **{k:w[k] for k in ('file','license','repo','size','sha','rev')})

def engine_watch(known):
    # New projects stay metadata-only until an adapter verifies their release and platform.
    result=[]
    for topic in ('llm-inference','local-llm'):
        try:
            q=parse.quote('topic:'+topic+' stars:>300 archived:false fork:false')
            rows=get('https://api.github.com/search/repositories?sort=updated&order=desc&per_page=40&q='+q)
            for x in rows['items']:
                repo=x['full_name']
                if repo in known or not re.fullmatch(r'[\w.-]+/[\w.-]+',repo):continue
                if not re.search(r'inference|serving|inference engine|runtime|llm server',x.get('description') or '',re.I):continue
                if (x.get('license') or {}).get('spdx_id') not in ('Apache-2.0','BSD-3-Clause','MIT'):continue
                result.append(repo)
        except Exception:continue
    updates=group(list(dict.fromkeys(result))[:7],release)
    return {k:v for k,v in updates.items() if v.get('published')}

def receipt():
    uid=os.environ.get('CLOCK_ID','')
    if not uid:return None
    from datetime import datetime
    assert re.fullmatch('[0-9]{5,20}',uid)
    task=get('https://api.github.com/repos/Jerry319711/modelnest-evals/actions/runs/'+uid)
    assert task['path']=='.github/workflows/clock.yml' and task['head_branch']=='main'
    assert task['event']=='workflow_dispatch' and task['conclusion']=='success'
    assert 0<=NOW-datetime.fromisoformat(task['updated_at'].replace('Z','+00:00')).timestamp()<3600
    start=int(datetime.fromisoformat(task['created_at'].replace('Z','+00:00')).timestamp())
    assert NOW-start>=50
    return dict(run=uid,created=start,elapsed=NOW-start)
def main():
    previous=get("https://raw.githubusercontent.com/Jerry319711/modelnest-catalog/main/index.json?t="+str(NOW))['doc']
    gh=group(SUITE['projects'],release)
    hubs=group([(s,o) for s in ('hf','ms') for o in ('downloads','lastModified','likes')]+[('hf',s) for s in ['createdAt','trendingScore','size-1B','size-2B','size-4B','size-Flash','size-Inkling','size-35B']]+[('hf','owner-'+author) for author in ('Qwen','unsloth','bartowski','OpenBMB','lmstudio-community','LiquidAI','microsoft','HuggingFaceTB','ibm-granite','ggml-org','deepseek-ai')],lambda p:community(*p))
    repos={(x['site'],x['repo']):x for page in hubs.values() for x in page}
    # Sweep different weight classes on successive six-hour refreshes.
    rotation=('0.5B','0.8B','1.5B','3B','7B','8B','9B','12B','14B','20B','24B','27B','30B','32B','70B','MoE')
    offset=(NOW//21600*4)%len(rotation)
    extra=group(['size-'+k for k in rotation[offset:offset+4]],lambda k:community('hf',k))
    for page in extra.values():
        for x in page:repos.setdefault((x['site'],x['repo']),x)
    details=group(repos,lambda k:weights(repos[k]))
    pool={x['id']:x for files in details.values() for x in files}
    annotate(pool)
    models=group(['strata','basalt','qwen4','mistral5','gemma'],attestation)
    build=gh.get('ggml-org/llama.cpp',{}).pop('build',None)
    if build:pool[build['id']]=build
    inventory=dict(checked=NOW,projects=gh,artifacts=models,pool=sorted(pool.values(),key=lambda x:x.get('date',''),reverse=True)[:900],
        sources=[dict(source=label,last=NOW,available=any(s==site and entries for (s,_),entries in details.items())) for site,label in [('hf','Hugging Face'),('ms','魔搭')]]
            +[dict(source='GitHub',last=NOW,available=bool(gh)),dict(source='ggml-org/llama.cpp',last=NOW,available=bool(build))])
    import signals
    inventory['references']=signals.collect()
    releases=group(set((repo,tag) for repo,tag,_,_ in TRACKS.values()),inspect_release)
    inventory['tracks']={k:releases[repo,tag].get(name) or 'missing' for k,(repo,tag,name,_) in TRACKS.items() if releases.get((repo,tag))}
    inventory['watch']=engine_watch(gh)
    print('new release watch',list(inventory['watch']))
    from policy import pilot_engine
    inventory['pilot']=pilot_engine(previous,NOW)
    inventory['clock']=receipt()
    prior=previous.get("ci",{}).get("tests",{})
    cases=[]
    for k in ["mini","qwen","strata","basalt","q8","q14","mini15","glimmer30"]:
        last=prior.get(k,{})
        due=7*DAY if k in ("glimmer30","mini15","q8") else DAY
        repo={"strata":"Niko1221/Strata","basalt":"jesdga95/basalt"}.get(k)
        if (k=='mini15' and not prior.get('glimmer30')) or NOW-last.get("stamp",0)>=due or (repo and gh.get(repo,{}).get('tag')!=last.get('tag')):cases.append(k)
    for key,lo,hi in [('compact',0,1),('challenge',1,3),('extended',3,10.25)]:
        entry=frontier(inventory['pool'],previous,lo,hi)
        inventory[key]=entry
        if not entry:continue
        print('selected',key,entry['repo'],entry['quant'])
        # New lineage or new runtime triggers a trial without waiting for the periodic retest.
        fresh=entry['sha'] not in {r['file']['sha'] for r in previous.get('pool',[]) if r.get('kind')=='weight'}
        initial=previous.get('ci',{}).get('desktop',{}).get('policy')!=2
        if initial or fresh or prior.get(key,{}).get('reason')=='BenchmarkTimeout' or (key=='extended' and previous.get('ci',{}).get('pilot')!=inventory['pilot']['version']) or (key=='challenge' and (inventory['clock'] and not previous.get('ci',{}).get('clock') or os.environ.get('GITHUB_EVENT_NAME')=='schedule' and not previous.get('ci',{}).get('cron'))) or NOW-prior.get(key,{}).get("stamp",0)>=(3 if lo==3 else 1)*DAY:cases.append(key)
    if build and int(build['version'][1:])>int(SUITE['engine']['version'][1:]):
        inventory['upgrade']=build
        if prior.get("upgrade",{}).get("engine")!=build["record"]["sha"] or NOW-prior.get("upgrade",{}).get("stamp",0)>7*DAY:
            cases.append("upgrade")
            if "mini" not in cases:cases.append("mini")
    from adapters import match_release,FORK,KOBOLD,kobold_versions
    kobolds=[]
    for kind,repo in [('variant',FORK),('kobold',KOBOLD),('koboldprev',KOBOLD)]:
        try:
            if kind=='koboldprev':
                if len(kobolds)<2:continue
                fork=kobolds[1]
            else:
                releases=get('https://api.github.com/repos/'+repo+'/releases?per_page=6')
                if kind=='kobold':
                    kobolds=kobold_versions(releases)
                    fork=kobolds[0] if kobolds else None
                else:fork=match_release(releases,repo)
            if not fork:continue
            inventory[kind]=fork
            if kind!='koboldprev':gh[repo]=dict(repo=repo,tag=fork['record']['version'],published=fork['published'],preview=fork['preview'],platforms=['windows'])
            recent=prior.get(kind,{})
            if (kind=='kobold' and 'koboldprev' not in prior) or recent.get('engine')!=fork['record']['sha'] or recent.get('model')!=SUITE['models']['fit']['sha'] or NOW-recent.get('stamp',0)>7*DAY:
                cases.append(kind)
                if 'fit' not in cases:cases.append('fit')
        except Exception as exc:print('variant unavailable',type(exc).__name__)
    from model_inventory import collect
    collect(get,group,inventory,prior,cases,NOW)
    if not cases:cases.append('mini')
    print("community",len(details),"repos",len(pool),"records",inventory["sources"])
    print("tracked",len(gh),"model checks",[(k,x['state']) for k,x in models.items()],"matrix",cases)
    Path('inventory.json').write_text(json.dumps(inventory),'utf8')
    with open(os.environ['GITHUB_OUTPUT'],'a') as output:print('cases='+json.dumps(cases),file=output)
if __name__=="__main__":main()

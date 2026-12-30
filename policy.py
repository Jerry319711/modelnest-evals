"""Compatibility and retirement rules for immutable artifacts. No network calls."""
import json,re,time,math,hashlib
from pathlib import Path
from model_inventory import MICRO,publish
from discovery import SUITE,DAY,digest,BLOCK,OWNERS,LICENSE

def tracks(inventory,old,now):
    # Installer integrity is independent of latest CLI smoke tests. No inference claim.
    from discovery import TRACKS
    out={}
    for key,(_,tag,_,sha) in TRACKS.items():
        actual=inventory.get("tracks",{}).get(key)
        prev=old.get("tracks",{}).get(key,{})
        if actual:
            out[key]=dict(tag=tag,sha=sha,checked=now,state="matched" if actual=="sha256:"+sha else "quarantine")
        elif prev.get("sha")==sha and prev.get("tag")==tag and (prev.get("state")=="quarantine" or 0<=now-prev["checked"]<7*DAY):
            out[key]=prev
    return out

def desktop(ci,retired):
    # Only the public, anonymous planner output. Never executable recipes.
    sheet=json.loads(Path('desktop.json').read_bytes())
    deny=set(retired)
    blocked=('failed','retired','quarantine','withdrawn')
    deny.update(x.get('sha') for x in [*ci['matrix'],*ci.get('special_cards',{}).values()] if x.get('state') in blocked)
    reject=set()
    for i,(name,q,engine,ctx,size,sha,recipe,key) in enumerate(sheet['rows']):
        if key=='omlx':key='omlx26'
        track=ci.get('tracks',{}).get(key)
        if sha in deny or track and track.get('state')!='matched' or ci['engines'].get(key,{}).get('state') in blocked:reject.add(i)
    for band in sheet['grid'].values():
        for ram,ids in band.items():band[ram]=[i for i in ids if i not in reject]
    return sheet

def require(x):
    if not x:raise ValueError('invalid evidence')
def valid_file(x):
    try:
        f=x['file'];repo=f['repo'];name=f['file']
        return (x['kind']=='weight' and x['repo']==repo and '..' not in name+repo and
          re.fullmatch(r'[\w.-]+/[\w.-]+',repo) and repo.split('/')[0].lower() in OWNERS and
          "gguf" in repo.lower() and not BLOCK.search(repo+name) and
          not re.search(r'[-_.](vl|v|draft|mtp)[-_.]|decision|diffusion|heretic|radiance|^wan|sideload',repo+name,re.I)
          and re.fullmatch(r'[\w.-]+\.gguf',name,re.I) and not re.search(r'-\d+-of-',name)
          and f['site']==x['site'] and f['site'] in ('hf','ms') and f['license'].lower() in LICENSE
          and re.fullmatch('[0-9a-f]{40}',f['rev']) and re.fullmatch('[0-9a-f]{64}',f['sha'])
          and type(f['size'])==int and 0<f['size']<2**38 and re.fullmatch('IQ[34]_(?:XXS|XS|S|M|NL)|Q[345]_K_[SM]|Q6_K|Q8_0',x['version']))
    except Exception:return False

def valid_engine(e):
    base=SUITE['engine'];version=e['version']
    return (set(e)==set(base) and re.fullmatch('b[0-9]+',version) and
        all(e[k]==base[k] for k in ('platform','asset','backend','id','repo','protocol','format')) and
        e['urls']==['https://github.com/ggml-org/llama.cpp/releases/download/'+version+'/llama-'+version+'-bin-win-cpu-x64.zip']
        and re.fullmatch('[a-f0-9]{64}',e['sha']) and 2**20<e['size']<220*2**20)
def valid_sample(s,e):
    return (s['version']==e['version'] and s['backend']=='cpu' and s['ctx'] in (2048,8192)
        and ('tasks' not in s or (len(s['tasks'])==4 and all(type(t)==int and t in (0,1) for t in s['tasks'])))
        and s['threads']==4 and s['n']==3 and s['tests']==2 and 0<=s['strict']<=s['correct']<=2
        and all(type(s[k]) in (float,int) and 0<s[k]<1e6 for k in ('decode','prefill')))
def passes(s):return s['correct']==2 and s['state']=='passed'
def faster(new,base):
    def cost(s):return 1024/s['prefill']+256/s['decode']
    return passes(new) and passes(base) and new['strict']>=base['strict'] and cost(new)<=1.05*cost(base)
def lifecycle(old,state,now,ttl=14*DAY):
    if state=="ok":return dict(state="verified",last=now,failures=0)
    last=old.get("last",0)
    count=old.get("failures",0)+int(state=="failed")
    if state=="mismatch" or count>=2 or last and now-last>ttl:status="retired"
    elif state=="failed" or old.get("state")=="quarantine":status="quarantine"
    elif old.get("state")=="retired":status="retired"
    else:status="unverified"
    return dict(state=status,last=last,failures=count)
def slot(x):
    # Version-one catalog identity includes all public recipe metadata.
    app=dict(id='write',protocol='llama',name='写作助手',prompt='你是中文写作助手，直接完成用户的要求，只输出最终内容。')
    return digest([app,x['engine'],x['model']])

def withdraw(prev,approved):
    old=set(prev['retired'])|{slot(x) for x in prev['tested']}
    # Reconcile the pair-only tombstone from the first upstream-date migration.
    pair='65a3257e3de068f2596dffc474f5c31158256f9e662da2ecc9d9b0a2ad1c5d9a'
    if pair in old:
        old.remove(pair)
        old.add('b6dcde8cce1234296b1cd318ffa40ed1594265c6cfaa010958f9e24e8f12688d')
    return old-{slot(x) for x in approved}
ROTATING=('compact','challenge','extended')

def pilot_engine(previous,now):
    """Only adopt the engine from a signed, promoted baseline, within its retest period."""
    default=SUITE['engine']
    for pair in previous.get('tested',[]):
        e=pair['engine']
        if pair['model']['sha']!=SUITE['models']['mini']['sha'] or not valid_engine(e):continue
        if int(e['version'][1:])<=int(default['version'][1:]):continue
        if not 0<=now-pair['tested']<=8*DAY or not passes(pair['sample']):continue
        track=previous.get('ci',{}).get('tracking',{})
        if track.get('combo/'+pair['model']['sha']+'/'+e['sha'],{}).get('state')=='verified':return e
    return default

def evaluate(prev,inventory,results,now,run,expected):
    pilot=pilot_engine(prev,inventory['checked'])
    if any(k in ROTATING for k in expected):require(inventory.get('pilot',SUITE['engine'])==pilot)
    def runtime(k):
        if k in ROTATING:return pilot
        if k in ('upgrade','variant','kobold','koboldprev'):return inventory[k]['record']
        return SUITE['engine']
    require(0<=now-inventory['checked']<3600)
    require(any(s["available"] for s in inventory["sources"][:2]))
    require(inventory["sources"][-2]['available'])
    old=prev.get('ci',{})
    tests=dict(old.get("tests",{}))
    tracking=old.get('tracking',{}).copy()
    for k in expected:require(k in results)
    for k,x in results.items():
        require(x['run']==run and x['key']==k and 0<=now-x['stamp']<3600)
        require(len(json.dumps(x))<=3000 and k in expected)
        if x['mode']=='inference':
            e=runtime(k)
            m=inventory[k] if k in MICRO or k in ('challenge','compact','extended') else SUITE["models"]["mini" if k=="upgrade" else "fit" if k in ("variant","kobold","koboldprev") else k]
            require(x["model"]==m["sha"] and x["engine"]==e["sha"] and valid_sample(x["sample"],e))
        tests[k]=x
    engine_checks={}
    for k,repo in [('strata','Niko1221/Strata'),('basalt','jesdga95/basalt')]:
        x=tests.get(k,{})
        tag=inventory['projects'].get(repo,{}).get('tag')
        ok=x.get("mode")=="compatibility" and x.get("tag")==tag and len(x['checks'])==2 and x['checks'][1]==0 and (k=='basalt' or x['checks'][0]==0)
        oldrec=tracking.get(k,{})
        if ok and now-x['stamp']<7*DAY:state='ok'
        elif k in results and x.get('mode')=='compatibility' and x.get("tag")==tag:state='failed'
        else:state='unknown'
        entry=lifecycle(oldrec if oldrec.get("tag")==tag else {},state,now)
        tracking[k]=dict(entry,tag=tag)
        engine_checks[k]=dict(tag=tag,state=entry['state'],inference=False,run=x.get("run"),checked=x.get("stamp"),asset=x.get("sha"))
    matrix=[]
    for key,model in SUITE["models"].items():
        if not model.get("engine"):continue
        engine=model["engine"]
        check=inventory['artifacts'].get(key,{})
        status={'pinned':'ok','mismatch':'mismatch'}.get(check.get('state'),'unknown')
        attr=lifecycle(tracking.get("pin/"+key,{}),status,now)
        tracking["pin/"+key]=attr
        phases=[attr['state'],engine_checks[engine]['state']]
        state="retired" if "retired" in phases else "quarantine" if "quarantine" in phases else "gpu_pending" if phases==["verified","verified"] else "unknown"
        matrix.append(dict(recipe=key,sha=model["sha"],repo=model['repo'],bytes=model['size'],engine=engine,
          release=engine_checks[engine]['tag'],state=state,checked=check.get("checked"),inference=False))
    # Missing upstream responses do not constitute negative measurements.
    known={x['id']:x for x in prev['pool'] if now-x['seen']<30*DAY}
    for x in inventory["pool"]:
        if x["kind"]=='weight' and valid_file(x) or x["kind"]=='engine' and valid_engine(x['record']):
            known[x["id"]]=x
    # Keep measured large GGUFs discoverable even when rankings rotate.
    # They remain hardware-filtered trial candidates, never the starter install.
    for k in ("q8","q14","glimmer30"):
        x=tests.get(k,{})
        m=SUITE['models'][k]
        if x.get('mode')!='inference' or x.get("model")!=m["sha"] or x["engine"]!=SUITE['engine']['sha']:continue
        if not passes(x["sample"]) or now-x['stamp']>=14*DAY:continue
        uid=digest(['weight','hf',m['repo'],m['sha']])
        if known.get(uid,{}).get('seen',0)>=x['stamp']:continue
        w=dict(site='hf',**{t:m[t] for t in ['repo','file','size','sha','rev','license']})
        row=dict(kind='weight',id=uid,site='hf',file=w,repo=m['repo'],version=m['quant'],downloads=0,
                 likes=0,date='',record=None,status='active',seen=x['stamp'])
        if valid_file(row):known[uid]=row
    profiles={x["file"]["sha"]:x for x in sorted(inventory["pool"],key=lambda v:v.get('site')=='hf') if x.get("kind")=="weight" and x.get("date") and valid_file(x)}
    dates={k:v["date"] for k,v in profiles.items()}
    def priority(x):
        return (x['kind']=='engine',bool(x.get('date')),x.get('date',''),x['seen'],x.get('downloads',0),x['id'])
    unique={}
    for row in sorted(known.values(),key=priority,reverse=True):
        identity=('engine',row['record']['sha']) if row['kind']=='engine' else ('weight',row['id'])
        unique.setdefault(identity,row)
    # Reserve one representative per base family and size tier before filling in other quants.
    first={};rest=[]
    for x in unique.values():
        if x['kind']=='engine':key=('engine',x['id'])
        else:
            size=x['file']['size']/2**30
            key=((x.get('parent') or x['repo']).lower(),sum(size>=v for v in (1,3,6,10,16,24,48)))
        if key not in first:first[key]=x
        else:rest.append(x)
    pool=(list(first.values())+rest)[:490]
    # Optional profiles are a separate namespace. Legacy clients never install a new runtime family.
    variants=[p for p in old.get('compatible',[]) if now-p['tested']<14*DAY]
    oldplans={x["model"]["sha"]:x for x in prev["tested"] if now-x['tested']<=30*DAY}
    plans=oldplans.copy()
    for k,x in results.items():
        if k in ("strata","basalt"):continue
        e=runtime(k)
        m=inventory[k] if k in MICRO or k in ('challenge','compact','extended') else SUITE["models"]["mini" if k=="upgrade" else "fit" if k in ("variant","kobold","koboldprev") else k]
        if not m:continue
        identifier='combo/'+m['sha']+'/'+e['sha']
        s=x.get("sample")
        state="ok" if s and passes(s) else "failed" if s or x.get('reason')=="ValueError" else "unknown"
        tracking[identifier]=lifecycle(tracking.get(identifier,{}),state,now,30*DAY)
        if k in ('variant','kobold','koboldprev'):
            from adapters import compatible,standalone
            require(compatible(e) if k=='variant' else standalone(e))
            if state!='unknown':
                variants=[v for v in variants if v['engine']['repo']!=e['repo'] or
                          (k!='variant' and v['engine']['version']!=e['version'] and v['engine']['sha']!=e['sha'])]
            base=results.get('fit',{}).get('sample',{})
            if state=='ok' and s.get("stream") is True and base and passes(base) and valid_sample(base,SUITE['engine']):
                variants.append(dict(model=m,engine=e,sample=s,tested=x['stamp'],preview=inventory[k]['preview'],
                                     date=dates.get(m['sha'],''),context=s['ctx'],
                                     preferred=bool(k=='variant' and faster(s,base) and sum(s.get('tasks',[]))>=sum(base.get('tasks',[])))))
            continue
        if state!="ok":
            if m['sha'] in plans and plans[m['sha']]['engine']['sha']==e['sha'] and tracking[identifier]['state'] in ('retired','quarantine'):
                plans.pop(m['sha'])
            continue
        if k not in ("mini","qwen","challenge","compact","upgrade"):continue
        if k in ('challenge','compact'):
            if sum(s.get('tasks',[]))<2:continue
            if not any(valid_file(row) and row['file']['sha']==m['sha'] for row in inventory['pool'] if row['kind']=='weight'):continue
            if m["size"]>3*1024**3 or not re.search(r'[._-]'+m["quant"]+r'\.gguf$',m['file'],re.I):continue
        if k=='upgrade':
            if "sample" not in results["mini"] or not faster(s,results["mini"]["sample"]):continue
        current=plans.get(m['sha'])
        if current and int(current["engine"]["version"][1:])>int(e["version"][1:]):continue
        plans[m['sha']]=dict(model=m,engine=e,sample=s,tested=x['stamp'],preview=(inventory["upgrade"]["preview"] if k=="upgrade" else True))
    # Age belongs to the upstream base, never the GGUF upload or benchmark.
    import datetime
    cutoff=datetime.datetime.fromtimestamp(max(0,now-365*DAY),datetime.timezone.utc).date().isoformat()
    eligible=[]
    for sha,pair in plans.items():
        date=dates.get(sha) or pair.get('date','')
        if date:pair=dict(pair,date=date)
        if sha in profiles:
            row=profiles[sha]
            pair=dict(pair,kvbytes=row.get('kvbytes'),context=row['file'].get('context'))
        if sha not in (SUITE['models']['mini']['sha'],SUITE['models']['qwen']['sha']) and (not date or date<cutoff):continue
        eligible.append(pair)
    approved=sorted(eligible,key=lambda z:(z.get('date',''),z['tested']),reverse=True)[:16]
    require(approved)
    retired=withdraw(prev,approved)
    # Group file/engine failures by immutable pair, not by family or model title.
    tracking={k:v for k,v in tracking.items() if not k.startswith("combo/") or not v["last"] or now-v["last"]<60*DAY}
    refs={}
    for x in old.get('references',[])+inventory.get('references',[]):
        if not 0<=now-x['checked']<14*DAY:continue
        if not re.fullmatch(r'https://(?:(?:github\.com|gist\.github\.com|eth-lab\.com)/[A-Za-z0-9_./-]+|omlx\.ai/benchmarks/performance/[A-Za-z0-9_-]{4,32})',x['url']):continue
        if not (0<x['decode']<100000 and 0<x['prefill']<1000000):continue
        refs[(x['engine'],x['family'],x['gpu'],x['gb'],x['quant'],x['tag'],x['context'])]=x
    labels=dict(old.get('labels',{}))
    for k in ('challenge','compact','extended'):
        if k in results and inventory.get(k):labels[k]=inventory[k]['name']+' · '+inventory[k]['quant']
    # Extended CPU profiles are opt-in and cannot replace a lightweight starter.
    large={p['model']['sha']:p for p in old.get("extra",[]) if 0<=now-p['tested']<=14*DAY}
    for name in ('extended','q8','q14','glimmer30'):
        proof=tests.get(name,{})
        sha=proof.get('model')
        approved_engine=pilot if name=='extended' else SUITE['engine']
        if not sha or sha not in profiles or proof.get('engine')!=approved_engine['sha'] or proof.get('mode')!='inference':continue
        if not passes(proof['sample']) or now-proof['stamp']>14*DAY:
            large.pop(sha,None);continue
        x=profiles[sha];w=x['file'];repo=w['repo']
        if not (3*2**30<w['size']<14*2**30) or w.get('site')!='hf':continue
        if not re.search(r'[._-]'+x['version']+r'\.gguf$',w['file'],re.I):continue
        if not valid_file(x):continue
        fields={k:w[k] for k in ('file','license','repo','size','sha','rev')}
        m=dict(fields,id='live-'+sha[:16],format='gguf',quant=x['version'],name=repo.split('/')[-1][:-5][:95],
              urls=['https://modelscope.cn/models/'+repo+'/resolve/master/'+w['file'],'https://huggingface.co/'+repo+'/resolve/'+w['rev']+'/'+w['file']])
        large[sha]=dict(model=m,engine=approved_engine,sample=proof['sample'],tested=proof['stamp'],date=x['date'],preview=True,
                        kvbytes=x.get('kvbytes'),context=w.get('context'),architecture=x.get('architecture'))
    extra=[p for sha,p in large.items() if tracking.get('combo/'+sha+'/'+p['engine']['sha'],{}).get('state')=='verified']
    from adapters import KOBOLD
    kobolds=sorted((v for v in variants if v['engine']['repo']==KOBOLD),
                   key=lambda v:tuple(map(int,v['engine']['version'][1:].split('.'))),reverse=True)
    variants=[v for v in variants if v['engine']['repo']!=KOBOLD]+kobolds[:2]
    cards,micro=publish(inventory,old,tests,tracking,SUITE['engine'],now)
    ci=dict(tracks=tracks(inventory,old,now),special_cards=cards,micro=micro,extra=sorted(extra,key=lambda x:x['tested'],reverse=True)[:12],architecture_revision=1,compatible=variants,profile_revision=2,policy=5,pilot=pilot["version"],watch=inventory.get('watch',{}),labels=labels,references=sorted(refs.values(),key=lambda x:x['date'],reverse=True)[:100],run=run,tests=tests,tracking=tracking,projects=inventory["projects"],engines=engine_checks,matrix=matrix)
    return dict(schema=1,revision=max(now,prev["revision"]+1),created=now,expires=now+7*DAY,tested=approved,
        pool=pool,retired=sorted(retired)[-500:],sources=inventory['sources'],ci=ci)

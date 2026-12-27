"""Compatibility and retirement rules for immutable artifacts. No network calls."""
import json,re,time,math,hashlib
from pathlib import Path
from discovery import SUITE,DAY,digest,BLOCK,OWNERS,LICENSE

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
          and type(f['size'])==int and 0<f['size']<2**38 and re.fullmatch('IQ3_XXS|Q[45]_K_M|Q[68]_0',x['version']))
    except Exception:return False

def valid_engine(e):
    base=SUITE['engine'];version=e['version']
    return (set(e)==set(base) and re.fullmatch('b[0-9]+',version) and
        all(e[k]==base[k] for k in ('platform','asset','backend','id','repo','protocol','format')) and
        e['urls']==['https://github.com/ggml-org/llama.cpp/releases/download/'+version+'/llama-'+version+'-bin-win-cpu-x64.zip']
        and re.fullmatch('[a-f0-9]{64}',e['sha']) and 2**20<e['size']<220*2**20)
def valid_sample(s,e):
    return (s['version']==e['version'] and s['backend']=='cpu' and s['ctx'] in (2048,8192)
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
def slot(x):return digest([x['model']['sha'],x['engine']['sha']])
def evaluate(prev,inventory,results,now,run,expected):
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
            e=inventory["upgrade"]["record"] if k=="upgrade" else SUITE['engine']
            m=inventory["challenge"] if k=="challenge" else SUITE["models"]["mini" if k=="upgrade" else k]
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
    pool=sorted(known.values(),key=lambda v:v['seen'],reverse=True)[:360]
    oldplans={x["model"]["sha"]:x for x in prev["tested"] if now-x['tested']<=30*DAY}
    plans=oldplans.copy()
    for k,x in results.items():
        if k in ("strata","basalt"):continue
        e=inventory["upgrade"]["record"] if k=="upgrade" else SUITE["engine"]
        m=inventory["challenge"] if k=="challenge" else SUITE["models"]["mini" if k=="upgrade" else k]
        if not m:continue
        identifier='combo/'+m['sha']+'/'+e['sha']
        s=x.get("sample")
        state="ok" if s and passes(s) else "failed" if s or x.get('reason')=="ValueError" else "unknown"
        tracking[identifier]=lifecycle(tracking.get(identifier,{}),state,now,30*DAY)
        if state!="ok":
            if m['sha'] in plans and plans[m['sha']]['engine']['sha']==e['sha'] and tracking[identifier]['state'] in ('retired','quarantine'):
                plans.pop(m['sha'])
            continue
        if k not in ("mini","qwen","challenge","upgrade"):continue
        if k=='challenge':
            if not any(valid_file(row) and row['file']['sha']==m['sha'] for row in inventory['pool'] if row['kind']=='weight'):continue
            if m["size"]>3*1024**3 or not re.search(r'[._-]'+m["quant"]+r'\.gguf$',m['file'],re.I):continue
        if k=='upgrade':
            if "sample" not in results["mini"] or not faster(s,results["mini"]["sample"]):continue
        current=plans.get(m['sha'])
        if current and int(current["engine"]["version"][1:])>int(e["version"][1:]):continue
        plans[m['sha']]=dict(model=m,engine=e,sample=s,tested=x['stamp'],preview=(inventory["upgrade"]["preview"] if k=="upgrade" else True))
    approved=sorted(plans.values(),key=lambda z:z['tested'],reverse=True)[:16]
    require(approved)
    retired=(set(prev['retired'])|{slot(x) for x in prev['tested']})-{slot(x) for x in approved}
    # Group file/engine failures by immutable pair, not by family or model title.
    tracking={k:v for k,v in tracking.items() if not k.startswith("combo/") or not v["last"] or now-v["last"]<60*DAY}
    ci=dict(policy=2,run=run,tests=tests,tracking=tracking,projects=inventory["projects"],engines=engine_checks,matrix=matrix)
    return dict(schema=1,revision=max(now,prev["revision"]+1),created=now,expires=now+7*DAY,tested=approved,
        pool=pool,retired=sorted(retired)[-500:],sources=inventory['sources'],ci=ci)

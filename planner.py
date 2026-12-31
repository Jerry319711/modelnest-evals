"""Build a fresh hardware directory from current evidence. No executable URLs or commands."""
import datetime as dt
import math,re,json
from pathlib import Path
from collections import Counter

G=1<<30
DAY=86400
BLOCK={'withdrawn','quarantine','retired','failed'}
SUPPORT=json.loads(Path('support.json').read_bytes())
def family(name):
    return re.sub('[^a-z0-9]','',re.sub(r'(?i)^(?:muse[-_ ]|unsloth[-_ ])|(?:[-_ ](?:gsq|rco|gguf|a3b))+$','',name.lower()))

def base_date(s,now):
    try:return (dt.datetime.fromtimestamp(now,dt.timezone.utc).date()-dt.date.fromisoformat(s)).days
    except (ValueError,TypeError):return -1

def gigabytes(row):
    return row[4]/G

def identity(row):
    name,q,engine,ctx,size,sha,recipe,key=row
    return (family(name),key,sha,q,ctx)

def supported(ci,arch,row,now,banned):
    name,q,e,ctx,size,sha,recipe,key=row
    if sha and sha in banned:return False
    tag='omlx26' if key=='omlx' else key
    def good(k):
        x=ci.get('tracks',{}).get(k,{})
        return x.get('state')=='matched' and 0<=now-x.get('checked',0)<7*DAY
    if not good(tag):return False
    if key not in ('basalt','strata'):return True
    if ci.get('engines',{}).get(key,{}).get('state') in BLOCK:return False
    ink=recipe.startswith('ink')
    if arch=='6.1':
        suffix='ink_shape' if ink else 'compact_shape' if recipe=='compact' else 'nemo_shape' if recipe in ('mistral5','nemo2','nemo3') else 'shape'
        if not good('pascal_'+suffix):return False
    parent={'compact':'qwen4','glim3':'strata','nemo2':'mistral5','nemo3':'mistral5'}.get(recipe,'strata' if ink else recipe)
    if parent=='b_mistral':parent='basalt'
    pin=ci.get('tracking',{}).get('pin/'+parent,{})
    return pin.get('state')=='verified' and 0<=now-pin.get('last',0)<7*DAY and not any(m.get('state') in BLOCK and m.get('recipe') in (recipe,parent) for m in ci['matrix'])

def eligible(x,now,denied):
    from policy import valid_file
    if x.get('kind')!='weight' or x.get('status')!='active' or not valid_file(x):return False
    if x['file']['sha'] in denied or x['id'] in denied or not x.get('parent'):return False
    if not 0<=now-x['seen']<30*DAY or not 0<=base_date(x.get('date'),now)<=365:return False
    if re.search(r'(?i)(?:^|[-_/ .])(gui|vision-only|embedding|reranker|reward|ocr|tts|asr|nsfw|uncensored|abliterated|mtp|dflash|draft|dspark|ngram|speech|parser|audio)(?:[-_/ .]|$)',x['repo']):return False
    return bool(re.fullmatch(r'[a-zA-Z0-9._-]{1,128}',x['repo'].split('/')[-1]))

def gguf(x,v,ram):
    w=x['file'];n=w['size'];budget=min(.89*v,.75*ram)*G
    if ram*G<n+3*G or budget<n+G:return
    hint=x.get('kvbytes')
    reserve=(hint*5+3)//4 if type(hint)==int and 8192<=hint<=4194304 else max(192,math.ceil(48*math.sqrt(n/G)))*1024
    limit=min(w.get('context') or 16384,131072 if v>=16 and ram>=30 else 65536)
    ctx=next((2**p for p in range(17,10,-1) if 2**p<=limit and n+G+reserve*(2**p)<=budget),0)
    if ctx:return [x['repo'].split('/')[-1],x['version'],'llama.cpp · VULKAN '+SUPPORT['vulkan'],ctx//1024,n,w['sha'],'','vulkan']

def repository_preference(x):
    # Only break ties between packages of the same source model, quant and context.
    hearts=min(2,math.log10(1+(x.get('likes') or 0))/2)
    volume=min(4,.7*math.log10(1+(x.get('downloads') or 0)))
    return (round(hearts+volume,3),x.get('site')=='ms',x['id'])

def packages(weights,v,ram):
    selected={}
    for x in weights:
        row=gguf(x,v,ram)
        if not row:continue
        k=(x['parent'].casefold(),row[1],row[3])
        if k not in selected or repository_preference(x)>repository_preference(selected[k][0]):
            selected[k]=(x,row)
    return selected.values()

def value(row,v,ram,threads,info,refs,now,apple):
    name,q,e,k,size,sha,recipe,key=row
    scale=gigabytes(row)
    meta=(info or {}).get('architecture') or {}
    p=re.search(r'(?i)(?<!\d)(\d+(?:\.\d+)?)b\b',name.replace('_','-'))
    params=(meta.get('parameters') or 0)/1e9 or (float(p[1]) if p else scale*1.55)
    score=6*math.log2(1+min(50,params))+2.9*math.log2(max(1,k))+min(k/8,4)
    if info:
        age=base_date(info['date'],now)
        score+=9*math.exp(-age/75)+min(3,math.log1p(info.get('likes') or 0)/2)
        score+=min(3,math.log1p(info.get('downloads') or 0)/5)
        if info.get('parent','').split('/')[0].lower() in {'qwen','mistralai','ibm-granite','openbmb','google','microsoft','deepseek-ai','liquidai'}:score+=3
    else:score+=8
    bits=re.search(r'(?i)(?:Q|IQ|^)([34568])',q)
    if bits:score-=1.5*abs(5-int(bits[1]))
    if 'Q2' in q:score-=7
    if apple:score-=6*scale/ram
    elif v:
        score-=6*min(1,scale/v)+18*max(0,scale-.82*v)/ram*(12/threads)**.5
        if key=='vulkan' and scale>.75*v:score-=4
    # Only compare speed for matching package, quant, context and hardware class.
    for x in refs.get((key,family(name),q,k,ram if apple else v),[]):
        if x['tag'] not in e.split() or not 0<=now-x.get('checked',0)<14*DAY:continue
        score+=min(7,math.log2(1+x['decode']/8)*2)+min(5,math.log2(1+x['prefill']/150))
        break
    return score

def rank(scored,origins=None):
    def group(row):
        return (origins or {}).get(row[5],family(row[0]))
    # Limit repeated quants, preserve alternatives even if a backend misses top 3.
    ordered=sorted(scored,key=lambda x:(-x[0],identity(x[1])))
    pairs=set();shortlist=[];counts=Counter()
    for points,row in ordered:
        f,key=group(row),row[-1]
        if (key,f) in pairs or counts[key]>=4:continue
        pairs.add((key,f));counts[key]+=1;shortlist.append((points,row))
    picked=[];families=set();engines=set()
    while len(picked)<3:
        options=[(points+3*(row[-1] not in engines),row) for points,row in shortlist if group(row) not in families]
        if not options:break
        _,row=max(options,key=lambda z:z[0])
        picked.append(row);families.add(group(row));engines.add(row[-1])
    return picked+[row for _,row in shortlist if row not in picked]

def cpu_options(doc,ram,threads,denied):
    best={}
    for pair in doc['tested']+doc['ci'].get('compatible',[])+doc['ci'].get('extra',[]):
        m,e,s=pair['model'],pair['engine'],pair['sample']
        if e.get('backend')!='cpu' or s['state']!='passed' or s['correct']!=2:continue
        if m['sha'] in denied or not 0<=doc['created']-pair['tested']<=14*DAY:continue
        if m['size']/G+1.5>min(ram*.55,3.5 if threads<=6 else 6):continue
        key=e['repo']
        label={'ggml-org/llama.cpp':'llama.cpp','unslothai/llama.cpp':'Unsloth llama.cpp','LostRuins/koboldcpp':'KoboldCpp'}.get(key)
        if not label:continue
        score=math.log2(1+m['size']/G)*4+math.log2(s['decode'])+math.log2(s['prefill'])+sum(s.get('tasks',[]))
        row=[m['name'],m['quant'],label+' · CPU · '+e['version'],s['ctx']//1024,m['size'],m['sha'],'','cpu']
        if not re.fullmatch(r'[\w .+-]{1,128}',m['name']):continue
        k=family(m['name']),key
        if k not in best or best[k][0]<score:best[k]=(score,row)
    return [r for _,r in sorted(best.values(),reverse=True)[:8]]

def engine_review(doc):
    from discovery import TRACKS
    ci=doc['ci']
    versions={}
    for repo,project in {**ci.get('watch',{}),**ci.get('projects',{})}.items():
        if not project.get('tag'):continue
        tag=project['tag']
        matches=[key for key,(owner,v,_,_) in TRACKS.items() if owner==repo and v==tag and ci.get('tracks',{}).get(key,{}).get('state')=='matched']
        tests=[x for x in [*doc['tested'],*ci.get('compatible',[])] if x['engine']['repo']==repo and x['engine']['version']==tag]
        cli=[x for name,x in ci.get('engines',{}).items() if TRACKS.get(name,[None])[0]==repo and x.get('tag')==tag]
        state='inference' if tests else 'cli' if any(x['state']=='verified' for x in cli) else 'pinned' if matches else 'needs_adapter'
        if any(x.get('state') in BLOCK for x in cli):state='blocked'
        versions[repo]=dict(version=tag,state=state,builds=matches,tests=len(tests))
    return versions

def generate(doc):
    ci=doc['ci'];now=doc['created']
    denied=set(doc['retired'])
    for m in [*ci['matrix'],*ci.get('special_cards',{}).values()]:
        if m.get('state') in BLOCK and m.get('sha'):denied.add(m['sha'])
    for key,track in ci.get('tracking',{}).items():
        if key.startswith('combo/') and track.get('state') in BLOCK:denied.add(key.split('/')[1])
    eligible_files=[x for x in doc['pool'] if eligible(x,now,denied)]
    weights={x['file']['sha']:x for x in sorted(eligible_files,key=repository_preference)}
    origins={sha:family(x['parent'].split('/')[-1]) for sha,x in weights.items()}
    refs={}
    for x in ci.get('references',[]):
        if not all(isinstance(x.get(n),(int,float)) and x[n]>0 for n in ('decode','prefill')):continue
        m=re.fullmatch(r'(\d+)[Kk]',str(x.get('context')))
        if m and x.get('tag'):
            refs.setdefault((x['engine'],family(x['family']),x['quant'],int(m[1]),x['gb']),[]).append(x)
    grid={};rows=[];ids={}
    def index(row):
        t=tuple(row)
        if t not in ids:ids[t]=len(rows);rows.append(row)
        return ids[t]
    for hw,mems in SUPPORT['profiles'].items():
        arch,v,t=hw.split('/');v=int(v);t=int(t);apple=arch.startswith('M')
        valid=[(a['package'],a['limits'][hw]) for a in SUPPORT['adapters'] if hw in a['limits'] and supported(ci,arch,a['package'],now,denied)]
        for ram in mems:
            scored=[]
            for row,(low,high) in valid:
                if low<=ram<=high:scored.append((value(row,v,ram,t,None,refs,now,apple),row))
            if not apple:
                for x,row in packages(weights.values(),v,ram):
                    scored.append((value(row,v,ram,t,x,refs,now,False),row))
            if scored:grid.setdefault(hw,{})[str(ram)]=[index(r) for r in rank(scored,origins)]
    for t in (6,12):
        for mem in (4,6,8,12,16,24,32,48,64,96,128):
            options=cpu_options(doc,mem,t,denied)
            if options:grid.setdefault('cpu/0/'+str(t),{})[str(mem)]=[index(r) for r in options]
    if not weights or not rows or not grid:raise ValueError('no verified capacity baseline')
    if any(not grid.get(h) for h in SUPPORT['profiles'] if not h.startswith('M') and int(h.split('/')[1])>=8):
        raise ValueError('empty GPU class')
    for row in rows:
        name,q,engine,ctx,n,sha,recipe,key=row
        if not all(isinstance(x,str) and len(x)<=150 and not re.search(r'[<>&"\\\x00-\x1f]',x) for x in (name,q,engine,sha,recipe,key)):raise ValueError('unsafe label')
        if key not in ('omlx','splash') and not re.fullmatch('[0-9a-f]{64}',sha):raise ValueError('missing pin')
    return dict(policy=2,revision=doc['revision'],expires=doc['expires'],grid=grid,rows=rows,
                review=engine_review(doc),evaluated=len(weights),profiles=sum(map(len,grid.values())),builds=len(ci.get('tracks',{})))

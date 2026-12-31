"""Publish compatibility evidence only. Never import or run downloaded skill code."""
import concurrent.futures, hashlib, json, os, re, time, urllib.request
from pathlib import Path
SOURCES={'github/awesome-copilot':'MIT','heygen-com/hyperframes':'Apache-2.0','coreyhaines31/marketingskills':'MIT'}
RULES={
 'image':(r'generate-image|image-generation|image-prompt|text-to-image',r'image|prompt|visual|style|composition'),
 'video':(r'hyperframes|slideshow|motion-graphics|video-script',r'timeline|scene|video|animation|slide|motion|frame'),
 'office':(r'convert-(?:excel|pdf|word|docx|xlsx)-to-md|meeting-minutes|excel-analysis',r'markdown|data|table|excel|pdf|action|document|summary'),
 'code':(r'premium-frontend-ui|markdown-to-html|frontend-design|responsive-web-design|web-design|html-css',r'css|layout|html|responsive|typography|design'),
 'write':(r'cold-email|email-drafter|copywriting|copy-editing|product-marketing|content-strategy|customer-research|ad-creative|competitor-profiling|seo-audit|sales-enablement|onboarding|pricing|launch|social|.*-communication',r'output|content|customer|audience|example|format|action|goal|question|user')}
probes={}
def grade(items):
    from bench import suite,fetch,call
    import subprocess,zipfile
    engine=suite['engine'];model=suite['models']['mini']
    for data,name in ((engine,'skill-engine.zip'),(model,'skill.gguf')):
        fetch(data['urls'][::-1],data['sha'],data['size'],Path(name))
    with zipfile.ZipFile('skill-engine.zip') as z:z.extractall('skill-engine')
    exe=next(Path('skill-engine').rglob('llama-server.exe'))
    cmd=[str(exe),'-m','skill.gguf','-ngl','0','-t','4','-c','2048','--parallel','1','--host','127.0.0.1','--port','18732','--no-warmup']
    with open('skill-server.log','wb') as log:
        p=subprocess.Popen(cmd,stdout=log,stderr=log)
        try:
            url='http://127.0.0.1:18732'
            for _ in range(100):
                if p.poll()!=None:raise RuntimeError('server exited')
                try:call(url+'/health',timeout=2);break
                except Exception:time.sleep(1)
            tasks={'image':'one image prompt about a pine tree','video':'a two-scene sequence about a pine tree','office':'one Markdown table row about a pine tree','code':'one HTML heading about a pine tree','write':'one short invitation to see a pine tree'}
            for i in items:
                task=tasks[i['kind']]
                prompt='Use the following skill as context only. No tools, URLs or commands.\\n'+probes[i['id']]+'\\nWrite '+task+'. Preserve the literal project name LUNA17 in your answer. English only. No explanation. 24 words maximum.'
                for attempt in range(2):
                    payload=dict(messages=[dict(role='user',content=prompt)],temperature=0,max_tokens=115,chat_template_kwargs=dict(enable_thinking=False))
                    out=call(url+'/v1/chat/completions',payload)['choices'][0]['message']['content'] or ''
                    ok='LUNA17' in out and len(out.strip())>=14 and re.search('pine|tree',out,re.I) and not re.search('https?:|<script|powershell|curl ',out,re.I)
                    if ok:break
                    prompt+=' Begin with LUNA17. Include the exact words pine tree.'
                i['probe']=model['name'] if ok else 'failed'
                print(i['id'], i['probe'],flush=True)
        finally:
            p.terminate();p.wait(20)
def get(url,limit):
    req=urllib.request.Request(url,headers={'User-Agent':'MoliDesk-Skill-Lab/1'})
    with urllib.request.urlopen(req,timeout=25) as r:
        data=r.read(limit+1)
        if len(data)>limit:raise ValueError('oversize')
        return data
def inspect(repo,slug,kind,rev,entry):
    path=entry['path']
    raw=get('https://raw.githubusercontent.com/'+repo+'/'+rev+'/'+path,180000)
    if hashlib.sha1(b'blob '+str(len(raw)).encode()+b'\0'+raw).hexdigest()!=entry['sha']:raise ValueError('revision')
    txt=raw.decode('utf-8-sig').replace('\r','')
    head,sep,body=txt[4:].partition('\n---')
    if not sep or not txt.startswith('---\n') or not re.search('(?m)^name: *.+',head) or 'description:' not in head:raise ValueError('metadata')
    if re.search(r'ignore (?:all |any )?(?:previous|prior|system) instructions|BEGIN (?:RSA |OPENSSH )?PRIVATE KEY|disable (?:antivirus|security)|exfiltrate credentials',txt,re.I):raise ValueError('policy')
    body=re.sub(r'\x60{3}.*?\x60{3}','',body,flags=re.S)
    if len(body)<200:raise ValueError('documentation')
    features=set(re.findall(RULES[kind][1],body.lower()))
    headings=len(re.findall('(?m)^#{1,5} ',body))
    if not features or not headings:raise ValueError('profile')
    score=60+min(20,len(features)*5)+min(10,headings*2)+10*bool(re.search('example|sample|template',body,re.I))
    if score<72:raise ValueError('coverage')
    probes[repo+'/'+slug]=re.sub(r'\s+',' ',body.strip())[:700]
    return dict(id=repo+'/'+slug,kind=kind,revision=rev,sha256=hashlib.sha256(raw).hexdigest(),size=len(raw),license=SOURCES[repo],score=score,features=sorted(features))
def scan(repo):
    tree=json.loads(get('https://api.github.com/repos/'+repo+'/git/trees/main?recursive=1',8500000))
    assert not tree.get('truncated') and re.fullmatch('[a-f0-9]{40}',tree['sha'])
    found=[];rejected=[];missed=[]
    for row in tree['tree']:
        m=re.fullmatch('skills/([a-z0-9-]{2,70})/SKILL.md',row['path'])
        if not m or row['type']!='blob':continue
        for kind,(pat,_) in RULES.items():
            if not re.search(r'(?:^|-)(?:'+pat+r')(?:-|$)',m[1]):continue
            if re.search(r'azure|cloud-|scrap|server-|agent-|mcp-|remotion-to-|registry|cli-|^cli$|hyperframes-cli|github|terraform',m[1]):continue
            try:found.append(inspect(repo,m[1],kind,tree['sha'],row))
            except ValueError:rejected.append(m[1])
            except OSError:missed.append(m[1])
            break
    if missed:raise RuntimeError('temporary failures '+str(missed))
    return found,rejected
def main():
    with concurrent.futures.ThreadPoolExecutor(3) as pool:result=list(pool.map(scan,SOURCES))
    items=sorted([i for ok,bad in result for i in ok],key=lambda i:i['id'])
    failed=[]
    if os.getenv('GITHUB_ACTIONS')=='true':
        grade(items)
        failed=[i['id'] for i in items if i['probe']=='failed']
        items=[i for i in items if i['probe']!='failed']
    assert set(i['kind'] for i in items)==set(RULES),[i['id'] for i in items]
    path=Path('skills-v1.json')
    previous=json.loads(path.read_text('utf8')) if path.exists() else {'items':[]}
    old={i['id']:i for i in previous['items']}
    now=int(time.time())
    for i in items:
        prior=old.get(i['id'])
        i['since']=prior['since'] if prior and prior['sha256']==i['sha256'] else now
    live=set(i['id'] for i in items)
    for key,i in old.items():
        if key not in live and now-i.setdefault('missing',now)<604800:items.append(i)
    data=dict(schema=1,checked=now,run=os.environ.get('GITHUB_RUN_ID','local'),items=items,rejected=failed+[s for _,bad in result for s in bad])
    path.write_text(json.dumps(data,ensure_ascii=True,indent=2)+'\n','utf8')
    print(json.dumps({k:[i['id'].split('/')[-1] for i in items if i['kind']==k] for k in RULES}),data['rejected'])
if __name__=='__main__':main()

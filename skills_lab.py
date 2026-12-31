"""Publish compatibility evidence only. Never import or run downloaded skill code."""
import concurrent.futures, hashlib, json, os, re, time, urllib.request
from pathlib import Path
SOURCES={'obra/superpowers':'MIT','addyosmani/agent-skills':'MIT','JimLiu/baoyu-skills':'MIT','alirezarezvani/claude-skills':'MIT','mattpocock/skills':'MIT','kepano/obsidian-skills':'MIT','github/awesome-copilot':'MIT','heygen-com/hyperframes':'Apache-2.0','coreyhaines31/marketingskills':'MIT'}
RULES={
 'image':(r'image|baoyu-(?:article-illustrator|cover-image|comic|infographic|image-gen|xhs-images)|cinematic-shot-prompting|generate-image|image-generation|image-prompt|text-to-image',r'image|prompt|visual|style|composition'),
 'video':(r'video|demo-video|md-slides|baoyu-slide-deck|video-content-strategist|hyperframes|slideshow|motion-graphics|video-script',r'timeline|scene|video|animation|slide|motion|frame'),
 'office':(r'meeting-analyzer|meetings|weekly-review|md-document|internal-comms|capacity-planner|meeting-minutes|research-summarizer|team-communications|weekly-report|convert-(?:excel|pdf|word|docx|xlsx)-to-md|meeting-minutes|excel-analysis',r'markdown|data|table|excel|pdf|action|document|summary'),
 'code':(r'web-design-reviewer|frontend-ui-engineering|ui-design-system|landing-page-generator|anti-ui-slop|design-system|macos-golden-gate-design|penpot-uiux-design|premium-frontend-ui|markdown-to-html|frontend-design|responsive-web-design|web-design|html-css',r'css|layout|html|responsive|typography|design'),
 'write':(r'writing|teach|prototype|tdd|debugging|systematic-debugging|brainstorming|writing-plans|code-review|to-spec|to-tickets|obsidian-markdown|perfect-docs|diagnosing-bugs|test-driven-development|source-driven-development|debugging-and-error-recovery|accessibility-engineering|code-simplification|documentation|documentation-writer|research|process-mapper|senior-pm|team-communications|gtm-.*|product-.*|create-readme|create-implementation-plan|architecture-blueprint-generator|refactor-plan|implementation-plan|breakdown-plan|create-specification|make-blog-post|performance-review-writer|bug-reproduction-brief|public-relations|ab-testing|ab-test-setup|campaign-analytics|churn-prevention|brand-guidelines|lead-magnets|events|community-marketing|co-marketing|conversion-tracking|emails|offers|competitors|referrals|free-tools|marketing-(?:ideas|psychology|plan|loops)|competitor-alternatives|content-(?:humanizer|production|creator)|email-sequence|linkedin-(?:profile|strategy|content)|marketing-strategy-pmm|source-audit|local-seo-manager|onboarding-cro|referral-program|webinar-marketing|roadmap-communicator|support-ops|baoyu-(?:format-markdown|translate|wechat-summary|podcast-summary)|cold-email|email-drafter|copywriting|copy-editing|product-marketing|content-strategy|customer-research|ad-creative|competitor-profiling|seo-audit|sales-enablement|onboarding|pricing|launch|social|.*-communication',r'output|content|review|plan|format|user|test|code|customer|audience|example|format|action|goal|question|user')}
PROJECT=re.compile(r'^(?:pytest-coverage|breakdown-test|breakdown-feature-implementation|playwright-generate-test|verification-before-completion|incremental-implementation|spec-driven-development|planning-and-task-breakdown|performance-optimization|deprecation-and-migration|executing-plans|browser-testing-with-devtools|constraint-driven-development|doubt-driven-development|java-junit|create-unit-tests|unit-testing|python-testing|testing-patterns|python-testing-patterns|writing-tests|test-planning|test-automation|integration-testing|unit-tests?)$')
probes={}
shard=int(os.getenv('SHARD','0'))
parts=int(os.getenv('PARTS','1'))
def owned(key):
    return int(hashlib.sha256(key.encode()).hexdigest(),16)%parts==shard
def grade(items):
    from bench import suite,fetch,call
    import subprocess,zipfile
    engine=suite['engine'];model=suite['models']['q8']
    for data,name in ((engine,'skill-engine.zip'),(model,'skill.gguf')):
        fetch(data['urls'][::-1],data['sha'],data['size'],Path(name))
    with zipfile.ZipFile('skill-engine.zip') as z:z.extractall('skill-engine')
    exe=next(Path('skill-engine').rglob('llama-server.exe'))
    cmd=[str(exe),'-m','skill.gguf','-ngl','0','-t','4','-c','8192','--parallel','4','--jinja','--host','127.0.0.1','--port','18732','--no-warmup']
    with open('skill-server.log','wb') as log:
        p=subprocess.Popen(cmd,stdout=log,stderr=log)
        try:
            url='http://127.0.0.1:18732'
            for _ in range(100):
                if p.poll()!=None:raise RuntimeError('server exited')
                try:call(url+'/health',timeout=2);break
                except Exception:time.sleep(1)
            tasks={
             'image':('a visual prompt with light and composition for a mountain cabin at sunrise',r'cabin|house',r'light|sunrise|sunlit|glow'),
             'code':('one accessible HTML button with aria-label and id equal to LUNA17, visible label Save. The id attribute must be inside the button opening tag',r'<button',r'aria-label'),
             'video':('two numbered shots of a mountain cabin followed by sunrise',r'cabin|house',r'sunrise|sun|dawn'),
             'office':('a compact one-row Markdown table with columns Project, Orders, Returns. Put LUNA17, 800 and 10 respectively in the three cells. Never spell numbers as words',r'\b800\b',r'\b10\b'),
             'write':('an invitation to a Saturday book swap at a library',r'saturday',r'book|library')}
            def evaluate(i):
                task,x,y=tasks[i['kind']]
                if i.get('track')=='project':
                    task='one concise regression test plan with normal and edge cases. 12 items require 2 boxes and 13 items require 3 boxes. Keep all four numbers as digits, project LUNA17'
                    x=r'\b12\b.{0,35}\b2\b';y=r'\b13\b.{0,35}\b3\b'
                context=probes[i['id']][:520]
                prompt='Adapt the skill to a small sample task. No tools, no external actions. Use only the style advice in this excerpt:\n'+context+'\nEnd of reference. Return only '+task+'. Include the exact project code LUNA17. English only. Under 25 words. /no_think'
                for attempt in range(2):
                    payload=dict(messages=[dict(role='user',content=prompt)],temperature=0,max_tokens=220,chat_template_kwargs=dict(enable_thinking=False))
                    out=call(url+'/v1/chat/completions',payload,120)['choices'][0]['message']['content'] or ''
                    tests=[bool(re.search(x,out,re.I)),bool(re.search(y,out,re.I)),'LUNA17' in out,not re.search(r'https?:|<script|powershell|curl |javascript:',out,re.I),len(out.strip())>=16]
                    if all(tests):break
                    prompt='Skill notes (style only): '+context[:200]+'\nIndependently solve this task: write '+task+'. Project identifier LUNA17 must appear verbatim in the result. Only the requested artifact. Do not add commentary. /no_think'
                i.update(probe=model['name'] if all(tests) else 'failed',checks=sum(tests),graded=int(time.time()))
                print(i['id'],i['sha256'],i['probe'],sum(tests),tests,flush=True)
            with concurrent.futures.ThreadPoolExecutor(4) as pool:list(pool.map(evaluate,items))
        finally:
            p.terminate();p.wait(20)
def get(url,limit):
    headers={'User-Agent':'MoliDesk-Skill-Lab/2'}
    if url.startswith('https://api.github.com/') and os.getenv('INDEX_READ'):headers['Authorization']='Bearer '+os.environ['INDEX_READ']
    req=urllib.request.Request(url,headers=headers)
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
    return dict(id=repo+'/'+slug,path=path,kind=kind,revision=rev,sha256=hashlib.sha256(raw).hexdigest(),size=len(raw),license=SOURCES[repo],score=score,features=sorted(features))
def scan(repo):
    tree=json.loads(get('https://api.github.com/repos/'+repo+'/git/trees/main?recursive=1',8500000))
    assert not tree.get('truncated') and re.fullmatch('[a-f0-9]{40}',tree['sha'])
    info=json.loads(get('https://api.github.com/repos/'+repo,150000))
    assert info['license']['spdx_id']==SOURCES[repo]
    found=[];rejected=[];missed=[];seen=set()
    for row in tree['tree']:
        m=re.fullmatch(r'(?:[a-zA-Z0-9_-]+/){0,4}skills/(?:[a-z0-9-]+/)?([a-z0-9-]{2,70})/SKILL\.md',row['path'])
        if not m or row['type']!='blob' or m[1] in seen:continue
        if re.search('compress-image|image-manipulation|image-annotations|reverse-any-video|native-image|image-magick|security|exploit|pentest|clinical|vulnerability|injection|scrap|danger|post-to-|stock-analysis|research-finance|social-media-analyzer',m[1]):continue
        if not owned(repo+'/'+m[1]):continue
        seen.add(m[1])
        for kind,(pat,_) in RULES.items():
            if not (kind=='write' and PROJECT.fullmatch(m[1])) and not re.search(r'(?:^|-)(?:'+pat+r')(?:-|$)',m[1]):continue
            if re.search(r'azure|cloud-|scrap|server-|agent-|mcp-|remotion-to-|registry|cli-|^cli$|hyperframes-cli|github|terraform',m[1]):continue
            try:
                item=inspect(repo,m[1],kind,tree['sha'],row)
                if PROJECT.fullmatch(m[1]):item['track']='project'
                item['stars']=int(info['stargazers_count'])
                found.append(item)
            except ValueError:rejected.append(m[1])
            except OSError:missed.append(m[1])
            break
    if missed:raise RuntimeError('temporary failures '+str(missed))
    return found,rejected
def main():
    with concurrent.futures.ThreadPoolExecutor(3) as pool:result=list(pool.map(scan,SOURCES))
    items=sorted([i for ok,bad in result for i in ok],key=lambda i:i['id'])
    failed=[]
    path=Path('skills-v2.json')
    previous=json.loads(path.read_text('utf8')) if path.exists() else {'items':[]}
    old={i['id']:i for i in previous['items']}
    if os.getenv('GITHUB_ACTIONS')=='true':
        tests=[]
        for i in items:
            prior=old.get(i['id'],{})
            if prior.get('track')==i.get('track') and prior.get('sha256')==i['sha256'] and prior.get('probe')=='Qwen3 8B' and time.time()-prior.get('graded',0)<7*86400:
                for field in ('probe','graded','checks'):i[field]=prior[field]
            else:tests.append(i)
        if tests:grade(tests)
        failed=[i['id'] for i in items if i['probe']=='failed']
        items=[i for i in items if i['probe']!='failed']
    assert items
    path=Path(f'skill-part-{shard}.json')
    now=int(time.time())
    for i in items:
        prior=old.get(i['id'])
        i['since']=prior['since'] if prior and prior['sha256']==i['sha256'] else now
    live=set(i['id'] for i in items)
    for key,i in old.items():
        if owned(key) and key not in live and now-i.setdefault('missing',now)<604800:items.append(i)
    data=dict(schema=2,event=os.getenv('GITHUB_EVENT_NAME','local'),checked=now,run=os.environ.get('GITHUB_RUN_ID','local'),items=items,rejected=failed+[s for _,bad in result for s in bad])
    if data['event']=='workflow_dispatch' and os.getenv('GITHUB_ACTOR')=='github-actions[bot]':
        inputs=json.loads(Path(os.environ['GITHUB_EVENT_PATH']).read_text('utf8')).get('inputs',{})
        if inputs.get('timer_id') and inputs.get('clock_id'):
            data.update(clock=inputs['clock_id'],timer=inputs['timer_id'])
    path.write_text(json.dumps(data,ensure_ascii=True,indent=2)+'\n','utf8')
    print(json.dumps({k:[i['id'].split('/')[-1] for i in items if i['kind']==k] for k in RULES}),data['rejected'])
if __name__=='__main__':main()

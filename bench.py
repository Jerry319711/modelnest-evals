"""Standalone Windows CPU inference and native runtime integration tests."""
import json,sys,time,urllib.request as u,zipfile,statistics,hashlib,os,re,subprocess,shutil,tarfile,ctypes
from pathlib import Path
from model_inventory import MICRO

suite=json.loads(Path("suite.json").read_bytes())
key=sys.argv[1] if __name__=='__main__' else None
server=None
started=int(time.time())
def call(url,data=None,timeout=45):
    req=u.Request(url,None if data is None else json.dumps(data).encode(),headers={"User-Agent":"modelnest-integration","Content-Type":"application/json"})
    with u.urlopen(req,timeout=timeout) as r:return json.load(r)
def fetch(urls,sha,n,out):
    for url in urls:
        try:
            print("fetch",url.split('/')[2],n)
            if shutil.disk_usage('.').free<n+600000000:raise ValueError("disk")
            h=hashlib.sha256();size=0
            with u.urlopen(u.Request(url,headers={"User-Agent":"ModelNest-CI"}),timeout=75) as res,out.open('wb') as f:
                if not res.url.startswith('https://'):raise ValueError('protocol')
                while b:=res.read(2**20):
                    size+=len(b)
                    if size>n:raise ValueError("length")
                    h.update(b);f.write(b)
            if size==n and h.hexdigest()==sha:
                print("verified",sha,size)
                return out
            print("mismatch",size)
        except Exception as err:print(type(err).__name__,getattr(err,'code',''))
    raise RuntimeError("asset not verified")
def binary(repo,regex):
    meta=call('https://api.github.com/repos/'+repo+'/releases/latest')
    f=next(v for v in meta['assets'] if re.fullmatch(regex,v['name']))
    digest=f['digest'].removeprefix('sha256:')
    if not re.fullmatch('[a-f0-9]{64}',digest):raise ValueError("digest")
    if not f['browser_download_url'].startswith("https://github.com/"+repo+"/releases/download/"):raise ValueError("origin")
    archive=fetch([f['browser_download_url']],digest,f['size'],Path('dist.zip'))
    with zipfile.ZipFile(archive) as z:
        if z.testzip():raise ValueError("zip")
        z.extractall('runtime')
    return dict(tag=meta['tag_name'],asset=f['name'],sha=digest,bytes=f['size'])
def probe():
    if os.name=='nt':ctypes.windll.kernel32.SetErrorMode(3)
    if key=="basalt":
        rec=binary('jesdga95/basalt',r'basalt-v.*-windows-x64.zip')
        exe=next(Path('runtime').rglob('basalt-device.exe'))
        commands=[[str(exe)], [str(exe.with_name('basalt.exe')),'--help']]
    else:
        rec=binary('Niko1221/Strata',r'strata-control-.*-windows-x86_64.zip')
        root=Path('runtime')
        print([str(p) for p in root.iterdir()][:24])
        print([str(p) for p in root.rglob('__main__.py') if 'python' not in str(p)][:12])
        exe=next(root.rglob('python.exe'))
        commands=[[str(exe),'-I','-c','import sys,ssl,sqlite3;print(sys.version)'],[str(exe),'-c',"import sys,runpy;sys.path.insert(0,'runtime');runpy.run_path('runtime/strata.py',run_name='__main__')",'--help']]
    rec.update(mode='compatibility',inference=False,hardware='no-nvidia',checks=[])
    for c in commands:
        try:
            p=subprocess.run(c,capture_output=True,timeout=25,stdin=subprocess.DEVNULL)
            print("probe",Path(c[0]).name,p.returncode,(p.stdout+p.stderr)[:330])
            rec["checks"].append(p.returncode)
        except Exception as e:print(type(e).__name__);rec["checks"].append(-1)
    return rec
def measure(e,w):
    standalone=key in ('kobold','koboldprev')
    exe=Path("koboldcpp.exe").resolve() if standalone else next(Path('runtime').rglob('llama-server.exe'))
    url="http://127.0.0.1:18706"
    ctx=2048 if w['size']>3*2**30 else 8192
    cmd=[str(exe),'-m','test.gguf','--ctx-size',str(ctx),'-ngl','0','-t','4','--no-warmup','--parallel','1','--port','18706','--host','127.0.0.1']
    from adapters import profile,streamed_followup,chat_body
    if standalone:
        cmd=[str(exe),'--skiplauncher','--usecpu','--quiet','--model','test.gguf','--contextsize',str(ctx),'--threads','4','--host','127.0.0.1','--port','18706','--jinja_kwargs',json.dumps(dict(enable_thinking=False))]
    cmd.append('--jinja')
    if key=='glimmer30':cmd.extend(['--reasoning-budget','0'])
    with Path('server.log').open('wb') as log:
        global server
        server=proc=subprocess.Popen(cmd,stdout=log,stderr=log,stdin=subprocess.DEVNULL)
        try:
            for i in range(210):
                if proc.poll()!=None:raise ValueError('server exited')
                try:
                    if standalone:
                        if call(url+'/v1/models',timeout=2).get('data'):break
                    elif call(url+'/health',timeout=2)['status']=='ok':break
                except Exception:pass
                time.sleep(1)
            else:raise TimeoutError('startup')
            rec,options=(dict(dialect='openai',strategy='jinja'),{}) if standalone else profile(url,call)
            score=strict=0
            for q,a in [('只输出数字。13 加 24 等于多少？','37'),('Extract only the reference number. Record: blue book, reference 6127, shelf 9. Number:','6127')]:
                data=dict(messages=[dict(role="user",content=q)],temperature=0,max_tokens=80,**options)
                res=call(url+'/v1/chat/completions',chat_body(data),160)
                reply=(res['choices'][0]['message'].get('content') or '').strip()
                print("visible answer",reply==a,len(reply))
                nums=re.findall(r'\d+',reply)
                if '<|' not in reply and nums and nums[-1]==a and set(nums)<=({a,'13','24'} if a=='37' else {a}) and not re.search(r'不等于|不是|not\b|incorrect',reply,re.I):score+=1
                if reply==a:strict+=1
            # Separate capability probes from the two interoperability checks.
            tasks=[('只返回一个合法 JSON 对象，键为 qty，值为整数 8。',lambda s:json.loads(s)=={'qty':8}),
                   ('Complete the sequence 4, 8, 16, 32. Output only the next number.',lambda s:s=='64'),
                   ('按价格从低到高，甲 70 元，乙 20 元，丙 55 元。第二便宜的是谁？只答一个字。',lambda s:s=='丙'),
                   ('Python: what does sum(range(2, 6)) print? Return the number only.',lambda s:s=='14')]
            marks=[]
            for q,grade in tasks:
                data=dict(messages=[dict(role='user',content=q)],temperature=0,max_tokens=32,**options)
                reply=(call(url+'/v1/chat/completions',chat_body(data),160)['choices'][0]['message'].get('content') or '').strip()
                try:marks.append(int(grade(reply)))
                except ValueError:marks.append(0)
            print('json, sequence, chinese, python',marks)
            passed_stream=streamed_followup(url,options) if rec['dialect']=='message-blocks' or key in MICRO or key in ('variant','kobold','koboldprev','fit') else None
            rates=[]
            for n in range(3):
                data=dict(prompt=str(n)+' Read the following and reply concisely. '+("Local inference on a computer. "*24),n_predict=24,ignore_eos=True,temperature=0,cache_prompt=False)
                if standalone:
                    call(url+'/api/v1/generate',dict(prompt=data['prompt'],temperature=0,max_length=24,max_context_length=ctx,ban_eos_token=True),160)
                    perf=call(url+'/api/extra/perf')
                    print('timing',[(k,perf[k]) for k in ('last_process_speed','last_eval_speed','last_token_count','last_input_count')])
                    if min(perf['last_process_speed'],perf['last_eval_speed'])<=0 or perf['last_token_count']!=24 or perf['last_input_count']<64:raise RuntimeError('empty timing')
                    rates.append([round(perf['last_process_speed'],2),round(perf['last_eval_speed'],2)])
                    continue
                t=call(url+'/completion',data,160)['timings']
                if t["predicted_n"]!=24 or t['prompt_n']<64:raise ValueError('timings')
                rates.append([round(t[k+'_n']*1000/t[k+'_ms'],2) for k in ('prompt','predicted')])
            print("raw prefill decode",rates)
            return dict(adapter=rec,stream=passed_stream,tasks=marks,state='passed' if score==2 and passed_stream is not False else 'failed',version=e["version"],backend="cpu",threads=4,ctx=ctx,tests=2,correct=score,strict=strict,n=3,
                prefill=statistics.median(x[0] for x in rates),decode=statistics.median(x[1] for x in rates))
        finally:
            proc.terminate();proc.wait(timeout=30)
            print(Path('server.log').read_bytes()[-1600:])
def run():
    if key in ['strata','basalt']:return probe()
    inventory=json.loads(Path('incoming/inventory.json').read_bytes())
    w=inventory[key] if key in MICRO or key in ('challenge','compact','extended') else suite['models']['mini' if key=='upgrade' else 'fit' if key in ('variant','kobold','koboldprev') else key]
    e=inventory[key]['record'] if key in ('upgrade','variant','kobold','koboldprev') else suite['engine']
    if key in ('challenge','compact','extended'):
        from policy import valid_engine
        e=inventory['pilot']
        if not valid_engine(e):raise ValueError('untrusted pilot')
    if key=='variant':
        from adapters import compatible
        if not compatible(e):raise ValueError('untrusted release')
    if key in ('kobold','koboldprev'):
        from adapters import standalone
        if not standalone(e):raise ValueError('untrusted release')
        fetch(e['urls'],e['sha'],e['size'],Path('koboldcpp.exe'))
    else:
        fetch(e['urls'],e['sha'],e['size'],Path('server.zip'))
        with zipfile.ZipFile("server.zip") as z:z.extractall('runtime')
    urls=list(reversed(w['urls']))
    if key=="mini15":urls.insert(0,"https://huggingface.co/"+w["repo"]+"/resolve/main/"+w["file"])
    fetch(urls,w['sha'],w['size'],Path('test.gguf'))
    return dict(mode="inference",engine=e['sha'],model=w['sha'],sample=measure(e,w))
def bounded(probe,seconds=17*60):
    # Reserve time for the receipt and artifact upload before the job's 22 minute cutoff.
    from threading import Thread
    result=[]
    def worker():
        try:result.append(probe())
        except Exception as e:
            print(type(e).__name__,str(e)[:150])
            result.append(dict(mode='unavailable',reason=type(e).__name__))
    t=Thread(target=worker,daemon=True)
    t.start()
    t.join(seconds)
    if t.is_alive():
        p=server
        if p is not None and p.poll() is None:
            try:p.kill();p.wait(timeout=5)
            except (OSError,subprocess.TimeoutExpired):pass
        return dict(mode='unavailable',reason='BenchmarkTimeout')
    if not result:raise RuntimeError("probe exited without evidence")
    return result[0]

if __name__=='__main__':
    out=bounded(run)
    out.update(key=key,stamp=started,run=os.environ['GITHUB_RUN_ID'])
    print("RESULT",json.dumps(out))
    Path('result-'+key+'.json').write_text(json.dumps(out),'utf8')

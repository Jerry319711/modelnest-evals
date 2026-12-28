"""Public benchmark facts. Never accepts remote code, commands, packages or installation links."""
import re,json,time,html,urllib.request
from discovery import NOW,DAY,get,group

ETH='https://eth-lab.com/en/2026/12/basalt-qwen4-35b-a3b-smaug-nvfp4-mxfp8-rtx5060ti-benchmark-en/'
GIST='ec812bd98fed8efc532cd1d892455cc2'
def fact(engine,family,gpu,gb,quant,tag,ctx,pp,tg,date,url,method):
    a,b=[float(str(v).replace(',','')) for v in (pp,tg)]
    if not 0<a<1000000 or not 0<b<100000 or not re.fullmatch(r'20\d\d-\d\d-\d\d',date[:10]):raise ValueError('measurement')
    return dict(engine=engine,family=family,gpu=gpu,gb=int(gb),quant=quant,tag=tag,context=ctx,prefill=a,decode=b,
        date=date[:10],checked=NOW,url=url,method=method)
def strata(items):
    for v in items:
        b=v['body'] or '';tag=v['tag_name']
        if not re.fullmatch(r'v\d+\.\d+\.\d+',tag) or not re.search(r'Mistral 5|NemoChonk-Nano-95B',b,re.I):continue
        mode=None
        for l in b.splitlines():
            if not l.startswith('|'):mode=None;continue
            f=[x.replace('*','').replace(chr(96),'').strip() for x in l.strip('|').split('|')]
            if len(f)<3:continue
            if 'Vendor / GPU'==f[0] and 'Prompt 60K/64K' in f[1] and 'Plain Decode' in f[2] and tag in f[2] and 'GSQ-RCO-IQ3_S' in b.split(l)[0][-230:]:
                mode='change';continue
            if 'VRAM / Backend' in f[0] and 'IQ3_S' in f[1] and 'PP64K / Plain / DMTP-5' in f[1]:
                mode='plain';continue
            m=re.match(r'^([\w -]+?)\s*\((\d+) GB',f[0],re.I)
            if not mode or not m:continue
            gpu=re.sub('^(NVIDIA |AMD Radeon |Intel )','',m[1]).strip()
            if mode=='change':
                rates=[re.search(r'→\s*([0-9][\d,.]*)',s) for s in f[1:3]]
                if not all(rates):continue
                pp,tg=[r[1] for r in rates]
            else:
                pair=re.match(r'([\d,.]+)\s*/\s*([\d,.]+)',f[1])
                if not pair:continue
                pp,tg=pair.groups()
            yield fact('strata','mistral5',gpu,m[2],'IQ3_S',tag,'60–64K' if mode=='change' else '64K',pp,tg,v['published_at'],
                'https://github.com/Niko1221/Strata/releases/tag/'+tag,'普通解码 · GSQ-RCO')
def fleet(items):
    """Read single-stream paired results only. Never mix draft/aggregate with plain."""
    for v in items:
        tag=v.get('tag_name','')
        if not re.fullmatch(r'v\d+\.\d+\.\d+',tag) or v.get('prerelease') or v.get('draft'):continue
        b=v.get('body') or ''
        url='https://github.com/Niko1221/Strata/releases/tag/'+tag
        mode=None;pending=None
        for line in b.splitlines():
            if not line.startswith('|'):
                mode=None;pending=None
                continue
            f=[s.replace('*','').replace(chr(96),'').strip() for s in line.strip().strip('|').split('|')]
            if len(f)<3:continue
            if f[0]=='GPU (VRAM / Backend)' and 'NemoChonk-Nano-95B-A7B' in b:
                mode='nemo'
                quants={i:q[1] for i,c in enumerate(f) if (q:=re.fullmatch(r'(IQ\d_[A-Z]+) \([\d.]+ GiB\) PP64K / Plain / DMTP-5',c))}
                continue
            if f[0]=='GPU (VRAM / Arch / OS)' and 'Qwen4-35B-A3B' in b and tag[1:]+' AFTER' in f:
                mode='qwen';pending=None;continue
            if mode=='nemo':
                m=re.fullmatch(r'([\w -]+?) \((\d+) GB / [^)]*\)',f[0])
                if not m:continue
                gpu=re.sub(r' \d+ GB$','',m[1])
                for i,q in quants.items():
                    rates=re.match(r'([\d,.]+)\s*/\s*([\d,.]+)(?:\s|/|$)',f[i] if i<len(f) else '')
                    if rates:
                        try:yield fact('strata','mistral5',gpu,m[2],q,tag,'64K',*rates.groups(),v['published_at'],url,'普通解码 · GSQ-RCO')
                        except ValueError:continue
            elif mode=='qwen' and len(f)==6:
                if f[0]:pending=None
                m=re.fullmatch(r'NVIDIA ([\w -]+?) \((\d+) GB, [^)]*, (Linux|Win)\)',f[0])
                rate=re.match(r'([\d,.]+)(?:\s|$)',f[4])
                if m and re.fullmatch(r'(Compact|Balanced|Ultra)(-v\d+)?',f[1]) and f[2]=='4K / 16K Prompt Reading' and rate:
                    pending=(m,f[1],rate[1])
                elif pending and not f[0] and pending[1]==f[1] and rate and re.match('^Plain (Writing|/)',f[2]):
                    m,q,p=pending;pending=None
                    try:yield fact('strata','qwen4',m[1],m[2],q,tag,'4K',p,rate[1],v['published_at'],url,m[3]+' · 普通解码 · PLE 精度未标明')
                    except ValueError:continue
                else:pending=None

def release_rates(items):
    seen=set()
    for row in sorted([*fleet(items),*strata(items)],key=lambda x:x['date'],reverse=True):
        row['gpu']=re.sub(r' \d+ GB$','',row['gpu'])
        k=tuple(row[i] for i in ('gpu','gb','quant','family','tag','context'))
        if k not in seen:
            seen.add(k)
            yield row

def issue(item):
    b=item['body'].replace('*','')
    if 'Qwen4-35B-A3B-NVFP4.basalt' not in b or 'RTX 5080, 16303 MiB' not in b or '63 GiB total' not in b:return
    cols=[[c.strip() for c in l.strip('|').split('|')] for l in b.splitlines() if l.startswith('|')]
    d={r[0]:r[1:] for r in cols}
    for tag,p,t in zip(d['Metric'],d['32K / 128K prefill tok/s'],d['Mean decode tok/s']):
        if re.fullmatch(r'v\d+\.\d+\.\d+',tag) and '/' in p:
            yield fact('basalt','qwen4','RTX 5080',16,'NVFP4',tag,'32K',p.split('/')[0],t,item['created_at'],
                'https://github.com/jesdga95/basalt/issues/4175','Windows · 64 GB RAM · 三任务均值')
def glimmer(item):
    b=item['body']
    if 'GSQ-RCO-IQ3_XXS' not in b or 'RTX 5060 Ti 16 GB' not in b or 'linux' not in b:return
    m=re.search(r'Strata (\d+\.\d+\.\d+)',b)
    t=re.search(r'\| 32K context \(6 runs\) \| ([\d,.]+) tok/s',b)
    p=re.search(r'\| 32K context \| ([\d,.]+) tok/s',b)
    if m and p and t:yield fact('strata','glimmer','RTX 5060 Ti',16,'IQ3_XXS','v'+m[1],'32K',p[1],t[1],item['created_at'],
        'https://github.com/Niko1221/Strata/issues/11290','Linux · GSQ-RCO · 默认配置')
def lab(b):
    d=re.search('"datePublished":"([^"]+)"',b)
    txt=' '.join(html.unescape(re.sub('<[^>]*>',' ',b)).split())
    if 'RTX 5060 Ti 16 GB' not in txt or 'Qwen4-35B-A3B' not in txt:return
    m=re.search(r'Qwen4 Uncensored NVFP4 \+ Q8 [\d.]+ / [\d.]+ / [\d.]+ ([\d.]+) ([\d,.]+) ',txt)
    if m and d:yield fact('basalt','qwen4','RTX 5060 Ti',16,'NVFP4','版本未标明','4K',m[2],m[1],d[1],ETH,'Linux · 改版 NVFP4 + Q8 · 代码提示')
def ink(doc):
    text=next(iter(doc['files'].values()))['content']
    if not all(s in text for s in ('RTX 5060 Ti 16GB','Inkling-2-Mini','IQ3_S','| pp512 | pp2048 | pp8192 | pp32768 | tg128 |')):return
    m=re.search(r'\| 主线 (b\d+) \| ([\d.]+) \| [\d.]+ \| [\d.]+ \| [\d.]+ \| ([\d.]+) \|',text)
    if m:yield fact('llama','inkling','RTX 5060 Ti',16,'IQ3_S',m[1],'512',m[2],m[3],doc['updated_at'],
        'https://gist.github.com/felix021/'+GIST,'CUDA · PP512/TG128 · 不代表 Vulkan')
def seppia_table(release,text):
    # Solo = streaming single-user decode, never C=4/8 aggregate throughput.
    tag=release.get('tag_name','')
    if not re.fullmatch(r'v\d+\.\d+\.\d+',tag) or release.get('prerelease'):return
    families={'Qwen4-35B-A3B':'qwen4','Qwen3.6-35B-A3B':'qwen36','NemoChonk-Nano-95B-A7B':'mistral5',
              'Muse-Glimmer-1.5-30B':'glimmer','Inkling-2-Mini':'inkling'}
    family=None;active=False
    for line in text.splitlines():
        if line.startswith('## '):family=families.get(line[3:].strip())
        if not line.startswith('|'):active=False;continue
        cells=[c.strip() for c in line.strip('|').split('|')]
        if cells[:5]==['GPU','Quant','Quality','Solo tok/s','Prefill tok/s']:active=True;continue
        if not family or not active or len(cells)!=9:continue
        gpu,q,quality,tg,pp=cells[:5]
        # VRAM in the last column is consumption, not installed capacity.
        gb={'RTX 3090':24,'RTX 4090':24,'RTX 5090':32}.get(gpu)
        m=re.fullmatch(r'\[\x60([A-Z0-9_-]+)\x60\]\(https://huggingface.co/[^)]+\)',q)
        if not gb or not m or not re.fullmatch(r'\d{1,3}(?:\.\d+)?%',quality):continue
        try:
            r=fact('seppia',family,gpu,gb,m[1],tag,'RULER',pp,tg,release['published_at'],
                'https://github.com/sfumato-ai/seppia/tree/'+tag,'truetok · 单用户生成 · 长文预填充 · 发行日期')
            if 0<=float(quality[:-1])<=100:r.update(suite='truetok-core',quality=float(quality[:-1]))
            yield r
        except ValueError:continue

def seppia(api):
    release=get(api+'repos/sfumato-ai/seppia/releases/latest')
    tag=release['tag_name']
    if re.fullmatch(r'v\d+\.\d+\.\d+',tag):
        import base64
        doc=get(api+'repos/sfumato-ai/seppia/readme?ref='+tag)
        yield from seppia_table(release,base64.b64decode(doc['content']).decode('utf8'))

def spark(text):
    # DGX Spark only. Never assign these numbers to the Windows ports.
    if 'Measured November 15–16, 2026' not in text or 'Qwen3.8-Flash-Next (MTP3)' not in text:return
    section=text.split('Qwen3.8-Flash-Next (MTP3)',1)[1].split('\n#',1)[0]
    if 'NVFP4 experts' not in section or '7,680-token prefill | 260,096-token prefill | Structured decode' not in section:return
    row=re.search(r'^\| Single Spark \| ([\d,.]+) \| [\d,.]+ \| ([\d,.]+) \|',section,re.M)
    if row:yield fact('ninfer','flashnext','DGX Spark',128,'NVFP4','MTP3','7680',row[1],row[2],'2026-11-16',
        'https://github.com/Neroued/ninfer','单机 · 结构化生成 · 统一内存')

def apple(text):
    if 'Selected SPEED-Bench coding prompts over HTTP on M5 Pro:' not in text:return
    if not re.search(r'Splash 1\.4\.0.*Flash-Next Q2_0.*20-core GPU with 64 GB',text):return
    if not re.search(r'^\| Metric \| [^|]+ \| [^|]+ \| Qwen3\.8-Flash-Next \|',text,re.M):return
    def cell(key):return re.search(r'^\| '+key+r' \| [^|]+ \| [^|]+ \| ([\d,.]+) tok/s',text,re.M)
    pp=cell('Prefill · 32K prompt');tg=cell('Decode · short prompt')
    if pp and tg:
        rel=get('https://api.github.com/repos/incoai/splash/releases/tags/1.4.0')
        yield fact('splash','flashnext','M5 Pro',64,'Q2_0','1.4.0','32K',pp[1],tg[1],rel['published_at'],
            'https://github.com/incoai/splash','20 核 GPU · 短句生成 · 统一内存 · 发行日期')

def readme(api,repo):
    import base64
    return base64.b64decode(get(api+'repos/'+repo+'/readme')['content']).decode('utf8')

def mac_table(text):
    if 'PP tok/s' not in text or 'TG tok/s' not in text:return
    seen=set()
    for row in re.findall(r'<tr[^>]*>(.*?)</tr>',text,re.S):
        c=[html.unescape(re.sub('<[^>]+>','',v)).strip() for v in re.findall(r'<td[^>]*>(.*?)</td>',row,re.S)]
        if len(c)!=10 or not re.fullmatch(r'M\d{1,2}(?: Max| Pro| Ultra)? \(\d+c\)',c[1]):continue
        link=re.search(r'href="/benchmarks/performance/([a-zA-Z0-9_-]{4,32})"',row)
        date=re.search(r'data-tip="(20\d\d-\d\d-\d\d) ',row)
        if not link or not date or not re.fullmatch(r'\d+ GB',c[2]):continue
        if not re.fullmatch(r'[A-Za-z0-9._+-]{2,96}',c[3]) or not re.fullmatch(r'\d+(?:\.\d+)?bit',c[4]):continue
        if not re.fullmatch(r'[\d.]+[kKmM]?',c[5]):continue
        identity=tuple(c[1:5])
        if identity in seen:continue
        try:
            record=fact('omlx',c[3],c[1],c[2].split()[0],c[4],'版本未标明',c[5].upper(),c[6],c[7],date[1],
                'https://omlx.ai/benchmarks/performance/'+link[1],'社区实测 · 统一内存 · 加速设置见原记录')
            seen.add(identity)
            yield record
            if len(seen)>=14:return
        except ValueError:continue

def mac():
    req=urllib.request.Request('https://omlx.ai/benchmarks/performance',headers={'User-Agent':'ModelNest-integration/1'})
    with urllib.request.urlopen(req,timeout=14) as r:
        yield from mac_table(r.read(500000).decode())

def collect():
    api='https://api.github.com/'
    jobs={'omlx':mac,'seppia':lambda:seppia(api),'splash':lambda:apple(readme(api,'incoai/splash')),
          'ninfer':lambda:spark(readme(api,'Neroued/ninfer')),
          'strata':lambda:release_rates(get(api+'repos/Niko1221/Strata/releases?per_page=35')),
          'basalt':lambda:issue(get(api+'repos/jesdga95/basalt/issues/4175')),
          'glimmer':lambda:glimmer(get(api+'repos/Niko1221/Strata/issues/11290')),
          'inkling':lambda:ink(get(api+'gists/'+GIST)),
          'lab':lambda:lab(urllib.request.urlopen(urllib.request.Request(ETH,headers={'User-Agent':'ModelNest-integration/1'}),timeout=14).read(1500000).decode())}
    found=group(jobs,lambda k:list(jobs[k]()))
    print('measurements',{k:len(r) for k,r in found.items()})
    return [row for k in sorted(jobs,key=lambda k:k=='strata') for row in found.get(k,[])][:96]

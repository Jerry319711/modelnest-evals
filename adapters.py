"""Select a bounded, data-only generation profile using the running server's metadata."""
import hashlib,json,urllib.request

def dialect(props):
    tmpl=props.get('chat_template') or ''
    if not isinstance(tmpl,str):return 'default'
    if all(mark in tmpl for mark in ('<|message_model|>','<|content_text|>','<|content_thinking|>','<|end_message|>')):
        return 'message-blocks'
    if 'enable_thinking' in tmpl:return 'thinking-switch'
    return 'default'

def profile(url,call):
    props=call(url+'/props')
    tmpl=props.get('chat_template') or ''
    info=props.get('model_meta') or {}
    fmt=dialect(props)
    def token(s):
        ids=call(url+'/tokenize',dict(content=s,add_special=False,parse_special=True))['tokens']
        return ids[0] if len(ids)==1 and type(ids[0])==int and ids[0]>0 else None
    ids={name:token('<|'+name+'|>') for name in ['content_text','content_thinking','message_model','end_message']}
    if all(ids.values()) and len(set(ids.values()))==4:fmt='message-blocks'
    rec=dict(dialect=fmt,template=hashlib.sha256(str(tmpl).encode()).hexdigest(),arch=str(info.get('general.architecture',''))[:64])
    data={}
    if fmt=='message-blocks':
        if not all(ids.values()) or len(set(ids.values()))!=4:raise ValueError('ambiguous message tokens')
        rec['token']=ids['content_thinking']
        rec['strategy']='continue-visible'
        data=dict(chat_template_kwargs={'reasoning_effort':'none'},continue_final_message='content',add_generation_prompt=False)
    elif fmt=='thinking-switch':
        data=dict(chat_template_kwargs={'enable_thinking':False})
    print('detected',rec)
    return rec,data

def chat_body(data):
    if data.get('continue_final_message')=='content':
        data['messages']=data['messages']+[dict(role='assistant',content='\n')]
    return data

def streamed_followup(url,data):
    prompt=[dict(role='user',content='Remember the ID 4721. Reply OK.'),dict(role='assistant',content='OK'),
            dict(role='user',content='Return only the ID from my first message.')]
    req=urllib.request.Request(url+'/v1/chat/completions',json.dumps(chat_body(dict(data,messages=prompt,temperature=0,stream=True,max_tokens=96))).encode(),headers={'Content-Type':'application/json'})
    chunks=[];done=False
    with urllib.request.urlopen(req,timeout=130) as r:
        for line in r:
            if not line.startswith(b'data:'):continue
            part=line[5:].strip()
            if part==b'[DONE]':done=True;break
            for choice in json.loads(part).get('choices',[]):
                s=choice.get('delta',{}).get('content')
                if s:chunks.append(s)
    answer=''.join(chunks).strip()
    print('stream + history',answer=='4721','done',done)
    return done and answer=='4721'

# Installation may only target reviewed publishers and signed, content-pinned assets.
# Asset names and tags are matched independently of release descriptions.
import re
FORK='unslothai/llama.cpp'
KOBOLD='LostRuins/koboldcpp'
def standalone(e):
    from discovery import SUITE
    v=e['version']
    return (set(e)==set(SUITE['engine']) and e['repo']==KOBOLD and re.fullmatch(r'v[0-9]+(?:\.[0-9]+){1,3}',v)
            and all(e[k]==SUITE['engine'][k] for k in ('protocol','backend','platform','id','format','asset'))
            and re.fullmatch('[0-9a-f]{64}',e['sha']) and 2**20<e['size']<300*2**20
            and e['urls']==[f'https://github.com/{KOBOLD}/releases/download/{v}/koboldcpp-nocuda.exe'])

def compatible(e):
    from discovery import SUITE
    v=e['version']
    return (set(e)==set(SUITE['engine']) and e['repo']==FORK and re.fullmatch(r'b[0-9]+-mix-[0-9a-f]{7,40}',v)
            and all(e[k]==SUITE['engine'][k] for k in ('protocol','backend','platform','id','format','asset'))
            and re.fullmatch('[0-9a-f]{64}',e['sha']) and 2**20<e['size']<200*2**20
            and e['urls']==[f'https://github.com/{FORK}/releases/download/{v}/app-{v}-windows-x64-cpu.zip'])

def match_release(releases,repo=FORK):
    from discovery import SUITE
    for release in releases:
        if release.get('draft'):continue
        for a in release['assets']:
            if not a.get('digest','') or not a['digest'].startswith('sha256:'):continue
            e=dict(SUITE['engine'],version=release['tag_name'],size=a['size'],urls=[a['browser_download_url']],repo=repo,sha=a['digest'][7:])
            if compatible(e) or standalone(e):return dict(record=e,preview=release['prerelease'],published=release['published_at'])

def kobold_versions(releases):
    versions={}
    for release in releases:
        if release.get('prerelease') or release.get('draft'):continue
        candidate=match_release([release],KOBOLD)
        if not candidate or not standalone(candidate['record']):continue
        version=tuple(map(int,candidate['record']['version'][1:].split('.')))
        versions[version]=candidate
    return [versions[k] for k in sorted(versions,reverse=True)[:2]]

def detect_assets(releases):
    # Metadata-only discovery. No command in an API response is ever executed.
    result=set()
    for a in releases.get('assets',[]):
        name=a['name'].lower()
        if not a.get('digest') or not a['digest'].startswith('sha256:'):continue
        if re.search(r'win(dows)?[-_.](?:(?:cpu|vulkan|cuda[0-9.]*|hip)[-_.])?(?:amd64|x64|x86_64)|windows.*\.zip',name):
            result.add('windows')
        if re.search(r'osx|macos|darwin|\.dmg$',name):result.add('macos')
        if re.search(r'linux|ubuntu',name):result.add('linux')
    return sorted(result)

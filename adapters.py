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
        data=dict(chat_template_kwargs={'reasoning_effort':'none'},logit_bias={str(rec['token']):-100})
    elif fmt=='thinking-switch':
        data=dict(chat_template_kwargs={'enable_thinking':False})
    print('detected',rec)
    return rec,data

def streamed_followup(url,data):
    prompt=[dict(role='user',content='Remember the ID 4721. Reply OK.'),dict(role='assistant',content='OK'),
            dict(role='user',content='Return only the ID from my first message.')]
    req=urllib.request.Request(url+'/v1/chat/completions',json.dumps(dict(data,messages=prompt,temperature=0,stream=True,max_tokens=96)).encode(),headers={'Content-Type':'application/json'})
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
    print('stream + history',repr(answer[:70]),'done',done)
    return done and answer=='4721'

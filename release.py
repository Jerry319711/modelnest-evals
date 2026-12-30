"""One verified, atomic commit to a data-only repository. No client signing capabilities."""
import base64,hashlib,json,os,re,time,tempfile,subprocess
from pathlib import Path
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey,Ed25519PublicKey
from policy import evaluate,require,valid_engine,valid_sample,passes

PUBLIC=bytes.fromhex("05f9c8f47908453107a6e01cb4ff44b1ac552d94159b8c3e6941c942943fa75f")
def bytes_for(d):
    return b'ModelNest index v1\n'+json.dumps(d,sort_keys=True,separators=(',',':'),allow_nan=False).encode()
def read(path):
    require(path.stat().st_size<900000)
    obj=json.loads(path.read_bytes())
    Ed25519PublicKey.from_public_bytes(PUBLIC).verify(base64.b64decode(obj['signature'],validate=True),bytes_for(obj['doc']))
    return obj['doc']
def check(doc):
    from adapters import compatible,standalone
    from discovery import SUITE
    for p in doc.get("ci",{}).get("compatible",[]):
        e,m,s=p["engine"],p["model"],p["sample"]
        require((compatible(e) or standalone(e)) and m==SUITE["models"]["fit"])
        require(s.get("stream") is True and valid_sample(s,e) and passes(s))
    require(len(doc['tested'])<=50 and len(doc['pool'])<=500)
    for pair in doc["tested"]+doc.get("ci",{}).get("extra",[])+doc.get("ci",{}).get("micro",[]):
        e=pair['engine'];m=pair['model'];s=pair['sample']
        require(valid_engine(e) and valid_sample(s,e) and passes(s))
        require(re.fullmatch(r'[\w.-]+/[\w.-]+',m['repo']) and re.fullmatch(r'[\w.-]+\.gguf',m['file'],re.I))
        require(re.fullmatch('[a-f0-9]{64}',m['sha']) and m['id']=='live-'+m['sha'][:16] and re.fullmatch('[a-f0-9]{40}',m['rev']))
        require(m["urls"] and set(m["urls"])<={f"https://huggingface.co/{m['repo']}/resolve/{m['rev']}/{m['file']}",f"https://modelscope.cn/models/{m['repo']}/resolve/master/{m['file']}"})
        require(len(m['name'])<110 and m["license"].lower() in ("apache-2.0","mit","bsd-2-clause","bsd-3-clause","isc"))
    require(len(bytes_for(doc))<800000)
def main():
    run=os.environ["GITHUB_RUN_ID"]
    require(os.environ['GITHUB_REPOSITORY']=='Jerry319711/modelnest-evals' and os.environ['GITHUB_REF']=='refs/heads/main')
    require(os.environ['GITHUB_EVENT_NAME'] in ('schedule','workflow_dispatch'))
    signing=Ed25519PrivateKey.from_private_bytes(base64.b64decode(os.environ.pop('INDEX_KEY_B64'),validate=True))
    inventory=json.loads(Path('incoming/inventory/inventory.json').read_bytes())
    cases=json.loads(os.environ['MATRIX'])
    results={}
    for k in cases:
        require(re.fullmatch('[a-z0-9]{1,15}',k))
        path=Path('incoming')/('result-'+k)/('result-'+k+'.json')
        require(path.stat().st_size<3600)
        results[k]=json.loads(path.read_bytes())
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp);ssh=root/'writer';hosts=root/'known_hosts'
        ssh.write_text(os.environ.pop("CATALOG_WRITER").strip()+"\n");ssh.chmod(0o600)
        hosts.write_text("github.com ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOMqqnkVzrm0SdG6UOoqKLsabgH5C9okWi0dh2l9GKJl\n")
        os.environ['GIT_SSH_COMMAND']=f'ssh -o BatchMode=yes -o StrictHostKeyChecking=yes -o UserKnownHostsFile={hosts} -o IdentitiesOnly=yes -i {ssh}'
        def git(*cmd):subprocess.run(['git',*cmd],cwd=root,check=True,timeout=90)
        git("clone","--depth","1","--branch","main","git@github.com:Jerry319711/modelnest-catalog.git","data")
        file=root/'data/index.json'
        prev=read(file)
        doc=evaluate(prev,inventory,results,int(time.time()),run,cases)
        doc['ci']['event']=os.environ['GITHUB_EVENT_NAME']
        doc['ci']['workflow_sha']=os.environ['GITHUB_SHA']
        old=prev.get('ci',{})
        native=doc['ci']['event']=='schedule'
        timer=inventory.get('clock')
        receipt=dict(run=run,started=inventory['checked'],revision=doc['revision'],cases=cases,
                     origin='schedule' if native else 'environment_timer' if timer else 'manual')
        doc['ci']['clock']=dict(receipt,timer=timer) if timer else old.get('clock')
        doc['ci']['cron']=receipt if native else old.get('cron')
        doc['ci']['scheduler']=receipt if native or timer else old.get('scheduler')
        from planner import generate
        sheet=doc['ci']['desktop']=generate(doc)
        print('Fresh baseline',sheet['revision'],'eligible weights',sheet['evaluated'],'hardware profiles',sheet['profiles'],'ranked variants',len(sheet['rows']))
        require(sheet['revision']==doc['revision'] and sheet['profiles']>0 and len(bytes_for(doc))<845000)
        check(doc)
        sig=base64.b64encode(signing.sign(bytes_for(doc))).decode()
        raw=(json.dumps(dict(doc=doc,signature=sig),ensure_ascii=False,separators=(',',':'))+'\n').encode()
        require(len(raw)<850000)
        file.write_bytes(raw)
        require(read(file)==doc)
        # Only a wake-up hint. Consumers still verify the full Ed25519 document.
        hint=json.dumps(dict(revision=doc['revision'],expires=doc['expires'])).encode()
        (file.parent/'revision.json').write_bytes(hint)
        git("-C","data","add","--","index.json","revision.json")
        git("-C","data","-c","user.name=ModelNest CI","-c","user.email=41898282+github-actions[bot]@users.noreply.github.com","commit","-m","Signed catalog "+str(doc['revision']))
        git("-C","data","push","origin","HEAD:main")
        git("-C","data","fetch","origin","main")
        content=subprocess.check_output(["git","-C","data","show","FETCH_HEAD:index.json"],cwd=root)
        require(content==raw)
        require(subprocess.check_output(['git','-C','data','show','FETCH_HEAD:revision.json'],cwd=root)==hint)
        # Publish comparable aggregates only. This report carries no install instructions.
        ci=doc['ci']
        week=time.strftime('%G-W%V',time.gmtime(doc['created']))
        report=dict(week=week,revision=doc['revision'],run=run,index_sha256=hashlib.sha256(raw).hexdigest(),
            tracked=len(ci['projects']),candidates=len(doc['pool']),plans=len(doc['tested']),
            engines={k:v['state'] for k,v in ci['engines'].items()},
            tests={k:{a:x[a] for a in ('mode','stamp','model','engine','sample','run','tag','checks','reason') if a in x} for k,x in ci['tests'].items()},
            excluded={k:v['state'] for k,v in ci['tracking'].items() if v['state'] in ('quarantine','retired')})
        with open(os.environ['GITHUB_OUTPUT'],'a') as f:
            print('report='+json.dumps(report,separators=(',',':')),file=f)
        print("verified release",doc['revision'],hashlib.sha256(raw).hexdigest(),"plans",len(doc["tested"]),"pool",len(doc["pool"]))
if __name__=='__main__':main()

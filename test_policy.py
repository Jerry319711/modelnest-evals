import unittest
from policy import *
from release import check

class PinTests(unittest.TestCase):
    def test_bounded_probe(self):
        import bench,threading
        stop=threading.Event()
        try:
            slow=bench.bounded(lambda:stop.wait(10),0.05)
            self.assertEqual(slow,{'mode':'unavailable','reason':'BenchmarkTimeout'})
            self.assertNotIn('sample',slow)
            self.assertEqual(bench.bounded(lambda:dict(mode='compatibility'),3),dict(mode='compatibility'))
        finally:stop.set()

    def test_desktop(self):
        from planner import supported,rank,gguf
        row=['sample','Q4','Strata',64,1000000,'a'*64,'glim3','strata']
        ci=dict(tracks={'strata':dict(state='matched',checked=100)},matrix=[],tracking={'pin/strata':dict(state='verified',last=100)},engines={'strata':{'state':'retired'}})
        self.assertFalse(supported(ci,'8.6',row,101,set()))
        ci['engines']['strata']['state']='verified'
        self.assertTrue(supported(ci,'8.6',row,101,set()))
        self.assertFalse(supported(ci,'8.6',row,101,{row[5]}))
        self.assertEqual(rank([(4,row),(7,row)]),[row])
        item=dict(repo='studio/new-GGUF',version='Q4_K_M',file=dict(size=7*2**30,sha='a'*64,context=65536))
        self.assertFalse(gguf(item,8,32))
        self.assertTrue(gguf(item,12,32))
    def test_repository_alias(self):
        from planner import packages
        x=dict(parent='org/Chat',repo='one/Chat-GGUF',version='Q4_K_M',id='one',file=dict(size=3*2**30,sha='9'*64,context=8192),likes=200)
        y=dict(x,repo='two/Chat-GSQ-GGUF',id='two',file=dict(x['file'],sha='a'*64),likes=11)
        z=dict(y,id='other',version='Q5_K_M')
        for variants in ([x,y,z],[y,z,x]):
            self.assertEqual({a['id'] for a,_ in packages(variants,8,32)},{'one','other'})
        self.assertEqual(len(list(packages([dict(x,status='active'),dict(y,parent='own/Chat')],8,32))),2)

    def test_unique_lineage(self):
        from planner import rank
        a=['A','Q4','llama',32,1,'abc','','vulkan']
        b=['B','Q5','llama',32,2,'xyz','','vulkan']
        self.assertEqual(rank([(1,a),(2,b)],{'abc':'same','xyz':'same'}),[b])

    def test_tracks(self):
        from discovery import TRACKS
        digest="sha256:"+TRACKS['strata'][3]
        good=tracks(dict(tracks={"strata":digest}),{},100)
        self.assertEqual(good['strata']['state'],'matched')
        self.assertEqual(tracks({},dict(tracks=good),101),good)
        self.assertFalse(tracks({},dict(tracks=good),100+7*DAY))
        bad=tracks(dict(tracks={"strata":"missing"}),dict(tracks=good),101)
        self.assertEqual(bad['strata']['state'],'quarantine')
        self.assertEqual(tracks({},dict(tracks=bad),200+8*DAY),bad)


class Acceptance(unittest.TestCase):
    def test_versioned_withdrawal(self):
        x=dict(engine=SUITE['engine'],model=SUITE['models']['mini'])
        y=dict(x,engine=dict(x['engine'],version='b99999'))
        self.assertNotEqual(slot(x),slot(y))
        self.assertEqual(withdraw(dict(tested=[x,y],retired=[]),[x]),{slot(y)})
        self.assertEqual(withdraw(dict(tested=[x],retired=[slot(y)]),[x,y]),set())

    def test_capability_boundaries(self):
        import adapters as a
        from discovery import architecture
        self.assertEqual(architecture(dict(model_type='unseen',num_attention_heads=32,num_key_value_heads=4,num_experts_per_tok=2)),dict(name='unseen',cache='gqa',moe=True))
        self.assertEqual(architecture(dict(kv_lora_rank=256))['cache'],'latent')
        self.assertEqual(a.dialect({'chat_template':'arbitrary text'}),'default')
        self.assertEqual(a.dialect({'chat_template':'<|message_model|><|content_text|><|content_thinking|><|end_message|>'}),'message-blocks')
        self.assertFalse(a.compatible(dict(SUITE['engine'],repo=a.FORK)))
        self.assertFalse(a.standalone(dict(SUITE['engine'],repo=a.KOBOLD)))

    def test_promoted_engine_rotation(self):
        from adapters import detect_assets
        self.assertIn('windows',detect_assets(dict(assets=[dict(name='llama-b123-bin-win-cpu-x64.zip',digest='sha256:'+'8'*64)])))
        e=dict(SUITE['engine'],version='b999999',sha='a'*64,urls=['https://github.com/ggml-org/llama.cpp/releases/download/b999999/llama-b999999-bin-win-cpu-x64.zip'])
        m=SUITE['models']['mini']
        pair=dict(engine=e,model=m,tested=1000,sample=dict(correct=2,state='passed'))
        key='combo/'+m['sha']+'/'+e['sha']
        prev=dict(tested=[pair],ci=dict(tracking={key:dict(state='verified')}))
        self.assertEqual(pilot_engine(prev,1001),e)
        self.assertEqual(pilot_engine(prev,1001+8*DAY),SUITE['engine'])
        prev['ci']['tracking'][key]['state']='retired'
        self.assertEqual(pilot_engine(prev,1001),SUITE['engine'])
        with self.assertRaises(ValueError):evaluate(prev,dict(checked=1000,pilot=e),{},1001,'1',['challenge'])

    def test_kobold_releases(self):
        from adapters import KOBOLD,kobold_versions
        def entry(v,pre=False):
            a=dict(digest='sha256:'+'a'*64,size=90*2**20,
                   browser_download_url=f'https://github.com/{KOBOLD}/releases/download/{v}/koboldcpp-nocuda.exe')
            return dict(tag_name=v,published_at='2026-12-27',draft=False,prerelease=pre,assets=[a])
        fake=entry('v2.0.1')
        fake['assets'][0]['browser_download_url']='https://invalid.example/extra.exe'
        releases=[entry('v1.9.1'),entry('v2.6',True),entry('v1.11.0'),fake,entry('v1.10.0')]
        self.assertEqual([v['record']['version'] for v in kobold_versions(releases)],['v1.11.0','v1.10.0'])

    def test_decline(self):
        ok=lifecycle({},"ok",10)
        self.assertEqual(lifecycle(ok,"unknown",11)['failures'],0)
        one=lifecycle(ok,"failed",11)
        self.assertEqual(one["state"],"quarantine")
        self.assertEqual(lifecycle(one,"unknown",12)["state"],"quarantine")
        self.assertEqual(lifecycle(lifecycle(ok,"mismatch",12),"unknown",13)["state"],"retired")
        self.assertEqual(lifecycle(one,"failed",12)["state"],"retired")
        self.assertEqual(lifecycle(ok,"mismatch",11)["state"],"retired")
        self.assertEqual(lifecycle(ok,"unknown",15*DAY)["state"],"retired")
    def test_eligibility(self):
        a=dict(strict=2,state="passed",correct=2,prefill=50,decode=12)
        self.assertFalse(faster(dict(a,decode=2),a))
        self.assertFalse(faster(dict(a,strict=0),a))
        self.assertTrue(faster(dict(a,decode=15),a))
        self.assertFalse(valid_engine(dict(SUITE["engine"],urls=['https://example.invalid/'])))
    def test_receipts(self):
        inv=dict(checked=1000,sources=[dict(available=True)]*4,pool=[],projects={},artifacts={})
        sample=dict(state='passed',version=SUITE["engine"]["version"],backend='cpu',threads=4,ctx=8192,n=3,correct=2,strict=1,tests=2,decode=18,prefill=42)
        receipt=dict(mode='inference',sample=sample,model=SUITE['models']['mini']['sha'],engine=SUITE['engine']['sha'],key='mini',run='1',stamp=1000)
        old=dict(revision=1,pool=[],retired=[],tested=[])
        with self.assertRaises(ValueError):evaluate(old,inv,dict(mini=receipt),1001,"2",["mini"])
        out=evaluate(old,inv,dict(mini=receipt),1001,"1",["mini"])
        self.assertEqual(len(out["tested"]),1)
        self.assertTrue(all(x["state"]=='unknown' and not x["inference"] for x in out['ci']['matrix']))
        check(out)

class ExtendedInventory(unittest.TestCase):
    def test_split_counts(self):
        from model_inventory import shards
        files=[('UD-IQ1_S/M-UD-IQ1_S-0000%d-of-00002.gguf'%i,i,str(i)) for i in (1,2)]
        self.assertFalse(shards(files[:1]))
        self.assertEqual(shards(files)[0],dict(size=3,quant='UD-IQ1_S',parts=2))
        self.assertFalse(shards([(n,s,'a') for n,s,k in files]))
    def test_stale_cards(self):
        from model_inventory import publish
        old=dict(special_cards={'flashnext':dict(checked=1)})
        self.assertEqual(publish({},old,{},{},{},20*86400),({},[]))
    def test_micro_without_stream(self):
        from model_inventory import publish
        card=dict(special_cards={'bonsai4':dict(checked=1,sha='m')})
        tests={'bonsai4':dict(engine='e',model='m',stamp=1,sample=dict(correct=2,state='passed',stream=False))}
        self.assertFalse(publish(card,{},tests,{'combo/m/e':dict(state='verified')},dict(sha='e'),2)[1])

import unittest
from policy import *
from release import check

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

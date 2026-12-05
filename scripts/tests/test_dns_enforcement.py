"""Synthetic operator tests; no host UCI, firewall, or resolver mutations."""
import json
import os
from pathlib import Path
import subprocess
import shlex
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
FAKE = r"""#!/usr/bin/env python3
import ipaddress, json, os, sys
from pathlib import Path
state = Path(os.environ['FIXTURE_STATE'])
d = json.loads(state.read_text())
name = Path(sys.argv[0]).name
a = sys.argv[1:]
def save(): state.write_text(json.dumps(d))
def fail(): sys.exit(1)
if name == 'uci':
    delta = None
    nocommit = '-P' in a
    if '-P' in a or '-t' in a:
        i = a.index('-P' if nocommit else '-t')
        delta = Path(a[i+1]) / 'changes.json'
        a[i:i+2] = []
    if '-q' in a: a.remove('-q')
    op = a.pop(0)
    staged = json.loads(delta.read_text()) if delta and delta.exists() else {}
    if op == 'changes':
        print(d.get('pending',''))
    elif op == 'show':
        for k,v in d['config'].items():
            if k==a[0] or k.startswith(a[0]+'.'): print(k+'='+v)
    elif op == 'get':
        key = a[0]
        if key not in d['config']: fail()
        print(d['config'][key])
    elif op in ('set','delete'):
        assert delta is not None
        if d.get('fail_rollback_stage') and delta.parent.name=='rollback': fail()
        key, _, value = a[0].partition('=')
        staged[key] = value if op == 'set' else None
        delta.write_text(json.dumps(staged))
    elif op == 'commit':
        assert delta is not None
        if nocommit: sys.exit(0)
        for key,value in staged.items():
            if value is None: d['config'].pop(key,None)
            else: d['config'][key]=value
        if delta.exists(): delta.unlink()
        save()
    else: fail()
elif name == 'fw4':
    if d.get('fail_check'):
        if d['fail_check']=='once':
            d.pop('fail_check');save()
        fail()
    if a==['print']:
        print('\n'.join('comment "!fw4: '+v+'"' for k,v in d['config'].items() if k.endswith('.name') and d['config'].get(k[:-5]+'.enabled','1')=='1'))
elif name == 'firewall':
    d['reloads'] += 1
    if d.pop('fail_reload_once',False):
        d['config']['firewall.unrelated.note']='concurrent'
        save()
        fail()
    d['loaded'] = [v for k,v in d['config'].items() if k.endswith('.name')
                   and d['config'].get(k[:-5]+'.enabled','1')=='1']
    if d.pop('duplicate_once',False): d['loaded'] += d['loaded'][:1]
    if d.pop('retain_once',False): d['loaded'] = ['DNS enforcement IPv4']
    save()
elif name == 'nft':
    if d.get('fail_nft'): fail()
    names=d['loaded']
    if a[:1]==['list'] and len(a)>1 and a[1]=='chain':
        names=[v for v in names if (v.endswith('encrypted'))==(a[-1]=='forward_lan')]
    print('\n'.join('comment "!fw4: '+s+'"' for s in names))
elif name == 'ip':
    addr = str(ipaddress.ip_address(a[-1]))
    if d.get('nonlocal_route'): print(addr+' dev wan')
    else: print('local '+addr+' dev lo')
elif name in ('adguardhome','timeout'):
    d['health_calls'] += 1
    save()
    if not d['healthy']: fail()
else: fail()
"""
class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.state = self.root / 'state.json'
        self.bin = self.root / 'bin'
        self.bin.mkdir()
        for name in ('uci','fw4','firewall','nft','adguardhome','timeout','ip'):
            path = self.bin / name
            path.write_text(FAKE)
            path.chmod(0o755)
        self.script = self.root / 'helper'
        self.script.write_text((ROOT/'scripts/router/dns-enforcement').read_text()
            .replace('/etc/init.d/firewall','firewall')
            .replace('/etc/init.d/adguardhome','adguardhome')
            .replace('root_owner=0',f'root_owner={os.getuid()}')
            .replace('lock_parent=/var/run',f'lock_parent={shlex.quote(str(self.root))}'))
        self.names = ['DNS enforcement IPv4','DNS enforcement IPv6','DNS enforcement encrypted']
        self.keys = ['firewall.dns_enforce_v4','firewall.dns_enforce_v6','firewall.dns_enforce_853']
        config = {'firewall.unrelated.note':'original'}
        for key,name,kind in zip(self.keys,self.names,['redirect','redirect','rule']):
            config.update({key:kind,key+'.name':name,key+'.src':'lan',key+'.enabled':'1',
                           key+'.proto':'tcp udp'})
            if kind=='redirect':
                config.update({key+'.dest_ip':'192.0.2.1' if key==self.keys[0] else '2001:db8::1',
                    key+'.family':'ipv4' if key==self.keys[0] else 'ipv6',key+'.src_dport':'53',
                    key+'.dest_port':'53',key+'.target':'DNAT',key+'.reflection':'0'})
            else:
                config.update({key+'.family':'any',key+'.dest':'wan',key+'.dest_port':'853',key+'.target':'REJECT'})
        self.write(dict(config=config,loaded=self.names,healthy=False,health_calls=0,reloads=0))
    def write(self,d): self.state.write_text(json.dumps(d))
    def read(self): return json.loads(self.state.read_text())
    def run_helper(self,action,success=True):
        result = subprocess.run(['sh',str(self.script),action],text=True,capture_output=True,
             env={**os.environ,'PATH':str(self.bin)+':'+os.environ['PATH'],'FIXTURE_STATE':str(self.state)})
        self.assertEqual(result.returncode==0,success,result.stdout+result.stderr)
        self.stderr=result.stderr
        return self.read()
    def test_off_resolver_absent_and_mixed(self):
        d=self.read();d['config'][self.keys[0]+'.enabled']='0'
        for k in list(d['config']):
            if k==self.keys[1] or k.startswith(self.keys[1]+'.'): del d['config'][k]
        self.write(d)
        d=self.run_helper('off')
        self.assertEqual(d['health_calls'],0)
        self.assertEqual(d['loaded'],[])
        self.assertEqual(d['config'][self.keys[2]+'.enabled'],'0')
        self.assertNotIn(self.keys[1],d['config'])
    def test_off_already_disabled(self):
        d=self.read()
        for k in self.keys: d['config'][k+'.enabled']='0'
        d['loaded']=[];self.write(d)
        d=self.run_helper('off')
        self.assertEqual(d['loaded'],[])
        self.assertEqual(d['health_calls'],0)
    def test_on_already_enabled(self):
        d=self.read();d['healthy']=True;self.write(d)
        d=self.run_helper('on')
        self.assertEqual(d['loaded'],self.names)
    def test_on_refuses_unhealthy(self):
        before=self.read()['config']
        d=self.run_helper('on',False)
        self.assertEqual(d['reloads'],0)
        self.assertEqual(d['config'],before)
        self.assertIn('AdGuard Home is not running',self.stderr)
    def test_on_healthy(self):
        d=self.read();d['healthy']=True
        for k in self.keys: d['config'][k+'.enabled']='0'
        d['loaded']=[];self.write(d)
        d=self.run_helper('on')
        self.assertEqual(d['loaded'],self.names)
    def test_failed_reload_scoped_rollback(self):
        d=self.read();d['fail_reload_once']=True;d['healthy']=True
        for k in self.keys: d['config'][k+'.enabled']='0'
        d['loaded']=[];self.write(d)
        d=self.run_helper('on',False)
        self.assertEqual(d['config']['firewall.unrelated.note'],'concurrent')
        self.assertTrue(all(d['config'][k+'.enabled']=='0' for k in self.keys))
        self.assertEqual(d['loaded'],[])
    def test_unsafe_lock_directory_refused(self):
        (self.root/'dns-enforcement').symlink_to(self.root/'bin',target_is_directory=True)
        d=self.run_helper('off',False)
        self.assertEqual(d['reloads'],0)
    def test_pending_changes_preserved(self):
        d=self.read();d['pending']='unrelated pending';self.write(d)
        d=self.run_helper('off',False)
        self.assertEqual(d['pending'],'unrelated pending')
        self.assertEqual(d['reloads'],0)
    def test_on_refuses_unexpected_match(self):
        d=self.read();d['healthy']=True
        d['config'][self.keys[0]+'.src_dport']='54';self.write(d)
        self.assert_on_semantic_refusal(d,self.keys[0])
    def assert_on_semantic_refusal(self,d,key):
        for k in self.keys: d['config'][k+'.enabled']='0'
        d['loaded']=[]; self.write(d)
        before=d['config'].copy()
        after=self.run_helper('on',False)
        self.assertEqual(after['reloads'],0)
        self.assertEqual(after['config'],before)
        self.assertEqual(after['health_calls'],0)
        self.assertIn('Unexpected rule semantics: '+key.split('.')[-1],self.stderr)
    def test_on_refuses_loopback(self):
        for key,addr in ((self.keys[0],'127.0.0.1'),
                         (self.keys[1],'::1'),
                         (self.keys[1],'0:0:0:0:0:0:0:1'),
                         (self.keys[1],'0000:0:0:0:0:0:0:0000'),
                         (self.keys[1],'::ffff:127.0.0.1')):
            with self.subTest(addr=addr):
                d=self.read();d['healthy']=True
                d['config'][key+'.dest_ip']=addr
                self.assert_on_semantic_refusal(d,key)
                d=self.read()
                d['config'][key+'.dest_ip']='192.0.2.1' if key==self.keys[0] else '2001:db8::1'
                self.write(d)
    def test_on_refuses_nonlocal_route(self):
        d=self.read(); d['healthy']=True; d['nonlocal_route']=True
        self.assert_on_semantic_refusal(d,self.keys[0])
    def test_on_rejects_duplicate_loaded_rule(self):
        d=self.read();d['healthy']=True;d['duplicate_once']=True
        for k in self.keys: d['config'][k+'.enabled']='0'
        d['loaded']=[];self.write(d)
        d=self.run_helper('on',False)
        self.assertEqual(d['loaded'],[])
    def test_rollback_stage_failure_is_reported(self):
        d=self.read();d['fail_reload_once']=True;d['fail_rollback_stage']=True;d['healthy']=True
        for k in self.keys: d['config'][k+'.enabled']='0'
        d['loaded']=[];self.write(d)
        self.run_helper('on',False)
        self.assertIn('Rollback could not be verified',self.stderr)
    def test_on_failed_fw4_check_rolls_back(self):
        d=self.read();d['healthy']=True;d['fail_check']='once'
        for k in self.keys: d['config'][k+'.enabled']='0'
        d['loaded']=[];self.write(d)
        d=self.run_helper('on',False)
        self.assertTrue(all(d['config'][k+'.enabled']=='0' for k in self.keys))
        self.assertEqual(d['loaded'],[])
    def test_off_failed_fw4_check_never_reenables(self):
        d=self.read();d['fail_check']=True;self.write(d)
        d=self.run_helper('off',False)
        self.assertTrue(all(d['config'][k+'.enabled']=='0' for k in self.keys))
        self.assertEqual(d['loaded'],self.names)
        self.assertIn('Emergency off incomplete',self.stderr)
    def test_off_loaded_rule_failure_never_reenables(self):
        d=self.read();d['retain_once']=True;self.write(d)
        d=self.run_helper('off',False)
        self.assertTrue(all(d['config'][k+'.enabled']=='0' for k in self.keys))
        self.assertEqual(d['loaded'],self.names[:1])
    def test_off_failed_reload_never_reenables(self):
        d=self.read();d['fail_reload_once']=True;self.write(d)
        d=self.run_helper('off',False)
        self.assertTrue(all(d['config'][k+'.enabled']=='0' for k in self.keys))
        self.assertEqual(d['config']['firewall.unrelated.note'],'concurrent')
        self.assertIn('Emergency off incomplete',self.stderr)
    def test_loaded_table_failure_is_failure(self):
        d=self.read();d['fail_nft']=True;self.write(d)
        self.run_helper('status',False)
    def test_reject_wrong_identity(self):
        d=self.read();d['config'][self.keys[0]+'.name']='other';self.write(d)
        d=self.run_helper('off',False)
        self.assertEqual(d['reloads'],0)

if __name__ == '__main__': unittest.main()

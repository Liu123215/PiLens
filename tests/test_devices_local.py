"""Hardware-free tests: no actual actions, service changes or camera access."""
import unittest
from unittest.mock import patch
from pathlib import Path
import tempfile
import devices as d
import workbench as w

class Integration(unittest.TestCase):
    def setUp(self):
        changes=patch.multiple(w,SESSIONS={'test':float('inf')},PENDING={})
        changes.start()
        self.addCleanup(changes.stop)
        logger=patch.object(w,'record')
        logger.start()
        self.addCleanup(logger.stop)
    def ask(self,q):
        return w.api({'op':'chat','q':q},'test')
    def test_relative(self):
        self.assertEqual(d.route('把分扇掉到75%。'),'fan_75')
        self.assertEqual(d.route('把分删掉到75%。'),'fan_75')
        self.assertEqual(d.route('不要把分删掉到75%。'),'cancel')
        self.assertIsNone(d.route('把分扇掉到地上'))
        with patch.object(d,'fan',return_value=dict(controllable=True,percent=75)):
            self.assertEqual(self.ask('帮我把风扇调快一点')['action'],'fan_85')
            self.assertEqual(self.ask('风扇慢一点')['action'],'fan_65')
        with patch.object(d,'fan',return_value=dict(controllable=True,percent=0)):
            self.assertNotIn('ticket',self.ask('风扇慢一点'))
        self.assertEqual(d.route('风扇现在是75%吗？'),'fan_read')
    def test_phrases(self):
        for q,a in [('把风扇设为百分之七十五','fan_75'),('请把风扇调高到八成','fan_80'),
                    ('风扇全速','fan_100'),('风扇30%','fan_30'),('恢复风扇自动','fan_auto'),
                    ('fan speed 66%','fan_66'),('把风扇设为７８％','fan_78'),
                    ('风扇现在多少转','fan_read'),('风扇不转了','diagnose'),
                    ('不要把风扇开到90%','cancel'),('帮我查一下进程','jobs'),
                    ('重启个人工作台','restart_wb'),('风扇调到-70','fan_help'),
                    ('风扇60或80','fan_help'),('风扇设置110%','fan_help')]:
            with self.subTest(q=q): self.assertEqual(d.route(q),a)
    def test_permissions(self):
        with self.assertRaises(PermissionError):w.api({'op':'chat','q':'风扇65%'},'')
        with self.assertRaises(ValueError):w.api({'op':'proposal','action':'fan_101'},'test')
        with self.assertRaises(ValueError):d.request('../../files')
        with self.assertRaises(ValueError):d.request('network',{'x':1})
    def test_cancel(self):
        r=self.ask('把风扇调到70%')
        self.ask('取消')
        with self.assertRaises(ValueError):w.api({'op':'confirm','ticket':r['ticket']},'test')
    def test_confirmed_target(self):
        with patch.object(d,'execute',return_value='ok') as act:
            r=self.ask('风扇设为80%')
            act.assert_not_called()
            w.api({'op':'confirm','ticket':r['ticket'],'action':'poweroff'},'test')
            act.assert_called_once_with('fan_80')
    def test_power(self):
        with patch.object(d,'execute',return_value='ok') as act:
            for q in ['关闭树莓派','重启树莓派','安装系统更新']:
                r=self.ask(q)
                with self.assertRaises(ValueError):w.api({'op':'confirm','ticket':r['ticket']},'test')
            act.assert_not_called()
    def test_file(self):
        with tempfile.TemporaryDirectory() as root,patch.object(d,'ROOT',Path(root)):
            self.assertIn('error',d.fan())
    def test_bad_readback(self):
        with patch.object(d,'request'),patch.object(d.time,'sleep'),patch.object(d,'fan',return_value={'mode':'manual','target_percent':55,'percent':80}):
            with self.assertRaises(ValueError):d.execute('fan_55')
    def test_not_running(self):
        with patch.object(d,'request',side_effect=ValueError('离线')):
            report,actions=d.issues(dict(temp=50,ram=4,total=8,load=1,disk=90,size=115,web='active',ai='inactive',camera='待机'))
            self.assertIn('restart_wb',actions)
            self.assertIn('restart_ai',actions)
    def test_overheat(self):
        with patch.object(d,'request'),patch.object(d.time,'sleep'),patch.object(d,'fan',return_value={'mode':'manual','target_percent':70,'percent':100,'safety_override':True}):
            self.assertIn('高温',d.execute('fan_70'))

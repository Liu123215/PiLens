import unittest, tempfile, os
from unittest.mock import patch
from pathlib import Path
import workbench as w

class Workbench(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        root=Path(t.name)
        p=patch.multiple(w,DATA=root,DB=root/'db',RUNTIME=root/'pair',SESSIONS={},PENDING={})
        p.start()
        self.addCleanup(p.stop)
        self.token=w.pair(w.issue())['token']
    def api(self,op,**d):
        return w.api(dict(op=op,**d),self.token)
    def test_lock(self):
        self.api('lock')
        with self.assertRaises(PermissionError):self.api('dashboard')
    def test_replay(self):
        ticket=self.api('chat',q='重启 Gemma')['ticket']
        with patch.object(w,'execute',return_value='ok') as act:
            self.api('confirm',ticket=ticket)
            with self.assertRaises(ValueError):self.api('confirm',ticket=ticket)
            act.assert_called_once_with('restart_ai')
    def test_pair_once(self):
        code=w.issue()
        w.pair(code)
        with self.assertRaises(PermissionError):w.pair(code)
    def test_notes(self):
        self.api('remember',q='abc')
        item=w.rows('notes')[0]
        self.assertEqual(item['body'],'abc')
        self.api('forget',id=item['id'])
        self.assertEqual(w.rows('notes'),[])
    def test_scope(self):
        self.assertIsNone(w.plan('不要重启模型'))
        with self.assertRaises(ValueError):self.api('proposal',action='shell')
    def test_image_input(self):
        with self.assertRaises(ValueError):self.api('vision',data='file:///tmp/x')
    def test_reject_audio_overflow(self):
        with self.assertRaises(ValueError):self.api('listen',data='x'*800000)

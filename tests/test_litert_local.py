"""No model, hardware or network required. Run from the project root."""
import unittest
from unittest.mock import patch
import app

@patch.object(app, 'BACKEND', 'litert')
class Local(unittest.TestCase):
    def test_chat(self):
        with patch.object(app, 'gemma', return_value='twenty-one') as llm:
            self.assertEqual(app.agent("12 + 9", .45)['results'][0]['text'], 'twenty-one')
            llm.assert_called_once_with('12 + 9')

    def test_actions(self):
        with patch.object(app,'gemma',return_value='{"actions":["detect","status","photo"]}'):
            self.assertEqual(app.local_actions('识别画面里的物品，再查温度','p',{}), ['detect','status'])
            self.assertEqual(app.local_actions('check device status','p',{}), ['status'])

    def test_denied_camera(self):
        with patch.object(app, 'gemma') as llm:
            for q in ['不要拍照','别识别物品','do not take a photo']:
                self.assertIsNone(app.local_actions(q,'p',{}))
            llm.assert_not_called()

    def test_malformed(self):
        with patch.object(app,'gemma',return_value='{"actions":"photo"}'):
            with self.assertRaises(ValueError):
                app.local_actions('拍照','p',{})

if __name__ == '__main__':
    unittest.main()

from io import BytesIO
import json
import unittest
from unittest.mock import patch

from services import model_api


def event(value):
    return ('data: ' + json.dumps(value, ensure_ascii=False) + '\n\n').encode('utf-8')


class ModelStreamTests(unittest.TestCase):
    def test_rate_limit_diagnostics_and_local_gate(self):
        quota = model_api.rate_limit_details('120', {'error':{'code':'insufficient_quota','message':'secret-value'}})
        self.assertEqual(quota,{'kind':'quota','retry_after':120})
        self.assertNotIn('secret-value',str(quota))
        token = model_api.rate_limit_details('45', {'error':{'type':'tokens_per_minute'}})
        self.assertEqual(token,{'kind':'tokens','retry_after':45})
        self.assertIn('45',model_api.status_error(429,{'_studio_rate_limit':token}))
        gate = model_api.CloudRequestGate()
        key = gate.enter('https://foundation-models.api.cloud.ru/v1','fake-key')
        with self.assertRaisesRegex(model_api.ProviderError,'уже выполняет'):
            gate.enter('https://foundation-models.api.cloud.ru/v1','fake-key')
        gate.leave(key,429,{'_studio_rate_limit':token})
        with self.assertRaisesRegex(model_api.ProviderError,'через'):
            gate.enter('https://foundation-models.api.cloud.ru/v1','fake-key')
        other = gate.enter('https://foundation-models.api.cloud.ru/v1','other-key')
        gate.leave(other)
        self.assertEqual(model_api.rate_limit_details(None,{}),{'kind':'unknown','retry_after':None})

    def test_stream_content_usage_and_progress(self):
        body = event({'choices':[{'delta':{'content':'{"вопрос":'}}]})
        body += event({'choices':[{'delta':{'content':'"текст"}'},'finish_reason':'stop'}]})
        body += event({'choices':[],'usage':{'prompt_tokens':32,'completion_tokens':8}})
        body += b'data: [DONE]\n\n'
        progress = []
        result = model_api.read_chat_stream(BytesIO(body),lambda n,c: progress.append((n,c)))
        self.assertEqual(json.loads(result['choices'][0]['message']['content']),{'вопрос':'текст'})
        self.assertEqual(result['choices'][0]['finish_reason'],'stop')
        self.assertEqual(result['usage']['completion_tokens'],8)
        self.assertGreater(progress[-1][1],0)

    def test_incomplete_stream_is_not_a_draft(self):
        partial = event({'choices':[{'delta':{'content':'{'}}]})
        with self.assertRaisesRegex(model_api.ProviderError,'прервался'):
            model_api.read_chat_stream(BytesIO(partial),lambda *args: None)
        with self.assertRaisesRegex(model_api.ProviderError,'повреждённый'):
            model_api.read_chat_stream(BytesIO(b'data: invalid\n\n'),lambda *args: None)

    def test_cloud_stream_request_is_single_and_scoped(self):
        with patch.object(model_api,'https_request',return_value=(200,{})) as send:
            model_api.cloud_stream_request('https://foundation-models.api.cloud.ru/v1','test-key','POST',
                                           '/chat/completions',{'model':'test'},lambda *args: None)
            self.assertEqual(send.call_count,1)
            args, kw = send.call_args
            payload = json.loads(args[4])
            self.assertTrue(payload['stream'])
            self.assertTrue(payload['stream_options']['include_usage'])
            self.assertEqual(kw['timeout'],600)
            self.assertNotIn('test-key',json.dumps(payload))
            with self.assertRaises(model_api.ProviderError):
                model_api.cloud_stream_request('https://example.com/v1','test','POST','/chat/completions',{},lambda *a: None)


if __name__ == '__main__':
    unittest.main()

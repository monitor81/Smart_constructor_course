import json
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit
import uuid

from services import model_api
from services.theory import Theory
from tests.research_fixture import MemoryCredentials


class OAuthTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.theory = Theory(Path(self.tmp.name), 'oauth-test')
        self.theory.credentials = MemoryCredentials()
        self.tokens = model_api.GigaChatTokens()
        self.patch = patch.object(model_api, 'gigachat_tokens', self.tokens)
        self.patch.start()
        self.addCleanup(self.patch.stop)
        self.calls = []

    def sender(self, base, key, method, endpoint, payload=None):
        self.calls.append((base, key, method, endpoint, payload))
        return 200, {'data': [{'id': 'GigaChat-2-Pro'}, {'id': 'cloud-model'}]}

    def save(self, **changes):
        data = {'connection_type': 'gigachat_oauth', 'base': model_api.GIGACHAT_BASE,
                'model': 'GigaChat-2-Pro', 'key': 'cabinet-key', 'scope': 'GIGACHAT_API_PERS'}
        data.update(changes)
        return self.theory.save_model(data, transport=self.sender)

    def test_exchange_request_and_tls_scope(self):
        requests = []
        def https(url, method, path, headers, body):
            requests.append((url, method, path, headers, body))
            return 200, {'access_token': 'access', 'expires_at': int((time.time() + 1800) * 1000)}
        with patch.object(model_api, 'https_request', side_effect=https):
            token, expiry = model_api.oauth_exchange('cabinet-key', 'GIGACHAT_API_PERS')
            model_api.oauth_exchange('cabinet-key', 'GIGACHAT_API_PERS')
        self.assertEqual(token, 'access')
        self.assertGreater(expiry, time.time())
        url, method, path, headers, body = requests[0]
        self.assertEqual(url.geturl(), model_api.GIGACHAT_OAUTH)
        self.assertEqual((method, path), ('POST', '/api/v2/oauth'))
        self.assertEqual(headers['Authorization'], 'Basic cabinet-key')
        self.assertEqual(headers['Content-Type'], 'application/x-www-form-urlencoded')
        self.assertEqual(parse_qs(body.decode()), {'scope': ['GIGACHAT_API_PERS']})
        self.assertEqual(uuid.UUID(headers['RqUID']).version, 4)
        self.assertNotEqual(headers['RqUID'], requests[1][3]['RqUID'])
        context = model_api.gigachat_tls_context(urlsplit(model_api.GIGACHAT_OAUTH))
        self.assertTrue(context.check_hostname)
        self.assertIsNone(model_api.gigachat_tls_context(urlsplit('https://foundation-models.api.cloud.ru/v1')))

    def test_cache_expiry_changes_and_cloud_isolation(self):
        with patch.object(model_api, 'oauth_exchange', side_effect=[
                ('token-1', time.time()+1800), ('token-2', time.time()+1800),
                ('token-3', time.time()+1800), ('token-4', time.time()+1800)]) as exchange:
            key = self.save()
            self.assertEqual(self.calls[-1][1:4], ('token-1', 'GET', '/models'))
            self.theory.recheck_model(key, self.sender)
            self.assertEqual(exchange.call_count, 1)
            self.tokens.tokens[key] = (self.tokens.tokens[key][0], 'token-1', time.time()-1)
            self.theory.recheck_model(key, self.sender)
            self.assertEqual(self.calls[-1][1], 'token-2')
            self.theory.save_model({'model': 'GigaChat-2-Pro', 'scope': 'GIGACHAT_API_CORP'},
                                   key, self.sender)
            self.assertEqual(self.calls[-1][1], 'token-3')
            self.theory.save_model({'model': 'GigaChat-2-Pro', 'key': 'new-key'}, key, self.sender)
            self.assertEqual(self.calls[-1][1], 'token-4')
            cloud = self.theory.save_model({'base': 'https://foundation-models.api.cloud.ru/v1',
                'model': 'cloud-model', 'key': 'cloud-key'}, transport=self.sender)
            self.assertEqual(self.calls[-1][1], 'cloud-key')
            self.assertEqual(exchange.call_count, 4)
            self.assertEqual(self.theory.model(cloud)['connection_type'], 'openai')
            self.assertNotIn('new-key', json.dumps(self.theory.models()))
            self.assertNotIn('token-4', json.dumps(self.theory.models()))

    def test_type_switch_requires_secret_and_errors_are_distinct(self):
        key = self.theory.save_model({'base': model_api.GIGACHAT_BASE, 'model': 'GigaChat-2-Pro',
                                      'key': 'old'}, transport=self.sender)
        with self.assertRaisesRegex(ValueError, 'ключ|ключ заново'):
            self.theory.save_model({'connection_type': 'gigachat_oauth', 'model': 'GigaChat-2-Pro'},
                                   key, self.sender)
        with patch.object(model_api, 'oauth_exchange', side_effect=model_api.ProviderError('Ошибка OAuth GigaChat')):
            self.theory.save_model({'connection_type': 'gigachat_oauth', 'model': 'GigaChat-2-Pro',
                                    'key': 'cabinet-key'}, key, self.sender)
        self.assertIn('OAuth', self.theory.model(key)['detail'])
        with patch.object(model_api, 'oauth_exchange', return_value=('token', time.time()+1800)):
            self.theory.recheck_model(key, lambda *args: (403, None))
        self.assertIn('Список моделей', self.theory.model(key)['detail'])

    def test_research_uses_bearer_and_cloud_uses_original_key(self):
        from services.researcher import Researcher
        with patch.object(model_api, 'oauth_exchange', return_value=('access', time.time()+1800)):
            key = self.save()
            cloud = self.theory.save_model({'base': 'https://foundation-models.api.cloud.ru/v1',
                'model': 'cloud-model', 'key': 'cloud-key'}, transport=self.sender)
            researcher = Researcher.__new__(Researcher)
            researcher.theory = self.theory
            researcher.transport = lambda base, secret, method, endpoint, payload: (
                self.calls.append((base, secret, method, endpoint, payload)) or
                (200, {'choices': [{'message': {'content': '{"findings":[]}'}}],
                       'usage': {'prompt_tokens': 10, 'completion_tokens': 2}}))
            researcher.checkpoint = lambda report: None
            researcher.model = lambda ident: (self.theory.model(ident),
                self.theory.credentials.get(ident), {}, '')
            for ident, expected in ((key, 'access'), (cloud, 'cloud-key')):
                report = {'budget': {'limit': 100000, 'input': 0, 'output': 0, 'uncertain': 0, 'calls': []}}
                model = self.theory.model(ident)
                researcher.call_model(report, [{'role': 'user', 'content': 'test'}], model,
                                      self.theory.credentials.get(ident), {'input_bound': 'utf8_bytes', 'overhead': 1024})
                self.assertEqual(self.calls[-1][1:4], (expected, 'POST', '/chat/completions'))


if __name__ == '__main__':
    unittest.main()

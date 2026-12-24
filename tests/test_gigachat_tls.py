import os
from pathlib import Path
import ssl
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit

from services import model_api


class GigaChatTLSTests(unittest.TestCase):
    direct = 'https://api.giga.chat/v1'

    def test_scoped_ca_and_invalid_file(self):
        certificates = ssl.create_default_context().get_ca_certs(binary_form=True)
        self.assertTrue(certificates)
        with tempfile.TemporaryDirectory() as temp:
            ca = Path(temp) / 'trusted.pem'
            ca.write_text(ssl.DER_cert_to_PEM_cert(certificates[0]), encoding='ascii')
            with patch.dict(os.environ, {'GIGACHAT_CA_FILE': str(ca)}):
                context = model_api.gigachat_tls_context(urlsplit(self.direct))
                self.assertTrue(context.check_hostname)
                self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)
                for other in ('https://foundation-models.api.cloud.ru/v1',
                              'https://api.giga.chat.example/v1', 'https://api.giga.chat:9443/v1'):
                    self.assertIsNone(model_api.gigachat_tls_context(urlsplit(other)))
            ca.write_text('invalid PEM', encoding='ascii')
            with patch.dict(os.environ, {'GIGACHAT_CA_FILE': str(ca)}):
                with self.assertRaisesRegex(model_api.ProviderError, 'не читается'):
                    model_api.gigachat_tls_context(urlsplit(self.direct))
            with patch.dict(os.environ, {'GIGACHAT_CA_FILE': str(ca.parent / 'missing.pem')}):
                with self.assertRaisesRegex(model_api.ProviderError, 'не найден'):
                    model_api.gigachat_tls_context(urlsplit(self.direct))

    def test_model_check_diagnostics_and_path(self):
        calls = []
        def transport(base, key, method, endpoint, payload=None):
            calls.append((base, method, endpoint, payload))
            return 401, None
        status, detail = model_api.check_model(self.direct + '/v1', 'test', 'GigaChat-2-Pro', transport)
        self.assertEqual(status, 'error')
        self.assertIn('Bearer Access Token', detail)
        self.assertEqual(calls, [(self.direct, 'GET', '/models', None)])
        self.assertIn('403', model_api.check_model(self.direct, 'test', 'x', lambda *a: (403, None))[1])
        self.assertEqual(model_api.check_model(self.direct, 'test', 'x',
                         lambda *a: (200, {'data': []}))[0], 'missing')
        self.assertEqual(model_api.check_model(self.direct, 'test', 'x',
                         lambda *a: (200, {'data': [{'id': 'x'}]}))[0], 'found')

    def test_direct_research_profile(self):
        from services.researcher import token_profile
        folder = Path(__file__).resolve().parents[1] / 'docs' / 'researcher'
        profile, _ = token_profile(folder, {'base': self.direct, 'model': 'GigaChat-2-Pro'})
        self.assertEqual(profile['output_parameter'], 'max_tokens')


if __name__ == '__main__':
    unittest.main()

from pathlib import Path
import json
import tempfile
import time
import unittest
from urllib.parse import parse_qs, urlsplit

from services import research_documents as documents, research_sources as sources
from services.researcher import instructions, token_profile
from research_fixture import fixture, ROOT, URL, EVIDENCE


class ResearchTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(dir=ROOT)
        self.addCleanup(self.tmp.cleanup)
        self.r, self.theory, self.course, self.models, self.calls = fixture(Path(self.tmp.name))

    def run_check(self, **kw):
        data = {'mode': 'lecture', 'lecture': '1_1', 'model': self.models[0], 'budget': 150000, **kw}
        key = self.r.start(data)
        deadline = time.monotonic() + 15
        while key in self.r.running and time.monotonic() < deadline:
            time.sleep(.01)
        self.assertNotIn(key, self.r.running)
        return self.r.load(key)

    def test_manual_scope_models_and_live_instructions(self):
        self.r.config()
        self.assertEqual(self.calls, {'model': [], 'fetch': [], 'search': []})
        report = self.run_check(mode='course', scope='selected', topics=['1'], model=self.models[1])
        self.assertEqual(report['status'], 'Завершено')
        self.assertEqual([x['lecture'] for x in report['coverage']], ['1_1'])
        self.assertTrue(self.calls['model'])
        for call in self.calls['model']:
            self.assertEqual(call['model'], 'model-b')
            self.assertNotIn('СЕКРЕТ ТЕМЫ 2', json.dumps(call, ensure_ascii=False))
            self.assertIn('Актуальность курса', call['messages'][0]['content'])
            self.assertNotIn('2. **Достоверность лекции**', call['messages'][0]['content'])
        rules = self.r.rules / 'SKILL.md'
        rules.write_text(rules.read_text(encoding='utf-8') + '\n## Тестовое правило\nМАРКЕР НОВОЙ РЕДАКЦИИ\n', encoding='utf-8')
        self.calls['model'].clear()
        second = self.run_check(model=self.models[0])
        self.assertNotEqual(report['instructions']['sha256'], second['instructions']['sha256'])
        self.assertIn('МАРКЕР НОВОЙ РЕДАКЦИИ', self.calls['model'][0]['messages'][0]['content'])
        self.assertEqual(self.calls['model'][0]['model'], 'model-a')
        self.assertNotIn('Идентификатор редакции', self.calls['model'][0]['messages'][0]['content'])
        self.assertEqual(self.theory.models()[0]['usage']['input'] > 0, True)

    def test_full_scope_and_source_policy(self):
        report = self.run_check(mode='course', scope='all')
        self.assertEqual({x['lecture'] for x in report['coverage']}, {'1_1', '2_1'})
        self.assertTrue(all(u in (URL, 'https://official.example/docs/redirect') for u in self.calls['fetch']))
        raw = json.dumps(report, ensure_ascii=False)
        for forbidden in ('blocked.example', 'unknown.example', '/docs/blocked'):
            self.assertNotIn(forbidden, raw)
            self.assertNotIn(forbidden, json.dumps(self.calls['model'], ensure_ascii=False))
        self.assertGreater(report['search']['excluded'], 0)
        self.assertTrue(all('official.example/docs/' in str(s) for _, s, _, _ in self.calls['search']))
        self.assertTrue(all(f['quote'] == EVIDENCE for f in report['findings']))
        self.assertTrue(report['findings'])
        with self.assertRaises(ValueError):
            self.r.start({'mode': 'course', 'scope': 'selected', 'topics': [], 'model': self.models[0], 'budget': 100000})

    def test_budget_missing_usage_and_timeout(self):
        stopped = self.run_check(budget=1)
        self.assertEqual(stopped['status'], 'Остановлено по лимиту')
        self.assertFalse(self.calls['model'])
        original = self.r.transport
        def no_usage(*args):
            code, result = original(*args)
            result.pop('usage')
            return code, result
        self.r.transport = no_usage
        report = self.run_check()
        self.assertGreater(report['budget']['uncertain'], 0)
        self.assertEqual(report['budget']['input'], 0)
        self.assertEqual(report['budget']['uncertain'], sum(c['reserve'] for c in report['budget']['calls']))
        self.assertLessEqual(report['budget']['uncertain'], report['budget']['limit'])
        def timeout(*args):
            raise TimeoutError('after send')
        self.r.transport = timeout
        failed = self.run_check()
        self.assertEqual(failed['status'], 'Ошибка')
        self.assertEqual(len(failed['budget']['calls']), 1)
        self.assertEqual(failed['budget']['uncertain'], failed['budget']['calls'][0]['reserve'])

    def test_provider_input_cap_and_usage_overrun(self):
        profile = self.r.rules / 'token-policy.yaml'
        with profile.open('a', encoding='utf-8') as f:
            f.write('    input_cap_parameter: truncate_prompt_tokens\n    context_limit: 262144\n')
        original = self.r.transport
        report = self.run_check()
        self.assertEqual(report['status'], 'Завершено')
        for call, entry in zip(self.calls['model'], report['budget']['calls']):
            self.assertEqual(call['truncate_prompt_tokens'], entry['input_bound'])
            self.assertEqual(call['max_tokens'], entry['max_output'])
        def excessive(*args):
            code, response = original(*args)
            response['usage']['prompt_tokens'] = 999999
            return code, response
        self.r.transport = excessive
        failed = self.run_check()
        self.assertEqual(failed['status'], 'Ошибка')
        self.assertEqual(len(failed['budget']['calls']), 1)

    def test_partial_report_at_budget_boundary(self):
        original = self.r.transport
        def no_usage(*args):
            code, response = original(*args)
            response.pop('usage')
            return code, response
        self.r.transport = no_usage
        full = self.run_check(mode='course', scope='all')
        reserve = full['budget']['calls'][0]['reserve']
        self.calls['model'].clear()
        partial = self.run_check(mode='course', scope='all', budget=reserve + 10)
        self.assertEqual(partial['status'], 'Остановлено по лимиту')
        self.assertEqual(len(self.calls['model']), 1)
        self.assertGreater(sum(c['checked'] for c in partial['coverage']), 0)
        self.assertTrue(any(c['status'] == 'Не проверено из-за лимита' for c in partial['coverage']))
        self.assertEqual(partial['budget']['uncertain'], reserve)

    def test_review_merge_conflict_revision_and_restart(self):
        report = self.run_check()
        finding = report['findings'][0]
        part = finding['parts'][0]
        request = {'finding': finding['id'], 'parts': [part['id']]}
        doc = self.theory.document('1_1')
        changed = doc['html'].replace('Вторая фраза остаётся.', 'Вторая фраза изменена вручную.')
        self.theory.save_document('1_1', changed, doc['revision'])
        plan = self.r.preview(report['id'], request)
        self.assertEqual(plan['entries'][0]['state'], 'merge')
        self.assertIn('изменена вручную', plan['entries'][0]['proposed'])
        doc = self.theory.document('1_1')
        self.theory.save_document('1_1', doc['html'].replace('Справка', 'Новая справка'), doc['revision'])
        with self.assertRaisesRegex(ValueError, 'после предпросмотра'):
            self.r.decide(report['id'], dict(request, decision='accept', revisions=plan['revisions']))
        plan = self.r.preview(report['id'], request)
        self.r.decide(report['id'], dict(request, decision='accept', revisions=plan['revisions']))
        html = self.theory.document('1_1')['html']
        self.assertIn('128 единиц', html)
        self.assertIn('изменена вручную', html)
        rev = self.theory.document('1_1')['revision']
        plan = self.r.preview(report['id'], request)
        self.r.decide(report['id'], dict(request, decision='accept', revisions=plan['revisions']))
        self.assertEqual(self.theory.document('1_1')['revision'], rev)
        from services.researcher import Researcher
        restarted = Researcher(self.r.root, self.theory, self.course, self.r.mutation_lock)
        self.assertEqual(restarted.load(report['id'])['findings'][0]['parts'][0]['status'], 'Принято')
        self.assertEqual(len(restarted.list()), 1)

    def test_conflict_requires_explicit_target_and_map_is_archived(self):
        report = self.run_check()
        f = report['findings'][0]
        p = f['parts'][0]
        req = {'finding': f['id'], 'parts': [p['id']]}
        doc = self.theory.document('1_1')
        self.theory.save_document('1_1', doc['html'].replace('64 единицы', '96 единиц'), doc['revision'])
        plan = self.r.preview(report['id'], req)
        self.assertEqual(plan['entries'][0]['state'], 'conflict')
        target = plan['entries'][0]['candidates'][0]
        manual = {p['id']: {'block_id': target['id'], 'text': 'Модель поддерживает 128 единиц. Вторая фраза остаётся.'}}
        plan = self.r.preview(report['id'], dict(req, manual=manual))
        self.r.decide(report['id'], dict(req, decision='accept', revisions=plan['revisions'], manual=manual))
        self.assertIn('128 единиц', self.theory.document('1_1')['html'])
        report = self.run_check(mode='course', scope='selected', topics=['1'])
        f = next(f for f in report['findings'] if f['parts'] and f['parts'][0]['kind'] == 'map')
        req = {'finding': f['id'], 'parts': [f['parts'][0]['id']]}
        previous = self.course.read_bytes()
        plan = self.r.preview(report['id'], req)
        self.r.decide(report['id'], dict(req, decision='accept', revisions=plan['revisions']))
        archives = list((self.course.parent / 'archive/course-map').glob('*.md'))
        self.assertEqual(archives[0].read_bytes(), previous)

    def test_policy_organization_revocation_and_profile_gate(self):
        policy = sources.Policy(self.r.rules / 'sources.yaml')
        for url in ('https://blocked.example/x', 'https://unknown.example/x',
                    'https://official.example/docs/blocked?x=1', 'https://official.example/docs/../private'):
            with self.assertRaises(sources.Rejected):
                policy.admission(url)
        path = self.r.rules / 'sources.yaml'
        with path.open('a', encoding='utf-8') as f:
            f.write('  - {organization: "Excluded Org", aliases: ["EO"], reason: "Тест", decided_at: "2026-01-01"}\n')
        policy = sources.Policy(path)
        for org in ([], ['EO'], ['Excluded Org']):
            with self.assertRaises(sources.Rejected):
                policy.admission(URL, org)
        self.assertEqual(policy.admission(URL, ['Other Org']), URL)
        with self.assertRaisesRegex(ValueError, 'профиля'):
            token_profile(self.r.rules, {'base': 'https://other.example/v1', 'model': 'model-a'})

    def test_cloud_profiles_match_documented_models(self):
        folder = ROOT / 'docs' / 'researcher'
        base = 'https://foundation-models.api.cloud.ru/v1'
        for model in ('GigaChat/GigaChat-4-708B-A41', 'GigaChat/GigaChat-4-37B-A3',
                      'GigaChat/GigaChat-3-Pro', 'ai-sage/GigaChat3.5-432B-A28B',
                      'ai-sage/GigaChat3-10B-A1.8B'):
            profile, _ = token_profile(folder, {'base': base, 'model': model})
            self.assertEqual(profile['input_cap_parameter'], 'truncate_prompt_tokens')
        with self.assertRaisesRegex(ValueError, 'профиля'):
            token_profile(folder, {'base': base, 'model': 'unknown-model'})

    def test_cloud_gigachat_four_request_is_capped(self):
        source = ROOT / 'docs' / 'researcher' / 'token-policy.yaml'
        (self.r.rules / 'token-policy.yaml').write_bytes(source.read_bytes())
        name = 'GigaChat/GigaChat-4-708B-A41'
        key = self.theory.save_model({'base': 'https://foundation-models.api.cloud.ru/v1',
            'model': name, 'key': 'test-key'},
            transport=lambda *a: (200, {'data': [{'id': name}]}))
        report = self.run_check(model=key)
        self.assertEqual(report['status'], 'Завершено')
        self.assertEqual(self.calls['model'][0]['model'], name)
        self.assertEqual(self.calls['model'][0]['truncate_prompt_tokens'],
                         report['budget']['calls'][0]['input_bound'])
        self.assertGreater(self.calls['model'][0]['max_tokens'], 0)

    def test_search_is_site_restricted_and_drops_snippets(self):
        requests = []
        def fetch(url):
            requests.append(parse_qs(urlsplit(url).query)['q'][0])
            return 200, {}, ('<rss><channel><item><link>' + URL +
                '</link><description>untrusted snippet</description></item></channel></rss>').encode()
        urls, failed = sources.search('site:blocked.example OR other', ['official.example/docs/'], None, None, fetch)
        self.assertFalse(failed)
        self.assertEqual(urls, [URL])
        self.assertIn('site:official.example/docs/', requests[0])
        self.assertNotIn('site:blocked.example', requests[0])

    def test_html_formatting_and_independent_changes(self):
        html = '<h2>Раздел</h2><p>Первое <strong>слово</strong> и &amp; текст.</p>'
        block = documents.theory_blocks(html, '1_1')[0]
        out = documents.patch_html(html, block, 'Первое слово и & новый текст.')
        self.assertIn('<strong>слово</strong>', out)
        self.assertIn('&amp;', out)
        self.assertEqual(documents.merge('Первое. Второе.', 'Первое. Третье.', 'Иное. Второе.')[0], 'merge')
        self.assertEqual(documents.merge('Число 64.', 'Число 96.', 'Число 128.')[0], 'conflict')
        new_url = URL + '-new'
        linked = '<h2>Раздел</h2><p><a href="' + URL + '">' + URL + '</a></p>'
        block = documents.theory_blocks(linked, '1_1')[0]
        updated = documents.patch_html(linked, block, new_url)
        self.assertIn('<a href="' + new_url + '">' + new_url + '</a>', updated)

    def test_existing_html_links_and_failed_search(self):
        doc = self.theory.document('1_1')
        html = doc['html'].replace('<p>' + URL + '</p>', '<p><a href="' + URL + '">Документация</a></p>')
        self.assertIn(URL, documents.theory_links(html))
        self.theory.save_document('1_1', html, doc['revision'])
        self.r.discover = lambda *a: (['https://official.example/docs/not-used'], True)
        report = self.run_check()
        self.assertEqual(report['search']['mode'], 'Проверка имеющихся источников')
        self.assertEqual(self.calls['fetch'], [URL])
        self.assertTrue(report['findings'], (report['status'], report['limitation']))

    def test_revoked_sources_are_hidden_and_not_applied(self):
        report = self.run_check()
        finding = report['findings'][0]
        request = {'finding': finding['id'], 'parts': [finding['parts'][0]['id']]}
        path = self.r.rules / 'sources.yaml'
        with path.open('a', encoding='utf-8') as f:
            f.write('  - {domain: official.example, reason: "Редакционное решение", decided_at: "2026-01-02"}\n')
        public = self.r.public(report['id'])
        self.assertEqual(public['revoked_sources'], 1)
        self.assertFalse(public['findings'])
        self.assertNotIn(URL, json.dumps(public, ensure_ascii=False))
        with self.assertRaisesRegex(ValueError, 'Допуск'):
            self.r.preview(report['id'], request)

    def test_partial_and_dependent_parts(self):
        report = self.run_check()
        f = report['findings'][0]
        self.assertEqual(len(f['parts']), 2)
        first, second = [p['id'] for p in f['parts']]
        req = {'finding': f['id'], 'parts': [first]}
        plan = self.r.preview(report['id'], req)
        self.r.decide(report['id'], dict(req, decision='accept', revisions=plan['revisions']))
        saved = self.r.load(report['id'])['findings'][0]
        self.assertEqual(saved['decision'], 'Применено частично')
        self.r.decide(report['id'], {'finding': f['id'], 'parts': [second], 'decision': 'reject'})
        self.assertIn('Справка для преподавателя.', self.theory.document('1_1')['html'])
        other = self.run_check(lecture='2_1')
        other['findings'][0]['dependent'] = True
        self.r.write(other)
        f = other['findings'][0]
        with self.assertRaisesRegex(ValueError, 'вместе'):
            self.r.preview(other['id'], {'finding': f['id'], 'parts': [f['parts'][0]['id']]})
        req = {'finding': f['id'], 'parts': [p['id'] for p in f['parts']]}
        plan = self.r.preview(other['id'], req)
        self.r.decide(other['id'], dict(req, decision='accept', revisions=plan['revisions']))
        self.assertIn('Справка для студентов.', self.theory.document('2_1')['html'])


if __name__ == '__main__':
    unittest.main()

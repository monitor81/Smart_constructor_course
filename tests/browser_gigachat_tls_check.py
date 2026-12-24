"""Explicit live model-list checks through the existing settings UI. No generation."""
import argparse
import json
from playwright.sync_api import sync_playwright


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--live', action='store_true', required=True)
    parser.parse_args()
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(
            executable_path=r'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe',
            headless=True)
        page = browser.new_page()
        page.goto('http://127.0.0.1:8787/settings/models')
        direct = page.locator('#model-rows tr').filter(has_text='GigaChat-2-Pro')
        direct.locator('summary').click()
        direct.locator('[data-edit]').click()
        assert page.locator('#model-key').input_value() == ''
        with page.expect_response(lambda r: r.url.endswith('/api/models/save'), timeout=60000) as response:
            page.locator('#model-save').click()
        assert response.value.ok
        models = response.value.json()['models']
        direct_result = next(m for m in models if m['model'] == 'GigaChat-2-Pro'
                             and m['base'] == 'https://api.giga.chat/v1')
        cloud = page.locator('#model-rows tr').filter(has_text='foundation-models.api.cloud.ru')
        cloud.locator('summary').click()
        with page.expect_response(lambda r: r.url.endswith('/api/models/recheck'), timeout=60000) as response:
            cloud.locator('[data-recheck]').click()
        assert response.value.ok
        cloud_result = next(m for m in response.value.json()['models']
                            if m['base'] == 'https://foundation-models.api.cloud.ru/v1')
        print(json.dumps({name: {k: item[k] for k in ('status', 'detail', 'key_configured')}
                          for name, item in (('direct', direct_result), ('cloud', cloud_result))},
                         ensure_ascii=True, indent=2))
        browser.close()


if __name__ == '__main__':
    main()

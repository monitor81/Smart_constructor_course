"""Audit course links against the local policy without making network requests."""
from pathlib import Path
import json
import sys
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from services.research_sources import Policy, Rejected, links_in


def main():
    folder = ROOT / 'docs' / 'researcher'
    if not (folder / 'SKILL.md').is_file():
        folder = ROOT / 'skills' / 'researcher'
    policy = Policy(folder / 'sources.yaml')
    urls = links_in((ROOT / 'docs' / 'Карта_курса.md').read_text(encoding='utf-8-sig'))
    counts = {'allowed': 0, 'denied': 0, 'unknown': 0}
    named = {host: dict.fromkeys(counts, 0) for host in ('education.yandex.ru', 'developers.sber.ru')}
    for url in urls:
        host = urlsplit(url).hostname
        try:
            policy.admission(url)
            status = 'allowed'
        except Rejected as exc:
            status = 'denied' if 'Исключён' in str(exc) else 'unknown'
        counts[status] += 1
        if host in named:
            named[host][status] += 1
    print(json.dumps({'policy_sha256': policy.hash, 'policy_version': policy.version,
                      'unique_links': len(urls), 'counts': counts, 'requested_hosts': named},
                     ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()

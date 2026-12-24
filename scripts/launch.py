"""Start the local server and reuse an existing Studio instance."""
from pathlib import Path
import json
import socket
import subprocess
import sys
import time
import urllib.request
import webbrowser

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from services.runtime import project_id, source_version

URL = 'http://127.0.0.1:8787'


def health_info():
    try:
        with urllib.request.urlopen(URL + '/api/health', timeout=1) as response:
            data = json.load(response)
            return data if data.get('app') in ('ПараВайб', 'AI Lecture Studio') else None
    except (OSError, ValueError):
        return None


def stop_stale_server(info):
    if info.get('project') != project_id(ROOT) or not info.get('shutdown_token'):
        print('На порту работает другая или устаревшая студия. Закройте её окно сервера и повторите запуск.')
        return False
    request = urllib.request.Request(URL + '/api/shutdown',
        data=json.dumps({'token': info['shutdown_token']}).encode('utf-8'),
        headers={'Content-Type': 'application/json', 'X-Studio-Request': '1'}, method='POST')
    try:
        with urllib.request.urlopen(request, timeout=3) as response:
            if not json.load(response).get('ok'):
                return False
    except (OSError, ValueError):
        print('Не удалось остановить старую студию. Проверьте, завершена ли генерация.')
        return False
    for _ in range(50):
        if health_info() is None:
            return True
        time.sleep(.1)
    print('Старая студия не остановилась. Закройте её окно сервера и повторите запуск.')
    return False


def main():
    existing = health_info()
    if existing:
        if existing.get('project') == project_id(ROOT) and existing.get('source') == source_version(ROOT):
            webbrowser.open(URL)
            return 0
        if not stop_stale_server(existing):
            return 1
    with socket.socket() as sock:
        try:
            sock.bind(('127.0.0.1', 8787))
        except OSError:
            print('Порт 8787 занят другим приложением. Освободите порт и повторите запуск.')
            return 1
    process = subprocess.Popen([sys.executable, str(ROOT / 'app.py')], cwd=ROOT)
    for _ in range(60):
        if health_info():
            webbrowser.open(URL)
            break
        if process.poll() is not None:
            return process.returncode or 1
        time.sleep(.2)
    else:
        print('Сервер не ответил. Проверьте вывод приложения.')
        process.terminate()
        return 1
    try:
        return process.wait()
    except KeyboardInterrupt:
        process.terminate()
        return 0


if __name__ == '__main__':
    raise SystemExit(main())

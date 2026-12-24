"""Stop this project's local Studio server when it is idle."""
from launch import ROOT, health_info, stop_stale_server
from services.runtime import project_id


def main():
    info = health_info()
    if not info:
        print('Студия не запущена.')
        return 0
    if info.get('project') != project_id(ROOT):
        print('На порту работает другое приложение или устаревшая студия.')
        return 1
    if not stop_stale_server(info):
        return 1
    print('Студия остановлена.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

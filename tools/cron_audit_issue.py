#!/usr/bin/env python3
"""Крон-аудит: issue при high (AI-12, слой 3 — оркестратор).

Что делает: после прогона зонта runner-hub читает итоги джоб ворот прогона
через GitHub REST API и сверяет с открытыми карточками крон-аудита в хабе
раннера. Красная джоба ворот (conclusion=failure) — находка high: main
обязан быть зелёным всегда. Для каждого красного репозитория скрипт
открывает issue с меткой cron-audit и ссылкой на прогон либо дописывает
комментарий в уже открытую карточку того же репозитория (дедупликация по
заголовку — новый красный прогон не плодит карточки). Зелёный прогон
закрывает открытые карточки крон-аудита автоматически с комментарием
со ссылкой на прогон. Отменённые джобы (cancel-in-progress зонта) не
считаются находкой. Для чего нужен: идея AI-12 (реестр 5 эталонного
мастер-плана студии, слой 3 — оркестратор, T-0011-038) — ежедневный
cron-аудит с issue при high: расписание зонта (09:00 МСК) уже было,
этот скрипт добавляет автоматизацию issue. Токен читается из переменной
окружения GITHUB_TOKEN и существует только в заголовке запроса, никогда
в коде или логах. Вывод консоли — ASCII: раннер NBK-HOME работает на
Windows PowerShell 5.1 (RUNNER_PROTOCOL 1.2.1, инцидент прогона 19).

Version: 1.0.0
Updated: 2026-12-15
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
import urllib.error
import urllib.request

LABEL = 'cron-audit'

# Джобы ворот зонта: префикс имени джобы (до « — ») -> репозиторий студии.
# Неизвестные префиксы (например, сама джоба cron-audit-issue) игнорируются.
GATE_JOBS = {
    'z-ai-platform': 'SvZAVCoding/z-ai-platform',
    'z-ai-studio': 'SvZAVCoding/z-ai-studio',
    'z-ai-pilot-s-0001': 'SvZAVCoding/z-ai-pilot-s-0001',
    'UI-TEAMs': 'SvZAVCoding/UI-TEAMs',
    'GWAR': 'SvZAVCoding/GWAR',
}


def api(path: str, method: str, payload: dict | None, token: str, base: str) -> tuple[int, object]:
    """Выполняет запрос к GitHub REST API.

    Args:
        path: Путь API, например /repos/{repo}/issues.
        method: HTTP-метод (GET/POST/PATCH).
        payload: Тело запроса или None.
        token: Токен из GITHUB_TOKEN; только в заголовке.
        base: Корень API, например https://api.github.com.

    Returns:
        Кортеж (HTTP-статус, разобранный JSON или None).
    """
    data = json.dumps(payload).encode('utf-8') if payload is not None else None
    req = urllib.request.Request(base.rstrip('/') + path, data=data, method=method,
                                 headers={'Authorization': 'Bearer ' + token,
                                          'Accept': 'application/vnd.github+json',
                                          'User-Agent': 'zai-runner-hub',
                                          'X-GitHub-Api-Version': '2022-11-28'})
    if data is not None:
        req.add_header('Content-Type', 'application/json')
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            body = resp.read()
            return resp.status, (json.loads(body) if body else None)
    except urllib.error.HTTPError as err:
        body = err.read()
        try:
            return err.code, json.loads(body)
        except Exception:
            return err.code, None


def repo_of(job_name: str) -> str | None:
    """Возвращает репозиторий студии по имени джобы ворот зонта.

    Args:
        job_name: Имя джобы из API (до « — » — префикс репозитория).

    Returns:
        Полное имя репозитория или None, если джоба не ворота.
    """
    prefix = job_name.split(' \u2014 ')[0].strip()
    return GATE_JOBS.get(prefix)


def classify(jobs: list[dict]) -> tuple[dict[str, list[str]], list[str]]:
    """Разбирает джобы прогона на красные репозитории и проигнорированные.

    Args:
        jobs: Список джоб из API: {name, conclusion, steps:[{name, conclusion}]}.

    Returns:
        Кортеж (красные: {репозиторий: [красные шаги]}, проигнорированные: [имена]).
        Отменённые джобы не находка: cancel-in-progress зонта отменяет старые
        прогоны при новом пуше.
    """
    failed: dict[str, list[str]] = {}
    ignored: list[str] = []
    for job in jobs:
        repo = repo_of(str(job.get('name') or ''))
        if repo is None:
            continue
        conclusion = job.get('conclusion')
        if conclusion == 'failure':
            steps = [str(s.get('name') or '?') for s in (job.get('steps') or [])
                     if s.get('conclusion') == 'failure']
            failed.setdefault(repo, [])
            failed[repo] += steps or ['(шаг не определён)']
        elif conclusion != 'success':
            ignored.append(f"{job.get('name')}={conclusion}")
    return failed, ignored


def issue_title(repo: str) -> str:
    """Заголовок карточки крон-аудита — ключ дедупликации.

    Args:
        repo: Полное имя репозитория студия, например SvZAVCoding/GWAR.

    Returns:
        Заголовок issue: «Крон-аудит [high]: {repo} — ворота красные».
    """
    return f'Крон-аудит [high]: {repo} — ворота красные'


def issue_body(repo: str, steps: list[str], run: dict) -> str:
    """Тело карточки крон-аудита: прогон, репозиторий, красные шаги.

    Args:
        repo: Полное имя репозитория студии.
        steps: Имена красных шагов джобы.
        run: Сводка прогона: html_url, run_number, event, created_at.

    Returns:
        Многострочный текст issue на русском.
    """
    lines = ['Прогон ворота красный — крон-аудит (AI-12, слой 3, T-0011-038).', '']
    lines.append(f"- Прогон: {run.get('html_url', '—')} "
                 f"(№{run.get('run_number', '—')}, {run.get('event', '—')}, "
                 f"{run.get('created_at', '—')})")
    lines.append(f'- Репозиторий: {repo}')
    lines.append('- Красные шаги:')
    lines.extend(f'  - {s}' for s in steps)
    lines.append('')
    lines.append('Правило: main всегда зелёный — красная джоба ворот = находка high. '
                 'Карточка ведётся автоматически: новый красный прогон дописывается '
                 'комментарием, зелёный прогон закрывает карточку.')
    return '\n'.join(lines)


def close_body(run: dict) -> str:
    """Комментарий закрытия карточки при зелёном прогоне.

    Args:
        run: Сводка прогона: html_url, run_number, event, created_at.

    Returns:
        Текст комментария на русском.
    """
    return (f"Зелёный прогон №{run.get('run_number', '—')} ({run.get('html_url', '—')}) — "
            f"все ворота зонта зелёные, карточка крон-аудита закрывается автоматически (AI-12).")


def fetch_run_jobs(run_id: int, repo: str, token: str, base: str) -> tuple[dict, list[dict]]:
    """Забирает сводку прогона и его джобы из API.

    Args:
        run_id: Номер прогона зонта (github.run_id).
        repo: Хаб-репозиторий, где живёт зонт.
        token: Токен из GITHUB_TOKEN.
        base: Корень API.

    Returns:
        Кортеж (сводка прогона, список джоб).
    """
    _, run = api(f'/repos/{repo}/actions/runs/{run_id}', 'GET', None, token, base)
    _, jobs_page = api(f'/repos/{repo}/actions/runs/{run_id}/jobs?per_page=100',
                       'GET', None, token, base)
    return (run if isinstance(run, dict) else {}), (jobs_page or {}).get('jobs') or []


def ensure_label(repo: str, token: str, base: str) -> None:
    """Создаёт метку cron-audit, если её ещё нет (422 — уже есть).

    Args:
        repo: Хаб-репозиторий карточек.
        token: Токен из GITHUB_TOKEN.
        base: Корень API.

    Returns:
        None. Метка создаётся или уже существует (422); при иной ошибке — WARN.
    """
    status, _ = api(f'/repos/{repo}/labels', 'POST',
                    {'name': LABEL, 'color': 'd73a4a',
                     'description': 'Крон-аудит: красная джоба ворот (high, AI-12)'},
                    token, base)
    if status not in (201, 422):
        print(f'WARN: label {LABEL} not ensured (HTTP {status})')


def open_issues(repo: str, token: str, base: str) -> list[dict]:
    """Список открытых карточек крон-аудита (без pull request).

    Args:
        repo: Хаб-репозиторий карточек.
        token: Токен из GITHUB_TOKEN.
        base: Корень API.

    Returns:
        Список issue-объектов с меткой cron-audit.
    """
    _, data = api(f'/repos/{repo}/issues?state=open&labels={LABEL}&per_page=100',
                  'GET', None, token, base)
    return [i for i in (data or []) if isinstance(i, dict) and 'pull_request' not in i]


def run_audit(repo: str, run: dict, jobs: list[dict], token: str, base: str, dry_run: bool = False) -> int:
    """Исполняет цикл крон-аудита: создать/дописать карточки или закрыть.

    Args:
        repo: Хаб-репозиторий карточек (z-ai-runner).
        run: Сводка прогона: html_url, run_number, event, created_at.
        jobs: Джобы прогона из API.
        token: Токен из GITHUB_TOKEN.
        base: Корень API.
        dry_run: True — только напечатать действия, без записи.

    Returns:
        0 — цикл исполнен (карточки созданы/дописаны/закрыты или тишина).
    """
    failed, ignored = classify(jobs)
    for name in ignored:
        print(f'skip: {name} (not a finding)')
    if failed:
        ensure_label(repo, token, base)
        existing = {i['title']: i for i in open_issues(repo, token, base)}
        for crepo, steps in sorted(failed.items()):
            title = issue_title(crepo)
            body = issue_body(crepo, steps, run)
            if title in existing:
                number = existing[title]['number']
                print(f'comment: issue #{number} for {crepo}')
                if not dry_run:
                    status, _ = api(f'/repos/{repo}/issues/{number}/comments', 'POST',
                                    {'body': body}, token, base)
                    if status != 201:
                        print(f'WARN: comment to #{number} HTTP {status}')
            else:
                if dry_run:
                    print(f'create: issue for {crepo}')
                else:
                    status, created = api(f'/repos/{repo}/issues', 'POST',
                                          {'title': title, 'body': body, 'labels': [LABEL]},
                                          token, base)
                    if status == 201:
                        print(f'created: issue #{created["number"]} for {crepo}')
                    else:
                        print(f'WARN: issue for {crepo} HTTP {status}')
        return 0
    cards = open_issues(repo, token, base)
    if not cards:
        print('OK: all gates green, no open cron-audit cards')
        return 0
    for card in cards:
        number = card['number']
        print(f'close: issue #{number}')
        if not dry_run:
            api(f'/repos/{repo}/issues/{number}/comments', 'POST',
                {'body': close_body(run)}, token, base)
            status, _ = api(f'/repos/{repo}/issues/{number}', 'PATCH',
                            {'state': 'closed', 'state_reason': 'completed'}, token, base)
            if status != 200:
                print(f'WARN: close #{number} HTTP {status}')
    return 0


def selftest() -> int:
    """Самотест: классификация джоб, дедупликация, тексты карточек — без сети.

    Args:
        Нет аргументов: самотест работает на фикстурах без сети.

    Returns:
        0 — все проверки пройдены; 1 — есть провал.
    """
    checks: list[tuple[str, bool]] = []

    jobs = [
        {'name': 'z-ai-platform \u2014 validate_repo all', 'conclusion': 'success', 'steps': []},
        {'name': 'GWAR \u2014 fmt, clippy, test (cargo на NBK-HOME)', 'conclusion': 'failure',
         'steps': [{'name': 'Format check', 'conclusion': 'success'},
                   {'name': 'Clippy (pedantic, warnings = errors)', 'conclusion': 'failure'}]},
        {'name': 'UI-TEAMs \u2014 pytest с покрытием 100 % tools', 'conclusion': 'cancelled', 'steps': []},
        {'name': 'Крон-аудит: issue при high (AI-12, слой 3)', 'conclusion': 'failure', 'steps': []},
    ]
    failed, ignored = classify(jobs)
    checks.append(('classify: red gate is a finding', list(failed) == ['SvZAVCoding/GWAR']))
    checks.append(('classify: failed steps listed',
                   failed.get('SvZAVCoding/GWAR') == ['Clippy (pedantic, warnings = errors)']))
    checks.append(('classify: cancelled is not a finding', not any('UI-TEAMs' in r for r in failed)))
    checks.append(('classify: cancelled reported as skipped', any('UI-TEAMs' in i for i in ignored)))
    checks.append(('classify: own job ignored', 'SvZAVCoding/z-ai-runner' not in failed))

    title = issue_title('SvZAVCoding/GWAR')
    checks.append(('title: dedup key includes repo', 'SvZAVCoding/GWAR' in title and 'high' in title))
    body = issue_body('SvZAVCoding/GWAR', ['Clippy'], {'html_url': 'https://example/run/1',
                                                       'run_number': 40, 'event': 'schedule',
                                                       'created_at': '2026-12-15T06:00:00Z'})
    checks.append(('body: run link present', 'https://example/run/1' in body and '40' in body))
    checks.append(('body: red step present', 'Clippy' in body))
    checks.append(('close: run link present', 'https://example/run/1' in close_body(
        {'html_url': 'https://example/run/1', 'run_number': 40})))

    existing = {'Крон-аудит [high]: SvZAVCoding/GWAR \u2014 ворота красные': {'number': 7}}
    checks.append(('dedup: same title hits existing card',
                   issue_title('SvZAVCoding/GWAR') in existing))
    checks.append(('dedup: other repo misses existing card',
                   issue_title('SvZAVCoding/UI-TEAMs') not in existing))

    width = max(len(name) for name, _ in checks)
    passed = True
    for name, ok in checks:
        print(f'{"PASS" if ok else "FAIL"}  {name:<{width}}')
        passed = passed and ok
    print('SELFTEST:', 'PASS' if passed else 'FAIL')
    return 0 if passed else 1


def main() -> int:
    """Точка входа: разбирает аргументы, запускает самотест или цикл аудита.

    Args:
        Нет аргументов: параметры читаются из sys.argv (--run-id, --repo,
        --jobs-file, --dry-run, --selftest).

    Returns:
        0 — цикл исполнен; 1 — нет токена/нет прогона/провал самотеста.
    """
    parser = argparse.ArgumentParser(description='Крон-аудит: issue при high (AI-12)')
    parser.add_argument('--run-id', type=int, default=None, help='прогон зонта (github.run_id)')
    parser.add_argument('--repo', default=None, help='хаб-репозиторий карточек (по умолчанию GITHUB_REPOSITORY)')
    parser.add_argument('--jobs-file', default=None, help='файл-фигура {run, jobs} вместо API (живой тест)')
    parser.add_argument('--dry-run', action='store_true', help='только напечатать действия, без записи')
    parser.add_argument('--selftest', action='store_true', help='самотест без сети')
    args = parser.parse_args()

    if args.selftest:
        return selftest()

    token = os.environ.get('GITHUB_TOKEN', '')
    if not token:
        print('ERROR: GITHUB_TOKEN is not set')
        return 1
    repo = args.repo or os.environ.get('GITHUB_REPOSITORY') or 'SvZAVCoding/z-ai-runner'
    base = os.environ.get('GITHUB_API_URL') or 'https://api.github.com'

    if args.jobs_file:
        with open(args.jobs_file, encoding='utf-8') as fh:
            fixture = json.load(fh)
        run, jobs = fixture.get('run') or {}, fixture.get('jobs') or []
    elif args.run_id:
        run, jobs = fetch_run_jobs(args.run_id, repo, token, base)
        if not run:
            print(f'ERROR: run {args.run_id} not found in {repo}')
            return 1
    else:
        print('ERROR: --run-id or --jobs-file is required (or --selftest)')
        return 1

    try:
        return run_audit(repo, run, jobs, token, base, dry_run=args.dry_run)
    except Exception as err:  # крон-аудит не должен ронять прогон: шаг мягкий (RUNNER_PROTOCOL 5)
        print(f'WARN: audit cycle failed: {err}')
        return 0


if __name__ == '__main__':
    sys.exit(main())

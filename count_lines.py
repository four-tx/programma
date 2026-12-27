"""Подсчёт логических строк собственного кода по правилам задания.

Не учитываются: пустые строки, строки комментариев, строки только с управляющими символами
({ } ( ) [ ] ; , и закрывающие теги), миграции, библиотека Chart.js и сторонний код.
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).parent
SKIP_PARTS = {'migrations', '.venv', 'staticfiles', '__pycache__', 'media'}
CONTROL_ONLY = re.compile(r'^[\s{}()\[\];,]*$')
CLOSING_TAG = re.compile(r'^\s*</[\w-]+>\s*$')


def logical(path):
    count, in_doc, in_comment = 0, False, False
    for raw in path.read_text(encoding='utf-8').splitlines():
        line = raw.strip()
        if not line or CONTROL_ONLY.match(line):
            continue
        if path.suffix == '.py':
            if in_doc:
                in_doc = not line.endswith('"""') or line == '"""' and False
                if line.endswith('"""'):
                    in_doc = False
                continue
            if line.startswith('#'):
                continue
            if line.startswith('"""') or line.startswith("r'''"):
                if not (len(line) > 3 and line.endswith('"""')):
                    in_doc = True
                continue
        elif path.suffix in ('.js', '.css'):
            if in_comment:
                in_comment = '*/' not in line
                continue
            if line.startswith('/*'):
                in_comment = '*/' not in line
                continue
            if line.startswith('//'):
                continue
        elif path.suffix == '.html':
            if CLOSING_TAG.match(line):
                continue
        count += 1
    return count


def main():
    groups = {'Python (без тестов и миграций)': 0, 'Python (тесты)': 0, 'HTML-шаблоны': 0, 'CSS': 0, 'JavaScript': 0}
    for path in sorted(ROOT.rglob('*')):
        if not path.is_file() or SKIP_PARTS & set(path.parts) or path.name in ('chart.umd.js', 'count_lines.py'):
            continue
        n = None
        if path.suffix == '.py' and 'manage.py' != path.name:
            n = logical(path)
            groups['Python (тесты)' if path.name == 'tests.py' else 'Python (без тестов и миграций)'] += n
        elif path.suffix in ('.html', '.css', '.js'):
            n = logical(path)
            groups[{'.html': 'HTML-шаблоны', '.css': 'CSS', '.js': 'JavaScript'}[path.suffix]] += n
        if n is not None and '-v' in sys.argv:
            print(f'{n:5d}  {path.relative_to(ROOT)}')
    for name, value in groups.items():
        print(f'{name}: {value}')
    own = sum(v for k, v in groups.items() if 'тесты' not in k)
    print(f'Итого без тестов: {own}; с тестами: {own + groups["Python (тесты)"]}')


main()

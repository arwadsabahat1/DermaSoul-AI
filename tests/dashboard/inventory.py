"""Read-only test inventory. Browser input selects IDs, never commands or paths."""
import ast
import hashlib
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[2]
UNIT_FOLDERS = {
    'dashboard': 'tests/backend', 'backend': 'tests/backend',
    'b3': 'training/kaggle/disease_candidate', 'b1': 'training/kaggle/skin_type_research',
}
CHECKS = [
    ('dashboard', 'Dashboard security checks'), ('frontend', 'Frontend logic'),
    ('backend', 'Backend and database rules'), ('build', 'Production frontend build'),
    ('browser', 'Browser workflows'), ('b3', 'B3 research checks'), ('b1', 'B1 research checks'),
    ('load', 'Synthetic load smoke test'), ('python-audit', 'Python dependency security'),
    ('npm-audit', 'Frontend dependency security'),
]


def item(group, kind, name, path='', target='', line=1):
    identifier = hashlib.sha256(f'{group}|{kind}|{path}|{target}'.encode()).hexdigest()[:24]
    return {'id': identifier, 'group': group, 'kind': kind, 'name': name,
            'path': path, 'target': target, 'line': line}


def test_catalog(root=ROOT):
    root = Path(root)
    entries = [item(group, 'suite', name) for group, name in CHECKS]
    for group, relative in UNIT_FOLDERS.items():
        folder = root/relative
        files = sorted(folder.glob('test_test_dashboard.py' if group == 'dashboard' else 'test_*.py'))
        for source in files:
            if source.is_symlink() or not source.resolve().is_relative_to(root.resolve()):
                continue
            path = source.relative_to(root).as_posix()
            tree = ast.parse(source.read_text(encoding='utf-8-sig'), filename=path)
            cases = []
            for node in tree.body:
                if not isinstance(node, ast.ClassDef):
                    continue
                for method in node.body:
                    if isinstance(method, (ast.FunctionDef, ast.AsyncFunctionDef)) and method.name.startswith('test_'):
                        target = node.name+'.'+method.name
                        cases.append(item(group, 'case', target, path, target, method.lineno))
            if cases:
                entries.append(item(group, 'file', source.name, path))
                entries.extend(cases)
    for source in sorted((root/'tests/frontend').glob('test_*.mjs')):
        if source.is_symlink() or not source.resolve().is_relative_to(root.resolve()):
            continue
        entries.append(item('frontend', 'file', source.name, source.relative_to(root).as_posix()))
    # Current specs declare named top-level tests with literal titles. Parsing text
    # avoids importing tests, starting browsers or running application code.
    call = re.compile(r'''(?m)^[ \t]*test(?:\.(?:only|skip|fixme))?\(\s*("(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*')''')
    for source in sorted((root/'tests/e2e').glob('*.spec.ts')):
        if source.is_symlink() or not source.resolve().is_relative_to(root.resolve()):
            continue
        path = source.relative_to(root).as_posix()
        entries.append(item('browser', 'file', source.name, path))
        text = source.read_text(encoding='utf-8-sig')
        for match in call.finditer(text):
            title = ast.literal_eval(match.group(1))
            line = text.count('\n', 0, match.start())+1
            entries.append(item('browser', 'case', title, path, title, line))
    return {'groups': [{'id': group, 'name': name} for group, name in CHECKS], 'items': entries,
            'case_count': sum(entry['kind'] == 'case' for entry in entries),
            'note': 'Python cases are declared unittest methods; browser cases are named literal declarations. '
                    'File runs also include inherited tests. Frontend assertion scripts run as whole files. '
                    'Browser selections include a production-build prerequisite. No tests run during listing.'}


def selected_test(identifier, root=ROOT):
    if not isinstance(identifier, str) or not re.fullmatch(r'[0-9a-f]{24}', identifier):
        raise ValueError('Choose a test from the dashboard catalog')
    for entry in test_catalog(root)['items']:
        if entry['id'] == identifier:
            return entry
    raise ValueError('That test is no longer available. Refresh the test list.')

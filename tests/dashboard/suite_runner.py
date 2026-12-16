"""Fixed test entry points with explicit local isolation; never accepts shell code."""
import argparse
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest
from urllib.parse import urlsplit
try:
    from .inventory import selected_test
except ImportError:
    from inventory import selected_test

ROOT = Path(__file__).resolve().parents[2]
GROUPS = {
    'backend': ROOT / 'tests/backend',
    'dashboard': ROOT / 'tests/backend',
    'b3': ROOT / 'training/kaggle/disease_candidate',
    'b1': ROOT / 'training/kaggle/skin_type_research',
}
BLOCKED = 78
STOPPED = 130


def local_postgres():
    from dotenv import dotenv_values
    source = ROOT / 'backend/.env.migrations.local'
    if not source.is_file():
        raise RuntimeError('Private local migration configuration is missing. PostgreSQL checks cannot run.')
    database = dotenv_values(source).get('DATABASE_URL', '')
    parsed = urlsplit(database)
    if parsed.scheme not in {'postgresql', 'postgresql+psycopg2'} or parsed.hostname not in {'localhost', '127.0.0.1', '::1'}:
        raise RuntimeError('Tests require explicitly local PostgreSQL. Remote database targets are refused.')
    return database


def configure(run_dir, postgres=False):
    os.environ.update(
        ENVIRONMENT='test', SERVICE_ROLE='api', DATABASE_URL='sqlite:///:memory:',
        JWT_SECRET_KEY='dashboard-isolated-test-only-0000000000000000',
        SMTP_ENABLED='false', REVIEW_EMAIL_WORKER_ENABLED='false', NLP_ENTITY_WARMUP_ON_START='false',
        NLP_HF_HUB_OFFLINE='true', HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1',
        HF_CACHE_DIR=str(run_dir / 'unused-model-cache'),
    )
    os.environ.pop('DERMASOUL_TEST_POSTGRES', None)
    if postgres:
        os.environ['DERMASOUL_TEST_POSTGRES'] = local_postgres()
    sys.path[:0] = [str(ROOT/'backend'), str(ROOT/'tests/backend'), str(ROOT/'tests')]


def unit_group(group, run_dir, selection=None):
    configure(run_dir, postgres=group == 'backend')
    folder = GROUPS[group]
    sys.path.insert(0, str(folder))
    pattern = 'test_test_dashboard.py' if group == 'dashboard' else 'test_*.py'
    loader = unittest.TestLoader()
    runtime_before = {name for name in sys.modules if name == 'torch' or name.startswith('torch.')}
    if selection and selection['kind'] == 'case':
        source = ROOT/selection['path']
        suite = loader.loadTestsFromName(source.stem+'.'+selection['target'])
        if suite.countTestCases() != 1:
            raise RuntimeError('Selected case did not resolve to exactly one test')
    else:
        if selection:
            pattern = Path(selection['path']).name
        suite = loader.discover(str(folder), pattern=pattern)
    runtime_after = {name for name in sys.modules if name == 'torch' or name.startswith('torch.')}
    if runtime_after - runtime_before:
        raise RuntimeError('Unexpected model-runtime import during discovery; model inference is outside this suite.')
    marker = run_dir/'stop.requested'
    planned = suite.countTestCases()

    class StopAwareResult(unittest.TextTestResult):
        def stopTest(self, test):
            super().stopTest(test)
            if marker.exists():
                self.stop()

    if marker.exists():
        suite = unittest.TestSuite()
    result = unittest.TextTestRunner(verbosity=2, resultclass=StopAwareResult).run(suite)
    stopped = marker.exists()
    summary = {
        'tests': result.testsRun, 'failures': len(result.failures), 'errors': len(result.errors),
        'skipped': len(result.skipped), 'skip_details': [{'test': str(test), 'reason': reason} for test, reason in result.skipped],
        'passed': result.wasSuccessful() and not stopped, 'model_accuracy_measured': False,
        'planned': planned, 'stopped': stopped, 'not_run': max(0, planned-result.testsRun),
    }
    (run_dir / (group+'-summary.json')).write_text(json.dumps(summary, indent=2), encoding='utf-8')
    print(json.dumps(summary), flush=True)
    return STOPPED if stopped and result.wasSuccessful() else 0 if result.wasSuccessful() else 1


def load_smoke(run_dir):
    configure(run_dir, postgres=True)
    # Synthetic processing, bounded local concurrency, separate temporary schemas.
    return subprocess.call([
        sys.executable, '-B', str(ROOT/'tests/load/run_load_test.py'),
        '--users', '10', '--cases-per-user', '2', '--analyses-per-stage', '2',
        '--output', str(run_dir/'load-smoke.json'),
    ], cwd=ROOT/'backend')


def python_audit(run_dir):
    configure(run_dir)
    result = subprocess.call([sys.executable, '-m', 'pip', 'check'])
    if result:
        return result
    if importlib.util.find_spec('pip_audit') is None:
        print('BLOCKED: pip-audit is not installed in the selected backend environment. No packages were installed automatically.')
        return BLOCKED
    requirements = run_dir/'python-audit-input.txt'
    result = subprocess.call([
        sys.executable, '-B', str(ROOT/'tests/security/resolve_runtime.py'),
        '--audit-installed', '--output', str(requirements),
    ])
    if result:
        return result
    return subprocess.call([
        sys.executable, '-m', 'pip_audit', '--no-deps', '--disable-pip', '--strict',
        '-r', str(requirements), '--format', 'json', '--output', str(run_dir/'python-audit.json'),
    ])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('group', choices=[*GROUPS, 'load', 'python-audit'])
    parser.add_argument('--run-dir', type=Path, required=True)
    parser.add_argument('--selection-id', help='An allowlisted test-file or test-case identifier')
    args = parser.parse_args()
    run_dir = args.run_dir.resolve()
    artifact_root = (ROOT/'.tools/test-dashboard/runs').resolve()
    if not run_dir.is_relative_to(artifact_root) or run_dir == artifact_root:
        parser.error('Refusing a run directory outside private dashboard artifacts')
    run_dir.mkdir(parents=True, exist_ok=True)
    try:
        selection = selected_test(args.selection_id) if args.selection_id else None
        if selection and (selection['group'] != args.group or selection['kind'] not in {'case', 'file'}):
            raise RuntimeError('Selected test does not belong to this Python test group')
        if args.group in GROUPS:
            return unit_group(args.group, run_dir, selection)
        if args.group == 'load':
            return load_smoke(run_dir)
        return python_audit(run_dir)
    except (RuntimeError, ValueError) as error:
        print('BLOCKED: '+str(error), flush=True)
        return BLOCKED


if __name__ == '__main__':
    raise SystemExit(main())

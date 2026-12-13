"""A loopback-only test console. Not part of the public DermaSoul web app."""
import argparse
from collections import deque
from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime, timezone
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import socket
import subprocess
import sys
import threading
import time
import webbrowser
from urllib.parse import unquote, urlsplit
try:
    from .inventory import selected_test, test_catalog
except ImportError:
    from inventory import selected_test, test_catalog

ROOT = Path(__file__).resolve().parents[2]
ASSETS = Path(__file__).resolve().parent
ARTIFACTS = ROOT/'.tools/test-dashboard/runs'
EXCLUSIONS = [
    'Model training and diagnostic-accuracy evaluation need their own frozen datasets/GPU jobs; this button does not train or replace models.',
    'The synthetic 10-user load smoke test checks queue/web behaviour, not 100 simultaneous real AI analyses or hosted capacity.',
    'Historical backend/test_*.py and tests/report/run_report_tests.py are not run automatically: some use configured data, real models or old APIs. Their modern regression counterparts are covered where available.',
    'External Google/provider delivery and deployed workflows are not exercised by isolated local tests.',
]


def stamp():
    return datetime.now(timezone.utc).isoformat()


class Redactor:
    def __init__(self, root):
        self.values = set()
        try:
            from dotenv import dotenv_values
            for filename in ('backend/.env', 'backend/.env.migrations.local'):
                for key, value in dotenv_values(root/filename).items():
                    if not value:
                        continue
                    if re.search(r'PASSWORD|SECRET|TOKEN|PRIVATE_KEY|ACCESS_KEY', key) and len(value) >= 6:
                        self.values.add(value)
                    if 'DATABASE_URL' in key:
                        password = unquote(urlsplit(value).password or '')
                        if len(password) >= 4:
                            self.values.add(password)
        except Exception:
            # Fail closed for logs rather than showing unredacted configuration failures.
            raise RuntimeError('Cannot initialize credential filtering; dashboard startup refused') from None

    def __call__(self, value):
        text = re.sub(r'\x1b\[[0-9;]*[A-Za-z]', '', str(value))
        for secret in sorted(self.values, key=len, reverse=True):
            text = text.replace(secret, '[REDACTED]')
        text = re.sub(r'(?i)(postgres(?:ql)?(?:\+[a-z0-9]+)?://[^\s:/]+:)[^@\s]+@', r'\1[REDACTED]@', text)
        text = re.sub(r'(?i)((?:password|secret|access_token|refresh_token|authorization)\s*[:=]\s*)[^\s,}]+', r'\1[REDACTED]', text)
        return text[:12000]


@dataclass
class Stage:
    id: str
    name: str
    description: str
    commands: list
    cwd: Path
    timeout: int = 1800


def node_tools():
    node = shutil.which('node')
    if not node:
        raise RuntimeError('Node.js is missing')
    npm = Path(node).parent/'node_modules/npm/bin/npm-cli.js'
    if not npm.is_file():
        command = shutil.which('npm')
        if command:
            npm = Path(command).resolve()
    if not npm.is_file():
        raise RuntimeError('npm CLI is missing')
    return node, str(npm)


class TestRunner:
    def __init__(self, root=ROOT, artifact_root=ARTIFACTS, plans=None):
        self.root = root
        self.artifact_root = artifact_root
        self.plans = plans
        self.lock = threading.RLock()
        self.stop_requested = threading.Event()
        self.token = secrets.token_urlsafe(32)
        self.redact = Redactor(root)
        self.logs = deque(maxlen=500)
        self.thread = None
        self.state = {'status': 'idle', 'profile': None, 'run_id': None, 'started_at': None,
                      'finished_at': None, 'stages': [], 'exclusions': EXCLUSIONS, 'stop_requested': False}

    def catalog(self):
        return test_catalog(self.root)

    def plan(self, profile, directory, selection=None):
        if self.plans is not None:
            return self.plans(profile, directory)
        if profile == 'selected':
            selected = selected_test(selection, self.root)
            full = self.plan('full', directory)
            base = next(stage for stage in full if stage.id == selected['group'])
            if selected['kind'] == 'suite':
                if selected['group'] == 'browser':
                    return [next(stage for stage in full if stage.id == 'build'), base]
                return [base]
            if selected['group'] in {'backend', 'dashboard', 'b3', 'b1'}:
                command = base.commands[0]+['--selection-id', selected['id']]
                return [Stage(base.id, selected['name'], selected['path'], [command], base.cwd, base.timeout)]
            if selected['group'] == 'frontend':
                node, _ = node_tools()
                return [Stage(base.id, selected['name'], selected['path'], [[node, '--test', selected['path']]], self.root)]
            if selected['group'] == 'browser':
                location = Path(selected['path']).name
                if selected['kind'] == 'case':
                    location += ':'+str(selected['line'])
                browser_command = base.commands[1] if Path(selected['path']).name == 'assistant-shell.spec.ts' else base.commands[0]
                command = [*browser_command, location]
                build = next(stage for stage in full if stage.id == 'build')
                return [build, Stage('browser', selected['name'], selected['path'], [command], base.cwd)]
            raise ValueError('Unsupported test selection')
        node, npm = node_tools()
        frontend = self.root/'frontend'
        helper = self.root/'tests/dashboard/suite_runner.py'
        unit = lambda group: [sys.executable, '-B', str(helper), group, '--run-dir', str(directory)]
        stages = [
            Stage('dashboard', 'Dashboard security checks', 'Local access, CSRF proof, fixed commands and concurrent-run safeguards.', [unit('dashboard')], self.root),
            Stage('frontend', 'Frontend logic', 'Google identity, education and assistant knowledge/context regressions.', [[node, '--test', 'tests/frontend/test_google_identity.mjs', 'tests/frontend/test_p2.mjs', 'tests/frontend/test_assistant_conversation.mjs', 'tests/frontend/test_assistant_knowledge.mjs']], self.root),
        ]
        if profile == 'quick':
            return stages
        stages.extend([
            Stage('backend', 'Backend and database rules', 'Unit, API integration, auth, privacy, concurrency and recovery tests; disposable local schemas.', [unit('backend')], self.root),
            Stage('build', 'Production frontend build', 'TypeScript validation and production asset compilation.', [
                [node, str(frontend/'node_modules/typescript/bin/tsc')],
                [node, str(frontend/'node_modules/vite/bin/vite.js'), 'build'],
            ], frontend),
            Stage('browser', 'Browser workflows', 'App suites use the isolated backend and production preview; assistant UI suites use synthetic APIs.', [
                [node, str(frontend/'node_modules/@playwright/test/cli.js'), 'test',
                 '--reporter=list,'+str(self.root/'tests/dashboard/stop-reporter.cjs')],
                [node, str(frontend/'node_modules/@playwright/test/cli.js'), 'test',
                 '--config', 'playwright.assistant.config.ts',
                 '--reporter=list,'+str(self.root/'tests/dashboard/stop-reporter.cjs')],
            ], frontend),
            Stage('b3', 'B3 research checks', 'Dataset grouping, training-policy and saved-evidence checks. No training or model activation.', [unit('b3')], self.root),
            Stage('b1', 'B1 research checks', 'Skin-type curation, partition and experiment checks; private research inputs may be required.', [unit('b1')], self.root),
            Stage('load', 'Synthetic load smoke test', '10 concurrent synthetic users, two synthetic analyses and isolated PostgreSQL; no real-model load.', [unit('load')], self.root, 600),
            Stage('python-audit', 'Python dependency security', 'Installed dependency consistency and pip-audit advisory scan. Internet is needed for advisories.', [unit('python-audit')], self.root, 900),
            Stage('npm-audit', 'Frontend dependency security', 'npm advisory scan; high/critical findings fail this stage. Internet is required.', [
                [node, npm, 'audit', '--audit-level=high', '--json'],
            ], frontend, 600),
        ])
        return stages

    def snapshot(self):
        with self.lock:
            result = deepcopy(self.state)
            result['logs'] = list(self.logs)
        try:
            import psutil
            result['free_ram_mb'] = round(psutil.virtual_memory().available/1024**2)
        except ImportError:
            result['free_ram_mb'] = None
        return result

    def log(self, message):
        safe = self.redact(message).rstrip()
        with self.lock:
            self.logs.append(safe)
            directory = self.state.get('directory')
        if directory:
            path = Path(directory)/'run.log'
            if not path.exists() or path.stat().st_size < 12*1024*1024:
                with path.open('a', encoding='utf-8') as stream:
                    stream.write(safe+'\n')

    def persist(self):
        with self.lock:
            directory = self.state.get('directory')
            result = deepcopy(self.state)
        if directory:
            path = Path(directory)/'report.json'
            temporary = path.with_suffix('.tmp')
            temporary.write_text(json.dumps(result, indent=2), encoding='utf-8')
            temporary.replace(path)

    def start(self, profile, selection=None):
        if profile not in {'quick', 'full', 'selected'}:
            raise ValueError('Choose quick, full or an allowlisted test')
        if profile == 'selected':
            selected_test(selection, self.root)
        elif selection is not None:
            raise ValueError('A selection is only valid with the selected plan')
        with self.lock:
            if self.state['status'] in {'running', 'stopping'}:
                return False
            run_id = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'-'+secrets.token_hex(4)
            directory = self.artifact_root/run_id
            directory.mkdir(parents=True, exist_ok=False)
            stages = self.plan(profile, directory, selection)
            self.stop_requested.clear()
            self.logs.clear()
            self.state = {
                'status': 'running', 'profile': profile, 'run_id': run_id, 'directory': str(directory),
                'selection': selection,
                'started_at': stamp(), 'finished_at': None, 'stop_requested': False, 'exclusions': EXCLUSIONS,
                'stages': [{'id': stage.id, 'name': stage.name, 'description': stage.description,
                            'status': 'pending', 'seconds': None, 'summary': None} for stage in stages],
            }
            self.thread = threading.Thread(target=self.execute, args=(stages, directory), name='dashboard-test-run', daemon=True)
            self.thread.start()
        return True

    def request_stop(self):
        with self.lock:
            if self.state['status'] not in {'running', 'stopping'}:
                return False
            self.stop_requested.set()
            self.state['stop_requested'] = True
            self.state['status'] = 'stopping'
            directory = self.state.get('directory')
            if directory:
                (Path(directory)/'stop.requested').touch(exist_ok=True)
        self.log('Stop requested: Python checks finish the current test and its cleanup; browser checks receive graceful cancellation. Other tools finish their active command. Remaining work will not start.')
        return True

    def environment(self):
        environment = os.environ.copy()
        for key in ('DERMASOUL_TEST_POSTGRES', 'DERMASOUL_TEST_REAL_MODELS', 'DERMASOUL_BROWSER_BASE_URL', 'NODE_OPTIONS'):
            environment.pop(key, None)
        environment.update(
            ENVIRONMENT='test', SERVICE_ROLE='api', DATABASE_URL='sqlite:///:memory:',
            JWT_SECRET_KEY='dashboard-isolated-test-only-0000000000000000',
            SMTP_ENABLED='false', REVIEW_EMAIL_WORKER_ENABLED='false', NLP_ENTITY_WARMUP_ON_START='false',
            NLP_HF_HUB_OFFLINE='true', HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1', PYTHONUNBUFFERED='1',
            DERMASOUL_TEST_PREVIEW='1', DERMASOUL_TEST_PYTHON=sys.executable,
        )
        if self.state.get('directory'):
            environment['DERMASOUL_DASHBOARD_STOP_FILE'] = str(Path(self.state['directory'])/'stop.requested')
        chrome = Path(os.environ.get('PROGRAMFILES', 'C:/Program Files'))/'Google/Chrome/Application/chrome.exe'
        if chrome.is_file():
            environment['DERMASOUL_TEST_CHROME'] = '1'
        return environment

    def command(self, command, cwd, environment, timeout):
        flags = subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0
        process = subprocess.Popen(command, cwd=cwd, env=environment, shell=False, stdin=subprocess.DEVNULL,
                                   stdout=subprocess.PIPE, stderr=subprocess.STDOUT, creationflags=flags)
        timed_out = threading.Event()
        done = threading.Event()
        try:
            import psutil
            owned_process = psutil.Process(process.pid)
        except ImportError:
            owned_process = None

        def deadline():
            if done.wait(timeout):
                return
            timed_out.set()
            self.log('Suite exceeded its timeout. Only its owned child process tree will be stopped; cleanup could not be confirmed.')
            try:
                if process.poll() is not None:
                    return
                if owned_process is None:
                    process.kill()
                    return
                parent = owned_process
                if not parent.is_running():
                    return
                children = parent.children(recursive=True)
                for child in reversed(children):
                    try: child.terminate()
                    except psutil.NoSuchProcess: pass
                parent.terminate()
                _, alive = psutil.wait_procs(children+[parent], timeout=5)
                for child in alive:
                    try: child.kill()
                    except psutil.NoSuchProcess: pass
            except Exception:
                # Popen retains the exact process handle; this fallback cannot
                # target an unrelated process after a PID is reused.
                if process.poll() is None:
                    process.kill()

        timer = threading.Thread(target=deadline, daemon=True)
        timer.start()
        try:
            while True:
                # Bound each read even if a tool emits one very large JSON line.
                output = process.stdout.readline(12000)
                if not output:
                    break
                self.log(output.decode('utf-8', errors='replace'))
            code = process.wait()
        finally:
            done.set()
            process.stdout.close()
        return (124 if timed_out.is_set() else code)

    def execute(self, stages, directory):
        try:
            environment = self.environment()
            for index, stage in enumerate(stages):
                if self.stop_requested.is_set():
                    break
                self.log('\n=== '+stage.name+' ===')
                started = time.monotonic()
                with self.lock:
                    self.state['stages'][index]['status'] = 'running'
                try:
                    try:
                        import psutil
                        if self.plans is None and psutil.virtual_memory().available < 512*1024**2:
                            raise RuntimeError('Less than 512 MB RAM is available. Close unused apps and rerun; no existing process was stopped.')
                    except ImportError:
                        pass
                    if stage.id == 'browser':
                        for port in (8011, 5175):
                            with socket.socket() as probe:
                                probe.settimeout(.3)
                                if probe.connect_ex(('127.0.0.1', port)) == 0:
                                    raise RuntimeError('Test port '+str(port)+' is already occupied; no existing service was stopped.')
                    code = 0
                    for command in stage.commands:
                        if self.stop_requested.is_set():
                            code = 130
                            break
                        code = self.command(command, stage.cwd, environment, stage.timeout)
                        if code:
                            break
                    status = ('blocked' if code == 78 else 'timed_out' if code == 124 else
                              'stopped' if code == 130 or (stage.id == 'browser' and self.stop_requested.is_set() and code) else
                              'passed' if code == 0 else 'failed')
                    summary_path = directory/(stage.id+'-summary.json')
                    summary = json.loads(summary_path.read_text(encoding='utf-8')) if summary_path.is_file() else None
                    if summary and (summary.get('failures', 0) or summary.get('errors', 0)):
                        status = 'failed'
                    if status == 'passed' and summary and summary.get('skipped'):
                        status = 'passed_with_skips'
                    if code == 124:
                        self.stop_requested.set()
                except (OSError, RuntimeError) as error:
                    self.log(str(error))
                    status, summary = 'blocked', None
                with self.lock:
                    self.state['stages'][index].update(status=status, seconds=round(time.monotonic()-started, 1), summary=summary)
                self.log(stage.name+': '+status.replace('_', ' '))
                self.persist()
            with self.lock:
                for stage in self.state['stages']:
                    if stage['status'] == 'pending':
                        stage['status'] = 'not_run'
                outcomes = {stage['status'] for stage in self.state['stages']}
                self.state['status'] = ('failed' if outcomes & {'failed', 'timed_out'} else
                                        'stopped' if self.stop_requested.is_set() else
                                        'incomplete' if outcomes & {'blocked', 'passed_with_skips', 'not_run'} else 'passed')
                self.state['finished_at'] = stamp()
        except Exception as error:
            self.log('Runner error: '+type(error).__name__+'. Check the local run report.')
            with self.lock:
                self.state['status'] = 'failed'
                self.state['finished_at'] = stamp()
        finally:
            self.persist()


class DashboardServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address, runner):
        if address[0] != '127.0.0.1':
            raise ValueError('Dashboard must bind to IPv4 loopback only')
        self.runner = runner
        super().__init__(address, Handler)


class Handler(BaseHTTPRequestHandler):
    server_version = 'LocalTestDashboard'

    def log_message(self, *_args):
        pass

    def headers_safe(self, code, content_type, length, attachment=None):
        self.send_response(code)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(length))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('X-Frame-Options', 'DENY')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('Content-Security-Policy', "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        self.send_header('Permissions-Policy', 'camera=(), microphone=(), geolocation=()')
        if attachment:
            self.send_header('Content-Disposition', 'attachment; filename="'+attachment+'"')
        self.end_headers()

    def respond(self, code, value, content_type='application/json; charset=utf-8', attachment=None):
        blob = json.dumps(value).encode('utf-8') if not isinstance(value, bytes) else value
        self.headers_safe(code, content_type, len(blob), attachment)
        self.wfile.write(blob)

    def valid_host(self):
        port = self.server.server_address[1]
        hosts = self.headers.get_all('Host') or []
        return (ipaddress.ip_address(self.client_address[0]).is_loopback and len(hosts) == 1 and
                hosts[0] in {'127.0.0.1:'+str(port), 'localhost:'+str(port)})

    def do_GET(self):
        if not self.valid_host():
            return self.respond(403, {'error': 'Local access only'})
        origin = self.headers.get('Origin')
        if origin and origin != 'http://'+self.headers['Host']:
            return self.respond(403, {'error': 'Origin rejected'})
        if self.path == '/api/state':
            return self.respond(200, self.server.runner.snapshot())
        if self.path == '/api/catalog':
            return self.respond(200, self.server.runner.catalog())
        if self.path == '/api/report':
            return self.respond(200, self.server.runner.snapshot(), attachment='dermasoul-test-report.json')
        if self.path == '/health':
            return self.respond(200, {'service': 'dermasoul-local-test-dashboard', 'local_only': True,
                                      'version': 2, 'individual_tests': True})
        files = {'/': ('index.html', 'text/html; charset=utf-8'), '/app.js': ('app.js', 'text/javascript; charset=utf-8'), '/styles.css': ('styles.css', 'text/css; charset=utf-8')}
        if self.path not in files:
            return self.respond(404, {'error': 'Not found'})
        name, mime = files[self.path]
        blob = (ASSETS/name).read_bytes()
        if name == 'index.html':
            blob = blob.replace(b'__DASHBOARD_TOKEN__', self.server.runner.token.encode('ascii'))
        return self.respond(200, blob, mime)

    def do_POST(self):
        if not self.valid_host() or self.headers.get('Origin') != 'http://'+self.headers.get('Host', ''):
            return self.respond(403, {'error': 'Origin rejected'})
        proof = self.headers.get('X-DermaSoul-Test-Token', '').encode('utf-8')
        if not hmac.compare_digest(proof, self.server.runner.token.encode('ascii')):
            return self.respond(403, {'error': 'Request proof rejected'})
        if self.headers.get('Content-Type', '').split(';')[0] != 'application/json' or self.headers.get('Transfer-Encoding'):
            return self.respond(415, {'error': 'JSON request required'})
        try:
            length = int(self.headers.get('Content-Length', '0'))
            if not 0 < length <= 2048:
                return self.respond(413, {'error': 'Invalid request size'})
            self.connection.settimeout(10)
            payload = json.loads(self.rfile.read(length))
            if not isinstance(payload, dict):
                raise ValueError()
            if self.path == '/api/run':
                if set(payload) == {'profile'} and isinstance(payload['profile'], str) and payload['profile'] in {'quick', 'full'}:
                    started = self.server.runner.start(payload['profile'])
                elif set(payload) == {'profile', 'selection'} and payload['profile'] == 'selected':
                    selected_test(payload['selection'])
                    started = self.server.runner.start('selected', payload['selection'])
                else:
                    return self.respond(400, {'error': 'Select a fixed plan or a test from the allowlisted catalog'})
                return self.respond(202 if started else 409, {'started': started})
            if self.path == '/api/stop':
                if payload:
                    raise ValueError()
                return self.respond(200, {'stop_requested': self.server.runner.request_stop()})
            return self.respond(404, {'error': 'Not found'})
        except (ValueError, TypeError, OSError):
            return self.respond(400, {'error': 'Invalid request'})
        except RuntimeError as error:
            return self.respond(503, {'error': self.server.runner.redact(error)})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=8766)
    parser.add_argument('--open', action='store_true')
    args = parser.parse_args()
    if not 1024 <= args.port <= 65535:
        parser.error('Choose an unprivileged local port')
    server = DashboardServer(('127.0.0.1', args.port), TestRunner())
    url = 'http://127.0.0.1:'+str(args.port)
    print('Local test dashboard: '+url, flush=True)
    if args.open:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        runner = server.runner
        runner.request_stop()
        if runner.thread:
            print('Waiting for the current suite to finish cleanup.', flush=True)
            runner.thread.join()
    finally:
        server.server_close()


if __name__ == '__main__':
    main()

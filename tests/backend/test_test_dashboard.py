"""Local execution dashboard boundaries; no app records, provider calls or inference."""
import http.client
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from dashboard.server import DashboardServer, Redactor, Stage, TestRunner, ROOT
from dashboard.inventory import selected_test, test_catalog as inventory_catalog
from dashboard import suite_runner


class FakeRunner:
    token = 'synthetic-dashboard-proof'
    redact = staticmethod(str)

    def __init__(self):
        self.calls = []
        self.running = False

    def snapshot(self):
        return {'status': 'idle', 'stages': [], 'logs': ['<script>synthetic</script>'], 'exclusions': []}

    def catalog(self):
        return inventory_catalog()

    def start(self, profile, selection=None):
        if self.running:
            return False
        self.calls.append((profile, selection) if selection else profile)
        self.running = True
        return True

    def request_stop(self):
        self.calls.append('stop')
        return self.running


class DashboardHTTPTests(unittest.TestCase):
    def setUp(self):
        self.runner = FakeRunner()
        self.server = DashboardServer(('127.0.0.1', 0), self.runner)
        self.port = self.server.server_address[1]
        self.origin = 'http://127.0.0.1:'+str(self.port)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.close)

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=3)

    def request(self, method, path, payload=None, **overrides):
        headers = {'Origin': self.origin, 'X-DermaSoul-Test-Token': self.runner.token, 'Content-Type': 'application/json'}
        headers.update(overrides)
        headers = {key:value for key,value in headers.items() if value is not None}
        connection = http.client.HTTPConnection('127.0.0.1', self.port, timeout=3)
        try:
            connection.request(method, path, body=json.dumps(payload) if payload is not None else None, headers=headers)
            response = connection.getresponse()
            return response.status, dict(response.getheaders()), response.read()
        finally:
            connection.close()

    def test_loopback_binding_is_mandatory(self):
        with self.assertRaises(ValueError):
            DashboardServer(('0.0.0.0', 0), self.runner)

    def test_host_rebinding_is_rejected(self):
        self.assertEqual(self.request('GET', '/', Host='attacker.example')[0], 403)

    def test_cross_origin_and_originless_posts_cannot_start_commands(self):
        for origin in ('https://attacker.example', 'null', None):
            with self.subTest(origin=origin):
                self.assertEqual(self.request('POST', '/api/run', {'profile':'full'}, Origin=origin)[0], 403)
        self.assertEqual(self.runner.calls, [])

    def test_missing_or_invalid_request_proof_is_rejected(self):
        for proof in (None, 'invalid'):
            self.assertEqual(self.request('POST', '/api/run', {'profile':'full'}, **{'X-DermaSoul-Test-Token':proof})[0], 403)
        self.assertEqual(self.runner.calls, [])

    def test_commands_cannot_be_supplied_by_the_browser(self):
        for payload in ({'command':'whoami'}, {'profile':'full','command':'whoami'}, {'profile':'unknown'}, ['full']):
            self.assertEqual(self.request('POST', '/api/run', payload)[0], 400)
        self.assertEqual(self.runner.calls, [])

    def test_only_one_run_can_be_active(self):
        self.assertEqual(self.request('POST', '/api/run', {'profile':'full'})[0], 202)
        self.assertEqual(self.request('POST', '/api/run', {'profile':'full'})[0], 409)
        self.assertEqual(self.runner.calls, ['full'])

    def test_get_requests_never_start_a_suite(self):
        self.assertEqual(self.request('GET', '/api/run')[0], 404)
        self.assertEqual(self.runner.calls, [])

    def test_only_fixed_static_files_are_served(self):
        for path in ('/../backend/.env', '/backend/.env', '/.git/config', '/api/report?path=backend/.env'):
            self.assertEqual(self.request('GET', path)[0], 404)

    def test_html_and_reports_are_not_cacheable_or_frameable(self):
        status, headers, body = self.request('GET', '/')
        self.assertEqual(status, 200)
        self.assertEqual(headers['Cache-Control'], 'no-store')
        self.assertEqual(headers['X-Frame-Options'], 'DENY')
        self.assertIn("frame-ancestors 'none'", headers['Content-Security-Policy'])
        self.assertNotIn('Access-Control-Allow-Origin', headers)
        self.assertNotIn(b'__DASHBOARD_TOKEN__', body)
        self.assertIn(self.runner.token.encode(), body)

    def test_logs_remain_data_not_executable_html(self):
        status, headers, body = self.request('GET', '/api/state')
        self.assertEqual(status, 200)
        self.assertTrue(headers['Content-Type'].startswith('application/json'))
        self.assertEqual(json.loads(body)['logs'], ['<script>synthetic</script>'])

    def test_json_body_is_required_and_bounded(self):
        self.assertEqual(self.request('POST', '/api/run', {'profile':'full'}, **{'Content-Type':'text/plain'})[0], 415)
        self.assertEqual(self.request('POST', '/api/run', {'profile':'x'*3000})[0], 413)
        self.assertEqual(self.runner.calls, [])

    def test_cross_origin_status_reads_are_rejected(self):
        self.assertEqual(self.request('GET', '/api/state', Origin='https://attacker.example')[0], 403)

    def test_catalog_lists_cases_without_running_anything(self):
        status, _, body = self.request('GET', '/api/catalog')
        self.assertEqual(status, 200)
        catalog = json.loads(body)
        self.assertGreater(catalog['case_count'], 400)
        self.assertTrue(any(item['group'] == 'browser' and item['kind'] == 'case' for item in catalog['items']))
        self.assertEqual(self.runner.calls, [])
        self.assertEqual(self.request('GET', '/api/catalog', Origin='https://attacker.example')[0], 403)

    def test_allowlisted_case_selection_is_accepted(self):
        selected = next(item for item in inventory_catalog()['items'] if item['group'] == 'dashboard' and item['kind'] == 'case')
        self.assertEqual(self.request('POST', '/api/run', {'profile': 'selected', 'selection': selected['id']})[0], 202)
        self.assertEqual(self.runner.calls, [('selected', selected['id'])])

    def test_custom_paths_and_commands_cannot_be_used_as_selections(self):
        for selection in ('../backend/.env', 'whoami', 'a'*24, None, {}, ['full']):
            self.assertEqual(self.request('POST', '/api/run', {'profile': 'selected', 'selection': selection})[0], 400)
        self.assertEqual(self.request('POST', '/api/run', {'profile': 'selected', 'selection': 'a'*24, 'command': 'whoami'})[0], 400)
        self.assertEqual(self.runner.calls, [])

    def test_stop_action_requires_the_same_origin_and_proof(self):
        self.assertEqual(self.request('POST', '/api/stop', {}, Origin='https://attacker.example')[0], 403)
        self.assertEqual(self.request('POST', '/api/stop', {}, **{'X-DermaSoul-Test-Token': 'wrong'})[0], 403)
        self.runner.running = True
        status, _, body = self.request('POST', '/api/stop', {})
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(body)['stop_requested'])
        self.assertEqual(self.runner.calls, ['stop'])


class DashboardRunnerTests(unittest.TestCase):
    def test_case_and_file_plans_use_allowlisted_identifiers(self):
        runner = TestRunner()
        catalog = inventory_catalog()
        selected = next(item for item in catalog['items'] if item['group'] == 'dashboard' and item['kind'] == 'case')
        with mock.patch('dashboard.server.node_tools', return_value=('trusted-node', 'trusted-npm')):
            stages = runner.plan('selected', ROOT/'.tools/test-dashboard/runs/synthetic-plan', selected['id'])
        self.assertEqual(len(stages), 1)
        self.assertEqual(stages[0].commands[0][-2:], ['--selection-id', selected['id']])
        with self.assertRaises(ValueError):
            runner.plan('selected', ROOT/'.tools/test-dashboard/runs/synthetic-plan', '../backend/.env')

    def test_single_browser_case_keeps_build_prerequisite_and_line_filter(self):
        selected = next(item for item in inventory_catalog()['items'] if item['group'] == 'browser' and item['kind'] == 'case')
        with mock.patch('dashboard.server.node_tools', return_value=('trusted-node', 'trusted-npm')):
            stages = TestRunner().plan('selected', ROOT/'.tools/test-dashboard/runs/synthetic-plan', selected['id'])
        self.assertEqual([stage.id for stage in stages], ['build', 'browser'])
        self.assertEqual(stages[1].commands[0][-1], Path(selected['path']).name+':'+str(selected['line']))
        self.assertTrue(any('stop-reporter.cjs' in part for part in stages[1].commands[0]))

    def test_inventory_reads_source_without_importing_or_starting_tests(self):
        with mock.patch('subprocess.Popen', side_effect=AssertionError('Must not launch during listing')):
            catalog = inventory_catalog()
        self.assertEqual(len({item['id'] for item in catalog['items']}), len(catalog['items']))
        for item in catalog['items'][::max(1, len(catalog['items'])//6)]:
            self.assertEqual(selected_test(item['id'])['id'], item['id'])
        with self.assertRaises(ValueError):
            selected_test('not-an-allowlisted-selection')

    def test_stop_marker_finishes_current_python_test_cleanup_and_skips_next(self):
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary)
            source = folder/'test_dashboard_cancel_fixture.py'
            cleanup = folder/'cleanup.complete'
            marker = folder/'stop.requested'
            source.write_text(
                'import unittest\nfrom pathlib import Path\n'
                'class CancelFixture(unittest.TestCase):\n'
                '    def test_a_requests_stop(self):\n'
                '        self.addCleanup(lambda: Path('+repr(str(cleanup))+').touch())\n'
                '        Path('+repr(str(marker))+').touch()\n'
                '    def test_b_must_not_run(self):\n'
                '        self.fail("Second case should not run")\n', encoding='utf-8')
            with mock.patch.object(suite_runner, 'configure'), mock.patch.dict(suite_runner.GROUPS, {'dashboard': folder}), mock.patch.object(sys, 'path', list(sys.path)):
                code = suite_runner.unit_group('dashboard', folder, {'kind': 'file', 'path': source.name})
            self.assertEqual(code, 130)
            self.assertTrue(cleanup.is_file())
            summary = json.loads((folder/'dashboard-summary.json').read_text())
            self.assertEqual(summary['tests'], 1)
            self.assertEqual(summary['not_run'], 1)
            self.assertTrue(summary['stopped'])
            self.assertFalse(summary['passed'])

    def test_selected_python_case_does_not_run_other_cases_in_its_file(self):
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary)
            source = folder/'test_dashboard_selection_fixture.py'
            source.write_text('import unittest\nclass SelectionFixture(unittest.TestCase):\n'
                              '    def test_chosen(self): pass\n'
                              '    def test_other(self): self.fail("Unselected case ran")\n', encoding='utf-8')
            selection = {'kind': 'case', 'path': source.name, 'target': 'SelectionFixture.test_chosen'}
            with mock.patch.object(suite_runner, 'configure'), mock.patch.dict(suite_runner.GROUPS, {'dashboard': folder}), mock.patch.object(sys, 'path', list(sys.path)), mock.patch.dict(sys.modules, {'torch': object()}):
                code = suite_runner.unit_group('dashboard', folder, selection)
            self.assertEqual(code, 0)
            self.assertEqual(json.loads((folder/'dashboard-summary.json').read_text())['tests'], 1)

    def test_discovery_still_rejects_a_new_model_runtime_import(self):
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary)
            module = 'torch.dashboard_discovery_probe'
            def discovery(*args, **kwargs):
                sys.modules[module] = object()
                return unittest.TestSuite()
            with mock.patch.object(suite_runner, 'configure'), mock.patch.dict(suite_runner.GROUPS, {'dashboard': folder}), mock.patch.object(sys, 'path', list(sys.path)), mock.patch.dict(sys.modules), mock.patch.object(unittest.TestLoader, 'discover', side_effect=discovery):
                sys.modules.pop(module, None)
                with self.assertRaisesRegex(RuntimeError, 'Unexpected model-runtime import'):
                    suite_runner.unit_group('dashboard', folder)

    def test_known_credentials_are_removed_from_logs(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root/'backend').mkdir()
            (root/'backend/.env').write_text('SMTP_PASSWORD=synthetic-mail-secret\nDATABASE_URL=postgresql://example:synthetic-db-secret@localhost/example\n')
            redactor = Redactor(root)
            clean = redactor('synthetic-mail-secret postgresql://example:synthetic-db-secret@localhost/example')
            self.assertNotIn('synthetic-mail-secret', clean)
            self.assertNotIn('synthetic-db-secret', clean)

    def test_runner_executes_fixed_commands_and_refuses_overlap(self):
        with tempfile.TemporaryDirectory() as temporary:
            def plan(_profile, _directory):
                return [Stage('synthetic', 'Synthetic', 'No application calls', [[sys.executable,'-c','import time; time.sleep(.3); print("synthetic result")']], ROOT, 10)]
            runner = TestRunner(artifact_root=Path(temporary), plans=plan)
            self.assertTrue(runner.start('quick'))
            self.assertFalse(runner.start('quick'))
            runner.thread.join(timeout=10)
            self.assertFalse(runner.thread.is_alive())
            state = runner.snapshot()
            self.assertEqual(state['status'], 'passed')
            self.assertEqual(state['stages'][0]['status'], 'passed')
            self.assertTrue((Path(state['directory'])/'report.json').is_file())
            self.assertTrue(any('synthetic result' in line for line in state['logs']))

    def test_nonzero_exit_is_not_reported_as_a_pass(self):
        with tempfile.TemporaryDirectory() as temporary:
            def plan(_profile, _directory):
                return [Stage('synthetic', 'Synthetic', 'Failure check', [[sys.executable,'-c','raise SystemExit(2)']], ROOT, 10)]
            runner = TestRunner(artifact_root=Path(temporary), plans=plan)
            runner.start('quick'); runner.thread.join(timeout=10)
            self.assertEqual(runner.snapshot()['status'], 'failed')

    def test_stop_finishes_current_command_and_leaves_next_not_run(self):
        with tempfile.TemporaryDirectory() as temporary:
            def plan(_profile, _directory):
                return [Stage('one', 'First', '', [[sys.executable,'-c','import time; time.sleep(.3)']], ROOT, 10),
                        Stage('two', 'Second', '', [[sys.executable,'-c','raise SystemExit(9)']], ROOT, 10)]
            runner = TestRunner(artifact_root=Path(temporary), plans=plan)
            runner.start('quick'); runner.request_stop(); runner.thread.join(timeout=10)
            state = runner.snapshot()
            self.assertEqual(state['status'], 'stopped')
            self.assertEqual(state['stages'][1]['status'], 'not_run')

    def test_timeout_stops_owned_command_without_stopping_an_unrelated_process(self):
        unrelated = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(15)'],
                                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            with tempfile.TemporaryDirectory() as temporary:
                runner = TestRunner(artifact_root=Path(temporary))
                code = runner.command([sys.executable, '-c', 'import time; time.sleep(15)'], ROOT, runner.environment(), .3)
                self.assertEqual(code, 124)
                self.assertIsNone(unrelated.poll())
        finally:
            unrelated.terminate()
            unrelated.wait(timeout=5)


if __name__ == '__main__':
    unittest.main()

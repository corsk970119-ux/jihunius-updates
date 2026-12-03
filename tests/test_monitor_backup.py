"""설비 보드의 예비 조회 서버(사용자 요청 2026-12-03).

주 서버(192.168.0.245)에 연결되지 않을 때만 예비 서버(192.168.0.248)에서 조회하고, 주 서버가 돌아오면 되돌아갑니다.
꺼진 호기 하나 때문에 옮기지는 않습니다. 소재 사용량 조사는 지금처럼 주 서버만 봅니다.
"""
import json
import os
import queue
import threading
import time
import tkinter as tk
import unittest
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs

import test_main_window_placement as placement
from test_host_stability import load_app

ROOT = Path(__file__).resolve().parents[1]
MACHINES = {'192.168.0.248': 1, '192.168.0.249': 2, '192.168.0.245': 4}


class Gate:
    """가짜 NC Gate 한 대: 어느 호기의 주소를 물어도 답합니다(실제와 같음)."""

    def __init__(self, machines=MACHINES):
        self.machines = dict(machines)
        self.requests = []                    # (조회 주소, 물어본 호기 주소)
        self.modes = {}                       # 호기 주소 → 'error'(응답 500) / 'slow'(시간 초과)
        self.alive = False
        self.port = None
        self.server = None
        self.revive()

    @property
    def host(self):
        return '127.0.0.1:{}'.format(self.port)

    def machine_requests(self):
        return [ip for endpoint, ip in list(self.requests) if endpoint == '/monitoring_ajax_this_machine.php']

    def revive(self):
        gate = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = 'HTTP/1.1'

            def log_message(self, *args):
                pass

            def do_POST(self):
                fields = parse_qs(self.rfile.read(int(self.headers.get('Content-Length', 0))).decode())
                if not gate.alive:            # 꺼진 서버: 열려 있던 연결도 답 없이 끊깁니다
                    self.close_connection = True
                    return
                ip = fields.get('ncgateIP', [''])[0]
                gate.requests.append((self.path, ip))
                if self.path == '/monitoring_ajax_setting.php':
                    body = {'ip': list(gate.machines), 'alarm_sec': '5', 'position_x': [], 'position_y': []}
                elif gate.modes.get(ip) == 'error':
                    self.send_error(500)
                    return
                else:
                    if gate.modes.get(ip) == 'slow':
                        time.sleep(1.0)
                    body = {'message': 'success', 'machine_name': 'machine{}'.format(gate.machines[ip]), 'state': 'RUN',
                            'program_number': str(1000 + gate.machines[ip]), 'part_count': '7', 'host_address': ip}
                data = json.dumps(body).encode()
                try:
                    self.send_response(200)
                    self.send_header('Content-Type', 'application/json')
                    self.send_header('Content-Length', str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                except OSError:
                    self.close_connection = True      # 기다리다 끊은 쪽(시간 초과)에는 보낼 곳이 없음

        self.server = ThreadingHTTPServer(('127.0.0.1', self.port or 0), Handler)
        self.server.daemon_threads = True
        self.port = self.server.server_address[1]
        self.alive = True
        threading.Thread(target=self.server.serve_forever, kwargs={'poll_interval': 0.02}, daemon=True).start()

    def kill(self):
        self.alive = False
        self.server.shutdown()
        self.server.server_close()


class BackupTests(unittest.TestCase):
    def setUp(self):
        self.m = load_app()
        self.m.MONITOR_INTERVAL = 0.05
        self.m.MONITOR_TIMEOUT = 0.5
        self.m.MONITOR_LIST_SECONDS = 0.2
        self.m.MONITOR_RETURN_SECONDS = 0.3
        self.main, self.backup = Gate(), Gate()
        self.events = queue.Queue()
        self.seen = []
        self.monitors = []
        self.addCleanup(self.close)

    def close(self):
        for monitor in self.monitors:
            monitor.stop()
        for gate in (self.main, self.backup):
            if gate.alive:
                gate.kill()

    def monitor(self, **options):
        options.setdefault('hosts', (self.main.host, self.backup.host))
        monitor = self.m.MachineMonitor(self.events, **options)
        self.monitors.append(monitor)
        monitor.start()
        return monitor

    def pump(self):
        while True:
            try:
                self.seen.append(self.events.get_nowait())
            except queue.Empty:
                return

    def wait(self, done, seconds=8.0, message=''):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            self.pump()
            if done():
                return
            time.sleep(0.01)
        self.pump()
        self.fail(message or 'timed out; events: {}'.format([event[:3] for event in self.seen[-12:]]))

    def of(self, kind, since=0):
        return [event for event in self.seen[since:] if event[0] == kind]

    def good(self, since=0):
        """(호기 주소 → 머신 번호) — since 뒤에 값이 들어온 호기들."""
        return {event[1]: event[2]['machine'] for event in self.of('machine_sample', since) if event[2] is not None}

    def failed(self, since=0):
        return [event[1] for event in self.of('machine_sample', since) if event[2] is None and event[4] is not None]

    def all_machines(self, since=0):
        return lambda: self.good(since) == MACHINES

    def test_normally_only_the_main_server_is_asked(self):
        monitor = self.monitor()
        self.wait(self.all_machines())
        time.sleep(0.5)
        self.pump()
        self.assertEqual(monitor.host, self.main.host)
        self.assertEqual(self.backup.requests, [])
        self.assertEqual(self.of('machine_host'), [])
        self.assertEqual(self.failed(), [])
        self.assertEqual(self.of('machine_connection')[0], ('machine_connection', None))

    def test_main_server_off_at_start_uses_the_backup(self):
        self.main.kill()
        monitor = self.monitor()
        self.wait(self.all_machines())
        self.assertEqual(monitor.host, self.backup.host)
        self.assertEqual(self.of('machine_host'), [('machine_host', self.backup.host, self.main.host, False)])
        self.assertNotIn(True, [bool(event[1]) for event in self.of('machine_connection')])   # 연결 오류로 알리지 않음
        self.assertEqual(self.main.requests, [])

    def test_main_server_going_off_keeps_every_machine_showing(self):
        monitor = self.monitor()
        self.wait(self.all_machines())
        self.assertEqual(monitor.host, self.main.host)
        mark = len(self.seen)
        self.main.kill()
        self.wait(lambda: monitor.host == self.backup.host)
        after = len(self.seen)
        self.wait(self.all_machines(after))
        self.assertEqual(self.failed(mark), [])                               # 넘어가는 동안에도 값이 끊기지 않음
        self.assertEqual(self.of('machine_host', mark), [('machine_host', self.backup.host, self.main.host, False)])
        self.assertEqual(set(self.backup.machine_requests()), set(MACHINES))

    def test_goes_back_when_the_main_server_answers_again(self):
        self.main.kill()
        monitor = self.monitor()
        self.wait(lambda: monitor.host == self.backup.host)
        self.wait(self.all_machines())
        self.main.revive()
        self.wait(lambda: monitor.host == self.main.host)
        self.assertEqual(self.of('machine_host')[-1], ('machine_host', self.main.host, self.backup.host, True))
        mark = len(self.seen)
        self.wait(self.all_machines(mark))
        time.sleep(0.3)                                                       # 연결을 옮길 시간
        before = len(self.backup.machine_requests())
        asked = len(self.main.machine_requests())
        time.sleep(0.5)
        self.assertEqual(len(self.backup.machine_requests()), before)         # 예비 서버에는 더 묻지 않음
        self.assertGreater(len(self.main.machine_requests()), asked)
        self.pump()
        self.assertEqual(len(self.of('machine_host')), 2)                     # 왔다 갔다 하지 않음

    def test_one_machine_that_is_off_does_not_move_the_board_to_the_backup(self):
        self.main.modes = {'192.168.0.249': 'error', '192.168.0.245': 'slow'}  # 응답 오류 / 응답이 늦음
        monitor = self.monitor()
        self.wait(lambda: self.good() == {'192.168.0.248': 1})
        self.wait(lambda: {'192.168.0.249', '192.168.0.245'} <= set(ip for ip in self.failed()) or len(self.of('machine_sample')) > 30)
        time.sleep(1.2)
        self.pump()
        self.assertEqual(monitor.host, self.main.host)
        self.assertEqual(self.of('machine_host'), [])
        self.assertEqual(self.backup.requests, [])
        self.assertEqual(self.good(), {'192.168.0.248': 1})

    def test_both_servers_off_reports_the_connection_and_recovers_with_either(self):
        self.main.kill()
        self.backup.kill()
        monitor = self.monitor()
        self.wait(lambda: any(event[1] for event in self.of('machine_connection')))
        self.assertEqual(monitor.host, self.main.host)
        self.assertEqual(self.of('machine_host'), [])
        self.backup.revive()
        self.wait(self.all_machines())
        self.assertEqual(monitor.host, self.backup.host)
        self.assertEqual(self.of('machine_connection')[-1], ('machine_connection', None))

    def test_backup_going_off_too_falls_back_to_the_main_server_when_it_is_there(self):
        self.main.kill()
        monitor = self.monitor()
        self.wait(lambda: monitor.host == self.backup.host)
        self.wait(self.all_machines())
        self.main.revive()
        self.backup.kill()
        mark = len(self.seen)
        self.wait(lambda: monitor.host == self.main.host)
        self.wait(self.all_machines(len(self.seen)))
        self.assertEqual(self.failed(mark), [])

    def test_list_is_not_asked_more_often_than_before_while_nothing_answers(self):
        self.m.MONITOR_INTERVAL = 0.25
        self.main.kill()
        self.backup.kill()
        calls = []
        real = self.m.monitor_request

        def spy(endpoint, fields, host=None):
            calls.append((time.monotonic(), endpoint, host))
            return real(endpoint, fields, host)
        with patch.object(self.m, 'monitor_request', spy):
            monitor = self.monitor()
            monitor.recheck.set()                                             # 연결 안 됨 알림이 계속 와도
            time.sleep(1.3)
            for _ in range(20):
                monitor.recheck.set()
                time.sleep(0.01)
            monitor.stop()
        lists = [moment for moment, endpoint, host in calls if endpoint == 'monitoring_ajax_setting.php' and host == self.main.host]
        self.assertGreaterEqual(len(lists), 2)
        self.assertLessEqual(len(lists), 8)
        self.assertGreaterEqual(min(later - earlier for earlier, later in zip(lists, lists[1:])), 0.24)

    def test_stop_ends_the_list_thread_at_once(self):
        self.m.MONITOR_LIST_SECONDS = 30.0
        monitor = self.monitor()
        self.wait(self.all_machines())
        before = threading.active_count()
        started = time.monotonic()
        monitor.stop()
        deadline = time.monotonic() + 3
        while threading.active_count() >= before and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertLess(time.monotonic() - started, 2.0)
        self.assertLess(threading.active_count(), before)

    def test_a_given_request_function_is_used_as_is(self):
        """시험용 조회 함수를 넘기면 서버를 고르지 않습니다(예전 동작 그대로)."""
        calls = []

        def request(endpoint, fields):
            calls.append(endpoint)
            if endpoint == 'monitoring_ajax_setting.php':
                return {'ip': ['192.168.0.248']}
            return {'message': 'success', 'machine_name': 'machine1', 'state': 'RUN', 'program_number': '1001'}
        monitor = self.monitor(request=request)
        self.wait(lambda: self.good() == {'192.168.0.248': 1})
        self.assertEqual(monitor.host, self.main.host)
        self.assertEqual((self.main.requests, self.backup.requests), ([], []))
        self.assertIn('monitoring_ajax_this_machine.php', calls)

    def test_only_a_refused_connection_counts_as_the_server_being_off(self):
        client = self.m.MonitorClient(host=self.main.host)
        self.addCleanup(client.close)
        fields = {'ajax_selector': 'callUpdateMachineOne', 'ncgateIP': '192.168.0.245'}
        self.assertEqual(client.request('monitoring_ajax_this_machine.php', fields)['machine_name'], 'machine4')
        self.main.modes = {'192.168.0.245': 'slow'}
        with self.assertRaises(OSError) as slow:                              # 응답이 늦음: 서버는 살아 있음
            client.request('monitoring_ajax_this_machine.php', fields)
        self.assertNotIsInstance(slow.exception, self.m.MonitorUnreachable)
        self.main.modes = {'192.168.0.245': 'error'}
        with self.assertRaises(ValueError):
            client.request('monitoring_ajax_this_machine.php', fields)
        self.main.kill()
        for _ in range(2):                                                    # 쓰던 연결이 끊긴 뒤에도, 처음부터도
            with self.assertRaises(self.m.MonitorUnreachable):
                client.request('monitoring_ajax_this_machine.php', fields)
        self.assertTrue(issubclass(self.m.MonitorUnreachable, OSError))

    def test_servers_are_the_two_the_user_named(self):
        self.assertEqual((self.m.MONITOR_HOST, self.m.MONITOR_BACKUP_HOST), ('192.168.0.245', '192.168.0.248'))
        self.assertEqual(self.m.MachineMonitor(queue.Queue()).hosts, ('192.168.0.245', '192.168.0.248'))
        self.assertEqual(load_app().MONITOR_LIST_SECONDS, 30.0)
        # 소재 사용량 조사는 주 서버만 봅니다(사용자: "메인화면설비보드만 할꺼임").
        material = (ROOT / 'src/material_counter.py').read_text(encoding='utf-8')
        self.assertIn("HOST = '192.168.0.245'", material)
        self.assertNotIn('192.168.0.248', material)


@unittest.skipUnless(os.environ.get('DISPLAY') or os.name == 'nt', 'requires Tk display')
class BoardTests(unittest.TestCase):
    setUp = placement.MainWindowPlacementTests.setUp
    cleanup = placement.MainWindowPlacementTests.cleanup
    close_app = placement.MainWindowPlacementTests.close_app
    launch = placement.MainWindowPlacementTests.launch

    def test_work_log_says_when_the_board_moves_to_the_backup_and_back(self):
        app = self.launch()
        self.assertEqual(app.machine_monitor.hosts, ('192.168.0.245', '192.168.0.248'))
        app.events.put(('machine_host', '192.168.0.248', '192.168.0.245', False))
        app.drain_events()
        app.events.put(('machine_host', '192.168.0.245', '192.168.0.248', True))
        app.drain_events()
        log = app.log.get('1.0', 'end')
        self.assertIn('가공현황: 주 서버(192.168.0.245)에 연결되지 않아 예비 서버(192.168.0.248)에서 조회합니다.\n', log)
        self.assertIn('가공현황: 주 서버(192.168.0.245)가 다시 응답해 원래대로 조회합니다.\n', log)
        self.assertNotIn('가공현황 연결 오류', log)

    def test_board_shows_machines_read_through_the_backup(self):
        """실제 창에서: 주 서버가 꺼져 있어도 예비 서버로 읽은 값이 머신 칸에 나오고, 돌아오면 되돌아갑니다."""
        self.m.MONITOR_INTERVAL = 0.05
        self.m.MONITOR_TIMEOUT = 0.5
        self.m.MONITOR_LIST_SECONDS = 0.2
        self.m.MONITOR_RETURN_SECONDS = 0.3
        main, backup = Gate(), Gate()
        self.addCleanup(lambda: [gate.kill() for gate in (main, backup) if gate.alive])
        main.kill()
        app = self.launch()
        monitor = self.m.MachineMonitor(app.events, hosts=(main.host, backup.host))
        app.machine_monitor = monitor                                         # 창을 닫을 때 함께 멈춥니다
        self.addCleanup(monitor.stop)
        threading.Thread(target=monitor._discover, daemon=True).start()       # 이 틀에서는 start()가 꺼져 있어 직접 돌립니다

        def until(done, seconds=10.0):
            deadline = time.monotonic() + seconds
            while not done() and time.monotonic() < deadline:
                app.drain_events()
                app.window.update()
                time.sleep(0.01)
            return done()

        shown = lambda: {number: record['prm_no'] for number, record in app.current_machines.items() if not record.get('_stale')}
        self.assertTrue(until(lambda: shown() == {1: '1001', 2: '1002', 4: '1004'}), shown())
        self.assertEqual(monitor.host, backup.host)
        tile = app.machine_tiles[4][0]
        self.assertEqual(tile.itemcget('machine_title', 'text'), '머신4')      # 물음표 없이 정상 표시
        self.assertIn('예비 서버({})에서 조회합니다.'.format(backup.host), app.log.get('1.0', 'end'))
        main.revive()
        self.assertTrue(until(lambda: monitor.host == main.host))
        self.assertTrue(until(lambda: '다시 응답해 원래대로 조회합니다.' in app.log.get('1.0', 'end')))
        self.assertEqual(shown(), {1: '1001', 2: '1002', 4: '1004'})


if __name__ == '__main__':
    unittest.main()

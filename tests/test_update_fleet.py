"""한 PC가 새 배포 버전으로 켜지면 다른 PC가 다음에 켤 때 버튼 없이 따라오는 기능(사용자 요청 2026-12-03).

- 알리기: 배포된 최신 버전으로 켜져 있는 PC가 공유폴더의 표시 파일에 그 버전을 적습니다(publish_fleet).
- 따라가기: 다른 PC는 켤 때 표시를 읽고, 더 새 버전이면 공개 배포 주소에서 받아 검증한 뒤 그 버전으로 켭니다(follow_fleet).
- 표시는 "어느 배포 버전인지"만 알려 줍니다. 받은 파일은 크기·검증 값·문법·버전 줄을 확인하고, 시작을 마치지 못하면
  이전 버전으로 되돌린 뒤 다시 따라가지 않습니다.
- 기존 동작(업데이트 버튼, 원본 교체, 새 버전 알림)은 그대로입니다.
"""
import hashlib
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from test_update_origin import e, ROOT, item, source
from test_update_notice import Scheduler
from test_host_stability import load_app
import test_main_window_placement as placement
import test_storage_location as storage_tests

spec = importlib.util.spec_from_file_location('fleet_ui', ROOT / 'src/update_ui.py')
u = importlib.util.module_from_spec(spec)
spec.loader.exec_module(u)

OLD, NEW, NEWER = '2026.11.09.2', '2026.11.09.3', '2026.11.09.4'


def marker(release, pc='PC-A'):
    return {'schema': 1, 'app': 'jihunius', 'release': release, 'pc': pc, 'at': '2026-12-03 09:00:00'}


class Shared(unittest.TestCase):
    """PC 한 대(원본 + 이 PC의 보관함)와 공유폴더의 표시 파일."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.share = self.base / '공유폴더'
        self.share.mkdir()
        self.marker = self.share / '지후니우스_적용버전.json'
        self.old = source(OLD)
        self.new = source(NEW)
        self.release = item(self.new, NEW)
        self.origin, self.store, self.current = self.pc('pc-b')
        self.fetched = []

    def pc(self, name, data=None, version=OLD):
        origin = self.base / name / 'app' / '지후니우스.pyw'
        origin.parent.mkdir(parents=True)
        origin.write_bytes(self.old if data is None else data)
        store = e.Store(self.base / name / 'cache', origin, version)
        return origin, store, store.prepare()

    def fetch(self, path, maximum, seconds):
        self.fetched.append((path, maximum, seconds))
        return self.new

    def follow(self, *written, store=None, current=None, **options):
        """표시를 주지 않으면 PC-A가 새 버전을 적어 둔 표시로."""
        options.setdefault('fetch', self.fetch)
        return e.follow_fleet(store or self.store, current or self.current,
                              written[0] if written else marker(self.release), **options)


class OfferTests(Shared):
    def check(self, offered):
        return e.check_offer(self.current, lambda *args: json.dumps({'schema': 1, 'apps': {'jihunius': offered}}).encode())

    def test_only_a_pc_on_the_released_latest_version_gets_something_to_announce(self):
        same = item(self.old, OLD)
        result = self.check(dict(same, notes='안내문'))
        self.assertEqual(result, {'kind': 'current', 'release': same})        # 안내문은 표시에 넣지 않음
        self.assertEqual(result['release']['sha256'], self.current['sha256'])
        self.assertNotIn('release', self.check(self.release))                 # 더 새 배포가 있음: 아직 최신이 아님
        self.assertEqual(self.check(self.release)['kind'], 'available')
        older = item(source('2026.11.09.1'), '2026.11.09.1')
        self.assertEqual(self.check(older), {'kind': 'current'})              # 검토용처럼 배포보다 앞선 버전: 알리지 않음
        with self.assertRaises(e.UpdateError):
            self.check(item(self.new, OLD))                                   # 같은 번호인데 내용이 다름

    def test_a_release_this_program_cannot_apply_is_not_announced(self):
        same = item(self.old, OLD)
        self.assertEqual(self.check(dict(same, update_protocol=2)), {'kind': 'current'})


class MarkerTests(Shared):
    def test_marker_must_name_one_official_release(self):
        good = marker(dict(self.release, notes='길어도 됨'))
        self.assertEqual(e.fleet_release(good), self.release)
        bad = [None, [], 'x', {}, dict(good, schema=2), dict(good, app='other'), dict(good, release=None),
               dict(good, release=dict(self.release, path='releases/jihunius/2026.11.09.9/app.pyw')),
               dict(good, release=dict(self.release, path='../' + self.release['path'])),
               dict(good, release=dict(self.release, sha256='zz')),
               dict(good, release=dict(self.release, size=e.MAX_PAYLOAD + 1)),
               dict(good, release=dict(self.release, size='10')),
               dict(good, release=dict(self.release, version='2026.13.40.1')),
               dict(good, release=dict(self.release, update_protocol=2)),
               dict(good, release=dict(self.release, min_python=[9, 9]))]
        for value in bad:
            self.assertIsNone(e.fleet_release(value), value)

    def test_reading_is_bounded_and_failures_read_as_nothing(self):
        self.assertEqual(e.fleet_finish(e.fleet_start(None)), {})
        self.assertEqual(e.fleet_finish(e.fleet_start(str(self.marker))), {})            # 표시가 아직 없음
        e.write_json(self.marker, marker(self.release))
        self.assertEqual(e.fleet_release(e.fleet_finish(e.fleet_start(str(self.marker)))), self.release)
        self.marker.write_bytes(b'{"schema": 1, "app"')                                  # 쓰다 만 파일
        self.assertEqual(e.fleet_finish(e.fleet_start(str(self.marker))), {})
        self.marker.write_bytes(b' ' * (e.MAX_MANIFEST + 1))                             # 터무니없이 큰 파일
        self.assertEqual(e.fleet_finish(e.fleet_start(str(self.marker))), {})
        self.assertEqual(e.fleet_finish(e.fleet_start(str(self.share / '없는 폴더' / 'x.json'))), {})

    def test_a_stuck_share_holds_the_start_for_the_wait_only(self):
        release = e.read_json
        def stuck(path):
            time.sleep(3)
            return release(path)
        e.write_json(self.marker, marker(self.release))
        with patch.object(e, 'read_json', stuck):
            started = time.monotonic()
            pending = e.fleet_start(str(self.marker))
            self.assertLess(time.monotonic() - started, .2)                              # 읽기는 따로 돌고
            self.assertEqual(e.fleet_finish(pending, wait=.3), {})                       # 정해진 시간만 기다림
            self.assertLess(time.monotonic() - started, 1.5)
        self.assertEqual(e.FLEET_WAIT, 1.5)

    def test_reading_that_cannot_even_start_reads_as_nothing(self):
        e.write_json(self.marker, marker(self.release))
        with patch.object(e.threading, 'Thread', side_effect=RuntimeError("can't start new thread")):
            self.assertEqual(e.fleet_finish(e.fleet_start(str(self.marker))), {})
        self.assertEqual(e.fleet_finish(None), {})

    def test_time_spent_preparing_counts_toward_the_wait(self):
        e.write_json(self.marker, marker(self.release))
        pending = e.fleet_start(str(self.marker))
        time.sleep(.3)                                                                   # 그동안 이 PC의 파일을 준비
        started = time.monotonic()
        self.assertEqual(e.fleet_release(e.fleet_finish(pending, wait=.1)), self.release)   # 이미 읽어 둔 것은 받음
        self.assertLess(time.monotonic() - started, .2)


class FollowTests(Shared):
    def test_a_newer_released_version_is_fetched_verified_and_selected_as_a_trial(self):
        value, notice = self.follow()
        self.assertEqual(value['version'], NEW)
        self.assertEqual(notice, {'from': OLD, 'version': NEW, 'pc': 'PC-A'})
        self.assertEqual(self.fetched, [(self.release['path'], self.release['size'], e.FLEET_FETCH_SECONDS)])
        state = self.store.state()
        self.assertEqual(state['current']['sha256'], self.release['sha256'])
        self.assertEqual(state['previous'], self.current)                    # 되돌아갈 버전
        self.assertEqual(state['trial'], self.release['sha256'])             # 시작을 마쳐야 확정
        self.assertEqual(self.store.path(value).read_bytes(), self.new)
        self.assertEqual(self.origin.read_bytes(), self.old)                 # 원본은 켜진 뒤 원본 교체가 바꿈
        # 다음에 켤 때도 그 버전
        self.store.confirm(value)
        self.assertEqual(self.store.prepare()['version'], NEW)
        self.assertIsNone(self.store.state()['trial'])

    def test_nothing_newer_means_nothing_happens(self):
        before = self.store.state()
        for written in ({}, marker(item(self.old, OLD)), marker(item(source('2026.11.09.1'), '2026.11.09.1')),
                        marker(dict(self.release, sha256='0')), {'schema': 1, 'app': 'jihunius'}, None, 'x'):
            self.assertEqual(self.follow(written), (self.current, None), written)
        self.assertEqual(self.fetched, [])
        self.assertEqual(self.store.state(), before)

    def test_a_version_that_failed_to_start_here_is_not_followed_again(self):
        value, _notice = self.follow()
        self.assertTrue(self.store.restore_failed(value))                    # 새 버전이 시작을 마치지 못함 → 되돌림
        state = self.store.state()
        self.assertEqual(state['current'], self.current)
        self.assertEqual(state['rejected_sha'], self.release['sha256'])
        self.fetched.clear()
        self.assertEqual(self.follow(current=self.store.prepare()), (self.current, None))
        self.assertEqual(self.fetched, [])
        # 고친 다음 배포는 다시 따라갑니다
        fixed = source(NEWER)
        self.new = fixed
        value, notice = self.follow(marker(item(fixed, NEWER)))
        self.assertEqual((value['version'], notice['from']), (NEWER, OLD))

    def test_a_file_that_is_not_the_named_release_is_never_selected(self):
        before = self.store.state()['current']
        tampered = source(NEW) + b'import os\n'
        wrong_version = source(NEWER)                                        # 내용은 온전하지만 다른 버전의 파일
        broken = b'def broken(:\n'
        cases = ((self.release, tampered), (item(wrong_version, NEW), wrong_version), (item(broken, NEW), broken),
                 (self.release, b''))
        for index, (release, payload) in enumerate(cases):
            origin, store, current = self.pc('case-{}'.format(index))
            result = e.follow_fleet(store, current, marker(release), fetch=lambda *args: payload)
            self.assertEqual(result, (current, None), index)
            state = store.state()
            self.assertEqual(state['current'], before, index)
            self.assertIsNone(state.get('trial'), index)
            self.assertFalse(store.path(release).exists(), index)

    def test_a_failed_download_starts_the_current_version_and_waits_before_trying_again(self):
        calls = []
        clock = [1000.0]
        def offline(*args):
            calls.append(args)
            raise e.UpdateError('GitHub에 연결하지 못했습니다.')
        options = dict(fetch=offline, now=lambda: clock[0])
        self.assertEqual(self.follow(**options), (self.current, None))
        self.assertEqual(self.store.state()['current'], self.current)
        self.assertEqual(len(calls), 1)
        clock[0] += e.FLEET_RETRY_SECONDS - 1                                # 그동안은 켤 때 다시 기다리지 않음
        self.assertEqual(self.follow(current=self.store.prepare(), **options), (self.current, None))
        self.assertEqual(len(calls), 1)
        clock[0] += 2
        self.follow(current=self.store.prepare(), **options)
        self.assertEqual(len(calls), 2)
        clock[0] = 5.0                                                       # PC 시계가 뒤로 감: 묶여 있지 않음
        self.follow(current=self.store.prepare(), **options)
        self.assertEqual(len(calls), 3)
        clock[0] += e.FLEET_RETRY_SECONDS + 1                                # 연결이 돌아온 뒤
        value, _notice = self.follow(current=self.store.prepare(), now=lambda: clock[0])
        self.assertEqual(value['version'], NEW)
        self.assertNotIn('follow_hold', self.store.state())

    def test_another_release_is_not_held_back_by_the_one_that_failed_to_download(self):
        def offline(*args):
            raise OSError('offline')
        self.follow(fetch=offline)
        fixed = source(NEWER)
        value, _notice = e.follow_fleet(self.store, self.current, marker(item(fixed, NEWER)), fetch=lambda *args: fixed)
        self.assertEqual(value['version'], NEWER)

    def test_a_copy_already_on_this_pc_needs_no_download(self):
        self.store.stage(self.release, self.new)
        value, _notice = self.follow()
        self.assertEqual(value['version'], NEW)
        self.assertEqual(self.fetched, [])

    def test_a_marker_cannot_dress_an_older_copy_on_this_pc_as_a_newer_version(self):
        value, _notice = self.follow()
        self.store.confirm(value)                                            # 이 PC는 새 버전, 보관함에는 예전 버전도 있음
        current = self.store.prepare()
        self.assertEqual(self.store.state()['previous']['version'], OLD)
        disguised = dict(item(self.old, NEWER))                              # 번호만 더 높게 적은 예전 파일
        self.assertEqual(self.follow(marker(disguised), current=current), (current, None))
        self.assertEqual(self.store.state()['current']['version'], NEW)
        self.assertIsNone(self.store.state()['trial'])

    def test_no_failure_keeps_the_program_from_starting(self):
        with patch.object(self.store, 'save', side_effect=OSError('disk full')):
            self.assertEqual(self.follow(), (self.current, None))
        with patch.object(self.store, 'state', side_effect=RuntimeError('unexpected')):
            self.assertEqual(self.follow(), (self.current, None))
        self.assertEqual(self.follow(marker(self.release, pc=['not', 'text']))[1]['pc'], '')

    def test_the_default_download_is_the_public_release_address(self):
        with patch.object(e, 'public_fetch', return_value=self.new) as fetch:
            value, _notice = e.follow_fleet(self.store, self.current, marker(self.release))
        fetch.assert_called_once_with('releases/jihunius/{}/app.pyw'.format(NEW), self.release['size'], e.FLEET_FETCH_SECONDS)
        self.assertEqual(value['version'], NEW)


class PublishTests(Shared):
    def publish(self, release=None, current=None, path=None):
        release = self.release if release is None else release
        return e.publish_fleet(str(self.marker) if path is None else path, release, release if current is None else current)

    def test_writes_the_release_once_and_a_follower_reads_it_back(self):
        self.assertEqual(self.publish(dict(self.release, notes='x' * 5000)), 'published')
        written = json.loads(self.marker.read_text(encoding='utf-8'))
        self.assertEqual(set(written), {'schema', 'app', 'release', 'pc', 'at'})
        self.assertEqual(written['release'], self.release)                    # 안내문 없이 배포 정보만
        self.assertTrue(written['pc'])
        self.assertEqual(e.fleet_release(e.fleet_finish(e.fleet_start(str(self.marker)))), self.release)
        self.assertEqual([p.name for p in self.share.iterdir()], [self.marker.name])   # 임시 파일을 남기지 않음
        before = self.marker.read_bytes()
        self.assertEqual(self.publish(), 'current')
        self.assertEqual(self.marker.read_bytes(), before)
        value, notice = self.follow(written)
        self.assertEqual((value['version'], notice['pc']), (NEW, written['pc']))

    def test_never_moves_the_marker_backwards(self):
        newer = source(NEWER)
        e.write_json(self.marker, marker(item(newer, NEWER), pc='PC-C'))
        before = self.marker.read_bytes()
        self.assertEqual(self.publish(), 'current')
        self.assertEqual(self.marker.read_bytes(), before)

    def test_replaces_an_older_or_unreadable_marker(self):
        for written in (json.dumps(marker(item(self.old, OLD))).encode(), b'{"schema": 1', b'',
                        json.dumps(marker(item(self.new + b'\n', NEW))).encode()):   # 같은 번호인데 다른 내용
            self.marker.write_bytes(written)
            self.assertEqual(self.publish(), 'published', written[:20])
            self.assertEqual(e.fleet_release(e.read_json(self.marker)), self.release)

    def test_only_the_version_this_pc_is_running_can_be_announced(self):
        running = item(self.old, OLD)
        for release in (self.release, dict(running, sha256='a' * 64), dict(running, size=running['size'] + 1)):
            with self.assertRaises(e.UpdateError):
                self.publish(release, current=running)
        with self.assertRaises(e.UpdateError):
            self.publish(dict(self.release, update_protocol=2))
        self.assertFalse(self.marker.exists())

    def test_never_creates_folders_or_writes_anywhere_odd(self):
        missing = self.share / '옮겨진 예전 폴더' / self.marker.name
        for path in (str(missing), 'relative.json', '', None, 5):
            with self.assertRaises(e.UpdateError):
                e.publish_fleet(path, self.release, self.release)
        self.assertFalse(missing.parent.exists())
        self.assertEqual([p.name for p in self.share.iterdir()], [])
        folder = self.share / '폴더.json'
        folder.mkdir()
        with self.assertRaises(e.UpdateError):
            self.publish(path=str(folder))
        tombstone = self.share / '지후니우스_인수인계'                       # 옮긴 뒤 예전 위치에 남는 막음 파일
        tombstone.write_text('moved')
        with self.assertRaises(e.UpdateError):
            self.publish(path=str(tombstone / self.marker.name))
        self.assertEqual(tombstone.read_text(), 'moved')


class WorkerTests(Shared):
    """실제 보조 프로세스로: 새 버전이 켜져 있는 PC가 원본을 바꾸고 표시를 남깁니다."""

    def setUp(self):
        super().setUp()
        environment = patch.dict(os.environ, LOCALAPPDATA=str(self.base / 'local'))
        environment.start()
        self.addCleanup(environment.stop)
        self.helper = '\n'.join((ROOT / 'src' / name).read_text(encoding='utf-8')
                                for name in ('update_engine.py', 'update_origin.py', 'update_ui.py'))
        self.install()

    def install(self, helper=None):
        """PC-A: 예전 버전에서 [업데이트]로 새 버전을 적용해 켜 둔 상태."""
        self.origin_a = self.base / ('pc-a' if helper is None else 'pc-a-other') / 'app' / '지후니우스.pyw'
        self.origin_a.parent.mkdir(parents=True)
        self.origin_a.write_bytes(self.old)
        self.store_a = e.Store(e.root_for(self.origin_a), self.origin_a, OLD)
        self.store_a.prepare()
        self.new = source(NEW) + ('SuiteUpdater = load("updater", ' + repr(self.helper if helper is None else helper) + ')\n').encode()
        self.release = item(self.new, NEW)
        self.nonce = 'a' * 32
        self.store_a.stage(self.release, self.new)
        self.store_a.request(self.release, self.nonce)
        self.store_a.consume_request(self.nonce, 0)
        self.context = dict(root=self.store_a.root, origin=str(self.origin_a), nonce=self.nonce, current=self.release)
        e.write_json(self.store_a.root / 'session.json', dict(nonce=self.nonce, current=self.release, pid=os.getpid()))
        e.write_json(self.store_a.root / 'ready.json', dict(nonce=self.nonce))

    def fleet(self, **changes):
        return dict({'path': str(self.marker), 'release': e.fleet_compact(self.release)}, **changes)

    def test_running_pc_replaces_its_original_and_announces_and_another_pc_follows(self):
        result = e.sync_origin_bounded(self.context, self.fleet())
        self.assertEqual((result['kind'], result['fleet']), ('updated', 'published'), result)
        self.assertEqual(self.origin_a.read_bytes(), self.new)
        self.assertEqual(e.fleet_release(e.read_json(self.marker)), e.fleet_compact(self.release))
        # PC-B: 예전 버전 그대로인 다른 PC가 켤 때
        value, notice = self.follow(e.fleet_finish(e.fleet_start(str(self.marker))))
        self.assertEqual(value['sha256'], self.release['sha256'])
        self.assertEqual(notice['from'], OLD)
        # 다시 확인해도 그대로
        again = e.sync_origin_bounded(self.context, self.fleet())
        self.assertEqual((again['kind'], again['fleet']), ('current', 'current'), again)

    def test_without_a_marker_request_the_worker_answers_as_before(self):
        result = e.sync_origin_bounded(self.context)
        self.assertEqual(result['kind'], 'updated', result)
        self.assertNotIn('fleet', result)
        self.assertFalse(self.marker.exists())

    def test_a_version_that_has_not_finished_starting_announces_nothing(self):
        e.write_json(self.store_a.root / 'ready.json', dict(nonce='b' * 32))
        result = e.sync_origin_bounded(self.context, self.fleet())
        self.assertEqual((result['kind'], result['fleet']), ('failed', 'failed'), result)
        self.assertFalse(self.marker.exists())
        self.assertEqual(self.origin_a.read_bytes(), self.old)

    def test_a_marker_problem_never_changes_the_original_result(self):
        other = item(source(NEWER), NEWER)
        for fleet in (self.fleet(path=str(self.share / '없는 폴더' / 'x.json')), self.fleet(release=e.fleet_compact(other)),
                      self.fleet(release=None), self.fleet(path=None)):
            result = e.sync_origin_bounded(self.context, fleet)
            self.assertIn(result['kind'], ('updated', 'current'), result)
            self.assertEqual(result['fleet'], 'failed', result)
        self.assertEqual(self.origin_a.read_bytes(), self.new)
        self.assertFalse(self.marker.exists())
        self.assertEqual([p.name for p in self.share.iterdir()], [])

    def test_a_stuck_share_gives_up_on_the_marker_but_keeps_the_original_result(self):
        stuck = self.helper.replace("FLEET_PUBLISH_SECONDS = 4 ", "FLEET_PUBLISH_SECONDS = .3 #") + (
            "\ndef publish_fleet(path, release, current):\n    time.sleep(60)\n")
        self.assertIn('FLEET_PUBLISH_SECONDS = .3', stuck)
        self.install(stuck)
        started = time.monotonic()
        result = e.sync_origin_bounded(self.context, self.fleet())
        self.assertLess(time.monotonic() - started, e.ORIGIN_SYNC_SECONDS - 1)
        self.assertEqual((result['kind'], result['fleet']), ('updated', 'failed'), result)
        self.assertEqual(self.origin_a.read_bytes(), self.new)

    def test_a_worker_killed_while_announcing_still_reports_the_original(self):
        stuck = self.helper + "\ndef _publish_fleet_bounded(fleet, current):\n    time.sleep(60)\n"
        self.install(stuck)
        with patch.object(e, 'ORIGIN_SYNC_SECONDS', 3):
            result = e.sync_origin_bounded(self.context, self.fleet())
        self.assertEqual((result['kind'], result['fleet']), ('updated', 'failed'), result)
        self.assertEqual(self.origin_a.read_bytes(), self.new)
        with patch.object(e, '_ORIGIN_BOOTSTRAP', 'import time;time.sleep(60)'), patch.object(e, 'ORIGIN_SYNC_SECONDS', .2):
            result = e.sync_origin_bounded(self.context, self.fleet())       # 아무것도 못 한 채 멈춘 경우는 예전과 같은 안내
        self.assertEqual(result['kind'], 'failed')
        self.assertIn('시간', result['message'])
        self.assertNotIn('fleet', result)


class LaunchTests(Shared):
    """실제 Python 프로세스로 켜 보기: 표시가 더 새 버전이면 예전 버전을 거치지 않고 바로 그 버전으로 켭니다."""

    def setUp(self):
        super().setUp()
        engine = str((ROOT / 'src/update_engine.py').resolve())
        self.preamble = ("import importlib.util, pathlib, os, json, time\n"
                         "s=importlib.util.spec_from_file_location('engine'," + repr(engine) + ")\n"
                         "e=importlib.util.module_from_spec(s);s.loader.exec_module(e)\n")
        self.app_dir = self.base / 'pc-b' / 'program'
        self.app_dir.mkdir(parents=True)
        self.origin = self.app_dir / '지후니우스.pyw'
        running = ("c=e.managed_context();assert c is not None\ne.mark_ready(c)\n"
                   "root=pathlib.Path(os.environ['JIHUNIUS_UPDATE_ORIGIN']).parent\n"
                   "(root/'trace.txt').open('a',encoding='utf-8').write({!r}+json.dumps(c.get('followed'),sort_keys=True)+'\\n')\n")
        self.origin.write_text(self.preamble + running.format('base '), encoding='utf-8')
        self.new = ("SUITE_APP_VERSION = '2026.11.03.3'\n" + self.preamble + running.format('new ')).encode()
        self.release = item(self.new, '2026.11.03.3')
        self.payload = self.base / 'github' / 'app.pyw'
        self.payload.parent.mkdir()
        self.payload.write_bytes(self.new)
        self.env = os.environ.copy()
        self.env['LOCALAPPDATA'] = str(self.base / 'pc-b' / 'local')
        for key in list(self.env):
            if key.startswith('JIHUNIUS_UPDATE_'):
                del self.env[key]

    def launch(self, extra='', fleet=True):
        fetched = self.base / 'fetched.txt'
        driver = (self.preamble
                  + "def fetch(path,maximum,seconds):\n"
                  + " open({!r},'a').write(path+'\\n')\n".format(str(fetched))
                  + " return open({!r},'rb').read()\n".format(str(self.payload))
                  + "e.public_fetch=fetch\n" + extra
                  + "raise SystemExit(e.launch({!r},'2026.11.03.2',fleet={!r}))".format(
                      str(self.origin), str(self.marker) if fleet else None))
        started = time.monotonic()
        result = subprocess.run([sys.executable, '-c', driver], env=self.env, capture_output=True, timeout=30)
        self.elapsed = time.monotonic() - started
        trace = self.app_dir / 'trace.txt'
        return result, (trace.read_text(encoding='utf-8').splitlines() if trace.exists() else []), \
            (fetched.read_text().splitlines() if fetched.exists() else [])

    def state(self):
        key = hashlib.sha256(os.path.normcase(str(self.origin.resolve())).encode()).hexdigest()[:24]
        return e.read_json(self.base / 'pc-b' / 'local' / 'JihuniusTools' / 'desktop-v1' / key / 'state.json')

    def test_starts_straight_into_the_version_another_pc_is_running(self):
        e.write_json(self.marker, marker(self.release, pc='조립 PC'))
        result, trace, fetched = self.launch()
        self.assertEqual(result.returncode, 0, result.stderr.decode(errors='replace'))
        followed = {'from': '2026.11.03.2', 'pc': '조립 PC', 'version': '2026.11.03.3'}
        self.assertEqual(trace, ['new ' + json.dumps(followed, sort_keys=True)])          # 예전 버전은 켜지지 않음
        self.assertEqual(fetched, [self.release['path']])
        state = self.state()
        self.assertEqual(state['current']['version'], '2026.11.03.3')
        self.assertEqual(state['previous']['version'], '2026.11.03.2')
        self.assertIsNone(state['trial'])                                                 # 시작을 마쳐 확정됨
        # 다음에 켤 때: 받을 것도 알릴 것도 없이 그 버전으로
        result, trace, fetched = self.launch()
        self.assertEqual(result.returncode, 0, result.stderr.decode(errors='replace'))
        self.assertEqual(trace[1:], ['new null'])
        self.assertEqual(len(fetched), 1)

    def test_without_a_marker_everything_is_as_before(self):
        for fleet in (True, False):                                                        # 표시 없음 / 표시 위치를 모름
            result, trace, fetched = self.launch(fleet=fleet)
            self.assertEqual(result.returncode, 0, result.stderr.decode(errors='replace'))
            self.assertEqual(trace[-1], 'base null')
            self.assertEqual(fetched, [])
        self.assertEqual(self.state()['current']['version'], '2026.11.03.2')

    def test_a_followed_version_that_cannot_start_is_rolled_back_and_left_alone(self):
        broken = b"SUITE_APP_VERSION = '2026.11.03.3'\nraise SystemExit(8)\n"
        self.payload.write_bytes(broken)
        release = item(broken, '2026.11.03.3')
        e.write_json(self.marker, marker(release))
        result, trace, fetched = self.launch()
        self.assertEqual(result.returncode, 8)
        self.assertEqual(trace, [])
        state = self.state()
        self.assertEqual(state['current']['version'], '2026.11.03.2')
        self.assertEqual(state['rejected_sha'], release['sha256'])
        result, trace, fetched = self.launch()                                             # 안내대로 다시 실행
        self.assertEqual(result.returncode, 0, result.stderr.decode(errors='replace'))
        self.assertEqual(trace, ['base null'])
        self.assertEqual(len(fetched), 1)                                                  # 다시 받지 않음

    def test_a_stuck_share_delays_the_start_by_the_wait_only(self):
        e.write_json(self.marker, marker(self.release))
        stuck = ("read=e.read_json\n"
                 "e.read_json=lambda path:(time.sleep(60) if str(path)=={!r} else None) or read(path)\n"
                 "e.FLEET_WAIT=.4\n").format(str(self.marker))
        result, trace, fetched = self.launch(stuck)
        self.assertEqual(result.returncode, 0, result.stderr.decode(errors='replace'))
        self.assertEqual(trace, ['base null'])                                             # 이번에는 지금 버전으로
        self.assertEqual(fetched, [])
        self.assertLess(self.elapsed, 15)
        result, trace, fetched = self.launch()                                             # 공유폴더가 돌아온 뒤
        self.assertEqual(trace[-1].split(' ')[0], 'new')

    def test_an_offline_pc_starts_its_own_version(self):
        e.write_json(self.marker, marker(self.release))
        offline = "def fetch(path,maximum,seconds):\n raise e.UpdateError('offline')\ne.public_fetch=fetch\n"
        result, trace, fetched = self.launch(offline)
        self.assertEqual(result.returncode, 0, result.stderr.decode(errors='replace'))
        self.assertEqual(trace, ['base null'])
        self.assertEqual(self.state()['follow_hold']['sha256'], self.release['sha256'])

    def test_a_second_start_does_not_touch_the_share(self):
        """이미 켜져 있을 때 다시 실행하면 창만 앞으로 가져오고 끝납니다(표시를 읽지 않음)."""
        key = hashlib.sha256(os.path.normcase(str(self.origin.resolve())).encode()).hexdigest()[:24]
        root = self.base / 'pc-b' / 'local' / 'JihuniusTools' / 'desktop-v1' / key
        held = e.FileLock(root / 'instance.lock')
        self.assertTrue(held.acquire())
        self.addCleanup(held.release)
        e.write_json(self.marker, marker(self.release))
        result, trace, fetched = self.launch("e.fleet_start=lambda path:(_ for _ in ()).throw(SystemExit(99))\n")
        self.assertEqual(result.returncode, 0, result.stderr.decode(errors='replace'))
        self.assertEqual((trace, fetched), ([], []))


class ControllerTests(unittest.TestCase):
    """화면 쪽: 언제 알리고, 못 알렸을 때 언제 다시 하고, 따라온 PC에 무엇을 보여 주는지."""

    def setUp(self):
        self.root = Scheduler()
        self.app = SimpleNamespace(window=self.root, tk=SimpleNamespace(StringVar=Mock(return_value=Mock()), TclError=RuntimeError),
                                   ttk=SimpleNamespace(Button=Mock(return_value=Mock())), title_label=SimpleNamespace(master=None),
                                   restore_from_tray=Mock(), request_complete_exit=Mock(), _suite_stopped=False,
                                   _finish_suite_shutdown=Mock(), append_log=Mock())
        self.current = dict(item(source(NEW), NEW), notes='')
        self.release = {key: self.current[key] for key in ('version', 'path', 'sha256', 'size', 'min_python', 'update_protocol')}
        self.clock = patch.object(u.time, 'monotonic', side_effect=lambda: self.root.now)
        self.clock.start()
        self.addCleanup(self.clock.stop)
        self.outcome = 'published'
        def worker(context, fleet=None):
            """실제 작업처럼: 알릴 것을 넘겨받았을 때만 그 결과를 함께 돌려줍니다."""
            return {'kind': 'current'} if fleet is None else {'kind': 'current', 'fleet': self.outcome}
        self.sync = Mock(side_effect=worker)
        patcher = patch.object(u, 'sync_origin_bounded', self.sync, create=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def controller(self, fleet='//server/share/지후니우스_적용버전.json', followed=None):
        context = {'current': dict(self.current), 'root': 'unused', 'origin': 'unused', 'base_version': OLD,
                   'nonce': 'n' * 32, 'followed': followed}
        with patch.object(u, 'Store', create=True):
            c = u.Controller(self.app, context, NEW, fleet)
        self.started = []
        def task(kind, action):
            self.started.append(kind)
            if kind == 'origin':
                c.busy = True
                c.events.put((kind, True, action()))
                c.poll()
            return True
        c.task = task
        self.c = c
        return c

    def checked(self, value=None, ok=True):
        self.c.events.put(('check', ok, {'kind': 'current', 'release': dict(self.release)} if value is None else value))
        self.c.poll()

    def test_announces_once_when_this_pc_runs_the_released_latest(self):
        c = self.controller()
        self.checked()
        self.sync.assert_called_once_with(c.context, {'path': '//server/share/지후니우스_적용버전.json', 'release': self.release})
        self.assertTrue(c.fleet_done)
        self.assertEqual(c.origin_result, {'kind': 'current'})               # 원본 교체 결과는 예전 모양 그대로
        for _ in range(3):
            self.root.advance(u.FLEET_NOTICE_RETRY_SECONDS + 1)
            self.checked()
        self.assertEqual(self.sync.call_count, 1)

    def test_nothing_is_announced_without_a_released_latest_or_a_marker_place(self):
        c = self.controller()
        for value in ({'kind': 'current'}, {'kind': 'available', 'offered': dict(self.release, version=NEWER)},
                      {'kind': 'rejected', 'offered': dict(self.release, version=NEWER)},
                      {'kind': 'current', 'release': dict(self.release, sha256='b' * 64)},
                      {'kind': 'current', 'release': dict(self.release, version=NEWER)},
                      {'kind': 'current', 'release': 'x'}):
            c.origin_checked = False
            self.checked(value)
            self.sync.assert_called_with(c.context)                           # 원본 교체만(예전과 같은 호출)
        self.assertFalse(c.fleet_done)
        self.sync.reset_mock()
        c = self.controller(fleet=None)
        self.checked()
        self.sync.assert_called_once_with(c.context)

    def test_a_failed_check_announces_nothing_and_a_later_good_one_does(self):
        c = self.controller()
        self.checked('GitHub에 연결하지 못했습니다.', ok=False)
        self.sync.assert_called_once_with(c.context)                          # 원본 교체는 예전처럼 첫 확인 뒤 한 번
        self.checked()
        self.assertEqual(self.sync.call_count, 2)
        self.assertEqual(self.sync.call_args.args[1]['release'], self.release)
        self.assertTrue(c.fleet_done)

    def test_a_marker_that_could_not_be_written_is_retried_later_not_every_minute(self):
        self.outcome = 'failed'
        c = self.controller()
        self.checked()
        self.assertFalse(c.fleet_done)
        self.assertEqual(c.fleet_result, 'failed')
        for _ in range(5):
            self.root.advance(60)
            self.checked()
        self.assertEqual(self.sync.call_count, 1)
        self.root.advance(u.FLEET_NOTICE_RETRY_SECONDS)
        self.outcome = 'current'                                              # 그 사이 다른 PC가 이미 적어 둠
        self.checked()
        self.assertEqual(self.sync.call_count, 2)
        self.assertTrue(c.fleet_done)
        self.assertEqual(c.fleet_result, 'current')

    def test_check_again_button_retries_at_once(self):
        self.outcome = 'failed'
        c = self.controller()
        self.checked()
        c.check(force=True)
        self.assertIsNone(c.fleet_due)
        self.checked()
        self.assertEqual(self.sync.call_count, 2)

    def test_nothing_starts_while_an_update_is_being_applied(self):
        c = self.controller()
        c.applying = True
        self.checked()
        self.sync.assert_not_called()
        self.assertIsNone(c.fleet_due)

    def test_update_window_says_whether_other_pcs_will_follow(self):
        c = self.controller()
        c.dialog = Mock(); c.dialog.winfo_exists.return_value = True
        c.versions = Mock(); c.notes = Mock(); c.notes.get.return_value = ''; c.status = Mock()
        c.check_button = Mock(); c.apply_button = Mock()
        c.message = '현재 사용할 수 있는 최신 버전입니다.'
        c.refresh()
        c.status.set.assert_called_with('현재 사용할 수 있는 최신 버전입니다.')              # 알린 것이 없으면 예전 문구 그대로
        for outcome, words in (('published', '다음에 켤 때'), ('current', '다음에 켤 때'), ('failed', '알리지 못했습니다')):
            c.fleet_result = outcome
            c.refresh()
            text = c.status.set.call_args.args[0]
            self.assertTrue(text.startswith('현재 사용할 수 있는 최신 버전입니다.\n'), text)
            self.assertIn(words, text)

    def test_a_pc_that_followed_says_so_in_the_work_log(self):
        self.controller(followed={'from': OLD, 'version': NEW, 'pc': '조립 PC'})
        self.app.append_log.assert_called_once_with(
            '다른 PC(조립 PC)가 쓰는 새 버전에 맞춰 켰습니다: {} → {}\n'.format(OLD, NEW))

    def test_only_a_real_follow_is_mentioned(self):
        for followed in (None, {}, 'x', {'from': OLD, 'version': NEWER, 'pc': 'PC'}):
            self.controller(followed=followed)
        self.app.append_log.assert_not_called()
        self.assertEqual(u.followed_text({'version': NEW, 'pc': 5}, self.current),
                         '다른 PC가 쓰는 새 버전에 맞춰 켰습니다: {}'.format(NEW))
        strange = u.followed_text({'version': NEW, 'from': OLD, 'pc': 'PC\n\x07' + 'x' * 200}, self.current)
        self.assertNotIn('\n', strange)
        self.assertLess(len(strange), 120)

    def test_a_log_that_cannot_be_written_does_not_stop_the_start(self):
        self.app.append_log.side_effect = RuntimeError('no log yet')
        c = self.controller(followed={'from': OLD, 'version': NEW, 'pc': ''})
        self.assertIn('맞춰 켰습니다', c.message)
        del self.app.append_log
        self.controller(followed={'from': OLD, 'version': NEW, 'pc': ''})


class MarkerPlaceTests(storage_tests.Sandbox):
    def test_marker_sits_with_the_rest_of_the_shared_data(self):
        storage = self.storage()
        old = r'\\192.168.0.254\내부공유폴더\생산관리\일일 업무 보고\최지훈\지후니우스_인수인계'
        self.assertTrue(storage_tests.same(storage.update_marker(), old + '\\지후니우스_적용버전.json'))
        self.mark_moved(storage)
        storage.check()
        self.assertEqual(Path(storage.update_marker()), self.new / '지후니우스_적용버전.json')
        self.assertFalse((self.new / '지후니우스_적용버전.json').exists())      # 경로만 알려 줌(읽거나 만들지 않음)
        self.assertNotIn(storage.UPDATE_MARKER_NAME, list(storage.NEW_NAMES.values()) + [storage.MARKER_NAME, storage.READY_NAME])
        with patch.dict(os.environ, JIHUNIUS_UPDATE_MARKER=str(self.base / 'elsewhere.json')):
            self.assertEqual(storage.update_marker(), str(self.base / 'elsewhere.json'))


class StartTests(unittest.TestCase):
    """프로그램의 시작 코드가 표시 위치를 실행기와 화면 양쪽에 넘깁니다."""

    def test_launcher_and_window_both_get_the_marker_place(self):
        m = load_app()
        with patch.object(m.SuiteStorage, 'update_marker', return_value='M:/표시.json'):
            self.assertEqual(m.suite_update_marker(), 'M:/표시.json')
            with patch.object(m.SuiteUpdater, 'managed_context', return_value=None), \
                    patch.object(m.SuiteUpdater, 'launch', return_value=0) as launch:
                m.main()
            launch.assert_called_once()
            self.assertEqual(launch.call_args.kwargs, {'fleet': 'M:/표시.json'})
            self.assertEqual(launch.call_args.args[1:], (m.SUITE_APP_VERSION, m.sys.argv[1:]))
            context, app = {'test': True}, Mock()
            with patch.object(m.SuiteUpdater, 'managed_context', return_value=context), \
                    patch.object(m.SuiteUpdater, 'managed_lease', return_value=Mock()), \
                    patch.object(m.SuiteUpdater, 'attach') as attach, patch.object(m.SuiteUpdater, 'mark_ready'), \
                    patch.object(m, 'configure_windows_app_identity'), patch.object(m.SuiteStorage, 'startup_check'), \
                    patch.object(m.SuiteStorage, 'attach'), patch.object(m, 'IntegrationApp', return_value=app), \
                    patch('tkinter.Tk', return_value=Mock()):
                m.main()
            attach.assert_called_once_with(app, context, m.SUITE_APP_VERSION, fleet='M:/표시.json')

    def test_an_unknown_marker_place_only_turns_the_feature_off(self):
        m = load_app()
        with patch.object(m.SuiteStorage, 'update_marker', side_effect=RuntimeError('storage module missing')):
            self.assertIsNone(m.suite_update_marker())
        self.assertEqual(m.suite_update_marker(), m.SuiteStorage.update_marker())

    def test_built_program_carries_the_same_update_code(self):
        m = load_app()
        for name in ('follow_fleet', 'fleet_start', 'fleet_finish', 'fleet_release', 'publish_fleet', 'followed_text'):
            self.assertTrue(callable(getattr(m.SuiteUpdater, name)), name)
        self.assertEqual(m.SuiteStorage.UPDATE_MARKER_NAME, '지후니우스_적용버전.json')


@unittest.skipUnless(os.environ.get('DISPLAY') or os.name == 'nt', 'requires Tk display')
class RunningProgramTests(unittest.TestCase):
    """만들어진 프로그램의 실제 창에서: 배포된 최신 버전으로 켜져 있으면 스스로 표시를 남깁니다."""
    setUp = placement.MainWindowPlacementTests.setUp
    cleanup = placement.MainWindowPlacementTests.cleanup
    close_app = placement.MainWindowPlacementTests.close_app

    def start(self, stable_version=None, followed=None, share=True):
        import tkinter as tk
        m = self.m
        updater = m.SuiteUpdater
        origin = Path(self.tmp.name) / 'Jihunius' / 'app' / '지후니우스.pyw'
        origin.parent.mkdir(parents=True)
        origin.write_bytes((ROOT / 'apps/jihunius/app.pyw').read_bytes())
        store = updater.Store(updater.root_for(origin), origin, m.SUITE_APP_VERSION)
        current = store.prepare()
        nonce = 'c' * 32
        updater.write_json(store.root / 'session.json', {'nonce': nonce, 'current': current, 'pid': os.getpid(),
                                                         'base_version': store.base_version, 'supervisor_pid': os.getpid()})
        context = {'origin': str(origin), 'nonce': nonce, 'root': store.root, 'current': current,
                   'base_version': store.base_version, 'supervisor_pid': os.getpid(),
                   'followed': dict(followed, version=current['version']) if followed else None}
        folder = Path(self.tmp.name) / '공유폴더'
        if share:
            folder.mkdir()
        self.marker = folder / m.SuiteStorage.UPDATE_MARKER_NAME
        offered = dict(current, notes='안내문')
        if stable_version:                                       # 공개 배포 주소에는 다른 버전이 올라 있음
            offered.update(version=stable_version, path='releases/jihunius/{}/app.pyw'.format(stable_version), sha256='d' * 64)
        stable = json.dumps({'schema': 1, 'apps': {'jihunius': offered}}).encode()
        real = updater.check_offer
        self.stack.enter_context(patch.object(
            updater, 'check_offer', lambda value, rejected_sha=None: real(value, fetch=lambda *args: stable, rejected_sha=rejected_sha)))
        root = tk.Tk()
        app = m.IntegrationApp(root)
        self.apps.append(app)
        controller = updater.attach(app, context, m.SUITE_APP_VERSION, fleet=str(self.marker))
        updater.mark_ready(context)
        return app, controller, current

    def run_until(self, app, done, seconds=40):
        deadline = time.monotonic() + seconds
        while not done() and time.monotonic() < deadline:
            app.window.update()
            time.sleep(.01)
        return done()

    def test_program_on_the_released_latest_writes_the_marker_by_itself(self):
        app, controller, current = self.start(followed={'from': '2026.11.26.2', 'pc': '검사실 PC'})
        self.assertTrue(self.run_until(app, lambda: controller.fleet_done), controller.message)
        updater = self.m.SuiteUpdater
        written = json.loads(self.marker.read_text(encoding='utf-8'))
        self.assertEqual(written['release'], updater.fleet_compact(current))
        self.assertEqual(updater.fleet_release(written)['version'], self.m.SUITE_APP_VERSION)
        self.assertEqual(controller.origin_result['kind'], 'current')         # 원본은 이미 같은 버전
        self.assertEqual([p.name for p in self.marker.parent.iterdir()], [self.marker.name])
        # 따라온 PC였다면 작업 기록에 한 줄
        self.assertIn('다른 PC(검사실 PC)가 쓰는 새 버전에 맞춰 켰습니다: 2026.11.26.2 → {}\n'.format(current['version']),
                      app.log.get('1.0', 'end'))
        # 업데이트 창에서 확인
        controller.open(); app.window.update()
        self.assertIn('다른 PC는 다음에 켤 때 버튼을 누르지 않아도 이 버전으로 맞춰 켜집니다.', controller.status.get())
        self.assertEqual(controller.label.get(), '업데이트')                  # 머리줄 버튼은 예전 그대로
        controller.close_dialog()
        # 예전 버전인 다른 PC가 그 표시를 읽고 따라옵니다
        older = (ROOT / 'apps/jihunius/app.pyw').read_bytes().replace(
            "SUITE_APP_VERSION = '{}'".format(self.m.SUITE_APP_VERSION).encode(), b"SUITE_APP_VERSION = '2026.11.26.2'")
        other = Path(self.tmp.name) / 'pc-b' / '지후니우스.pyw'
        other.parent.mkdir()
        other.write_bytes(older)
        store = updater.Store(Path(self.tmp.name) / 'pc-b' / 'cache', other, '2026.11.26.2')
        before = store.prepare()
        self.assertEqual(before['version'], '2026.11.26.2')
        value, notice = updater.follow_fleet(store, before, updater.fleet_finish(updater.fleet_start(str(self.marker))),
                                             fetch=lambda *args: (ROOT / 'apps/jihunius/app.pyw').read_bytes())
        self.assertEqual(value['sha256'], current['sha256'])
        self.assertEqual(notice['from'], '2026.11.26.2')

    def test_program_that_is_not_the_released_latest_writes_nothing(self):
        for stable_version in ('2099.01.01.1', '2020.01.01.1'):               # 아직 업데이트 안 한 PC / 배포보다 앞선 검토용
            app, controller, _current = self.start(stable_version=stable_version)
            self.assertTrue(self.run_until(app, lambda: controller.origin_result is not None))
            self.assertFalse(controller.fleet_done)
            self.assertFalse(self.marker.exists())
            self.assertNotIn('맞춰 켰습니다', app.log.get('1.0', 'end'))
            self.close_app(app)
            import shutil
            shutil.rmtree(Path(self.tmp.name) / 'Jihunius')
            shutil.rmtree(self.marker.parent)

    def test_unreachable_share_only_shows_a_note_in_the_update_window(self):
        app, controller, _current = self.start(share=False)
        self.assertTrue(self.run_until(app, lambda: controller.fleet_result is not None))
        self.assertEqual(controller.fleet_result, 'failed')
        self.assertFalse(controller.fleet_done)
        self.assertEqual(controller.origin_result['kind'], 'current')
        self.assertEqual(controller.label.get(), '업데이트')                  # 노란 알림을 띄우지 않음
        self.assertFalse(self.marker.parent.exists())
        controller.open(); app.window.update()
        self.assertIn('공유폴더에 이 버전을 알리지 못했습니다', controller.status.get())
        controller.close_dialog()


if __name__ == '__main__':
    unittest.main()

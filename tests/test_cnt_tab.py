"""드라이브 정리의 CNT 탭(사용자 요청 2026-12-10).

- CNT 탭을 고르면 가운데 번호 칸이 CNT 번호 칸, 실행 버튼이 CNT 가져오기가 된다.
- 번호를 넣으면 CNC와 같은 NC프로그램 폴더(연도·날짜 폴더)에서 찾아 G:\\에 **내용 그대로**, 이름은 O5001처럼 .nc 없이 넣는다.
- 입력한 순서대로 연속가공.nc에 'M98 P5001' 줄을 적는다(사용자가 준 파일과 같은 모양).
- '@932 = 8.5 (End Position)' 값이 15를 넘는 파일은 가공하면 안 되므로 넣지 않고 팝업으로 알린다(연속가공에서도 뺀다).
- 가져오기는 아무것도 지우지 않는다. 비우기를 누를 때만 O5001 꼴의 파일을 지우고 폴더·다른 파일은 둔다.
  O1113은 비우기를 눌러도 남긴다("1113은 안지우고 그냥 냅두게").
- CNT 탭의 목록에는 O5001 꼴의 파일만 보인다.
- CNC 탭의 동작은 예전 그대로다.
"""
import hashlib
import os
import queue
import tempfile
import time
import tkinter as tk
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import test_main_window_placement as placement
from test_host_stability import load_app, host

# 사용자가 보낸 연속가공.nc 그대로(줄 끝 CRLF, 마지막 % 뒤에 줄바꿈 없음).
USER_LIST = b'%\r\n\r\nM98 P5024\r\nM98 P5026\r\nM98 P5031\r\n\r\nM30\r\n%'


def program(end_position='8.5', head=b''):
    """사용자가 보낸 O5027-10.3.nc(e.DENT Plus 출력, cp949)의 머리와 @932를 쓰는 줄을 본뜬 짧은 프로그램.

    CNC용 수정 규칙이 건드릴 만한 글자(A9.7, X-15.25, M11 구간)도 넣어 '내용 그대로'를 확인한다.
    """
    assign = b'' if end_position is None else b'@932 = ' + end_position.encode('ascii') + b' (End Position)\r\n'
    return (b'(e.DENT Plus by Hankookcns)\r\n(2026-12-10 \xbf\xc0\xc8\xc4 1:35:24)\r\n \r\n' + head + assign
            + b'@933=@932+4.55(Part Length)\r\n\r\nN1 (T4 D4*90ZXZ)\r\nG0 G17 G40 G80 G90\r\n'
              b'G99 G83 R41. Z32.25-@932  F200. Q.3\r\nG52 X@978 Y@1018\r\nG0 G54 G95 Y0. X40.-@932 B-90.\r\n'
              b'G0X-15.25Y21.0 (A9.7)\r\nG300\r\nG50\r\nM5\r\nM11\r\nG0X1.\r\nM200\r\nM20\r\nM10\r\n'
              b'@935=@933 +@940\r\nM80 R@935\r\n \r\nM30\r\n%\r\n')


def files(folder):
    return {str(path.relative_to(folder)): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted(Path(folder).rglob('*')) if path.is_file()}


def tree(folder):
    return sorted(str(path.relative_to(folder)) + ('/' if path.is_dir() else '') for path in Path(folder).rglob('*'))


class CntRulesTests(unittest.TestCase):
    """화면 없이: 이름 꼴, @932 읽기, 연속가공.nc 모양, 번호 읽기."""

    @classmethod
    def setUpClass(cls):
        cls.m = load_app()

    def test_list_file_is_byte_for_byte_the_file_the_user_sent(self):
        m = self.m
        self.assertEqual(m.generate_cnt_list(['5024', '5026', '5031']), USER_LIST)
        self.assertEqual(m.CNT_LIST_FILENAME, '연속가공.nc')
        # 같은 번호를 두 번 넣으면 두 번 부른다(3999와 같게), 순서는 넣은 그대로.
        self.assertEqual(m.generate_cnt_list(['9001', '5001', '9001']),
                         b'%\r\n\r\nM98 P9001\r\nM98 P5001\r\nM98 P9001\r\n\r\nM30\r\n%')

    def test_only_o_and_four_digits_without_extension_counts_as_a_cnt_program_name(self):
        m = self.m
        for name in ('O5001', 'O9001', 'o5001', 'O0001'):
            self.assertTrue(m.is_cnt_program_name(name), name)
        for name in ('O5008.nc', 'O5001.NC', '5001', 'O501', 'O50011', 'O5001-10.3', 'O5001 ', ' O5001', 'MAIN', 'MAIN.nc',
                     '연속가공', '연속가공.nc', '영점.nc', '23.nc', 'O1113.txt', 'CNT.py', '수정10.30.py', 'OO5001', 'P5001',
                     'O5001\n'):
            self.assertFalse(m.is_cnt_program_name(name), repr(name))

    def test_end_position_is_read_from_the_assignment_line_only(self):
        m = self.m
        self.assertEqual(m.cnt_end_positions(program('8.5')), [8.5])            # 쓰는 줄(-@932, @933=@932+…)은 세지 않음
        self.assertEqual(m.cnt_end_positions(program(None)), [])                 # 대입 줄이 없으면 빈 목록
        for text, expected in (('15', 15.0), ('15.', 15.0), ('15.0', 15.0), ('15.001', 15.001), ('16', 16.0),
                               ('.5', 0.5), ('+7.25', 7.25), ('-3', -3.0), ('0', 0.0)):
            self.assertEqual(m.cnt_end_positions(program(text)), [expected], text)
        for raw, expected in ((b'@932=16.5(End Position)\r\n', [16.5]), (b'@932\t=\t9.\r\n', [9.0]),
                              (b'N10 @932 = 12.5\r\n', [12.5]), (b'@932 = 8.5 ; end\r\n', [8.5]),
                              (b'@932 = 8.5\n@932 = 15.5\n', [8.5, 15.5]),          # 두 번 적혀 있으면 둘 다
                              (b'@932 = @940+1 (End Position)\r\n', [None]),        # 숫자가 아니면 '읽지 못함'
                              (b'@932 = 8.5.1\r\n', [None]), (b'@932 = \r\n', [None]), (b'@932 = 1e3\r\n', [None]),
                              (b'@9320 = 99\r\n@1932 = 99\r\nX40.-@932\r\n@933=@932+4.55\r\n', []),
                              (b'IF @932 == 99\r\n', [])):
            self.assertEqual(m.cnt_end_positions(raw), expected, raw)
        self.assertEqual(m.CNT_END_POSITION_LIMIT, 15.0)

    def test_cnt_numbers_accept_3999_while_the_cnc_list_name_stays_reserved(self):
        m = self.m
        self.assertEqual(m.parse_numbers('5024\nO5026, 5031 9001', reserved=()), ['5024', '5026', '5031', '9001'])
        self.assertEqual(m.parse_numbers('3999', reserved=()), ['3999'])
        with self.assertRaises(m.WorkError):
            m.parse_numbers('3999')                                             # CNC 쪽은 예전 그대로
        with self.assertRaises(m.WorkError):
            m.parse_numbers('50241', reserved=())

    def test_cnt_looks_at_g_and_h_and_cnc_keeps_f_then_g(self):
        # 사용자 요청 2026-12-10: "오른쪽자리는 H드라이브로 뜨는데 … CNT디스플레이에 내부 내용이 안보여서".
        m = self.m
        self.assertEqual(m.CNT_DESTINATION_CANDIDATES, ('G:/', 'H:/'))
        self.assertEqual(m.DESTINATION_CANDIDATES, ('F:/', 'G:/'))
        with tempfile.TemporaryDirectory() as folder:
            first, card = Path(folder) / 'f', Path(folder) / 'g'
            first.mkdir(); card.mkdir()
            with patch.object(m, 'DESTINATION_CANDIDATES', (str(first), str(card))), \
                 patch.object(m, 'get_drive_type', return_value=2):
                self.assertEqual(m.select_destination(), first.resolve())       # CNC: 앞의 것 먼저(예전 그대로)
                self.assertEqual(m.select_destination((str(card),)), card.resolve())
            with patch.object(m, 'get_drive_type', return_value=1):
                with self.assertRaises(m.WorkError) as caught:
                    m.select_destination(m.CNT_DESTINATION_CANDIDATES)
                self.assertEqual(str(caught.exception), 'G:\\ 또는 H:\\에 CNT USB를 연결해 주세요.')
                with self.assertRaises(m.WorkError) as caught:
                    m.select_cnt_destination()
                self.assertEqual(str(caught.exception), 'G:\\ 또는 H:\\에 CNT USB를 연결해 주세요.')
                with self.assertRaises(m.WorkError) as caught:
                    m.select_destination()
                self.assertEqual(str(caught.exception), 'F:\\ 또는 G:\\에 이동식 드라이브를 연결해 주세요.')

    def test_cnt_usb_is_found_on_h_and_told_apart_from_another_drive_on_g(self):
        m = self.m
        with tempfile.TemporaryDirectory() as folder:
            g, h = Path(folder) / 'g', Path(folder) / 'h'
            plugged = set()
            with patch.object(m, 'CNT_DESTINATION_CANDIDATES', (str(g), str(h))), \
                 patch.object(m, 'get_drive_type', side_effect=lambda path: 2 if Path(path).name in plugged else 1):
                g.mkdir(); h.mkdir()
                plugged.add('h')                                                   # 오른쪽 자리: USB 가 H:\ 로만 잡힘
                self.assertEqual(m.select_cnt_destination(), h.resolve())
                plugged.clear(); plugged.add('g')                                  # 왼쪽 자리: G:\
                self.assertEqual(m.select_cnt_destination(), g.resolve())
                plugged.add('h')                                                   # 둘 다 꽂힘, 어느 쪽에도 연속가공.nc 없음
                self.assertEqual(m.select_cnt_destination(), g.resolve())
                (h / m.CNT_LIST_FILENAME).write_bytes(b'%')                        # 연속가공.nc 가 있는 쪽이 CNT USB
                self.assertEqual(m.select_cnt_destination(), h.resolve())
                (g / m.CNT_LIST_FILENAME).write_bytes(b'%')                        # 양쪽 다 있으면 앞의 것
                self.assertEqual(m.select_cnt_destination(), g.resolve())
                (g / m.CNT_LIST_FILENAME).unlink(); (g / m.CNT_LIST_FILENAME).mkdir()   # 같은 이름의 폴더는 아님
                self.assertEqual(m.select_cnt_destination(), h.resolve())


class CntBatchTests(unittest.TestCase):
    """화면 없이: 가져오기(run_cnt_batch)와 비우기(empty_cnt_programs)가 드라이브에 남기는 것."""

    def setUp(self):
        self.m = load_app()
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name)
        self.day = base / 'nc' / '★ 2026' / '12월' / '12.10'
        (self.day / '하위').mkdir(parents=True)
        self.card = base / 'card'
        self.card.mkdir()
        for patcher in (patch.object(self.m, 'validate_fixed_destination'),
                        patch.object(self.m, 'print', create=True, new=lambda *args, **kwargs: None)):
            patcher.start(); self.addCleanup(patcher.stop)

    def put(self, name, data):
        path = self.day / name
        path.write_bytes(data)
        return path

    def furnish_card(self):
        """사용자의 G:\\ 사진처럼: 폴더, O번호가 아닌 파일, 예전 O번호 파일."""
        (self.card / 'CNT').mkdir(); (self.card / 'CNT' / 'O7777').write_bytes(b'inside a folder')
        (self.card / '수정폴더').mkdir()
        (self.card / 'O4321').mkdir()                                           # 이름이 O번호인 '폴더'
        for name in ('MAIN', 'MAIN.nc', '23.nc', '영점.nc', '연속가공', 'CNT.py', '수정10.30.py', 'O5008.nc',
                     '2파이10', 'O1113.txt', '5001', 'O50011'):
            (self.card / name).write_bytes(('keep ' + name).encode('utf-8'))
        for name in ('O5002', 'O9001', 'o9003'):
            (self.card / name).write_bytes(('old ' + name).encode('utf-8'))
        (self.card / 'O1113').write_bytes(b'keep O1113')                         # 비우기를 눌러도 남기는 번호

    def test_files_go_in_unchanged_without_extension_and_the_list_follows_the_typed_order(self):
        m = self.m
        first = self.put('O5024-10.3.nc', program('8.5'))
        second = self.put('하위/O5026 고객.nc', program('15'))                   # 15는 넘지 않은 것
        third = self.put('O5031.NC', program('0.5'))
        self.put('O5099.nc', program('3'))                                       # 넣지 않은 번호는 가져오지 않음
        self.furnish_card()
        (self.card / 'O5024').write_bytes(b'older copy')                         # 같은 이름은 새 것으로 바뀜(CNC와 같게)
        (self.card / '연속가공.nc').write_bytes(b'older list')
        before, sources = files(self.card), files(self.day)
        result = m.run_cnt_batch([self.day], self.card, ['5031', '5024', '5026', '5024'], popup=False)
        after = files(self.card)
        self.assertEqual((self.card / 'O5031').read_bytes(), third.read_bytes())  # 한 글자도 고치지 않음
        self.assertEqual((self.card / 'O5024').read_bytes(), first.read_bytes())
        self.assertEqual((self.card / 'O5026').read_bytes(), second.read_bytes())
        self.assertIn(b'A9.7', (self.card / 'O5024').read_bytes())               # CNC용 수정 규칙은 적용하지 않음
        self.assertIn(b'X-15.25', (self.card / 'O5024').read_bytes())
        self.assertNotIn(b'G4U2.0', (self.card / 'O5024').read_bytes())
        self.assertEqual((self.card / '연속가공.nc').read_bytes(),
                         b'%\r\n\r\nM98 P5031\r\nM98 P5024\r\nM98 P5026\r\nM98 P5024\r\n\r\nM30\r\n%')
        # 바뀐 것은 가져온 세 파일과 연속가공.nc뿐. 폴더·다른 파일·예전 O번호 파일은 그대로(가져오기는 지우지 않음).
        changed = {name for name in set(before) | set(after) if before.get(name) != after.get(name)}
        self.assertEqual(changed, {'O5024', 'O5026', 'O5031', '연속가공.nc'})
        self.assertEqual((self.card / '연속가공').read_bytes(), 'keep 연속가공'.encode('utf-8'))
        self.assertTrue((self.card / 'O4321').is_dir())
        self.assertFalse((self.card / 'O3999').exists())                         # CNC의 리스트 파일은 만들지 않음
        self.assertEqual(files(self.day), sources)                               # 원본은 그대로
        self.assertEqual((result['blocked'], result['missing_numbers'], result['alarms']), ([], [], []))
        self.assertEqual(result['listed_numbers'], ['5031', '5024', '5026', '5024'])
        self.assertEqual(m.cnt_warnings(result), [])
        self.assertEqual([path.name for path in self.card.iterdir() if path.name.startswith('.')], [])   # 임시 파일 없음

    def test_a_program_over_15_is_not_put_on_the_drive_and_is_left_out_of_the_list(self):
        m = self.m
        self.put('O5024.nc', program('8.5'))
        over = self.put('O5027-10.3.nc', program('15.5'))
        self.put('O5031.nc', program('16'))
        (self.card / 'O5027').write_bytes(b'older copy of 5027')                 # 예전에 넣어 둔 것은 건드리지 않음
        result = m.run_cnt_batch([self.day], self.card, ['5024', '5027', '5031', '5027'], popup=False)
        self.assertEqual(sorted(path.name for path in self.card.iterdir()), ['O5024', 'O5027', '연속가공.nc'])
        self.assertEqual((self.card / 'O5027').read_bytes(), b'older copy of 5027')
        self.assertEqual((self.card / '연속가공.nc').read_bytes(), b'%\r\n\r\nM98 P5024\r\n\r\nM30\r\n%')
        self.assertEqual([(entry['number'], entry['source'], entry['value']) for entry in result['blocked']],
                         [('5027', over.resolve(), 15.5), ('5031', (self.day / 'O5031.nc').resolve(), 16.0)])
        self.assertEqual(result['missing_numbers'], [])                          # 막힌 번호는 '못 찾음'이 아님
        warnings = m.cnt_warnings(result)
        self.assertEqual(len(warnings), 1)
        self.assertIn('@932(End Position)가 15를 넘어 가공하면 안 됩니다.', warnings[0])
        self.assertIn('O5027-10.3.nc → @932 = 15.5', warnings[0])
        self.assertIn('O5031.nc → @932 = 16', warnings[0])
        self.assertIn('연속가공.nc에서도 뺐습니다', warnings[0])

    def test_when_every_number_is_over_15_nothing_on_the_drive_changes(self):
        m = self.m
        self.put('O5027.nc', program('20'))
        self.furnish_card()
        (self.card / '연속가공.nc').write_bytes(USER_LIST)
        before = files(self.card)
        result = m.run_cnt_batch([self.day], self.card, ['5027'], popup=False)
        self.assertEqual(files(self.card), before)
        self.assertEqual((result['listed_numbers'], result['list_created']), ([], False))
        self.assertEqual(len(result['blocked']), 1)
        self.assertIn('O5027.nc → @932 = 20', m.cnt_warnings(result)[0])

    def test_exactly_15_passes_and_any_assignment_over_15_blocks(self):
        m = self.m
        self.put('O5001.nc', program('15.0'))
        self.put('O5002.nc', program('15.0001'))
        self.put('O5003.nc', program('8.5', head=b'@932 = 15.5\r\n'))             # 두 번 적혀 있고 하나가 넘음
        result = m.run_cnt_batch([self.day], self.card, ['5001', '5002', '5003'], popup=False)
        self.assertEqual(sorted(path.name for path in self.card.iterdir()), ['O5001', '연속가공.nc'])
        self.assertEqual([(entry['number'], entry['value']) for entry in result['blocked']],
                         [('5002', 15.0001), ('5003', 15.5)])

    def test_a_number_that_is_not_found_stays_in_the_list_and_is_reported_like_cnc(self):
        m = self.m
        self.put('O5024.nc', program('8.5'))
        result = m.run_cnt_batch([self.day], self.card, ['5024', '5555'], popup=False)
        self.assertEqual(sorted(path.name for path in self.card.iterdir()), ['O5024', '연속가공.nc'])
        self.assertEqual((self.card / '연속가공.nc').read_bytes(), b'%\r\n\r\nM98 P5024\r\nM98 P5555\r\n\r\nM30\r\n%')
        self.assertEqual(result['missing_numbers'], ['5555'])
        warnings = m.cnt_warnings(result)
        self.assertEqual(len(warnings), 1)
        self.assertIn('O5555', warnings[0])
        self.assertIn('연속가공.nc에 포함했지만 프로그램 파일은 가져오지 못했습니다', warnings[0])
        self.assertNotIn('O3999', warnings[0])

    def test_a_program_whose_end_position_cannot_be_read_is_put_in_with_a_warning(self):
        m = self.m
        self.put('O5024.nc', program(None))                                      # @932 대입 줄이 없음
        self.put('O5026.nc', program('@940+1'))                                  # 숫자가 아님
        result = m.run_cnt_batch([self.day], self.card, ['5024', '5026'], popup=False)
        self.assertEqual(sorted(path.name for path in self.card.iterdir()), ['O5024', 'O5026', '연속가공.nc'])
        self.assertEqual(result['blocked'], [])
        self.assertEqual(len(result['alarms']), 2)
        for name, alarm in zip(('O5024.nc', 'O5026.nc'), m.cnt_warnings(result)):
            self.assertIn(name, alarm)
            self.assertIn('15 초과 여부를 확인하지 못했습니다', alarm)

    def test_the_same_number_in_two_places_asks_which_one_like_cnc(self):
        m = self.m
        one = self.put('O5024.nc', program('8.5'))
        two = self.put('하위/O5024-수정.nc', program('9.5'))
        asked = []

        def chooser(number, paths):
            asked.append((number, list(paths)))
            return paths[1]
        m.run_cnt_batch([self.day], self.card, ['5024'], chooser=chooser, popup=False)
        self.assertEqual(asked, [('5024', [one.resolve(), two.resolve()])])
        self.assertEqual((self.card / 'O5024').read_bytes(), two.read_bytes())
        with self.assertRaises(m.WorkError):
            m.run_cnt_batch([self.day], self.card, ['5024'], chooser=lambda number, paths: None, popup=False)

    def test_a_missing_day_folder_stops_before_anything_is_written(self):
        m = self.m
        self.furnish_card()
        before = files(self.card)
        with self.assertRaises(m.WorkError) as caught:
            m.run_cnt_batch([self.day.parent / '12.09'], self.card, ['5024'], popup=False)
        self.assertIn('검색 폴더를 찾을 수 없습니다', str(caught.exception))
        self.assertEqual(files(self.card), before)

    def test_cnt_import_is_checked_against_g_only(self):
        m = self.m
        self.put('O5024.nc', program('8.5'))
        m.run_cnt_batch([self.day], self.card, ['5024'], popup=False)
        m.validate_fixed_destination.assert_called_with(self.card.resolve(), m.CNT_DESTINATION_CANDIDATES)
        m.empty_cnt_programs(self.card)
        m.validate_fixed_destination.assert_called_with(self.card.resolve(), m.CNT_DESTINATION_CANDIDATES)

    def test_empty_deletes_only_o_number_files_and_keeps_folders_and_everything_else(self):
        m = self.m
        self.furnish_card()
        (self.card / '연속가공.nc').write_bytes(USER_LIST)
        before = tree(self.card)
        kept = files(self.card)
        result = m.empty_cnt_programs(self.card)
        self.assertEqual(result, {'cleared_entries': 3})
        self.assertEqual(sorted(set(before) - set(tree(self.card))), ['O5002', 'O9001', 'o9003'])
        after = files(self.card)
        self.assertEqual(after, {name: digest for name, digest in kept.items() if name not in ('O5002', 'O9001', 'o9003')})
        self.assertTrue((self.card / 'O4321').is_dir())                          # 이름이 O번호여도 폴더는 지우지 않음
        self.assertTrue((self.card / 'CNT' / 'O7777').is_file())                 # 폴더 안의 것도 그대로
        for name in ('O5008.nc', '연속가공.nc', '연속가공', 'MAIN', 'MAIN.nc', '5001', 'O50011', '수정10.30.py'):
            self.assertTrue((self.card / name).is_file(), name)
        self.assertEqual((self.card / 'O1113').read_bytes(), b'keep O1113')      # 1113은 O번호 파일이어도 남김
        self.assertEqual(m.empty_cnt_programs(self.card), {'cleared_entries': 0})  # 한 번 더 눌러도 그대로
        self.assertEqual(files(self.card), after)

    def test_empty_keeps_o1113_in_either_letter_case_and_nothing_else(self):
        m = self.m
        self.assertEqual(m.CNT_KEEP_NUMBERS, ('1113',))
        for name in ('O1113', 'o1113'):
            self.assertTrue(m.is_cnt_kept_name(name), name)
        for name in ('O1112', 'O1114', 'O0113', 'O1113.nc', '1113', 'O11130', 'O3111'):
            self.assertFalse(m.is_cnt_kept_name(name), name)
        for name in ('O1112', 'O1114', 'O5001'):
            (self.card / name).write_bytes(b'x')
        (self.card / 'o1113').write_bytes(b'keep me')
        self.assertEqual(m.empty_cnt_programs(self.card), {'cleared_entries': 3})
        self.assertEqual(tree(self.card), ['o1113'])
        self.assertEqual((self.card / 'o1113').read_bytes(), b'keep me')
        self.assertEqual(m.empty_cnt_programs(self.card), {'cleared_entries': 0})  # 1113만 남았을 때 눌러도 그대로
        self.assertEqual(tree(self.card), ['o1113'])

    def test_empty_never_adds_the_cnc_modifier_script(self):
        m = self.m
        (self.card / 'O5002').write_bytes(b'x')
        with patch.object(m, 'sync_card_modifier') as sync:
            m.empty_cnt_programs(self.card)
        sync.assert_not_called()
        self.assertEqual(list(self.card.iterdir()), [])

    def test_cnc_import_and_list_are_exactly_as_before(self):
        """CNC 쪽 함수에 덧붙인 선택 인자(list_file, list_label)를 주지 않으면 결과가 예전과 같다."""
        m = self.m
        cnc = self.day / 'O1482 고객.nc'
        cnc.write_bytes('%\r\nO1482\r\nG0X-15.25Y21.0\r\nM11\r\nG1X-14.6F0.02\r\nM30\r\n%\r\n'.encode('utf-8'))
        result = m.run_batch([self.day], self.card, ['1482', '1500'], popup=False, mode=m.MODE_BOTH)
        self.assertEqual(sorted(path.name for path in self.card.iterdir()), ['O1482', 'O3999'])
        self.assertEqual((self.card / 'O3999').read_bytes(), m.generate_o3999(['1482', '1500']))
        self.assertIn(b'X-14.25', (self.card / 'O1482').read_bytes())            # CNC는 수정 규칙이 적용된 복사본
        self.assertEqual(result['missing_numbers'], ['1500'])
        self.assertIn('O3999에 포함했지만', m.missing_program_warnings(['1500'])[0])
        self.assertFalse((self.card / '연속가공.nc').exists())


class CntListingTests(unittest.TestCase):
    """목록 읽기: CNT 탭은 CNT USB(G:\\ 또는 H:\\)의 O번호 파일만 보여 준다. CNC 탭은 예전 그대로."""

    def setUp(self):
        self.m = load_app()
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / 'CNT').mkdir(); (self.root / 'O4321').mkdir()
        for name in ('O9001', 'O5002', 'o5003', 'MAIN.nc', '연속가공.nc', 'O5008.nc', '수정10.30.py', '5001'):
            (self.root / name).write_bytes(b'x')

    def test_cnt_snapshot_lists_only_o_number_files(self):
        m = self.m
        with patch.object(m, 'select_cnt_destination', return_value=self.root) as select:
            snapshot = m.read_drive_snapshot(cnt=True)
        select.assert_called_once_with()
        self.assertEqual(snapshot['labels'], ['O5002', 'o5003', 'O9001'])
        self.assertEqual(snapshot['paths'], [self.root / 'O5002', self.root / 'o5003', self.root / 'O9001'])
        self.assertTrue(snapshot['status'].endswith('연결됨 · O번호 파일 3개'))
        self.assertIsNone(snapshot['modifier_signature'])
        for path in (self.root / 'O5002', self.root / 'o5003', self.root / 'O9001'):
            path.unlink()
        with patch.object(m, 'select_cnt_destination', return_value=self.root):
            snapshot = m.read_drive_snapshot(cnt=True)
        self.assertEqual((snapshot['labels'], snapshot['paths']), ([], []))
        self.assertTrue(snapshot['status'].endswith('연결됨 · O번호 파일 없음'))
        with patch.object(m, 'select_destination', side_effect=m.WorkError('none')):
            snapshot = m.read_drive_snapshot(cnt=True)
        self.assertEqual((snapshot['destination'], snapshot['status']), (None, 'G:\\ / H:\\ 연결 대기'))

    def test_cnc_snapshot_is_exactly_as_before(self):
        m = self.m
        with patch.object(m, 'select_destination', return_value=self.root) as select:
            snapshot = m.read_drive_snapshot()
        select.assert_called_once_with()                                         # 예전처럼 인자 없이(F:\ 우선, 없으면 G:\)
        self.assertEqual(snapshot['labels'], ['[폴더] CNT', '[폴더] O4321', '5001', 'MAIN.nc', 'O5002', 'o5003',
                                              'O5008.nc', 'O9001', '수정10.30.py', '연속가공.nc'])
        self.assertTrue(snapshot['status'].endswith('연결됨 · 파일 8개 · 폴더 2개'))
        self.assertIsNotNone(snapshot['modifier_signature'])
        with patch.object(m, 'select_destination', side_effect=m.WorkError('none')):
            self.assertEqual(m.read_drive_snapshot()['status'], '드라이브 연결 대기')

    def deliver(self, app):
        while True:
            event = app.events.get(timeout=2)
            if event[0] == 'drive_listing':
                app.finish_drive_listing(*event[1:])
            elif event[0] == 'drive_refreshed':
                app.finish_drive_refresh(*event[1:])
                return

    def test_refresh_follows_the_tab_and_the_cnt_tab_never_touches_the_modifier_script(self):
        m = self.m
        app = host(m)
        app.drive_tab = m.DRIVE_TAB_CNT
        with patch.object(m, 'select_cnt_destination', return_value=self.root) as select, \
             patch.object(m, 'select_destination') as plain_select, \
             patch.object(m, 'sync_card_modifier') as sync:
            app.refresh_destination()
            self.deliver(app)
            select.assert_called_with()
            plain_select.assert_not_called()                                     # CNC 용 고르기(F:\ 우선)는 쓰지 않음
            self.assertEqual(app.destination, self.root)
            self.assertEqual(app.drive_contents.items, ['O5002', 'o5003', 'O9001'])
            self.assertEqual(app.empty_button.options['text'], 'O번호 파일 비우기')
            for callback in app.window.idle:                                     # 새로고침 뒤에 잡힌 수정 스크립트 확인
                callback()
            self.assertFalse(app.busy)
            sync.assert_not_called()
            self.assertEqual(sorted(path.name for path in self.root.iterdir() if path.name.startswith('수정')),
                             ['수정10.30.py'])
        # CNC 탭(탭 값이 아예 없는 예전 상태 포함)은 예전 그대로 전체 목록.
        plain = host(m)
        with patch.object(m, 'select_destination', return_value=self.root) as select:
            plain.refresh_destination()
            self.deliver(plain)
            select.assert_called_with()
        self.assertEqual(len(plain.drive_contents.items), 10)
        self.assertIn('드라이브 비우기', plain.empty_button.options['text'])

    def test_an_old_tab_result_is_dropped_when_the_tab_changes_mid_read(self):
        m = self.m
        app = host(m)
        with patch.object(m, 'select_destination', return_value=self.root):
            app.refresh_destination()                                            # CNC 탭에서 읽기 시작
            events = []
            while True:
                event = app.events.get(timeout=2)
                events.append(event)
                if event[0] == 'drive_refreshed':
                    break
            app.drive_tab = m.DRIVE_TAB_CNT                                      # 그 사이 CNT 탭으로
            app.refresh_destination(invalidate=True)
            for event in events:                                                 # 늦게 도착한 CNC 탭의 결과
                if event[0] == 'drive_listing':
                    app.finish_drive_listing(*event[1:])
                else:
                    app.finish_drive_refresh(*event[1:])
            self.assertEqual(app.drive_contents.items, [])                       # CNC 목록이 CNT 탭에 뜨지 않음
            self.assertIsNone(app.destination)
            self.deliver(app)
        self.assertEqual(app.drive_contents.items, ['O5002', 'o5003', 'O9001'])


@unittest.skipUnless(os.environ.get('DISPLAY') or os.name == 'nt', 'requires Tk display')
class CntTabTests(unittest.TestCase):
    """실제 창: 탭을 바꿨을 때의 화면과 버튼이 하는 일."""
    setUp = placement.MainWindowPlacementTests.setUp
    cleanup = placement.MainWindowPlacementTests.cleanup
    close_app = placement.MainWindowPlacementTests.close_app

    def launch(self):
        root = tk.Tk()
        app = self.m.IntegrationApp(root)
        self.apps.append(app)
        app.messagebox = Mock()
        base = Path(self.tmp.name)
        self.base, self.card = base / 'nc', base / 'card'
        self.day = self.base / '★ 2026' / '12월' / '12.10'
        self.day.mkdir(parents=True)
        self.card.mkdir()
        app.program_base_root = str(self.base)
        app.year_input.delete(0, 'end'); app.year_input.insert(0, '2026')
        app.folder_input.delete(0, 'end'); app.folder_input.insert(0, '12.10')
        app.destination = self.card
        root.update()
        return app

    def to_cnt(self, app):
        app.drive_tab_buttons[self.m.DRIVE_TAB_CNT].invoke()
        app.window.update()
        app.destination = self.card                                              # 새로고침은 이 틀에서 막아 두었으므로 직접
        app.refresh_destination.reset_mock()

    def wait(self, app, condition, seconds=10):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            app.window.update()
            if condition():
                return
            time.sleep(.01)
        self.fail('시간 안에 끝나지 않았습니다')

    def screen(self, app):
        return dict(tabs={key: str(button.cget('style')) for key, button in app.drive_tab_buttons.items()},
                    title=str(app.number_title.cget('text')), run=str(app.import_button.cget('text')),
                    empty=str(app.empty_button.cget('text')),
                    modes=[str(button.cget('state')) for button in app.mode_buttons],
                    dates=(str(app.folder_input.cget('state')), str(app.year_input.cget('state'))),
                    single=str(app.single_import_button.cget('state')), mode=app.mode.get())

    def test_starts_on_cnc_and_the_cnt_tab_turns_the_number_box_and_buttons_into_cnt_ones(self):
        m = self.m
        app = self.launch(); root = app.window
        self.assertEqual(app.drive_tab, m.DRIVE_TAB_CNC)
        self.assertEqual([str(button.cget('text')) for button in app.drive_tab_buttons.values()], ['CNC', 'CNT'])
        cnc = self.screen(app)
        self.assertEqual(cnc, dict(tabs={'cnc': 'Selected.AppTab.TButton', 'cnt': 'AppTab.TButton'}, title='프로그램 번호',
                                   run='파일 + 리스트 만들기', empty='드라이브 비우기', modes=['normal'] * 3,
                                   dates=('normal', 'normal'), single='normal', mode=m.MODE_BOTH))
        app.single_import.open(); root.update()
        self.to_cnt(app)
        self.assertEqual(app.drive_tab, m.DRIVE_TAB_CNT)
        self.assertEqual(self.screen(app), dict(
            tabs={'cnc': 'AppTab.TButton', 'cnt': 'Selected.AppTab.TButton'}, title='CNT 번호', run='CNT 가져오기 → USB',
            empty='O번호 파일 비우기', modes=['disabled'] * 3, dates=('normal', 'normal'), single='disabled',
            mode=m.MODE_BOTH))
        self.assertFalse(app.single_import.visible())                            # 하나만 가져오기(CNC용)는 닫힘
        self.assertEqual(app.drive_contents_status.get(), 'G:\\ / H:\\ 연결 대기')
        app.drive_tab_buttons[m.DRIVE_TAB_CNC].invoke(); root.update()
        self.assertEqual(self.screen(app), cnc)                                  # 돌아오면 예전 화면 그대로
        self.assertEqual(app.drive_contents_status.get(), '드라이브 연결 대기')

    def test_switching_tabs_drops_the_old_drive_and_reads_again(self):
        app = self.launch(); root = app.window
        app.display_drive_snapshot(dict(destination=self.card, labels=['[폴더] CNT', 'MAIN.nc', 'O5001'],
                                        paths=[self.card / 'CNT', self.card / 'MAIN.nc', self.card / 'O5001'],
                                        status='연결됨'))
        app.card_modifier_signature = ('seen',)
        app.refresh_destination.reset_mock()
        app.drive_tab_buttons[self.m.DRIVE_TAB_CNT].invoke(); root.update()
        self.assertIsNone(app.destination)                                       # 앞 탭의 드라이브로 CNT 작업이 시작되지 않게
        self.assertEqual((app.drive_contents.size(), app.drive_item_paths), (0, []))
        self.assertIsNone(app.card_modifier_signature)
        app.refresh_destination.assert_called_once_with(invalidate=True)
        app.refresh_destination.reset_mock()
        app.drive_tab_buttons[self.m.DRIVE_TAB_CNT].invoke(); root.update()      # 같은 탭을 또 눌러도 아무 일 없음
        app.refresh_destination.assert_not_called()

    def test_cnt_tab_keeps_the_date_boxes_open_even_when_list_only_mode_was_selected(self):
        m = self.m
        app = self.launch(); root = app.window
        app.mode.set(m.MODE_LIST); app.update_mode(); root.update()
        self.assertEqual(self.screen(app)['dates'], ('disabled', 'disabled'))    # CNC의 리스트만 만들기: 예전 그대로
        self.to_cnt(app)
        self.assertEqual(self.screen(app)['dates'], ('normal', 'normal'))
        app.set_busy(True, '작업 중'); root.update()
        self.assertEqual(self.screen(app)['dates'], ('disabled', 'disabled'))
        self.assertEqual({str(button.cget('state')) for button in app.drive_tab_buttons.values()}, {'disabled'})
        app.drive_tab_buttons[m.DRIVE_TAB_CNC].invoke(); root.update()
        self.assertEqual(app.drive_tab, m.DRIVE_TAB_CNT)                         # 작업 중에는 탭이 바뀌지 않음
        app.set_busy(False); root.update()
        self.assertEqual(self.screen(app)['dates'], ('normal', 'normal'))
        self.assertEqual(self.screen(app)['modes'], ['disabled'] * 3)            # 작업이 끝나도 CNT 탭에서는 잠긴 채
        self.assertEqual(self.screen(app)['run'], 'CNT 가져오기 → USB')
        app.drive_tab_buttons[m.DRIVE_TAB_CNC].invoke(); root.update()
        self.assertEqual(self.screen(app)['dates'], ('disabled', 'disabled'))    # 돌아오면 고른 모드(리스트만)대로
        self.assertEqual((self.screen(app)['mode'], self.screen(app)['run']), (m.MODE_LIST, '리스트만 만들기'))

    def test_switching_tabs_does_not_move_or_resize_anything(self):
        m = self.m
        for scale in (96 / 72, 120 / 72):
            root = tk.Tk(); root.tk.call('tk', 'scaling', scale)
            app = m.IntegrationApp(root); self.apps.append(app)
            for size in ('1120x930', '{}x{}'.format(app.minimum_width, app.minimum_height)):
                root.geometry(size); root.update()

                def bounds():
                    return (root.minsize(), tuple(
                        (w.winfo_rootx(), w.winfo_rooty(), w.winfo_width(), w.winfo_height())
                        for w in (root, app.body, app.drive_card, app.number_card, app.machine_board, app.drive_contents,
                                  app.number_input, app.import_button, app.empty_button, app.drive_delete_button,
                                  app.log)))
                before = bounds()
                for tab in (m.DRIVE_TAB_CNT, m.DRIVE_TAB_CNC, m.DRIVE_TAB_CNT):
                    app.drive_tab_buttons[tab].invoke(); root.update()
                    with self.subTest(scale=scale, size=size, tab=tab):
                        self.assertEqual(bounds(), before)
                app.display_drive_snapshot(dict(destination=Path('G:/'), labels=['O5001'], paths=[Path('G:/O5001')],
                                                status='G:\\ 연결됨 · O번호 파일 1개', cnt=True)); root.update()
                with self.subTest(scale=scale, size=size, tab='listed'):
                    self.assertEqual(bounds(), before)
                    self.assertEqual(str(app.empty_button.cget('text')), 'O번호 파일 비우기')
                app.drive_tab_buttons[m.DRIVE_TAB_CNC].invoke(); root.update()
            self.close_app(app)

    def test_the_run_button_on_the_cnt_tab_brings_files_and_writes_the_list(self):
        m = self.m
        app = self.launch(); root = app.window
        self.stack.enter_context(patch.object(m, 'validate_fixed_destination'))
        first, second = program('8.5'), program('15')
        (self.day / 'O5024-10.3.nc').write_bytes(first)
        (self.day / 'O5026.nc').write_bytes(second)
        (self.card / 'MAIN.nc').write_bytes(b'main'); (self.card / 'CNT').mkdir()
        (self.card / 'O9001').write_bytes(b'yesterday')                          # 가져오기는 지우지 않음
        self.to_cnt(app)
        app.mode.set(m.MODE_FILES)                                               # 고른 작업 모드와 상관없이 파일 + 연속가공
        app.number_input.insert('1.0', '5026\n5024')
        with patch.object(m, 'run_batch') as cnc:
            app.import_button.invoke()
            self.wait(app, lambda: not app.busy and app.number_input.get('1.0', 'end').strip() == '')
            cnc.assert_not_called()
        self.assertEqual(tree(self.card), ['CNT/', 'MAIN.nc', 'O5024', 'O5026', 'O9001', '연속가공.nc'])
        self.assertEqual((self.card / 'O5024').read_bytes(), first)
        self.assertEqual((self.card / 'O5026').read_bytes(), second)
        self.assertEqual((self.card / '연속가공.nc').read_bytes(), b'%\r\n\r\nM98 P5026\r\nM98 P5024\r\n\r\nM30\r\n%')
        self.assertEqual((self.card / 'O9001').read_bytes(), b'yesterday')
        app.messagebox.showwarning.assert_not_called()
        app.messagebox.showerror.assert_not_called()
        self.assertEqual(app.status.get(), 'CNT 가져오기 완료')
        app.refresh_destination.assert_called_with(invalidate=True)              # 끝나면 목록을 다시 읽음
        log = app.log.get('1.0', 'end')
        self.assertIn('M98 P5026 → M98 P5024', log)
        self.assertNotIn('G4U2.0', log)

    def test_a_program_over_15_raises_the_popup_and_is_not_put_on_the_drive(self):
        m = self.m
        app = self.launch(); root = app.window
        self.stack.enter_context(patch.object(m, 'validate_fixed_destination'))
        (self.day / 'O5024.nc').write_bytes(program('8.5'))
        (self.day / 'O5027-10.3.nc').write_bytes(program('15.5'))
        self.to_cnt(app)
        app.number_input.insert('1.0', '5024 5027 5555')
        app.start_import()
        self.wait(app, lambda: not app.busy and app.messagebox.showwarning.called)
        self.assertEqual(tree(self.card), ['O5024', '연속가공.nc'])
        self.assertEqual((self.card / '연속가공.nc').read_bytes(), b'%\r\n\r\nM98 P5024\r\nM98 P5555\r\n\r\nM30\r\n%')
        app.messagebox.showwarning.assert_called_once()
        title, text = app.messagebox.showwarning.call_args.args
        self.assertEqual(title, 'CNT 가공 금지 · @932 확인')
        self.assertIn('O5027-10.3.nc → @932 = 15.5', text)
        self.assertIn('가공하면 안 됩니다', text)
        self.assertIn('O5555', text)                                             # 못 찾은 번호도 같은 팝업에
        self.assertLess(text.index('가공하면 안 됩니다'), text.index('O5555'))    # 가공 금지가 먼저
        self.assertEqual(app.number_input.get('1.0', 'end').strip(), '')
        # 못 찾은 번호만 있을 때는 예전 제목
        app.messagebox.showwarning.reset_mock()
        app.number_input.insert('1.0', '5556')
        app.start_import()
        self.wait(app, lambda: not app.busy and app.messagebox.showwarning.called)
        self.assertEqual(app.messagebox.showwarning.call_args.args[0], '프로그램 확인 필요')

    def test_empty_inputs_and_wrong_numbers_are_caught_before_any_work(self):
        m = self.m
        app = self.launch(); root = app.window
        self.to_cnt(app)
        with patch.object(m, 'run_cnt_batch') as batch:
            app.start_import(); root.update()
            app.messagebox.showinfo.assert_called_once()
            for wrong in ('abc', '50241'):
                app.number_input.delete('1.0', 'end'); app.number_input.insert('1.0', wrong)
                app.start_import(); root.update()
            self.assertEqual(app.messagebox.showerror.call_count, 2)
            app.number_input.delete('1.0', 'end'); app.number_input.insert('1.0', '5024')
            app.folder_input.delete(0, 'end'); app.folder_input.insert(0, '13.40')
            app.start_import(); root.update()
            self.assertEqual(app.messagebox.showerror.call_args.args[0], '날짜 폴더 확인')
            batch.assert_not_called()
        self.assertFalse(app.busy)

    def test_the_cnt_run_goes_to_the_cnt_batch_with_the_day_folder_and_typed_order(self):
        m = self.m
        app = self.launch(); root = app.window
        calls = []

        def batch(roots, destination, numbers, chooser=None, popup=True):
            calls.append((list(roots), destination, list(numbers), popup))
            return {'alarms': [], 'blocked': [], 'missing_numbers': [], 'list_created': True, 'listed_numbers': numbers}
        self.stack.enter_context(patch.object(m, 'run_cnt_batch', batch))
        self.to_cnt(app)
        app.number_input.insert('1.0', '9001\nO5001 3999, 9001')                  # 3999도 CNT 번호로는 쓸 수 있음
        app.start_import()
        self.wait(app, lambda: not app.busy and calls)
        self.assertEqual(calls, [([self.day], self.card, ['9001', '5001', '3999', '9001'], False)])
        # Ctrl+Enter 도 같은 길
        app.number_input.insert('1.0', '5002')
        app.import_shortcut(None)
        self.wait(app, lambda: not app.busy and len(calls) == 2)
        self.assertEqual(calls[1][2], ['5002'])

    def test_the_empty_button_follows_the_tab(self):
        m = self.m
        app = self.launch(); root = app.window
        cnc = self.stack.enter_context(patch.object(m, 'empty_fixed_drive', return_value={'cleared_entries': 0}))
        self.stack.enter_context(patch.object(m, 'validate_fixed_destination'))
        for name in ('O5002', 'O9001', 'MAIN.nc', '연속가공.nc'):
            (self.card / name).write_bytes(b'x')
        (self.card / 'CNT').mkdir()
        self.to_cnt(app)
        app.empty_button.invoke()
        self.wait(app, lambda: not app.busy and not (self.card / 'O5002').exists())
        cnc.assert_not_called()                                                  # 드라이브 전체 비우기는 불리지 않음
        self.assertEqual(tree(self.card), ['CNT/', 'MAIN.nc', '연속가공.nc'])
        self.assertEqual(app.status.get(), 'O번호 파일 비우기 완료')
        app.messagebox.showerror.assert_not_called()
        app.drive_tab_buttons[m.DRIVE_TAB_CNC].invoke(); root.update()
        app.destination = self.card
        with patch.object(m, 'empty_cnt_programs') as cnt:
            app.empty_button.invoke()
            self.wait(app, lambda: not app.busy and cnc.called)
            cnt.assert_not_called()
        cnc.assert_called_once_with(self.card)                                   # CNC 탭은 예전 그대로

    def test_the_cnc_tab_still_runs_the_cnc_import(self):
        m = self.m
        app = self.launch(); root = app.window
        calls = []

        def run_batch(roots, destination, numbers, chooser=None, popup=True, mode=None, list_number=None):
            calls.append((list(roots), destination, list(numbers), mode, list_number))
            return {'alarms': [], 'copied_sources': [], 'list_created': True, 'list_number': list_number,
                    'missing_numbers': [], 'mode': mode}
        self.stack.enter_context(patch.object(m, 'run_batch', run_batch))
        cnt = self.stack.enter_context(patch.object(m, 'run_cnt_batch'))
        self.to_cnt(app)
        app.drive_tab_buttons[m.DRIVE_TAB_CNC].invoke(); root.update()           # 갔다가 돌아온 뒤
        app.destination = self.card
        app.number_input.insert('1.0', '1061 1062')
        app.start_import()
        self.wait(app, lambda: not app.busy and calls)
        self.assertEqual(calls, [([self.day], self.card, ['1061', '1062'], m.MODE_BOTH, '3999')])
        cnt.assert_not_called()

    def test_single_import_does_nothing_on_the_cnt_tab(self):
        m = self.m
        app = self.launch(); root = app.window
        batch = self.stack.enter_context(patch.object(m, 'run_batch'))
        self.to_cnt(app)
        app.start_single_import(app.single_import, None, ['1482'], [self.day])
        root.update()
        batch.assert_not_called()
        self.assertFalse(app.busy)

    def test_drive_messages_name_the_drive_the_tab_looks_at(self):
        m = self.m
        app = self.launch(); root = app.window
        self.assertIsNone(app.drive_candidates())
        with self.assertRaises(m.WorkError) as caught:
            app.require_current_drive(None)
        self.assertEqual(str(caught.exception), 'F:\\ 또는 G:\\에 이동식 드라이브를 연결해 주세요.')
        self.to_cnt(app)
        self.assertEqual(app.drive_candidates(), m.CNT_DESTINATION_CANDIDATES)
        with self.assertRaises(m.WorkError) as caught:
            app.require_current_drive(None)
        self.assertEqual(str(caught.exception), 'G:\\ 또는 H:\\에 CNT USB를 연결해 주세요.')
        with patch.object(m, 'validate_fixed_destination') as check:
            app.require_current_drive(self.card)
            check.assert_called_once_with(self.card, m.CNT_DESTINATION_CANDIDATES)


if __name__ == '__main__':
    unittest.main()

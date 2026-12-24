"""현장관리에서 조회, 행 체크와 세척순서 입력만 허용하는 메모리 표."""
from types import SimpleNamespace
from unittest.mock import Mock, patch

import test_wash_large_list as fake


class PopSite(fake.FakePop):
    def __init__(self, rows):
        data = list(rows)
        super().__init__(len(data), page=11, reflect_after=1)
        for row, (number, project, machine) in zip(self.rows, data):
            row.update(세척순서=number, 프로젝트No=project, 설비명=f'CNC 자동선반 {machine}호기',
                       배송업체='배송', 거래처명='시험', 지시일='2026-12-23')
        self.target = dict(pid=800, handle=8000, title='현장관리')
        self.fields = dict(검사일='2026-12-24', 작업자='시험작업자', 프로젝트No='', 세척순서='')
        self.events = []
        self.verify = Mock()
        self.u = Mock()
        self.u.GetForegroundWindow.return_value = self.target['handle']
        self.u.GetAsyncKeyState.return_value = 0
        self.click_handle = Mock(side_effect=AssertionError('POP 버튼 추가 조작'))

    def install(self, pop, stack):
        stack.enter_context(patch.object(fake, 'COLUMNS', [
            '선택', '세척순서', '배송업체', '설비명', '프로젝트No', '거래처명', '지시일']))
        stack.enter_context(patch.object(fake, 'WIDTHS', [76, 76, 142, 285, 190, 284, 190]))
        stack.enter_context(patch.object(pop, 'visible_windows', return_value=[self.target]))
        stack.enter_context(patch.object(pop, 'WindowsClicks', return_value=self))
        return self

    def rect(self, handle):
        if handle == 8102:
            return SimpleNamespace(left=575, top=-50, right=665, bottom=-30)
        assert handle == 8100
        return SimpleNamespace(left=675, top=-50, right=720, bottom=-30)

    def text(self, handle, klass=False):
        assert handle == 8100
        return 'Button' if klass else '조회'

    def query_click(self, binding):
        assert binding['handle'] == 8100 and binding['purpose'] == 'query'
        self.events.append('query')

    def report(self, mode, glitch=False):
        result, n = super().report(mode, glitch)
        records = result['records']

        def add(role, name, x, y, width, value='', handle=None):
            key = len(records) + 10000
            records.insert(-1, dict(kind='element', id=key, parent=-1, handle=handle or key,
                                    name=name, role=role, bounds=[x, y, width, 20], value=value,
                                    enabled=True, state_known=True, offscreen=False))

        for name, x, y in [('세척순서', 520, -50), ('프로젝트No', 360, -50),
                           ('검사일', 10, -50), ('작업자', 10, -25)]:
            add(41, name, x, y, 52)
            add(47 if name == '검사일' else 42, '', x + 55, y, 90, self.fields[name], 8102 if name == '세척순서' else None)
        add(43, '조회', 675, -50, 45, handle=8100)
        add(43, '저장', 600, -90, 60, handle=8101)
        return result, n

    def capture(self, target, label, stop):
        assert target['pid'] == self.target['pid']
        assert target['handle'] in (8000, fake.GRID)
        return super().capture(target, label, stop)

    def selected(self):
        return [i for i, row in enumerate(self.rows, 1) if row['선택'] == '선택']

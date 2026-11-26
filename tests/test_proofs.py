from tests.loopback import WorkshopCase


class TestProof(WorkshopCase):
    def test_fit(self):
        layout = self.register(columns=2)['layout']
        cells = [['A甲', ''], ['竹', 'a ']]
        draft = self.draft(cells)
        proof = self.proof(draft['revision'])
        self.assertEqual(proof['layout_revision'], layout['revision'])
        self.assertEqual(proof['draft_revision'], draft['revision'])
        self.assertEqual(proof['cells'], cells)
        self.assertEqual(proof['widths'], [[3, 0], [2, 2]])
        package = self.sign(proof['proof_id'])
        prepared = self.mount(package['issue_id'])['receipt']
        self.open_show()
        display = self.visible()
        self.assertEqual(prepared['proof_id'], proof['proof_id'])
        self.assertEqual(display['mount_id'], prepared['mount_id'])
        self.scenario('v1', {'width_limit': 3, 'cells': cells}, [[3, 0], [2, 2]], proof['widths'],
                      cells, display['cells'], ['editorial/proofs.py', 'issues/signatures.py', 'floor/display.py'],
                      '逐格手算 1+2、0、2、1+1，营业读牌保留输入的行格和空串。')
        self.scenario('v1.width_weight', 'A甲', 3, proof['widths'][0][0], ['A甲', '', '竹', 'a '], self.chars(),
                      ['editorial/proofs.py', 'board/cells.py'], '手算 A 占一宽、甲占两宽，物理格按两行次序写入。')

    def test_registration(self):
        registered = self.register()
        invalid = dict(exhibit_id='other', device_id='another', rows=2, columns=1, cell_width=3)
        for key, value in [('rows', 0), ('columns', True), ('cell_width', 1.5)]:
            with self.subTest(field=key):
                error = self.call(422, 'editorial', 'POST', '/exhibits', invalid | {key: value})
                self.assertEqual(error, {'error': 'invalid_layout', 'field': key})
        conflict = self.call(409, 'editorial', 'POST', '/exhibits', invalid | {'device_id': 'sign-1'})
        self.call(404, 'editorial', 'GET', '/exhibits/other')
        payload = dict(exhibit_id='craft', device_id='sign-1', rows=2, columns=1, cell_width=3)
        self.assertEqual(self.call(200, 'editorial', 'POST', '/exhibits', payload), registered)
        self.call(409, 'editorial', 'POST', '/exhibits', payload | {'cell_width': 4})
        original = self.call(200, 'editorial', 'GET', '/exhibits/craft')
        self.scenario('v1.registration', {'second_exhibit': 'other', 'device': 'sign-1'},
                      'device_already_registered', conflict['error'], registered, original,
                      ['exhibits/layout.py', 'exhibits/catalog.py'], '同一设备一次只能归属一个展位，原版式完整保留。')

    def test_overflow(self):
        self.register(columns=2)
        original = [['竹', ''], ['a', '甲乙']]
        first = self.draft(original)
        error = self.call(422, 'editorial', 'POST', '/exhibits/craft/proofs', {'draft_revision': first['revision']})
        corrected = self.draft([['竹', ''], ['a', '乙']], first['revision'])
        proof = self.proof(corrected['revision'])
        old = self.call(200, 'editorial', 'GET', '/exhibits/craft/drafts/1')
        self.assertEqual(old['cells'], original)
        self.scenario('v2', original, {'error': 'cell_too_wide', 'row': 2, 'column': 2, 'width': 4, 'limit': 3},
                      error, [[2, 0], [1, 2]], proof['widths'], ['editorial/proofs.py', 'editorial/revisions.py'],
                      '甲乙为 2+2，改成乙后为 2，原修订仍保留超宽输入。')

    def test_row_shape(self):
        self.register(columns=2)
        malformed = [['甲', '乙', '丙'], ['丁']]
        draft = self.draft(malformed)
        error = self.call(422, 'editorial', 'POST', '/exhibits/craft/proofs', {'draft_revision': draft['revision']})
        corrected = [['甲', '乙'], ['丙', '丁']]
        next_draft = self.draft(corrected, draft['revision'])
        proof = self.proof(next_draft['revision'])
        self.scenario('v2.row_shape', malformed, ['column_count', 1, 3],
                      [error['error'], error['row'], error['column']], corrected, proof['cells'],
                      ['editorial/proofs.py', 'editorial/revisions.py'], '总数虽为四，第一行第三格仍越界。')
        previous = next_draft['revision']
        for cells, expected in [([['甲'], ['乙', '丙']], ['column_count', 1, 2]),
                                ([['甲', '乙']], ['row_count', 2, 1]),
                                (corrected + [['戊', '己']], ['row_count', 3, 1])]:
            with self.subTest(cells=cells):
                revision = self.draft(cells, previous)['revision']
                response = self.call(422, 'editorial', 'POST', '/exhibits/craft/proofs', {'draft_revision': revision})
                self.assertEqual([response['error'], response['row'], response['column']], expected)
                previous = revision

    def test_unknown_character(self):
        self.register()
        original = [['A竹'], ['乙?']]
        revision = self.draft(original)['revision']
        error = self.call(422, 'editorial', 'POST', '/exhibits/craft/proofs', {'draft_revision': revision})
        replacement = self.draft([['A竹'], ['乙 ']], revision)
        proof = self.proof(replacement['revision'])
        self.scenario('v2.unknown_character', original, ['unknown_character', 2, 1, 2, '?'],
                      [error[key] for key in ('error', 'row', 'column', 'character_index', 'character')],
                      [[3], [3]], proof['widths'], ['editorial/proofs.py'],
                      '问号位于第二行唯一格的第二个字符，换成普通空格后 2+1 正好满宽。')

    def test_draft_conflict(self):
        missing = self.call(404, 'editorial', 'POST', '/exhibits/craft/drafts',
                            {'expected_revision': None, 'cells': [['甲'], ['乙']]})
        self.assertEqual(missing['error'], 'unknown_exhibit')
        self.register()
        first = self.draft([['甲'], ['乙']])
        second = self.draft([['丙'], ['丁']], first['revision'])
        for expected in (None, first['revision']):
            error = self.call(409, 'editorial', 'POST', '/exhibits/craft/drafts',
                              {'expected_revision': expected, 'cells': [['戊'], ['己']]})
            self.assertEqual(error, {'error': 'draft_revision_conflict', 'current_revision': second['revision']})
        self.call(404, 'editorial', 'GET', '/exhibits/craft/drafts/3')
        proof = self.proof(second['revision'])
        self.scenario('v2.draft_conflict', {'expected_revision': 1, 'saved_revision': 2}, 2,
                      error['current_revision'], [['丙'], ['丁']], proof['cells'],
                      ['editorial/drafts.py', 'editorial/revisions.py'], '落后的改稿未推进当前修订，校样仍用第二版。')

import http.client

from tests.loopback import WorkshopCase, sample


class TestShow(WorkshopCase):
    def test_partial_mount(self):
        self.register()
        package = self.publish([['甲'], ['乙']])
        key = ('sign-1', 'P', 2, 1)
        self.rig.faults[key] = 'fail'
        error = self.mount(package['issue_id'], status=503)
        self.assertEqual((error['row'], error['column']), (2, 1))
        self.assertEqual(self.chars(), ['甲'])
        self.assertEqual(self.open_show(status=409)['error'], 'panel_not_verified')
        self.assertEqual(self.rig.physical()['selections'], 0)
        self.visible(status=409)
        del self.rig.faults[key]
        readiness = self.mount(package['issue_id'])
        self.open_show()
        self.assertEqual(readiness['receipt']['cells'], [['甲'], ['乙']])
        self.scenario('v6', {'fail_at': [2, 1]}, 'device_write_failed', error['error'],
                      [['甲'], ['乙']], self.visible()['cells'], ['board/cells.py', 'board/mounting.py', 'floor/opening.py'],
                      '第一次仅有首格实写，整面重备才可开馆。')

    def test_previous_ready(self):
        self.register()
        first = self.publish([['甲'], ['乙']])
        second = self.publish([['甲'], ['丁']], first['draft_revision'])
        old = self.mount(first['issue_id'])
        key = ('sign-1', 'P', 2, 1)
        self.rig.faults[key] = 'fail'
        self.mount(second['issue_id'], status=503)
        state = self.rig.physical()['panels']['P']
        self.assertEqual(self.chars(), ['甲', '乙'])
        self.assertEqual([row[3] for row in state['cells']], [2, 1])
        self.assertEqual(state['prepared'], ['failed', None, 'device_write_failed'])
        denied = self.open_show(status=409)
        old_id = old['receipt']['mount_id']
        self.assertEqual(self.call(200, 'board', 'GET', f'/mounts/{old_id}'), old)
        del self.rig.faults[key]
        self.mount(second['issue_id'])
        self.open_show()
        self.scenario('v6.previous_ready', {'old': ['甲', '乙'], 'failed_target': ['甲', '丁']},
                      'panel_not_verified', denied['error'], [['甲'], ['丁']], self.visible()['cells'],
                      ['board/readback.py', 'board/mounting.py', 'floor/opening.py'],
                      '当失败后的实格碰巧仍等于旧稿，旧首执可查询，开馆资格仍已失效。')

    def test_false_ack(self):
        self.register()
        old = self.publish([['甲'], ['乙']])
        new = self.publish([['丙'], ['丁']], old['draft_revision'])
        self.mount(old['issue_id'])
        key = ('sign-1', 'P', 2, 1)
        self.rig.faults[key] = 'skip'
        error = self.mount(new['issue_id'], status=503)
        self.assertEqual(self.chars(), ['丙', '乙'])
        self.assertEqual(self.rig.physical()['panels']['P']['prepared'], ['failed', None, 'readback_mismatch'])
        self.assertEqual(self.open_show(status=409)['error'], 'panel_not_verified')
        del self.rig.faults[key]
        self.mount(new['issue_id'])
        self.open_show()
        self.scenario('v6.false_ack', {'skipped_cell': [2, 1], 'target': ['丙', '丁']},
                      'readback_mismatch', error['error'], [['丙'], ['丁']], self.visible()['cells'],
                      ['board/cells.py', 'board/readback.py', 'board/mounting.py'],
                      '第二格虽应答成功仍留乙，完整读回应拒绝，重备后才显示丙丁。')

    def test_open_readback(self):
        self.register()
        package = self.publish([['甲'], ['乙']])
        self.mount(package['issue_id'])
        self.rig.change_physical_cell('丙')
        before = self.rig.physical()
        denied = self.open_show(status=409)
        self.assertEqual(self.rig.physical(), before)
        self.call(404, 'board', 'GET', '/openings/s1')
        self.scenario('v6.open_readback', {'before_open': ['甲', '丙']}, 'panel_not_verified', denied['error'],
                      0, self.rig.physical()['selections'], ['board/readback.py', 'floor/opening.py'],
                      '实格与备妥首执的乙不一致，因此不发生选面。')
        self.mount(package['issue_id'])
        self.open_show()
        self.assertEqual(self.visible()['cells'], [['甲'], ['乙']])

    def test_open_maintenance(self):
        data = sample()
        self.call(201, 'editorial', 'POST', '/exhibits', data['registration'])
        original = self.publish(data['initial'])
        back = self.publish(data['back'], original['draft_revision'])
        replacement = self.publish(data['replacement'], back['draft_revision'])
        first_mount = self.mount(original['issue_id'], 'P')
        self.mount(back['issue_id'], 'Q')
        self.open_show(panel='P')
        visible = self.visible()
        physical = self.rig.physical()
        errors = []
        for panel in ('P', 'Q'):
            error = self.mount(replacement['issue_id'], panel, status=409)
            errors.append(error['error'])
            self.assertEqual(self.visible(), visible)
        self.assertEqual(self.call(200, 'board', 'GET', f"/mounts/{first_mount['receipt']['mount_id']}"), first_mount)
        self.scenario('v7', {'visible_panel': 'P', 'mount_panel': 'P'}, 'maintenance_while_open', errors[0],
                      [['甲'], ['乙']], self.visible()['cells'], ['board/routes.py', 'board/mounting.py', 'floor/display.py'],
                      '营业中闭馆装牌被拒绝，读牌仍为甲乙。')
        self.scenario('v7.both_faces', {'requested_panels': ['P', 'Q']}, ['maintenance_while_open'] * 2, errors,
                      physical, self.rig.physical(), ['board/mounting.py', 'board/storage.py'],
                      '与装牌前的两个实际格网、首执、实写和选面计数逐项比较。')

    def test_selected_face_and_conflicts(self):
        self.register()
        first = self.publish([['甲'], ['乙']])
        second = self.publish([['丙'], ['丁']], first['draft_revision'])
        p = self.mount(first['issue_id'], 'P')['receipt']
        q = self.mount(second['issue_id'], 'Q')['receipt']
        self.assertGreater(q['mount_id'], p['mount_id'])
        opened = self.open_show(panel='P')
        live = self.visible()
        self.assertEqual(live['mount_id'], p['mount_id'])
        self.assertEqual(live['issue_id'], p['issue_id'])
        self.scenario('v8.selected_face', {'earlier_ready': 'P', 'latest_ready': 'Q', 'chosen': 'P'},
                      ['P', 'P', 'P'], [opened['panel'], self.rig.physical()['selected'], live['panel']],
                      [['甲'], ['乙']], live['cells'], ['board/device.py', 'floor/opening.py', 'floor/display.py'],
                      '现场明选早备的 P，各入口均应报告 P 上的甲乙。')
        before = self.rig.physical()
        opened_conflict = self.open_show('second', 'Q', status=409)
        self.scenario('v8.open_conflict', {'active': 's1', 'proposed': 'second'}, 'show_already_open',
                      opened_conflict['error'], before, self.rig.physical(), ['floor/opening.py', 'floor/sessions.py'],
                      '已有营业场时，第二场不能改实际选面和实格。')
        wrong_close = self.close_show('second', status=409)
        self.call(404, 'board', 'GET', '/records/second')
        self.scenario('v8.wrong_show', {'active': 's1', 'closing': 'second'}, 'show_mismatch', wrong_close['error'],
                      live, self.visible(), ['floor/closeout.py', 'floor/sessions.py'],
                      '关错场号时，原现场继续营业且没有错误的闭馆记录。')
        self.assertEqual(self.close_show(), live)
        self.assertEqual(self.open_show('s1', 'Q', status=409)['error'], 'show_id_already_used')
        self.assertEqual(self.rig.physical(), before)

    def test_close_and_read(self):
        data = sample()
        registered = self.call(201, 'editorial', 'POST', '/exhibits', data['registration'])
        self.call(404, 'board', 'GET', '/exhibits/unknown/visible')
        self.assertEqual(self.visible(status=409)['error'], 'exhibit_closed')
        first = self.publish(data['initial'])
        mounted = self.mount(first['issue_id'])
        opened = self.open_show()
        self.call(404, 'board', 'GET', '/records/s1')
        live = self.visible()
        closed = self.close_show()
        self.assertEqual(closed, live)
        expected = {'show_id': 's1', 'exhibit_id': 'craft', 'device_id': 'sign-1', 'panel': 'P',
                    'issue_id': first['issue_id'], 'mount_id': mounted['receipt']['mount_id'], 'cells': [['甲'], ['乙']]}
        self.assertEqual(closed, expected)
        self.visible(status=409)
        self.close_show(status=409)
        later = self.draft(data['replacement'], first['draft_revision'])
        self.rig.restart()
        before_reads = self.rig.physical()
        self.assertEqual(self.call(200, 'editorial', 'GET', '/exhibits/craft'), registered)
        self.assertEqual(self.call(200, 'editorial', 'GET', '/exhibits/craft/drafts/1')['cells'], [['甲'], ['乙']])
        saved = self.call(200, 'editorial', 'GET', '/exhibits/craft/drafts/2')
        recovered = self.call(200, 'editorial', 'GET', f"/issues/{first['issue_id']}")
        self.assertEqual(recovered, first)
        stale = self.call(409, 'editorial', 'POST', '/exhibits/craft/drafts',
                          {'expected_revision': 1, 'cells': data['back']})
        self.assertEqual(stale['current_revision'], 2)
        record = self.call(200, 'board', 'GET', '/records/s1')
        self.assertEqual(self.call(200, 'board', 'GET', '/openings/s1'), opened)
        self.assertEqual(self.call(200, 'board', 'GET', f"/mounts/{mounted['receipt']['mount_id']}"), mounted)
        self.assertEqual(self.rig.physical(), before_reads)
        self.scenario('v8.restart_init', {'saved_revision': 2, 'closed_show': 's1'}, later, saved, expected, record,
                      ['editorial/storage.py', 'editorial/revisions.py', 'board/storage.py', 'floor/closeout.py'],
                      '用重开前的草稿、原固定稿及闭馆快照作对照，读原执不增加实作计数。')

        replacement = self.sign(self.proof(later['revision'])['proof_id'])
        newer = self.mount(replacement['issue_id'], 'P')['receipt']
        self.assertNotEqual(expected['mount_id'], newer['mount_id'])
        self.open_show('s2', 'P')
        self.rig.restart()
        today = self.visible()
        original = self.call(200, 'board', 'GET', '/records/s1')
        self.assertEqual(today['show_id'], 's2')
        self.assertEqual(today['mount_id'], newer['mount_id'])
        self.assertEqual(today['issue_id'], replacement['issue_id'])
        self.scenario('v8', {'first_show': 's1', 'next_show': 's2'}, expected, original,
                      [['戊'], ['己']], today['cells'], ['floor/opening.py', 'floor/closeout.py', 'floor/sessions.py'],
                      '原场甲乙及原备牌首执固定，下一场公开显示戊己。')
        self.scenario('v8.remount_history', {'overwritten_panel': 'P', 'query_show': 's1'}, expected, original,
                      ['戊', '己'], self.chars(), ['board/readback.py', 'floor/sessions.py', 'floor/closeout.py'],
                      '同一 P 面的现场实格已覆写，取原场号仍返回独立保存的原记录。')
        self.assertEqual(self.close_show('s2'), today)

    def test_relay_gates_first_delivery(self):
        self.register()
        package = self.publish([['甲'], ['乙']])
        payload = {'panel': 'Q', 'issue_id': package['issue_id']}
        path = '/exhibits/craft/mount'
        gate = self.rig.board_link.control('POST', path, fields=payload, hold=True)
        pending = self.rig.later('board', 'POST', path, payload)
        try:
            self.assertTrue(gate.seen.wait(5))
            self.assertFalse(gate.arrived.is_set())
            self.assertEqual(self.chars('Q'), [])
        finally:
            gate.release.set()
        status, result = pending.result(timeout=20)
        self.assertEqual(status, 201)
        self.assertEqual(result['receipt']['cells'], [['甲'], ['乙']])
        self.assertTrue(gate.arrived.is_set())
        self.assertTrue(gate.returned.is_set())
        self.assertEqual(gate.status, 201)
        self.open_show(panel='Q')
        drop = self.rig.board_link.control('POST', '/exhibits/craft/close', fields={'show_id': 's1'}, drop=True)
        with self.assertRaises(http.client.RemoteDisconnected):
            self.rig.request('board', 'POST', '/exhibits/craft/close', {'show_id': 's1'})
        self.assertTrue(drop.arrived.is_set())
        self.assertTrue(drop.returned.is_set())
        self.assertEqual(drop.status, 200)
        record = self.call(200, 'board', 'GET', '/records/s1')
        self.assertEqual(record['cells'], [['甲'], ['乙']])
        self.assertEqual(record['panel'], 'Q')
        self.assertEqual(self.visible(status=409)['error'], 'exhibit_closed')

    def test_mount_gate_rechecks_after_opening(self):
        self.register()
        old = self.publish([['甲'], ['乙']])
        new = self.publish([['丙'], ['丁']], old['draft_revision'])
        self.mount(old['issue_id'])
        before = self.rig.physical()
        issue_path = f"/issues/{new['issue_id']}"
        gate = self.rig.editorial_link.control('GET', issue_path, hold=True)
        pending = self.rig.later('board', 'POST', '/exhibits/craft/mount', {'panel': 'Q', 'issue_id': new['issue_id']})
        try:
            self.assertTrue(gate.seen.wait(5))
            self.assertFalse(gate.arrived.is_set())
            self.open_show()
        finally:
            gate.release.set()
        self.assertEqual(pending.result(timeout=20), (409, {'error': 'maintenance_while_open'}))
        self.assertTrue(gate.arrived.is_set())
        self.assertEqual(self.rig.physical()['panels'], before['panels'])
        self.assertEqual(self.visible()['cells'], [['甲'], ['乙']])

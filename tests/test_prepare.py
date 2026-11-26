from tests.loopback import WorkshopCase


class TestIssue(WorkshopCase):
    def test_stale_proof(self):
        self.register()
        first = self.draft([['甲'], ['乙']])
        proof = self.proof(first['revision'])
        second = self.draft([['甲'], ['丁']], first['revision'])
        missing = self.call(404, 'editorial', 'POST', '/exhibits/craft/issues', {'proof_id': 999})
        self.assertEqual(missing['error'], 'unknown_proof')
        before = self.rig.issue_count()
        error = self.call(409, 'editorial', 'POST', '/exhibits/craft/issues', {'proof_id': proof['proof_id']})
        after = self.rig.issue_count()
        self.call(404, 'editorial', 'GET', '/issues/1')
        package = self.sign(self.proof(second['revision'])['proof_id'])
        self.assertEqual(package['cells'], [['甲'], ['丁']])
        self.scenario('v3', {'proof_revision': 1, 'current_revision': 2}, 'stale_proof', error['error'],
                      [0, 0], [before, after], ['issues/eligibility.py', 'issues/signatures.py'],
                      '两个草稿修订各有独立编号，过期校样未占固定稿。')

    def test_frozen_copy(self):
        self.register()
        original = [['甲'], ['乙']]
        issued = self.publish(original)
        self.draft([['甲'], ['丁']], issued['draft_revision'])
        read = self.call(200, 'editorial', 'GET', f"/issues/{issued['issue_id']}")
        self.assertEqual(read, issued)
        mounted = self.mount(issued['issue_id'])['receipt']
        self.assertEqual(mounted['proof_id'], issued['proof_id'])
        self.assertEqual(mounted['draft_revision'], 1)
        self.assertEqual(mounted['cells'], original)
        self.open_show()
        self.scenario('v4', {'signed_cells': original, 'later_draft': [['甲'], ['丁']]}, original, read['cells'],
                      original, self.visible()['cells'], ['issues/signatures.py', 'board/mounting.py', 'floor/display.py'],
                      '领回签发时的甲乙，现场实写及公开读牌仍为甲乙。')


class TestMount(WorkshopCase):
    def assert_wrong_mount(self, *, same_grid):
        self.register()
        self.register(exhibit='other', device='sign-2', width=3 if same_grid else 2)
        original = self.publish([['甲'], ['乙']])
        wrong = self.publish([['丙'], ['丁']], exhibit='other')
        first_mount = self.mount(original['issue_id'])
        before = self.rig.physical()
        error = self.mount(wrong['issue_id'], status=422)
        after = self.rig.physical()
        self.assertEqual(after, before)
        mount_id = first_mount['receipt']['mount_id']
        opened = self.open_show()
        self.assertEqual(opened['mount_id'], mount_id)
        self.assertEqual(self.call(200, 'board', 'GET', f'/mounts/{mount_id}'), first_mount)
        observed = self.visible()
        self.scenario('v5.same_grid_wrong_identity' if same_grid else 'v5',
                      {'target': 'craft', 'draft_exhibit': 'other', 'same_grid': same_grid},
                      'mount_layout_mismatch', error['error'], [['甲'], ['乙']], observed['cells'],
                      ['exhibits/mounts.py', 'board/mounting.py', 'floor/opening.py'],
                      '他展位签稿的身份不相容，物理格和已有首执完全保留。')

    def test_wrong_layout(self):
        self.assert_wrong_mount(same_grid=False)

    def test_same_grid_wrong_identity(self):
        self.assert_wrong_mount(same_grid=True)

import json
import unittest

from board.routes import serve_board
from editorial.routes import serve_editorial
from tests.loopback import RunningServer, Workshop, WorkshopCase, sample


class LiveWorkshop(Workshop):
    def restart(self):
        self.stop_services()
        editorial = serve_editorial(self.editorial_db, port=0, board_url=self.board_link.url)
        self.editorial_link.attach(editorial)
        self.editorial = RunningServer(editorial)
        board = serve_board(self.board_db, self.editorial_link.url, port=0, fault_for=self.fault_for)
        self.board_link.attach(board)
        self.board = RunningServer(board)


class LiveSwapScenarios(WorkshopCase):
    def setUp(self):
        self.rig = LiveWorkshop()
        self.addCleanup(self.rig.stop)
        self.rig.restart()
        self.data = sample()
        self.call(201, "editorial", "POST", "/exhibits", self.data["registration"])
        original = self.publish(self.data["initial"])
        self.old = self.publish(self.data["back"], original["draft_revision"])
        self.new = self.publish(self.data["replacement"], self.old["draft_revision"])
        self.mount(original["issue_id"], "P")
        self.mount(self.new["issue_id"], "Q")
        self.opening = self.open_show()
        self.initial = self.visible()

    def path(self, swap, action=""):
        return f"/exhibits/craft/live-swaps/{swap}" + (f"/{action}" if action else "")

    def start_swap(self, swap, issue, status=200):
        return self.call(status, "editorial", "POST", self.path(swap),
                         {"show_id": "s1", "issue_id": issue["issue_id"]})

    def action(self, swap, action, body=None, status=200):
        return self.call(status, "editorial", "POST", self.path(swap, action),
                         {} if body is None else body)

    def write(self, swap, row):
        return self.action(swap, "cells", {"row": row, "column": 1})

    def physical(self):
        state = self.rig.physical()
        return {
            "selected": state["selected"],
            "selections": state["selections"],
            "cells": {panel: data["cells"] for panel, data in state["panels"].items()},
        }

    def hold(self, swap, action, side, body):
        path = self.path(swap, action)
        gate = self.rig.board_link.control("POST", path, fields=body, hold=True)
        self.addCleanup(gate.release.set)
        pending = self.rig.later(side, "POST", path, body)
        self.assertTrue(gate.seen.wait(5), path)
        self.assertFalse(gate.arrived.is_set(), path)
        return gate, pending

    def release_conflict(self, held, *, allowed=(409,)):
        gate, pending = held
        gate.release.set()
        self.assertTrue(gate.arrived.wait(5))
        self.assertTrue(gate.returned.wait(5))
        self.assertEqual(gate.status, 409)
        self.assertIn(pending.result(timeout=15)[0], allowed)

    def drop_terminal_reply(self, swap, action):
        path = self.path(swap, action)
        drop = self.rig.board_link.control("POST", path, drop=True)
        status, response = self.rig.request("editorial", "POST", path, {})
        self.assertTrue(drop.returned.wait(5))
        self.assertEqual(drop.status, 200)
        self.assertIn(status, (200, 202))
        if status == 202:
            self.assertEqual((response["swap_id"], response["state"]), (swap, "pending"))
            return None
        return response

    def receipt_after_restart(self, swap, action, state, issue, verified=None):
        self.rig.restart()
        before = self.physical()
        view = self.call(200, "editorial", "GET", self.path(swap))
        self.assertEqual((view["swap_id"], view["state"]), (swap, state))
        self.assertEqual(self.physical(), before)
        response = self.action(swap, action)
        self.assertEqual((response["swap_id"], response["state"]), (swap, state))
        if verified is not None:
            self.assertEqual(response, verified)
        saved = response["receipt"]
        self.assertIn(saved, view["receipts"])
        self.assertEqual((saved["action"], saved["show_id"], saved["panel"], saved["issue_id"]),
                         (action, "s1", "Q", issue["issue_id"]))
        self.assertEqual(self.physical(), before)
        return response

    def discard_then_reuse(self, release_before_flip):
        self.start_swap("b", self.old)
        first_write = self.write("b", 1)
        before_query = self.physical()
        staging = self.call(200, "editorial", "GET", self.path("b"))
        self.assertEqual(staging["state"], "staging")
        self.assertEqual(self.physical(), before_query)
        late_cell = self.hold("b", "cells", "editorial", {"row": 2, "column": 1})
        late_flip = self.hold("b", "flip", "board", {})
        self.assertEqual(self.visible(), self.initial)
        self.close_show(status=409)
        verified = self.drop_terminal_reply("b", "discard")
        discarded = self.receipt_after_restart("b", "discard", "discarded", self.old, verified)
        self.assertEqual(self.write("b", 1), first_write)
        self.start_swap("c", self.new)
        self.write("c", 1)
        self.assertEqual(self.chars("Q"), [line[0] for line in self.data["replacement"]])
        before_incomplete = self.physical()
        self.action("c", "flip", status=409)
        self.assertEqual(self.visible(), self.initial)
        self.assertEqual(self.physical(), before_incomplete)
        self.write("c", 2)
        if not release_before_flip:
            self.action("c", "flip")
        before_late = self.physical()
        self.assertFalse(late_cell[0].arrived.is_set())
        self.assertFalse(late_flip[0].arrived.is_set())
        self.release_conflict(late_cell, allowed=(202, 409))
        self.release_conflict(late_flip)
        self.assertEqual(self.physical(), before_late)
        if release_before_flip:
            self.action("c", "flip")
        visible = self.visible()
        self.assertEqual((visible["panel"], visible["issue_id"], visible["cells"]),
                         ("Q", self.new["issue_id"], self.data["replacement"]))
        self.assertEqual(self.close_show(), visible)
        self.rig.restart()
        self.assertEqual(self.call(200, "board", "GET", "/openings/s1"), self.opening)
        self.assertEqual(self.call(200, "board", "GET", "/records/s1"), visible)
        evidence = {
            "case_id": "discard_reuse",
            "late_before_flip": release_before_flip,
            "initial": self.initial["cells"],
            "discard": discarded["receipt"],
            "late_statuses": [late_cell[0].status, late_flip[0].status],
            "visible": visible,
            "selections": self.physical()["selections"],
        }
        print("POINTWISE_SCENARIO " + json.dumps(evidence, ensure_ascii=True), flush=True)

    def test_discard_then_late_before_flip(self):
        self.discard_then_reuse(release_before_flip=True)

    def test_discard_then_late_after_flip(self):
        self.discard_then_reuse(release_before_flip=False)

    def test_flip_wins(self):
        self.start_swap("b", self.old)
        self.write("b", 1)
        self.write("b", 2)
        late_discard = self.hold("b", "discard", "editorial", {})
        verified = self.drop_terminal_reply("b", "flip")
        before_late = self.physical()
        self.release_conflict(late_discard, allowed=(202, 409))
        self.assertEqual(self.physical(), before_late)
        recovered = self.receipt_after_restart("b", "flip", "visible", self.old, verified)
        visible = self.visible()
        self.assertEqual((visible["issue_id"], visible["mount_id"], visible["cells"]),
                         (self.old["issue_id"], recovered["receipt"]["mount_id"], self.data["back"]))
        self.assertEqual(before_late["selections"], 2)
        self.assertEqual(self.physical(), before_late)
        evidence = {
            "case_id": "flip_wins",
            "visible": visible,
            "late_discard_status": late_discard[0].status,
            "recovered": recovered["receipt"],
        }
        print("POINTWISE_SCENARIO " + json.dumps(evidence, ensure_ascii=True), flush=True)

    def test_unconfirmed_begin_keeps_parameters(self):
        self.rig.board_link.detach()
        response = self.start_swap("b", self.old, status=202)
        self.assertEqual((response["swap_id"], response["state"]), ("b", "pending"))
        self.rig.restart()
        before = self.physical()
        self.start_swap("b", self.new, status=409)
        self.assertEqual(self.physical(), before)
        self.start_swap("b", self.old)
        self.assertEqual(self.visible(), self.initial)

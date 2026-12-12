"""R08/R10: native PC history/recovery shapes and transaction boundaries."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from copy import deepcopy
import json
import os
from pathlib import Path
from threading import Barrier, RLock
from types import MethodType, SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from app import state
from app.business.combat_rules import SkillBattleMode
from app.business.gameplay import GameplayService
from app.business.local_compat.local_raid_debug import NAMESPACE, RaidScenario
from app.business.patrol_story import PatrolStory
from app.business.raid_battles import EXECUTE, LOG_LIMIT, RANK_KEY, STARTER
from app.business.raid_encounters import RaidEncounters
from app.business.registry import Registry
from tests import test_raid_encounters as encounter_fixtures
from tests import test_raid_gameplay as fixtures

LOGS = "battle/getRaidBossLogs"
ENTRIES = "battle/getRaidBossEntries"
DETAIL = "battle/getRaidBossDetail"
RESCUE = "battle/sendRescueRequest"
PC_SOURCE = Path(os.environ["ONISOUL_PC_SOURCE"]) if os.environ.get("ONISOUL_PC_SOURCE") else None


class RaidLogsAndRecoveryTests(TestCase):
    def setUp(self):
        self.now = 1800000000
        self.rows = {pid: fixtures.player(pid) for pid in ("owner", "friend", "other", "outsider")}
        self.records = {RANK_KEY: None}
        self.lock = RLock()
        self.service = SimpleNamespace(_player_id=lambda s: (s or {}).get("playerId"),
            _prepare_state=lambda p, pid: deepcopy(p),
            catalog=SimpleNamespace(load=lambda name: {"soul_limit": {"value": 60000}} if name == "defines" else {}))
        # Exercise current main/#142, rather than an errorReason-only fake.
        self.service._failure = MethodType(GameplayService._failure, self.service)
        self.raid = fixtures.Raids(self.service, clock=lambda: self.now, atomic=self.atomic)
        self.raid.spawn(self.rows["owner"])
        self.registry = Registry()
        self.raid.register(self.registry)
        self.loader = patch("app.business.raid_battles.state.load", side_effect=lambda pid: deepcopy(self.rows[pid]))
        self.loader.start()
        self.addCleanup(self.loader.stop)

    @contextmanager
    def atomic(self, *, player_ids, shared_keys):
        # Same serialization/rollback contract as ordered DB row locks; no DB
        # instance or running stub is started for these deterministic races.
        with self.lock:
            for pid in player_ids:
                if pid not in self.rows:
                    raise ValueError(f"no stub response: missing player {pid}")
            unit = SimpleNamespace(players={pid: deepcopy(self.rows[pid]) for pid in player_ids},
                                   records={key: deepcopy(self.records.get(key)) for key in shared_keys})
            yield unit
            self.rows.update(unit.players)
            self.records.update(unit.records)

    def call(self, api, params=None, pid="owner", *, authenticated=True):
        status, body = self.registry.dispatch(api, params or {}, {"playerId": pid} if authenticated else None)
        self.assertEqual(status, 200)
        return body

    def attack(self, pid="owner", owner="owner", index=1, operation=None):
        params = fixtures.request(owner, index)
        if operation is not None:
            params["operationId"] = operation
        return self.call(EXECUTE, params, pid)

    def befriend(self, a="owner", b="friend"):
        self.rows[a]["friends"][b] = {}
        self.rows[b]["friends"][a] = {}

    def current(self, pid="owner"):
        return self.raid.active(self.rows[pid])[1]

    def assert_recoverable(self, result, *, warning=True):
        self.assertIs(result["succeeded"], False)
        self.assertIs(result["recoverable"], True)
        self.assertNotIn("errorReason", result)
        self.assertTrue(result["errorCode"])
        self.assertTrue(result["message"])
        self.assertEqual("warning" in result, warning)

    def assert_fatal(self, result):
        self.assertIs(result["succeeded"], False)
        self.assertTrue(result["errorReason"])
        self.assertNotIn("recoverable", result)
        self.assertNotIn("warning", result)

    def test_spawn_logs_exact_encounter_shape_without_query_duplicates(self):
        expected = {"0": {"date": self.now, "action": "Encount", "from": {"name": "owner"},
                          "to": {"name": "boss_name"}}}
        self.assertEqual(self.call(LOGS), expected)
        self.call(ENTRIES)
        self.call(DETAIL, {"entry": {"owner": "owner", "index": 1}})
        self.assertEqual(self.call(LOGS), expected)
        self.assertEqual(self.call(LOGS, pid="outsider"), {})

    def test_paid_story_step_and_retry_write_one_encounter_log(self):
        raid = encounter_fixtures.Tables(None, clock=lambda: self.now)
        producer = RaidEncounters(raid, rng=encounter_fixtures.Rolls(0, 0))
        patrol = PatrolStory(SimpleNamespace())
        patrol.raid_encounters = producer
        player = fixtures.player("quest-player")
        args = dict(questType="story", questId=1, chapterId=1, areaId=1,
                    expectedStep=0, operationId="a" * 32)
        patrol.step(player, args)
        args.update(expectedStep=1, operationId="b" * 32)
        first = patrol.step(player, args)
        saved = deepcopy(player)
        self.assertEqual(patrol.step(player, args), first)
        self.assertEqual(player, saved)
        self.assertEqual(first["eventInfo"]["eventType"], 8)
        self.assertEqual([r["action"] for r in raid.logs(player, {}).values()], ["Encount"])

    def test_rescue_projects_only_invited_friends_and_dedupes_after_attack(self):
        self.befriend()
        self.assertEqual(self.call(RESCUE), {"friend": {}})
        expected = {"0": {"date": self.now, "action": "ReceiveRescue", "from": {"name": "owner"},
                          "to": {"name": "boss_name"}}}
        self.assertEqual(self.call(LOGS, pid="friend"), expected)
        self.assertEqual(self.call(LOGS, pid="outsider"), {})
        self.attack()
        self.now += 1
        self.assertEqual(self.call(RESCUE), {"friend": {}})
        self.assertEqual(self.call(LOGS, pid="friend"), expected)
        self.assertEqual(self.call(LOGS)["0"]["action"], "Result")

    def test_new_friend_and_new_encounter_get_distinct_rescue_events(self):
        self.befriend()
        self.call(RESCUE)
        self.befriend(b="other")
        self.call(RESCUE)
        self.assertEqual(len(self.call(LOGS, pid="other")), 1)
        self.current()["hp"] = 0
        self.call("battle/removeRaidBossWork", {"entry": {"owner": "owner", "index": 1}})
        self.now += 1
        self.raid.spawn(self.rows["owner"])
        self.call(RESCUE)
        self.assertEqual([r["date"] for r in self.call(LOGS, pid="friend").values()], [self.now, self.now - 1])
        self.assertEqual(len(self.call(LOGS)), 2)

    def test_unilateral_or_bilateral_unlink_hides_rescue_and_blocks_old_ticket(self):
        self.befriend()
        self.call(RESCUE)
        self.attack(pid="friend")
        accepted = deepcopy(self.rows)
        for sides in (("owner",), ("friend",), ("owner", "friend")):
            with self.subTest(sides=sides):
                self.rows = deepcopy(accepted)
                for pid in sides:
                    self.rows[pid]["friends"].pop("friend" if pid == "owner" else "owner")
                logs = self.call(LOGS, pid="friend")
                self.assertEqual(list(logs), ["0"])
                self.assertEqual(logs["0"]["action"], "Result")  # Own past battle, no peer identity.
                detail = self.call(DETAIL, {"entry": {"owner": "owner", "index": 2}}, "friend")
                self.assert_fatal(detail)
                self.assertNotEqual(detail.get("ownerInfo", {}).get("name"), "owner")
                before = deepcopy(self.rows)
                refused = self.attack(pid="friend")  # Even its successful old receipt is private now.
                self.assert_fatal(refused)
                self.assertEqual(self.rows, before)
                listed = self.call(ENTRIES, pid="friend")
                self.assertNotIn("owner", listed.get("friend", {}))

    def test_nonfriend_and_uninvited_battle_refusals_are_fatal_before_debit(self):
        before = deepcopy(self.rows)
        self.assert_fatal(self.call(DETAIL, {"entry": {"owner": "owner", "index": 1}}, "outsider"))
        self.assert_fatal(self.attack(pid="outsider"))
        self.assertEqual(self.rows, before)
        self.befriend()
        before = deepcopy(self.rows)
        self.assert_fatal(self.attack(pid="friend"))  # Accepted friend, but no rescue permission.
        self.assertEqual(self.rows, before)

    def test_missing_friend_record_does_not_block_logs_entries_or_rescue(self):
        self.befriend()
        self.rows["owner"]["friends"]["vanished"] = {}
        self.assertEqual(self.call(LOGS)["0"]["action"], "Encount")
        self.assertEqual(self.call(RESCUE), {"friend": {}})
        self.assertEqual(self.call(LOGS, pid="friend")["0"]["action"], "ReceiveRescue")
        self.assertEqual(self.call(ENTRIES)["player"]["entry"], {"owner": "owner", "index": 1})
        self.assertNotIn("vanished", self.rows)
        self.assertIn("vanished", self.rows["owner"]["friends"])  # No destructive relationship cleanup.

    def test_missing_explicit_owner_is_fatal_instead_of_an_optional_friend(self):
        self.rows["friend"]["friends"]["vanished"] = {}
        before = deepcopy(self.rows)
        self.assert_fatal(self.call(DETAIL, {"entry": {"owner": "vanished", "index": 1}}, "friend"))
        self.assert_fatal(self.attack(pid="friend", owner="vanished"))
        self.assertEqual(self.rows, before)

    def test_missing_row_marker_from_action_is_not_swallowed_or_retried(self):
        self.befriend()
        before = deepcopy(self.rows)
        with patch.object(self.raid, "append_log", side_effect=ValueError("no stub response: missing player friend")) as append:
            self.assertIn("errorReason", self.call(RESCUE))
            self.assertEqual(append.call_count, 1)
        self.assertEqual(self.rows, before)

    def test_rescue_partial_delivery_failure_rolls_back_every_recipient_and_marker(self):
        self.befriend()
        self.befriend(b="other")
        before = deepcopy(self.rows)
        original = self.raid.append_log
        count = 0

        def fail_second(*args, **kwargs):
            nonlocal count
            count += 1
            if count == 2:
                raise ValueError("invalid saved raid history")
            return original(*args, **kwargs)

        with patch.object(self.raid, "append_log", side_effect=fail_second):
            self.assertIn("errorReason", self.call(RESCUE))  # Bare-map fatal shape stays intact.
        self.assertEqual(self.rows, before)

    def test_legacy_receipts_migrate_once_without_invented_encounter_dates(self):
        self.attack()
        ledger = self.rows["owner"]["localRaidV1"]
        del ledger["logs"]
        first = self.call(LOGS)
        self.assertEqual([r["action"] for r in first.values()], ["Result"])
        self.assertEqual(first["0"]["values"], {"damage": 40})
        saved = deepcopy(self.rows)
        self.assertEqual(self.call(LOGS), first)
        self.assertEqual(self.rows, saved)

    def test_legacy_migration_uses_numeric_versions_after_sorted_json_save(self):
        self.attack()
        ledger = self.rows["owner"]["localRaidV1"]
        template = deepcopy(ledger["receipts"]["1"])
        ledger["receipts"] = {str(i): deepcopy(template) for i in range(1, LOG_LIMIT + 6)}
        for key, receipt in ledger["receipts"].items():
            receipt["feed"]["information"]["defender"]["initHp"] = int(key) + 60
        del ledger["logs"]
        self.rows["owner"] = json.loads(json.dumps(self.rows["owner"], sort_keys=True))
        result = self.call(LOGS)
        self.assertEqual([r["values"]["damage"] for r in result.values()], list(range(105, 5, -1)))

    def test_unknown_old_boss_is_skipped_without_losing_receipts_or_blocking_writers(self):
        self.attack()
        self.befriend()
        baseline = deepcopy(self.rows)
        definition = self.raid.definition

        def lookup(table, code):
            if table == "raidBoss" and code == "retired_boss":
                raise ValueError("stub has no assets: missing raidBoss entry retired_boss")
            return definition(table, code)

        for action in ("logs", "spawn", "rescue"):
            with self.subTest(action=action), patch.object(self.raid, "definition", side_effect=lookup):
                self.rows = deepcopy(baseline)
                target = self.rows["friend" if action == "rescue" else "owner"]
                ledger = self.raid.ledger(target)
                good = deepcopy(baseline["owner"]["localRaidV1"]["receipts"]["1"])
                bad = deepcopy(good)
                bad["feed"]["log"]["defenderId"] = "retired_boss"
                ledger["receipts"] = {"1": good, "2": bad, "broken": {}}
                ledger.pop("logs", None)
                receipts = deepcopy(ledger["receipts"])
                if action == "spawn":
                    self.raid.spawn(target)
                elif action == "rescue":
                    self.assertEqual(self.call(RESCUE), {"friend": {}})
                result = self.call(LOGS, pid=target["entity"]["playerId"])
                self.assertEqual(sum(r["action"] == "Result" for r in result.values()), 1)
                self.assertEqual(self.raid.ledger(self.rows[target["entity"]["playerId"]])["receipts"], receipts)

    def test_dates_are_floats_in_actual_json_including_pre_fix_journal(self):
        self.befriend()
        self.call(RESCUE)
        self.attack()
        # Simulate an already-saved journal from the earlier raid format.
        self.rows["owner"]["localRaidV1"]["logs"][0]["payload"]["date"] = self.now
        for pid in ("owner", "friend"):
            result = json.loads(json.dumps(self.call(LOGS, pid=pid)))
            self.assertTrue(result)
            for event in result.values():
                self.assertIs(type(event["date"]), float)

    def test_history_limit_keeps_numeric_newest_first_and_does_not_prune_receipts(self):
        first = self.attack()
        for _ in range(LOG_LIMIT + 3):
            self.now += 1
            self.raid.spawn(self.rows["owner"])
        logs = self.call(LOGS)
        self.assertEqual(list(logs), [str(i) for i in range(LOG_LIMIT)])
        self.assertEqual([r["date"] for r in logs.values()], list(range(self.now, self.now - LOG_LIMIT, -1)))
        saved = deepcopy(self.rows)
        with patch("app.protocol.envelope._now", return_value=first["now"]):
            self.assertEqual(self.attack(), first)
        self.assertEqual(self.rows, saved)

    def test_evicted_rescue_event_is_not_resurrected_by_duplicate_request(self):
        self.befriend()
        self.call(RESCUE)
        for _ in range(LOG_LIMIT):
            self.raid.spawn(self.rows["friend"])
        self.call(RESCUE)
        self.assertTrue(all(r["action"] == "Encount" for r in self.call(LOGS, pid="friend").values()))

    def test_friend_advances_entry_old_owner_attack_warns_then_refresh_can_attack(self):
        self.befriend()
        self.call(RESCUE)
        self.attack(pid="friend")
        before = deepcopy((self.rows, self.records))
        warning = self.attack()
        self.assert_recoverable(warning)
        self.assertEqual(warning["errorCode"], "state_conflict")
        self.assertEqual((self.rows, self.records), before)
        current = self.call(ENTRIES)["player"]["entry"]
        self.assertEqual(current["index"], 2)
        result = self.attack(index=current["index"])
        self.assertTrue(result["succeeded"])
        self.assertEqual(self.rows["owner"]["actionPoints"]["battlePoint"]["point"], 80)

    def test_friend_first_kill_returns_warning_for_old_and_current_versions(self):
        self.befriend()
        self.call(RESCUE)
        self.raid.damage = 100
        self.attack(pid="friend")
        before = deepcopy((self.rows, self.records))
        for index in (1, 2):
            self.assert_recoverable(self.attack(index=index))
        self.assertEqual((self.rows, self.records), before)
        self.assertEqual(self.call(ENTRIES)["player"]["raidBossInfo"]["status"], "punish")

    def test_real_concurrent_attackers_one_entry_one_settlement_and_one_warning(self):
        self.befriend()
        self.call(RESCUE)
        self.raid.damage = 100
        gate = Barrier(2)

        def run(pid):
            gate.wait()
            return self.attack(pid=pid)

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(run, ("owner", "friend")))
        self.assertEqual(sum(r["succeeded"] is True for r in results), 1)
        self.assertEqual(sum("warning" in r for r in results), 1)
        self.assertEqual(sum(len(p.get("localRaidV1", {}).get("receipts", {})) for p in self.rows.values()), 1)
        total_bp = sum(self.rows[p]["actionPoints"]["battlePoint"]["point"] for p in ("owner", "friend"))
        self.assertIn(total_bp, (180, 190))

    def test_concurrent_replays_same_actor_charge_once_and_log_once(self):
        gate = Barrier(2)

        def run(_):
            gate.wait()
            return self.attack(operation="raid_operation_0001")

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(run, range(2)))
        self.assertEqual(results[0]["information"], results[1]["information"])
        self.assertEqual(self.rows["owner"]["actionPoints"]["battlePoint"]["point"], 80)
        self.assertEqual([r["action"] for r in self.call(LOGS).values()], ["Result", "Encount"])

    def test_countdown_exact_boundary_and_finished_target_leave_balances_unchanged(self):
        baseline = deepcopy(self.rows)
        for delta, hp, permitted in ((-1, 100, False), (0, 100, False), (1, 100, True), (1, 0, False)):
            with self.subTest(delta=delta, hp=hp):
                self.rows = deepcopy(baseline)
                self.current().update(limitDate=self.now + delta, hp=hp)
                before = deepcopy((self.rows, self.records))
                result = self.attack()
                if permitted:
                    self.assertTrue(result["succeeded"])
                else:
                    self.assert_recoverable(result)
                    self.assertEqual((self.rows, self.records), before)

    def test_removed_or_replaced_entry_detail_uses_native_list_refresh_shape(self):
        self.current()["limitDate"] = self.now
        self.call("battle/removeRaidBossWork", {"entry": {"owner": "owner", "index": 1}})
        for replaced in (False, True):
            with self.subTest(replaced=replaced):
                if replaced:
                    self.raid.spawn(self.rows["owner"], "raidBoss1_00019_01")
                before = deepcopy(self.rows)
                self.assert_recoverable(self.attack())
                detail = self.call(DETAIL, {"entry": {"owner": "owner", "index": 1}})
                self.assert_recoverable(detail, warning=False)
                self.assertEqual(detail["ownerInfo"]["name"], "owner")
                self.assertEqual(detail["raidBossInfo"], {})
                self.assertEqual(detail["playersInfo"], {})
                self.assertEqual(self.rows, before)

    def test_operation_and_entry_replays_survive_expiry_death_and_removal(self):
        self.raid.damage = 100
        first = self.attack(operation="raid_operation_0001")
        self.now += 8000
        self.call("battle/removeRaidBossWork", {"entry": {"owner": "owner", "index": 2}})
        for operation in ("raid_operation_0001", "raid_operation_0002", None):
            result = self.attack(operation=operation)
            self.assertEqual(result["information"], first["information"])
            self.assertNotIn("warning", result)
        self.assertEqual(self.rows["owner"]["actionPoints"]["battlePoint"]["point"], 80)
        self.assertEqual(len(self.rows["owner"]["localRaidV1"]["receipts"]), 1)
        self.assertEqual([r["action"] for r in self.call(LOGS).values()], ["Result", "Encount"])

    def test_operation_cannot_rebind_entry_owner_or_deck(self):
        self.befriend()
        self.raid.spawn(self.rows["friend"])
        self.call(RESCUE, pid="friend")
        self.attack(operation="raid_operation_0001")
        for owner, index in (("owner", 2), ("friend", 1)):
            before = deepcopy((self.rows, self.records))
            result = self.attack(owner=owner, index=index, operation="raid_operation_0001")
            self.assert_recoverable(result, warning=False)
            self.assertEqual((self.rows, self.records), before)
        params = fixtures.request("owner", 1)
        params["battleInformation"]["deckIndex"]["attacker"] = 1
        self.assert_recoverable(self.call(EXECUTE, params), warning=False)

    def test_invalid_operation_is_rejected_before_debit(self):
        for operation in ("short", [], 123):
            before = deepcopy(self.rows)
            self.assert_recoverable(self.attack(operation=operation), warning=False)
            self.assertEqual(self.rows, before)

    def test_warning_attempt_does_not_consume_operation_identity(self):
        self.current()["limitDate"] = self.now
        self.assert_recoverable(self.attack(operation="raid_operation_0001"))
        self.assertNotIn("operations", self.rows["owner"]["localRaidV1"])

    def test_authentication_is_fatal_and_never_becomes_warning_or_logs(self):
        before = deepcopy(self.rows)
        for api in (EXECUTE, DETAIL, LOGS, RESCUE):
            body = self.call(api, fixtures.request("owner", 1) if api == EXECUTE else {}, authenticated=False)
            self.assertEqual(body["errorReason"], "authentication required")
            self.assertNotIn("warning", body)
            self.assertNotIn("recoverable", body)
        self.assertEqual(self.rows, before)

    def test_failed_reward_rolls_back_result_log_operation_hp_and_bp(self):
        before = deepcopy((self.rows, self.records))
        with patch("app.business.reward_delivery.RewardDelivery.grant", side_effect=ValueError("invalid reward")):
            self.assert_recoverable(self.attack(operation="raid_operation_0001"), warning=False)
        self.assertEqual((self.rows, self.records), before)

    def test_transaction_conflict_rolls_back_and_uses_native_warning(self):
        original = self.atomic

        @contextmanager
        def conflict(**kwargs):
            with original(**kwargs) as unit:
                yield unit
                raise state.StateConflictError("player revision changed")

        before = deepcopy((self.rows, self.records))
        for mode in (SkillBattleMode.RAID_BOSS, SkillBattleMode.GIGANTIC_RAID_BOSS):
            with self.subTest(mode=mode), patch.object(self.raid, "atomic", conflict), patch.object(self.raid, "combat_mode", mode):
                result = self.attack(operation="raid_operation_0001")
            self.assert_recoverable(result, warning=mode == SkillBattleMode.RAID_BOSS)
            self.assertEqual((self.rows, self.records), before)
            if mode == SkillBattleMode.RAID_BOSS:
                self.assertEqual(result["errorCode"], "state_conflict")

    def test_local_undo_reconstructs_history_and_operation_aliases(self):
        self.records[NAMESPACE, "owner"] = None
        before = deepcopy(self.rows["owner"])
        scenario = RaidScenario(self.raid, STARTER, "item11_0001101")
        scenario.state = SimpleNamespace(atomic=self.atomic)
        scenario.prepare("owner")
        index = self.current()["index"]
        self.attack(index=index, operation="raid_operation_0001")
        self.attack(index=index, operation="raid_operation_0002")
        scenario.restore("owner", original=True)
        final = deepcopy(self.rows["owner"])
        final["localRaidV1"]["nextIndex"] = before["localRaidV1"]["nextIndex"]
        self.assertEqual(final, before)

    def test_logs_are_json_numeric_maps_with_message_key_and_real_result_damage(self):
        self.attack()
        result = json.loads(json.dumps(self.call(LOGS)))
        self.assertEqual(result["0"]["values"]["damage"], 40)
        self.assertIs(result["0"]["punish"], False)
        self.assertEqual(result["0"]["to"]["name"], "boss_name")
        self.assertNotIn("owner", result["0"])

import datetime as dt
import json
import sqlite3
from pathlib import Path
import tempfile
import time
import unittest
import threading
from unittest.mock import Mock, patch

from services import headmao as h
from services import headmao_desktop as ui


def message(idx=1, text="hello", **kwargs):
    stamp = dt.datetime.now(dt.timezone.utc).isoformat()
    return dict(dict(localId=idx, timestamp=stamp, chatId="g", type=1, content=text,
                     sender="member", senderName="guest", isSelf=False), **kwargs)


class WorkerTest(unittest.TestCase):
    def setUp(self):
        self.cfg = dict(name="Bot", dm=["d"], groups=["g"], proactive=["g"],
                        persona="friendly", friends="group-only", friends_chat="g", account="correct",
                        members={"friend": ["pal"]})
        self.store = h.Store(":memory:")
        self.addCleanup(self.store.db.close)
        self.worker = h.Worker(self.cfg, self.store)
        self.addCleanup(self.worker.pool.shutdown)
        self.now = time.time()
        self.mention = message(2, "@Bot 打电话给pal", isMentioned=True)

    def claim(self, rows, chat="g", seed=None):
        return self.store.claim(chat, rows, chat=="g", True, self.now, "Bot", seed)

    def test_no_backfill_and_identical_new_request(self):
        self.assertEqual(self.claim([self.mention]), (None, "baseline"))
        self.assertEqual(self.claim([self.mention]), (None, None))
        new = dict(self.mention, localId=3)
        self.assertEqual(self.claim([self.mention, new]), (new, "mention"))
        self.assertEqual(self.claim([new]), (None, None))

    def test_cursor_survives_crash_after_claim(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp)/"s"
            first = h.Store(db)
            first.claim("g", [message()], True, True, self.now, "Bot")
            first.claim("g", [self.mention], True, True, self.now, "Bot")
            first.db.close()
            second = h.Store(db)
            self.assertEqual(second.claim("g", [self.mention], True, True, self.now, "Bot"), (None,None))
            second.db.close()

    def test_latest_mention_not_last_speaker(self):
        self.claim([message()])
        self.assertEqual(self.claim([self.mention, message(3, "为什么？")]), (self.mention, "mention"))

    def test_skip_own_and_stale(self):
        self.claim([message()])
        self.assertIsNone(self.claim([message(3, isSelf=True)])[0])
        self.assertIsNone(self.claim([dict(self.mention, localId=4, timestamp="2021-01-01T00:00:00Z")])[0])

    def test_proactive_and_cooldown(self):
        self.claim([message()])
        self.assertEqual(self.claim([message(2, "有什么可以帮我？")])[1], "join")
        self.assertIsNone(self.claim([message(3, "Bot 在吗")])[0])
        self.assertEqual(self.claim([message(4, "@Bot 你好")])[1], "mention")
        self.assertIsNone(self.claim([message(5, "密码是什么？")])[0])

    def test_proactive_seed_and_daily_limit(self):
        day = time.strftime("%Y-%m-%d")
        self.claim([message()], seed={"counts": {day:3}})
        self.assertIsNone(self.claim([message(2,"求助")])[0])

    def test_dm_has_no_group_map_or_dial(self):
        self.claim([message()], "d")
        self.assertEqual(self.claim([self.mention],"d")[1], "dm")
        system, _ = h.prompt(self.cfg, "d", [self.mention], self.mention, "dm")
        self.assertNotIn("group-only", system)
        cfg = dict(self.cfg,groups=["g","test"])
        self.assertNotIn("group-only", h.prompt(cfg,"test",[],self.mention,"mention")[0])
        self.assertIn("group-only", h.prompt(cfg,"g",[],self.mention,"mention")[0])
        self.worker.generate = Mock(return_value="hello")
        self.worker.deliver = Mock(return_value="confirmed")
        with patch.object(h.subprocess,"run") as run:
            self.worker.respond("d", self.mention, "dm", "hello")
            run.assert_not_called()

    def test_only_current_trusted_command_can_dial(self):
        for text in ("@Bot 你不要打给pal","@Bot 打给pal吗？","他说打给pal","@Bot 打给pal或者其他人"):
            self.assertFalse(h.dial_target(dict(self.mention,content=text), self.cfg["members"],"Bot"))
        for extra in ({"type":49},{"isMentioned":False}):
            self.assertIsNone(h.dial_target(dict(self.mention,**extra),self.cfg["members"],"Bot"))
        for text in ("@Bot 打电话给pal，叫佢下来", "@Bot call pal", "@Bot 打俾pal", "@Bot 打个电话比pal"):
            self.assertEqual(h.dial_target(dict(self.mention,content=text),self.cfg["members"],"Bot"),"friend")

    @patch.object(h, "busy", return_value=False)
    def test_dial_passes_only_config_target_and_current_group(self, busy):
        self.worker.messages = Mock(return_value=[self.mention])
        with patch.object(h.subprocess, "run", return_value=Mock(returncode=0,stdout=b'{"started":true}')) as run:
            result = self.worker.respond("g", self.mention, "mention", None)
        self.assertEqual(result,"dialed")
        self.assertEqual(run.call_args.args[0], [h.CALL,"friend","--expected-chat-id","g",
                        "--gpt-voice","--voice-opening-local-id","2"])

    def test_bad_chat_and_wrong_account(self):
        self.worker.api = Mock(return_value={"status":"logged_in","loggedInUser":"other"})
        self.assertFalse(self.worker.authenticated())
        with self.assertRaises(ValueError):
            self.worker.messages("outsider")
        self.worker.api.return_value = [message(chatId="d")]
        with self.assertRaises(ValueError):
            self.worker.messages("g")

    @patch.object(h, "busy", return_value=False)
    @patch.object(h.time, "sleep")
    def test_confirm_real_self_echo_without_resend(self, sleep, busy):
        with tempfile.TemporaryDirectory() as tmp, patch.object(h,"LOCK",Path(tmp)/"lock"):
            self.worker.send_checked = Mock(return_value=True)
            self.worker.messages = Mock(return_value=[message()])
            self.assertEqual(self.worker.deliver("g","hello",False),"pending")
            self.assertEqual(self.store.reconcile("g",[message()],self.now+9),"pending")
            self.assertEqual(self.store.reconcile("g",[message(2,isSelf=True)],self.now+20),"confirmed")
            self.worker.send_checked.assert_called_once()
            self.assertIsNone(self.store.receipt("g"))

    @patch.object(h, "busy", return_value=False)
    def test_only_allowlist_and_no_replay_when_model_fails(self, busy):
        self.worker.authenticated = Mock(return_value=True)
        self.worker.api = Mock(return_value=[{"id":"outsider"}])
        self.worker.messages = Mock(side_effect=lambda c,limit:[message(chatId=c)])
        self.worker.poll()
        self.worker.messages.side_effect=lambda c,limit:[self.mention] if c=="g" else [message(chatId=c)]
        self.worker.respond=Mock(side_effect=TimeoutError())
        with self.assertLogs("headmao", level="ERROR"):
            self.worker.poll()
        self.worker.poll()
        self.worker.respond.assert_called_once()
        self.assertTrue(all(args.args[0] in ("g","d") for args in self.worker.messages.call_args_list))

    def test_no_reply_never_leaves_service(self):
        self.worker.model = Mock(return_value="NO_REPLY")
        self.worker.deliver = Mock()
        self.assertEqual(self.worker.respond("g", message(), "join", "NO_REPLY"),"silent")
        self.worker.deliver.assert_not_called()

    def test_window_is_bounded(self):
        rows = [message(i,"x"*1000) for i in range(99)]
        sys, data = h.prompt(self.cfg, "g", rows, rows[-1], "mention")
        self.assertIn("group-only",sys)
        self.assertEqual(len(data["最近对话"]),24)
        self.assertLess(len(json.dumps(data)),20000)

    def test_ambiguous_name_or_wrong_open_target_never_pastes(self):
        self.cfg["names"] = {"g":"group"}
        chats = [{"id":"g","name":"group"}]
        self.worker.api = Mock(side_effect=[
            chats+[{"id":"d","name":"group"}], chats, {"ok":True,"username":"d"},
            chats, {"ok":True}])
        with patch.object(h.subprocess, "run") as run:
            for _ in range(3):
                self.assertFalse(self.worker.send_checked("g", "text"))
            run.assert_not_called()
        self.assertFalse(ui.matches_row("group2 hello", "group"))
        self.assertTrue(ui.matches_row("group 12:30", "group"))

    def test_wrong_title_blocks_even_if_row_matches(self):
        frame, row, title, edit, send = (Mock() for _ in range(5))
        row.get_name.return_value = "one xx"
        title.get_name.return_value = "two"
        edit.get_name.return_value = "one"
        with patch.object(ui, "A", Mock(), create=True), self.assertRaises(ui.Refused):
            ui.check(frame, (row, title, edit, send), "one", "")

    def test_followup_survives_intervening_self_reply(self):
        self.claim([message()])
        new = [message(2,"@Bot one"), message(3,"@Bot two"), message(4,isSelf=True)]
        self.assertEqual(self.claim(new)[0]["localId"],2)
        self.assertEqual(self.claim(new)[0]["localId"],3)
        self.assertEqual(self.claim(new),(None,None))
        self.assertEqual(self.store.cursor("g"),4)

    def test_receipt_late_wrong_or_missing(self):
        self.claim([message()])
        self.store.expect("g",1,"expected",True)
        rows = [message(1,"expected",isSelf=True), message(2,"other",isSelf=True),
                message(3,"expected")]
        self.assertEqual(self.store.reconcile("g",rows,self.now+25),"pending")
        self.assertEqual(self.store.reconcile("g",rows,self.now+125),"unconfirmed")
        self.assertIsNone(self.store.receipt("g"))
        self.assertEqual(self.store.db.execute("SELECT count FROM chats").fetchone()[0],0)

    def test_outbound_call_cancellations(self):
        for text in ("@Bot 打给pal，先别打", "@Bot 打给pal，还是算了", "@Bot 打给pal，或者乙",
                     "@Bot 打给pal 等下", "@Bot 打给pal，明天", "@Bot 打给pal 或者乙",
                     "@Bot 打给pal，同佢講算啦", "@Bot 打给pal，测试一下",
                     "@Bot 打个电话比pal，叫他下来，迟点再打", "@Bot 打俾pal，叫佢落嚟，今晚先打",
                     "@Bot 打俾pal，叫佢落嚟等我通知先打", "@Bot 打给pal，叫他下午三点打",
                     "@Bot 打给pal，叫他10分钟后打", "@Bot 打给pal，叫他20:00打"):
            self.assertFalse(h.dial_target(dict(self.mention, content=text),
                                           self.cfg["members"],"Bot"), text)
        self.assertFalse(h.dial_target(dict(self.mention,reply={"content":"x"}),
                                       self.cfg["members"],"Bot"))

    @patch.object(h,"busy",return_value=False)
    def test_next_message_cancels_call(self, busy):
        self.worker.messages = Mock(return_value=[self.mention, message(3,"算了")])
        with patch.object(h.subprocess,"run") as run:
            self.assertEqual(self.worker.respond("g", self.mention, "mention", None),"call_skipped")
            run.assert_not_called()

    @patch.object(h,"busy",return_value=False)
    def test_never_replay_call_on_start_or_busy_error_reply(self, busy):
        self.worker.messages = Mock(return_value=[self.mention])
        self.worker.deliver = Mock(return_value="busy")
        old = dict(self.mention, timestamp=dt.datetime.fromtimestamp(
            self.worker.started-3, dt.timezone.utc).isoformat())
        with patch.object(h.subprocess,"run",return_value=Mock(returncode=1)) as run:
            self.assertEqual(self.worker.respond("g",old,"mention",None),"call_skipped")
            with self.assertLogs("headmao",level="WARNING"):
                self.assertEqual(self.worker.respond("g",self.mention,"mention",None),"dial_failed")
            run.assert_called_once()

    @patch.object(h.time,"sleep")
    def test_retry_only_inference(self, sleep):
        self.worker.model = Mock(side_effect=[TimeoutError(), "answer"])
        with self.assertLogs("headmao",level="WARNING"):
            self.assertEqual(self.worker.generate("g",[],message(),"mention"),"answer")
        self.assertEqual(self.worker.model.call_count,2)
        error=h.urllib.error.HTTPError("mock",401,"unauthorized",{},None)
        self.worker.model = Mock(side_effect=error)
        with self.assertRaises(h.urllib.error.HTTPError):
            self.worker.generate("g",[],message(),"mention")
        self.worker.model.assert_called_once()

    def test_persistent_scoped_notes_with_bounded_recall(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"state"
            s = h.Store(path)
            s.remember("g","one","记住：喜欢喝咖啡")
            for i in range(40):
                s.remember("g","one","记住：记录%d"%i)
            self.assertEqual(s.db.execute("SELECT count(*) FROM notes").fetchone()[0],41)
            s.db.close()
            s=h.Store(path)
            self.assertEqual(s.notes("g","one","咖啡")[0],"喜欢喝咖啡")
            self.assertEqual(len(s.notes("g","one")),12)
            self.assertEqual(s.notes("g","one")[0],"记录39")
            self.assertFalse(s.notes("d","one"))
            self.assertFalse(s.notes("g","two"))
            s.remember("g","two","忘记记录39")
            self.assertIn("记录39",s.notes("g","one"))
            s.remember("g","one","忘记记录39")
            self.assertNotIn("记录39",s.notes("g","one"))
            s.db.close()

    def test_pending_receipt_does_not_block_next_message_or_double_count(self):
        self.claim([message()], "d")
        self.store.expect("d",1,"same",False)
        self.worker.messages=Mock(return_value=[message(2,"next",chatId="d")])
        self.worker.prepare=Mock(return_value="same")
        self.worker.collect("d",2,0)
        self.assertEqual(self.worker.jobs["d"][0]["localId"],2)
        self.store.expect("d",2,"same",False)
        rows=[message(3,"same",isSelf=True)]
        self.store.reconcile("d",rows,self.now+12)
        self.assertEqual(self.store.receipt("d")[0],3)
        self.assertEqual(self.store.reconcile("d",rows,self.now+18),"pending")
        rows.append(message(4,"same",isSelf=True))
        self.assertEqual(self.store.reconcile("d",rows,self.now+24),"confirmed")
        self.assertIsNone(self.store.receipt("d"))

    def test_late_receipt_out_of_order(self):
        self.claim([message()])
        self.store.expect("g",1,"old",False)
        self.store.expect("g",2,"new",False)
        self.store.finish("g","pending")
        self.store.reconcile("g",[message(3,"new",isSelf=True)],self.now+10)
        self.assertEqual(self.store.receipt("g")[1],h.digest("old"))
        self.store.reconcile("g",[],self.now+125)
        self.assertEqual(self.store.db.execute("select result from chats").fetchone()[0],"confirmed")

    def test_legacy_pending_survives_upgrade(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"state"
            db=sqlite3.connect(path)
            db.execute("CREATE TABLE receipts(chat TEXT PRIMARY KEY,after_id INTEGER,digest BLOB,sent REAL,proactive INTEGER)")
            db.execute("INSERT INTO receipts VALUES(?,?,?,?,?)",("d",1,h.digest("old"),self.now,0))
            db.commit()
            db.close()
            store=h.Store(path)
            store.expect("d",2,"next",False)
            store.db.close()
            store=h.Store(path)
            self.assertEqual(store.db.execute("select count(*) from receipts").fetchone()[0],2)
            store.db.close()

    @patch.object(h,"busy",return_value=False)
    def test_restart_recovers_generation_not_desktop_attempt(self,busy):
        with tempfile.TemporaryDirectory() as tmp, patch.object(h,"LOCK",Path(tmp)/"lock"):
            path=Path(tmp)/"state"
            rows=[message(1,chatId="d"),message(2,"question",chatId="d")]
            store=h.Store(path)
            store.claim("d",rows[:1],False,False,self.now,"Bot")
            store.claim("d",rows,False,False,self.now,"Bot",members=self.cfg["members"])
            store.db.close()
            self.worker.store=h.Store(path)
            self.worker.messages=Mock(return_value=rows)
            self.worker.prepare=Mock(return_value="answer")
            self.worker.collect("d",2,0)
            self.assertEqual(self.worker.jobs["d"][0],rows[1])
            self.worker.send_checked=Mock(side_effect=TimeoutError())
            with self.assertRaises(TimeoutError):
                self.worker.deliver("d","answer",False)
            self.worker.store.db.close()
            self.worker.store=h.Store(path)
            self.worker.jobs.clear()
            self.worker.collect("d",2,0)
            self.assertFalse(self.worker.jobs)
            self.worker.store.db.close()

    def test_no_recovery_for_dials_notes_and_changed_requests(self):
        for text in ("@Bot 打给pal","@Bot 记住资料","@Bot 忘记资料"):
            self.assertFalse(h.resumable(dict(self.mention,content=text),"mention","Bot",self.cfg["members"]))
        self.claim([message()])
        msg=message(2,"@Bot 问题")
        self.store.claim("g",[msg],True,False,self.now,"Bot",members=self.cfg["members"])
        self.worker.messages=Mock(return_value=[dict(msg,content="@Bot 另一个问题")])
        with self.assertLogs("headmao",level="WARNING"):
            self.worker.collect("g",2,0)
        self.assertFalse(self.worker.jobs)
        self.assertIsNone(self.store.generating("g"))

    @patch.object(h,"busy",return_value=False)
    def test_slow_model_does_not_block_group(self, busy):
        gate = threading.Event()
        started = threading.Event()
        def generate(chat,*args):
            if chat=="d":
                gate.wait(3)
            else:
                started.set()
            return "ok"
        self.worker.authenticated=Mock(return_value=True)
        self.worker.generate=generate
        self.worker.api=Mock(return_value=[])
        self.worker.deliver=Mock(return_value="confirmed")
        self.worker.messages=lambda c,limit:[message(chatId=c)]
        self.worker.poll()
        self.worker.messages=lambda c,limit:[message(2,"@Bot hello",chatId=c)]
        try:
            self.worker.poll()
            self.assertTrue(started.wait(1))
            if "g" in self.worker.jobs:
                self.worker.jobs["g"][2].result(1)
            self.worker.poll()
            self.worker.deliver.assert_called_once_with("g","ok",False)
            self.assertIn("d",self.worker.jobs)
        finally:
            gate.set()

    def test_long_call_defers_direct_message_not_stale_dial(self):
        self.claim([message()])
        earlier = dict(self.mention, timestamp=dt.datetime.fromtimestamp(
            time.time()-1200,dt.timezone.utc).isoformat())
        msg,kind=self.store.claim("g",[earlier],True,True,self.now,"Bot",since=self.now-1800)
        self.assertEqual(kind,"mention")
        self.assertEqual(self.worker.respond("g",msg,kind,None),"call_skipped")

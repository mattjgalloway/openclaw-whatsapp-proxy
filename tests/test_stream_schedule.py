from datetime import datetime
from zoneinfo import ZoneInfo
import copy
import importlib.util
from pathlib import Path
import tempfile
import unittest
import json

spec=importlib.util.spec_from_file_location('scheduled_receiver',Path(__file__).resolve().parents[1]/'integrations/openclaw/receiver.py')
r=importlib.util.module_from_spec(spec);spec.loader.exec_module(r)
CHAT='120363000000001@g.us'
OTHER='120363000000002@g.us'
SCHEDULE={'timezone':'Europe/London','daily_catchup':'00:00','fast_window':{'start':'07:00','end':'08:30','quiet_seconds':300,'max_wait_seconds':300}}
def stamp(day,clock):return int(datetime.fromisoformat(day+'T'+clock).replace(tzinfo=ZoneInfo('Europe/London')).timestamp())

class ScheduleTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);p=self.root/'policy.md';p.write_text('Synthetic trusted policy')
        self.q=r.Queue(self.root/'q.db');self.calls=[]
        self.cfg={'agent_id':'main','streams':[{'id':'scheduled','processing_chats':[CHAT],'policy_file':str(p),'schedule':copy.deepcopy(SCHEDULE)}]}
    def add(self,mid,when,chat=CHAT):self.q.ingest([{'chat':chat,'message_id':mid}],now=when)
    def tick(self,when,send=None):
        def fake(bid,body):self.calls.append((bid,body));return {'ok':True,'runId':'synthetic'}
        return self.q.drain(self.cfg,send or fake,now=when,scope_resolver=lambda:{CHAT,OTHER})
    def mids(self):return [x['message_id'] for _,body in self.calls for x in json.loads(body['message'].rsplit('\n',1)[1])]
    def test_daytime_held_then_midnight_cutoff(self):
        self.add('day',stamp('2026-12-07','12:00'))
        self.tick(stamp('2026-12-07','23:59'));self.assertEqual(self.calls,[])
        self.add('after-midnight',stamp('2026-12-08','00:00:30'))
        self.tick(stamp('2026-12-08','00:01'))
        self.assertEqual(self.mids(),['day'])
        self.tick(stamp('2026-12-08','03:00'));self.assertEqual(self.mids(),['day'])
    def test_morning_five_minute_maximum_despite_new_arrivals(self):
        self.add('first',stamp('2026-12-08','07:01'))
        self.tick(stamp('2026-12-08','07:05'));self.assertEqual(self.calls,[])
        self.add('new',stamp('2026-12-08','07:05:30'))
        self.tick(stamp('2026-12-08','07:06'));self.assertEqual(self.mids(),['first','new'])
    def test_end_boundary_flush_then_hold_new_daytime_arrivals(self):
        self.add('before',stamp('2026-12-08','08:29:40'))
        self.tick(stamp('2026-12-08','08:29:50'));self.assertEqual(self.calls,[])
        self.tick(stamp('2026-12-08','08:30'));self.assertEqual(self.mids(),['before'])
        self.add('after',stamp('2026-12-08','08:30:01'))
        self.tick(stamp('2026-12-08','08:31'));self.tick(stamp('2026-12-08','18:00'))
        self.assertEqual(self.mids(),['before'])
        self.tick(stamp('2026-12-09','00:00'));self.assertEqual(self.mids(),['before','after'])
    def test_missed_midnight_and_large_backlog_drain_without_post_cutoff_leak(self):
        for i in range(101):self.add(str(i),stamp('2026-12-07','23:00'))
        self.add('new-day',stamp('2026-12-08','00:02'))
        self.tick(stamp('2026-12-08','00:05'));self.assertEqual(len(self.mids()),100)
        self.tick(stamp('2026-12-08','00:06'));self.assertEqual(len(self.mids()),101)
        self.assertNotIn('new-day',self.mids())
    def test_overnight_messages_catch_up_at_morning_start(self):
        self.add('overnight',stamp('2026-12-08','02:00'))
        self.tick(stamp('2026-12-08','06:59'));self.assertEqual(self.calls,[])
        self.tick(stamp('2026-12-08','07:00'));self.assertEqual(self.mids(),['overnight'])
    def test_local_windows_survive_summer_and_clock_change_days(self):
        cfg={'schedule':SCHEDULE}
        for day in ('2026-07-01','2026-03-29','2026-10-25','2026-12-08'):
            self.assertEqual(r.schedule_mode(cfg,stamp(day,'07:00'))['mode'],'fast')
            self.assertEqual(r.schedule_mode(cfg,stamp(day,'08:29'))['mode'],'fast')
            self.assertEqual(r.schedule_mode(cfg,stamp(day,'08:30'))['cutoff'],stamp(day,'08:30'))
            self.assertEqual(r.schedule_mode(cfg,stamp(day,'00:01'))['cutoff'],stamp(day,'00:00'))
    def test_schedule_cannot_change_other_stream_timing(self):
        other={k:v for k,v in self.cfg['streams'][0].items() if k!='schedule'}
        other.update(id='other',processing_chats=[OTHER],quiet_seconds=0,max_wait_seconds=3600)
        self.cfg['streams'].append(other)
        self.add('school',stamp('2026-12-08','12:00'))
        self.add('other',stamp('2026-12-08','12:00'),OTHER)
        self.tick(stamp('2026-12-08','12:01'));self.assertEqual(self.mids(),['other'])
    def test_invalid_schedules_fail_before_dispatch(self):
        for schedule in ({},dict(SCHEDULE,timezone='Invalid/Zone'),dict(SCHEDULE,daily_catchup='0:00'),dict(SCHEDULE,daily_catchup='12:00'),dict(SCHEDULE,fast_window=dict(SCHEDULE['fast_window'],end='06:00'))):
            self.cfg['streams'][0]['schedule']=schedule
            with self.assertRaises((ValueError,KeyError)):self.tick(stamp('2026-12-08','12:00'))
        self.assertEqual(self.calls,[])
    def test_uncertain_night_batch_reuses_original_key_and_body(self):
        self.add('prior',stamp('2026-12-07','12:00'));failed=[]
        def fail(bid,body):failed.append((bid,body));raise TimeoutError()
        self.tick(stamp('2026-12-08','00:00'),fail)
        self.add('after',stamp('2026-12-08','00:01'))
        self.tick(stamp('2026-12-08','00:02'))
        self.assertEqual(self.calls[0],failed[0]);self.assertEqual(self.mids(),['prior'])

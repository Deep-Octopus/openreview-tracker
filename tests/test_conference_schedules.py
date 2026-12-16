from datetime import datetime, timezone
import json
from pathlib import Path
import socket
import tempfile
import unittest
from unittest.mock import MagicMock,patch

from app import conference_schedules as c
from app import paper_progress as p
from app import feishu_worker as w

VENUE='Example.org/2028/Conference'
URL='https://conference.example/2028/dates'
HTML='''<h1>Example Conference 2028</h1><p>All deadlines are AoE.</p>
<table><tr><td>Paper submission deadline</td><td>September 15, 2027</td></tr>
<tr><td>Author response period</td><td>October 24-31, 2027</td></tr>
<tr><td>Decision notification</td><td><del>November 15, 2027</del>November 30, 2027</td></tr></table>
<p>Camera-ready deadline: 14 December 2027</p>'''


def manual_event(key='decision',date='2027-12-01',**extra):
    return {'key':key,'label':p.LABELS.get(key,'Custom stage'),'date':date,**extra}


class GenericParserTests(unittest.TestCase):
    def test_unadapted_venue_common_table_range_and_obsolete_dates(self):
        result=c.parse_generic(VENUE,HTML,URL)
        dates={e['key']:e['date'] for e in result['events']}
        self.assertEqual(dates,{'submission_end':'2027-09-15','response_start':'2027-10-24','response_end':'2027-10-31','decision':'2027-11-30','camera_ready':'2027-12-14'})
        self.assertTrue(all(e['timezone']=='AoE' for e in result['events']))
        self.assertNotIn(VENUE,p.PROFILES)
        self.assertEqual(result['conflicts'],[])

    def test_explicit_times_offsets_iso_chinese_and_no_invented_time(self):
        for text,expected in [('Decision notification: 2027-11-30 11:59 PM UTC-12','2027-12-01T11:59:00+00:00'),
                              ('Decision notification: 2027-11-30T12:00:00+08:00','2027-11-30T04:00:00+00:00')]:
            event=c.parse_generic(VENUE,'<p>'+text+'</p>',URL)['events'][0]
            self.assertEqual(event['at'],datetime.fromisoformat(expected).timestamp())
        events=c.parse_generic(VENUE,'<p>录用结果公布：2027年11月30日</p>',URL)['events']
        self.assertEqual(events[0]['date'],'2027-11-30')
        self.assertEqual(events[0]['precision'],'date')
        self.assertIsNone(events[0]['timezone'])
        date=c.date_values('Decision notification: November 30, 2027 12:00 UTC+8','AoE')[0]
        self.assertEqual(date['at'],datetime(2027,11,30,4,0,tzinfo=timezone.utc).timestamp())
        dates=c.date_values('October 24, 2027 12:00 UTC - November 1, 2027 13:00 UTC')
        self.assertEqual(dates[0]['at'],datetime(2027,10,24,12,0,tzinfo=timezone.utc).timestamp())
        self.assertEqual(dates[1]['at'],datetime(2027,11,1,13,0,tzinfo=timezone.utc).timestamp())

    def test_json_ld_event_and_year_mismatch(self):
        html='<h1>Example 2028</h1><script type="application/ld+json">'+json.dumps({'@type':'Event','name':'Author response','startDate':'2027-10-24T08:00:00Z','endDate':'2027-10-31T08:00:00Z'})+'</script>'
        events=c.parse_generic(VENUE,html,URL)['events']
        self.assertEqual({e['key'] for e in events},{'response_start','response_end'})
        with self.assertRaises(ValueError):c.parse_generic(VENUE,HTML.replace('Conference 2028','Conference 2026'),URL)

    def test_conflicting_track_dates_are_reported_instead_of_chosen(self):
        result=c.parse_generic(VENUE,HTML+'<p>Decision notification: December 10, 2027</p>',URL)
        self.assertNotIn('decision',{e['key'] for e in result['events']})
        self.assertEqual(result['conflicts'][0]['key'],'decision')
        self.assertEqual(len(result['conflicts'][0]['candidates']),2)
        self.assertEqual(c.parse_generic(VENUE,'<p>Author response: October 24, 2027</p>',URL)['events'],[], 'A lone unlabeled response date is ambiguous')

    def test_discovered_website_and_one_linked_dates_page(self):
        client=MagicMock();client.get_group.return_value={'content':{'title':{'value':'Example 2028'},'website':{'value':'https://conference.example/2028'}}}
        landing='<h1>Example 2028</h1><a href="/2028/dates">Important Dates</a><a href="http://127.0.0.1/">Call for papers</a>'
        with patch.object(c,'fetch_page',side_effect=[(landing,'https://conference.example/2028'),(HTML,URL)]) as fetch:
            result=c.automatic_schedule(VENUE,client)
        self.assertEqual(fetch.call_count,2)
        self.assertIn('decision',{e['key'] for e in result['events']})
        self.assertEqual(result['discovered_url'],'https://conference.example/2028')
        self.assertEqual(result['pages'],['https://conference.example/2028',URL])

    def test_group_dates_work_when_website_is_absent(self):
        client=MagicMock();client.get_group.return_value={'content':{'date':{'value':'Submission Deadline: Sep 15 2027 11:59AM UTC-0'},'decision_release_date':{'value':'2027-11-30'}}}
        with patch.object(c,'fetch_page') as fetch: result=c.automatic_schedule(VENUE,client)
        fetch.assert_not_called()
        self.assertIn('decision',{e['key'] for e in result['events']})
        self.assertEqual(result['events'][0]['source'],'openreview')

    def test_website_failure_keeps_readable_openreview_dates(self):
        client=MagicMock();client.get_group.return_value={'content':{'website':{'value':URL},'decision_release_date':{'value':'2027-11-30'}}}
        with patch.object(c,'fetch_page',side_effect=RuntimeError('offline')):
            result=c.automatic_schedule(VENUE,client)
        self.assertEqual(result['events'][0]['date'],'2027-11-30')
        self.assertEqual(result['events'][0]['source'],'openreview')
        self.assertTrue(result['notices'])


class SourceSecurityTests(unittest.TestCase):
    def test_private_literals_credentials_protocols_ports_and_redirects_are_rejected(self):
        for url in ['http://localhost/','https://127.0.0.1/','https://10.0.0.2/','https://[::1]/','https://169.254.169.254/',
                    'file:///etc/passwd','https://user:password@example.org/','https://example.org:8000/','https://thing.local/']:
            with self.subTest(url=url),self.assertRaises(ValueError):c.normalized_url(url)
        self.assertEqual(c.normalized_url('http://conference.example/path#schedule'),'https://conference.example/path')
        with self.assertRaises(ValueError):c.PublicRedirect().redirect_request(None,None,302,'',{},'https://172.16.0.2/')

    def test_dns_addresses_are_all_validated_before_a_socket_is_opened(self):
        answer=[(socket.AF_INET,socket.SOCK_STREAM,6,'',('127.0.0.1',443))]
        with patch.object(c.socket,'getaddrinfo',return_value=answer),patch.object(c.socket,'socket') as connection:
            with self.assertRaises(ValueError):c._public_socket('conference.example',443,8)
            connection.assert_not_called()
        answer=[(socket.AF_INET,socket.SOCK_STREAM,6,'',('8.8.8.8',443))]
        with patch.object(c.socket,'getaddrinfo',return_value=answer),patch.object(c.socket,'socket') as connection:
            c._public_socket('conference.example',443,8)
            connection.return_value.connect.assert_called_once_with(('8.8.8.8',443))


class ManualAndSharingTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.path=str(Path(self.tmp.name)/'state.sqlite3');self.db=w.connect(self.path)
    def tearDown(self):self.db.close();self.tmp.cleanup()

    def test_manual_edits_survive_auto_refresh_and_are_shared_with_new_papers(self):
        auto=c.parse_generic(VENUE,HTML,URL)
        p._save(self.db,'venue',VENUE,auto,100,21600)
        config=c.save_config(self.db,VENUE,{'events':[manual_event()]},0,now=101)
        for pid in ['one','two','added-later']:
            info=p.load_progress(self.db,pid,{pid:{'id':pid}},{'venue_id':VENUE+'/Submission'},now=1800000000)
            decision=next(e for e in info['timeline'] if e['key']=='decision')
            self.assertEqual((decision['date'],decision['source']),('2027-12-01','manual'))
        auto['events']=[{**event,'date':'2027-11-29'} if event['key']=='decision' else event for event in auto['events']]
        p._save(self.db,'venue',VENUE,auto,102,21600)
        merged=c.merge_events(auto['events'],c.manual_config(self.db,VENUE))
        event=next(e for e in merged if e['key']=='decision');self.assertEqual(event['date'],'2027-12-01')
        self.assertEqual(event['automatic_value']['date'],'2027-11-29')
        c.save_config(self.db,VENUE,{'events':[]},config['revision'],now=103)
        self.assertEqual(next(e for e in c.merge_events(auto['events'],c.manual_config(self.db,VENUE)) if e['key']=='decision')['date'],'2027-11-29')
        self.assertEqual(self.db.execute('SELECT count(*) FROM outbox').fetchone()[0],0)

    def test_hide_restore_custom_nodes_and_no_overwrite_on_stale_revision(self):
        auto=c.parse_generic(VENUE,HTML,URL)['events']
        config=c.save_config(self.db,VENUE,{'events':[manual_event('custom-demo',label='额外结果公布',announcement=True)],'hidden_keys':['decision']},0)
        merged=c.merge_events(auto,config)
        self.assertNotIn('decision',{e['key'] for e in merged});self.assertIn('custom-demo',{e['key'] for e in merged})
        with self.assertRaises(ValueError):c.save_config(self.db,VENUE,{'events':[]},0)
        self.assertEqual(c.manual_config(self.db,VENUE)['events'][0]['key'],'custom-demo')
        config=c.save_config(self.db,VENUE,{'events':[],'hidden_keys':[]},config['revision'])
        self.assertIn('decision',{e['key'] for e in c.merge_events(auto,config)})
        self.db.close();self.db=w.connect(self.path)
        self.assertEqual(c.manual_config(self.db,VENUE)['revision'],2)

    def test_exact_manual_time_requires_timezone_and_invalid_ranges_are_rejected(self):
        event=c.validate_config({'events':[manual_event(time='19:59',timezone='Asia/Taipei')]})['events'][0]
        self.assertEqual(event['at'],datetime(2027,12,1,11,59,tzinfo=timezone.utc).timestamp())
        for events in [[manual_event(time='19:59')],[manual_event(date='2027-02-31')],[manual_event(time='25:99',timezone='UTC')],
                       [manual_event(),manual_event()], [manual_event('response_start',date='2027-12-02'),manual_event('response_end',date='2027-12-01')]]:
            with self.assertRaises(ValueError):c.validate_config({'events':events})
        with self.assertRaises(ValueError):c.validate_config({'source_url':'https://127.0.0.1/','events':[]})

    def test_manual_response_override_has_priority_over_per_paper_window(self):
        now=datetime(2027,11,1,tzinfo=timezone.utc).timestamp()
        window={'kind':'response','start':now-86400,'end':now+86400,'source_url':URL}
        config=c.validate_config({'events':[manual_event('response_end',date='2027-10-31')]})
        result=p.present_progress('one',{'one':{'id':'one'}},paper_cache={'data':{'windows':[window]}},manual=config,now=now)
        self.assertEqual(result['state'],'awaiting_decision')
        self.assertEqual(next(e for e in result['timeline'] if e['key']=='response_end')['source'],'manual')

    def test_changing_source_during_download_does_not_cache_the_old_page(self):
        def download(*args):
            c.save_config(self.db,VENUE,{'source_url':'https://new.example/dates','events':[]},0)
            return c.parse_generic(VENUE,HTML,URL)
        with patch.object(c,'automatic_schedule',side_effect=download): c.refresh_shared(self.db,VENUE,MagicMock(),now=100)
        self.assertEqual(p.cached(self.db,'venue',VENUE)['data'],{})
        self.assertEqual(p.cached(self.db,'venue',VENUE)['next_try'],0)

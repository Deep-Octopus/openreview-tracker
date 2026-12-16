import json
from pathlib import Path
import tempfile
from datetime import datetime, timezone
import unittest
from unittest.mock import MagicMock, patch

from app import paper_progress as p
from app import feishu_worker as w

MAIN = 'AAAI.org/2027/Conference'
AISI = 'AAAI.org/2027/Artificial_Intelligence_for_Social_Impact_Track'
ARR = 'aclweb.org/ACL/ARR/2026/October'
AAAI_HTML = '''<h1>AAAI-27</h1><p>All deadlines anywhere on earth (UTC-12)</p>
<p><del>October 19-25, 2026</del>October 24-31, 2026<br>Author feedback window</p>
<p>November 30, 2026<br>Notification of final acceptance or rejection</p>
<p>December 14, 2026<br>Submission of camera-ready files</p>'''
ARR_HTML = '''<table><tr><th>Cycle</th><th>Submission</th><th>Contributor registration</th><th>Reviews due</th><th>Author Response</th><th>Meta-reviews release date</th><th>Cycle End</th></tr>
<tr><td>October 2026</td><td>October 12</td><td>October 14</td><td>November 16</td><td>November 24-November 30</td><td>December 17</td><td>December 20</td></tr></table>'''


def ts(value):
    return datetime.fromisoformat(value.replace('Z', '+00:00')).timestamp()


NOW = ts('2026-10-31T07:00:00Z')


def cached(data, now=NOW, failed=False):
    return {'data': data, 'checked_at': now, 'failed': failed}


def root():
    return {'paper': {'id': 'paper', 'content': {'title': 'Submission'}}}


def response_window(start='2026-10-24T00:00:00Z', end='2026-11-01T11:59:00Z'):
    return {'kind': 'response', 'start': ts(start), 'end': ts(end), 'source_url': 'https://openreview.net/invitation?id=response'}


class CalendarTests(unittest.TestCase):
    def test_aaai_dates_ignore_obsolete_struck_through_dates_and_track_source(self):
        result = p.parse_official(MAIN, AAAI_HTML)
        dates = {e['key']: e['date'] for e in result['events']}
        self.assertEqual(dates, {'response_start': '2026-10-24', 'response_end': '2026-10-31', 'decision': '2026-11-30', 'camera_ready': '2026-12-14'})
        self.assertTrue(all(e['precision'] == 'date' and e['timezone'] == 'AoE' for e in result['events']))
        self.assertNotEqual(p.parse_official(AISI, AAAI_HTML)['source_url'], result['source_url'])
        with self.assertRaises(ValueError): p.parse_official(MAIN, AAAI_HTML.replace('2026', '2025'))
        with self.assertRaises(ValueError): p.parse_official(MAIN, '<h1>AAAI-27</h1>Schedule not yet announced')

    def test_arr_reviews_due_and_meta_release_are_not_acceptance_notifications(self):
        result = p.parse_official(ARR, ARR_HTML)
        dates = {e['key']: e['date'] for e in result['events']}
        self.assertEqual(dates['review_end'], '2026-11-16')
        self.assertEqual(dates['response_start'], '2026-11-24')
        self.assertEqual(dates['meta_release'], '2026-12-17')
        self.assertNotIn('decision', dates)
        self.assertTrue(all(e['timezone'] is None for e in result['events']))
        with self.assertRaises(ValueError): p.parse_official(ARR, ARR_HTML.replace('October 2026', 'October 2025'))

    def test_redirects_cannot_leave_official_https_hosts(self):
        for url in ('http://aaai.org/test', 'https://evil.test/', 'https://127.0.0.1/'):
            with self.assertRaises(ValueError): p.OfficialRedirect().redirect_request(None, None, 302, '', {}, url)

    def test_invitation_due_date_is_used_instead_of_hard_cutoff(self):
        inv = {'id': 'Venue/Submission7/Official_Review1/-/Rebuttal', 'cdate': NOW*1000-10000, 'duedate': NOW*1000+10000, 'expdate': NOW*1000+999999}
        result = p.invitation_window(inv)
        self.assertEqual(result['end'], NOW+10)
        self.assertNotIn('expdate', result)
        for modified in ({'duedate': None}, {'cdate': None}, {'cdate': True}, {'duedate': NOW-100}, {'ddate': NOW}, {'id': 'Venue/AI_Review1/-/Author_Response'}, {'id': 'Venue/-/Withdrawal'}):
            self.assertIsNone(p.invitation_window({**inv, **modified}))


class ProgressTests(unittest.TestCase):
    def test_unspecified_date_uses_shanghai_day_bounds_without_changing_source(self):
        event = {'key': 'decision', 'label': '录用决定', 'precision': 'date', 'date': '2026-11-04'}
        self.assertEqual(p.event_bounds(event), (ts('2026-11-03T16:00:00Z'), ts('2026-11-04T15:59:59Z')))
        calendar = cached({'events': [event]})
        progress = p.present_progress('paper', root(), venue_cache=calendar, now=ts('2026-11-04T15:00:00Z'))
        self.assertEqual(progress['timezone'], 'Asia/Shanghai')
        self.assertEqual(progress['next_event'], event)
        self.assertNotIn('timezone', event, 'Unknown source timezone must remain unknown')
        after = p.present_progress('paper', root(), venue_cache=calendar, now=ts('2026-11-04T16:00:00Z'))
        self.assertIsNone(after['next_event'])

    def test_date_bounds_preserve_aoe_and_dst_source_timezone(self):
        event = {'precision': 'date', 'date': '2026-11-03', 'timezone': 'AoE'}
        self.assertEqual(p.event_bounds(event), (ts('2026-11-03T12:00:00Z'), ts('2026-11-04T11:59:59Z')))
        event.update(date='2026-11-01', timezone='America/New_York')
        self.assertEqual(p.event_bounds(event), (ts('2026-11-01T04:00:00Z'), ts('2026-11-02T04:59:59Z')))

    def test_paper_window_overrides_official_response_dates_and_still_shows_next_announcement(self):
        official = p.parse_official(AISI, AAAI_HTML.replace('October 24-31', 'October 19-25'))
        data = root()
        data['r'] = {'id': 'r', 'invitations': ['V/-/Official_Review']}
        data['a'] = {'id': 'a', 'invitations': ['V/-/Rebuttal']}
        progress = p.present_progress('paper', data, paper_cache=cached({'windows': [response_window(), response_window()]}), venue_cache=cached(official), now=NOW)
        self.assertEqual((progress['state'], progress['basis']), ('author_response', 'openreview'))
        self.assertEqual(progress['next_event']['key'], 'response_end')
        self.assertEqual(progress['next_event']['at'], ts('2026-11-01T11:59:00Z'))
        self.assertEqual(progress['next_announcement']['date'], '2026-11-30')
        self.assertEqual(sum(e['key']=='response_end' for e in progress['timeline']), 1)
        self.assertEqual(progress['observed']['response'], 1, 'Submitting replies does not close the response window')

    def test_arr_current_phase_and_next_author_visible_stage(self):
        calendar = cached(p.parse_official(ARR, ARR_HTML))
        result = p.present_progress('paper', root(), venue_cache=calendar, now=NOW)
        self.assertEqual(result['state'], 'reviewing')
        self.assertEqual(result['basis'], 'official')
        self.assertEqual(result['next_event']['date'], '2026-11-24')
        self.assertEqual(result['next_announcement']['key'], 'response_start')
        result = p.present_progress('paper', root(), venue_cache=calendar, now=ts('2026-12-02T00:00:00Z'))
        self.assertEqual(result['label'], '等待元评审')
        self.assertEqual(result['next_announcement']['date'], '2026-12-17')
        before = p.present_progress('paper', root(), venue_cache=calendar, now=ts('2026-10-10T00:00:00Z'))
        self.assertEqual(before['state'], 'submission')

    def test_calendar_passing_notification_date_does_not_invent_a_decision(self):
        calendar = cached(p.parse_official(MAIN, AAAI_HTML))
        result = p.present_progress('paper', root(), venue_cache=calendar, now=ts('2026-12-02T00:00:00Z'))
        self.assertEqual(result['state'], 'awaiting_decision')
        self.assertIsNone(result['next_announcement'])
        self.assertNotIn('已公布', result['label'])

    def test_visible_decision_is_terminal_and_metareview_is_not_acceptance(self):
        data = root()
        data['meta'] = {'id': 'meta', 'invitations': ['V/-/Meta_Review'], 'content': {'recommendation': 'Accept'}}
        result = p.present_progress('paper', data, now=NOW)
        self.assertEqual(result['state'], 'meta_review_available')
        data['decision'] = {'id': 'decision', 'invitations': ['V/-/Decision'], 'content': {'decision': {'value': 'Reject'}}}
        result = p.present_progress('paper', data, paper_cache=cached({'windows': [response_window()]}), now=NOW)
        self.assertEqual(result['state'], 'decision_available')
        self.assertEqual(result['detail'], 'Reject')
        self.assertIsNone(result['next_event'])

    def test_withdrawn_and_desk_rejected_papers_have_no_scheduled_next_action(self):
        for state, venue in [('withdrawn', 'V/Withdrawn'), ('desk_rejected', 'V/Desk_Rejected')]:
            data = root(); data['paper']['content']['venueid'] = venue
            result = p.present_progress('paper', data, venue_cache=cached(p.parse_official(MAIN, AAAI_HTML)), now=NOW)
            self.assertEqual(result['state'], state)
            self.assertIsNone(result['next_event'])

    def test_unknown_calendar_reports_observations_without_guessing_phase_or_date(self):
        data = root(); data['r'] = {'id': 'r', 'invitations': ['V/-/Official_Review']}
        result = p.present_progress('paper', data, now=NOW)
        self.assertEqual(result['state'], 'unknown')
        self.assertIn('已收到评审', result['label'])
        self.assertIsNone(result['next_event'])
        self.assertFalse(result['schedule_supported'])
        self.assertEqual(p.present_progress('paper', {}, now=NOW)['label'], '等待首次读取')

    def test_cached_sources_report_failures_and_staleness(self):
        result = p.present_progress('paper', root(), venue_cache=cached(p.parse_official(MAIN, AAAI_HTML), now=NOW-200000, failed=True), now=NOW)
        self.assertTrue(result['sources'][0]['refresh_failed'])
        self.assertTrue(result['sources'][0]['stale'])
        self.assertIsNotNone(result['next_announcement'])


class RefreshTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = w.connect(str(Path(self.tmp.name)/'state.sqlite3'))
        self.client = MagicMock()
        self.root = MagicMock(domain=MAIN)
        self.root.to_json.return_value = {'id': 'paper', 'content': {}}
        self.client.get_all_invitations.return_value = [{'id': MAIN+'/Submission1/-/Author_Response', 'cdate': NOW*1000-100000, 'duedate': NOW*1000+100000}]
        self.client.get_invitations.return_value = [{'id': MAIN+'/-/Rebuttal', 'cdate': NOW*1000-100000, 'duedate': NOW*1000+50000}]

    def tearDown(self):
        self.db.close(); self.tmp.cleanup()

    def test_reuses_client_caches_sources_and_never_modifies_snapshots_or_outbox(self):
        with patch.object(p, 'fetch_official', return_value=p.parse_official(MAIN, AAAI_HTML)) as fetch:
            p.refresh_progress(self.db, 'paper', self.client, self.root, now=NOW)
            p.refresh_progress(self.db, 'paper', self.client, self.root, now=NOW+10)
        self.client.get_all_invitations.assert_called_once_with(replyForum='paper')
        fetch.assert_called_once_with(MAIN)
        data = p.cached(self.db,'paper','paper')['data']
        self.assertEqual(len(data['windows']), 1, 'Paper deadlines take precedence over venue templates')
        self.assertEqual(data['windows'][0]['end'], NOW+100)
        self.assertEqual(self.db.execute('SELECT count(*) FROM snapshots').fetchone()[0], 0)
        self.assertEqual(self.db.execute('SELECT count(*) FROM outbox').fetchone()[0], 0)
        self.assertEqual(p.load_progress(self.db, 'paper', root(), now=NOW)['basis'], 'openreview')

    def test_failed_refresh_keeps_last_good_data_and_backs_off(self):
        with patch.object(p, 'fetch_official', return_value=p.parse_official(MAIN, AAAI_HTML)):
            p.refresh_progress(self.db, 'paper', self.client, self.root, now=NOW)
        old = p.cached(self.db,'paper','paper')['data']
        self.client.get_all_invitations.side_effect = RuntimeError('offline')
        with patch.object(p, 'fetch_official', side_effect=RuntimeError('offline')), patch('app.conference_schedules.fetch_page',side_effect=RuntimeError('offline')):
            p.refresh_progress(self.db, 'paper', self.client, self.root, now=NOW+22000)
        self.assertEqual(p.cached(self.db,'paper','paper')['data'], old)
        self.assertTrue(p.cached(self.db,'paper','paper')['failed'])
        self.assertTrue(p.cached(self.db,'venue',MAIN)['failed'])
        self.assertEqual(p.cached(self.db,'paper','paper')['next_try'], NOW+22900)

    def test_shared_venue_schedule_is_fetched_once_for_multiple_papers(self):
        with patch.object(p,'fetch_official',return_value=p.parse_official(MAIN,AAAI_HTML)) as fetch:
            p.refresh_progress(self.db,'paper',self.client,self.root,now=NOW)
            p.refresh_progress(self.db,'second',self.client,self.root,now=NOW+1)
        self.assertEqual(fetch.call_count,1)
        self.assertEqual(self.client.get_all_invitations.call_count,2)

    def test_submission_venue_label_is_resolved_to_real_venue_group(self):
        self.root.to_json.return_value = {'id': 'paper', 'content': {'venueid': {'value': MAIN+'/Submission'}}}
        self.root.domain = None
        with patch.object(p,'fetch_official',return_value=p.parse_official(MAIN,AAAI_HTML)) as fetch:
            p.refresh_progress(self.db,'paper',self.client,self.root,now=NOW)
        fetch.assert_called_once_with(MAIN)
        self.client.get_invitations.assert_called_once_with(prefix=MAIN+'/-/',limit=1000)
        self.assertEqual(p.load_progress(self.db,'paper',root(),{'venue_id':MAIN+'/Submission'},now=NOW)['next_announcement']['date'],'2026-11-30')

"""Editing a poll from the dashboard (used to fail with a server error)."""

from datetime import timedelta

from django.utils import timezone

from apps.core.tests import Base


class PollEditTests(Base):
    def test_edit_poll_returns_results(self):
        self.login_password('+971500000002', 'Manager@12345')
        p = self.post('/manage/polls/', {'community': str(self.palm.pk), 'question': 'Tea?', 'option_labels': ['Yes', 'No'],
                                         'closes_at': (timezone.now() + timedelta(days=2)).isoformat()}, expect=201)
        r = self.patch(f'/manage/polls/{p["id"]}/', {'question': 'Tea or coffee?', 'owners_only': True})
        self.assertEqual((r['question'], r['owners_only'], r['total_votes']), ('Tea or coffee?', True, 0))
        self.assertEqual([o['label'] for o in r['options']], ['Yes', 'No'])

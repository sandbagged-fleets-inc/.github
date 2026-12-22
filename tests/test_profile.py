import unittest
from unittest.mock import patch
from scripts import update_org_profile as u

class ProfileTests(unittest.TestCase):
    def test_private_and_archive_excluded(self):
        base = {"owner":{"login":u.ORG},"visibility":"public","private":False}
        fixtures = [dict(base,name="public"),dict(base,name="private",private=True,visibility="private"),dict(base,name="archive",archived=True),dict(base,name="foreign",owner={"login":"other"})]
        with patch.object(u,"pages",return_value=iter(fixtures)):
            self.assertEqual([r["name"] for r in u.public_repos()],["public"])

    def test_aggregate_real_users_and_ignore_bots(self):
        responses = [{"login":"julian-valedev","type":"User","contributions":4},{"login":"github-actions[bot]","type":"Bot","contributions":9}]
        with patch.object(u,"pages",side_effect=[iter(responses),iter([{"login":"julian-valedev","type":"User","contributions":2}])]):
            stats = u.contributions([{"name":".github"},{"name":"app"}])
        self.assertEqual(stats["julian-valedev"]["count"],6)
        self.assertNotIn("github-actions[bot]",stats)
        self.assertIn("6 public org commits",u.render_crew([{"login":"julian-valedev","name":"Julian Vale","role":"Planning","unit":"Fleet-001"}],stats))

    def test_marker_replacement_is_idempotent_and_preserves_unmanaged(self):
        s="Manual\n<!-- X:START -->old<!-- X:END -->\nTail"
        result=u.replace_block(s,"X","new")
        self.assertEqual(result,u.replace_block(result,"X","new"))
        self.assertTrue(result.startswith("Manual"))
        self.assertTrue(result.endswith("Tail"))
        with self.assertRaises(ValueError):u.replace_block(s,"ABSENT","new")

    def test_no_public_projects(self):
        p,m=u.project_sections([{"name":".github"},{"name":"project-template","is_template":True}])
        self.assertIn("No public product repositories",p)
        self.assertIn("No open milestones",m)

    def test_escaped_markdown(self):
        self.assertNotIn("|",u.markdown("a|b<script>"))
        self.assertNotIn("<script>",u.markdown("a|b<script>"))

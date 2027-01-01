import unittest
from unittest.mock import patch
from scripts import update_org_profile as u

class ProfileTests(unittest.TestCase):
    def test_private_and_archive_excluded(self):
        base = {"owner":{"login":u.ORG},"visibility":"public","private":False}
        fixtures = [dict(base,name="public"),dict(base,name="private",private=True,visibility="private"),dict(base,name="archive",archived=True),dict(base,name="foreign",owner={"login":"other"})]
        with patch.object(u,"pages",return_value=iter(fixtures)):
            self.assertEqual([r["name"] for r in u.public_repos()],["public"])

    def test_aggregate_real_users_ignore_bots_and_repeat_reviews(self):
        repo = [{"name":"project"}]
        user = {"login":"julian-valedev","id":123,"type":"User"}
        bot = {"login":"github-actions[bot]","type":"Bot"}
        commits = [{"sha":str(i),"author":user} for i in range(4)] + [{"sha":"bot","author":bot}]
        pr = [{"number":1,"user":user}]
        review = [dict(user=user,state="APPROVED",submitted_at="now"),dict(user=user,state="COMMENTED",submitted_at="now"),dict(user=bot,state="APPROVED",submitted_at="now")]
        with patch.object(u,"pages",side_effect=[iter(commits),iter(pr),iter([]),iter(review)]):
            stats=u.contributions(repo,private=True,allowed={"julian-valedev"})
        self.assertEqual(u.count_stats(stats["julian-valedev"]),{"commits":4,"opened":1,"reviewed":1})
        self.assertEqual(stats["julian-valedev"]["repos"],set())
        self.assertNotIn("github-actions[bot]",stats)
        snap={"scope":"public_and_private_organization_repositories","as_of":"2026-01-01","crew":{"julian-valedev":u.count_stats(stats["julian-valedev"])}}
        cards=u.render_crew([{"login":"julian-valedev","name":"Julian Vale","role":"Planning","unit":"Fleet-001"}],stats,snap)
        self.assertIn("6 total contributions",cards)
        self.assertIn("avatars.githubusercontent.com/u/123",cards)
        self.assertIn("profile/stats/crew-julian-valedev.svg",cards)
        self.assertIn("6 total contributions",u.badge_svg(stats["julian-valedev"]))
        self.assertNotIn("project</sub>",cards)

    def test_private_commit_counts_deduplicate_open_stacked_prs(self):
        user = {"login":"avery-stone","id":123,"type":"User"}
        c = lambda sha: {"sha":sha,"author":user}
        prs = [{"number":1,"user":user,"state":"open"},{"number":2,"user":user,"state":"open"}]
        with patch.object(u,"pages",side_effect=[iter([c("base")]),iter(prs),iter([c("base"),c("first")]),iter([]),iter([c("first"),c("second")]),iter([])]):
            stats=u.contributions([{"name":"project"}],private=True,allowed={"avery-stone"})
        self.assertEqual(u.count_stats(stats["avery-stone"]),{"commits":3,"opened":2,"reviewed":0})
        self.assertEqual(stats["avery-stone"]["repos"],set())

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

    def test_unassigned_crew_has_no_role_label(self):
        roster = [{"login":"worker","name":"Worker","role":"","unit":""}]
        with patch.object(u,"avatar_id",return_value=123):
            rendered = u.render_crew(roster, {}, {"crew":{}})
        self.assertIn("<sub>&nbsp;</sub>", rendered)
        self.assertNotIn("<sub></sub>", rendered)

    def test_rank_pins_maintainer_then_total_contributions(self):
        roster = [{"login":login,"name":login,"role":"","unit":""}
                  for login in ["adrian-linden","ellis-briar","KyroXova","avery-stone","theo-marlowe"]]
        snapshot = {"crew":{
            "kyroxova":{"commits":1},
            "adrian-linden":{"reviewed":3},
            "ellis-briar":{"commits":7,"opened":1},
            "avery-stone":{"commits":3,"opened":5},
            "theo-marlowe":{"commits":4},
        }}
        with patch.object(u,"avatar_id",return_value=123):
            rendered = u.render_crew(roster,{},snapshot)
        order = ["KyroXova","avery-stone","ellis-briar","theo-marlowe","adrian-linden"]
        self.assertEqual(sorted(order,key=lambda login:rendered.index(f'href="https://github.com/{login}"')),order)

    def test_seven_member_crew_centers_two_rows(self):
        roster=[{"login":f"worker-{i}","name":f"Worker {i}","role":"Engineering","unit":"Crew"} for i in range(7)]
        with patch.object(u,"avatar_id",return_value=123):
            rendered=u.render_crew(roster,{}, {"crew":{}})
        self.assertEqual(rendered.count('<table align="center">'),2)
        self.assertEqual(rendered.count('<td align="center"'),7)

    def test_fork_merged_pr_counted_without_upstream_commits(self):
        requested = []
        repos = [{"name":"ModernizedGreg","private":True,"fork":True}]
        def fake_pages(path, *, private=False):
            requested.append(path)
            if path.endswith("/ModernizedGreg/commits"):
                raise AssertionError("Must not fetch full upstream /commits for fork repo")
            if path.endswith("/pulls?state=all"):
                return [{"number":46,"state":"closed","user":{"login":"ellis-briar","type":"User","id":1}}]
            if path.endswith("/pulls/46/commits"):
                return [
                    {"sha":"a"*40,"author":{"login":"ellis-briar","type":"User","id":1}},
                    {"sha":"a"*40,"author":{"login":"ellis-briar","type":"User","id":1}},
                ]
            if path.endswith("/pulls/46/reviews"):
                return [{"state":"APPROVED","submitted_at":"2027-01-01T04:55:00Z","user":{"login":"adrian-linden","type":"User","id":2}}]
            return []
        with patch.object(u, "pages", side_effect=fake_pages):
            stats = u.contributions(repos, private=True, allowed={"ellis-briar","adrian-linden"})
        self.assertFalse(any(p.endswith("/ModernizedGreg/commits") for p in requested))
        self.assertEqual(u.count_stats(stats["ellis-briar"]), {"commits":1,"opened":1,"reviewed":0})
        self.assertEqual(u.count_stats(stats["adrian-linden"]), {"commits":0,"opened":0,"reviewed":1})

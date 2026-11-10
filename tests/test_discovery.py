import contextlib
import io
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import yaml

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT / "tools"))
import match


def work(wid, flags, *uses):
    return {"id": wid, "title": wid.title(), "artist": "A", "what_is_happening": "x",
            "content_flags": flags, "targets": [{"id": "a"}, {"id": "b"}],
            "uses": [{"structure": s, "bindings": b} for s, b in uses]}


FIXTURE = {
    "structures": [
        {"id": "chase", "description": "one party chases another", "roles": ["hunter", "prey"]},
        {"id": "feast", "description": "appetite overrides reason", "roles": ["eater", "eaten"]},
        {"id": "quiet", "description": "silent contemplation", "roles": ["watcher"]},
    ],
    "works": [
        work("both", ["gore"], ("chase", {"hunter": "a", "prey": "b"}),
             ("feast", {"eater": "b", "eaten": "a"})),
        work("gentle", [], ("chase", {"hunter": "b", "prey": "a"})),
        work("feaster", [], ("feast", {"eater": "a", "eaten": "b"})),
    ],
}


def run(*argv):
    out = io.StringIO()
    with patch.object(match, "load_index", return_value=FIXTURE), \
            contextlib.redirect_stdout(out):
        match.main(list(argv))
    return out.getvalue()


def run_yaml(*argv):
    return yaml.safe_load(run(*argv))


class DiscoveryTests(unittest.TestCase):
    def test_query_groups_distinct_artworks_with_bindings_per_structure(self):
        result = run_yaml("--query", "someone is chasing me while appetite grows")
        by_id = {s["structure"]: s for s in result["structures"]}
        self.assertEqual(set(by_id), {"chase", "feast"})
        self.assertEqual({a["id"] for a in by_id["chase"]["artworks"]}, {"both", "gentle"})
        self.assertEqual(by_id["chase"]["roles"], ["hunter", "prey"])

    def test_multi_use_work_has_each_structures_own_bindings(self):
        result = run_yaml("--query", "chases appetite")
        bindings = {s["structure"]: next(a["bindings"] for a in s["artworks"] if a["id"] == "both")
                    for s in result["structures"]}
        self.assertEqual(bindings["chase"], {"hunter": "a", "prey": "b"})
        self.assertEqual(bindings["feast"], {"eater": "b", "eaten": "a"})

    def test_exclusions_apply_and_are_reported(self):
        result = run_yaml("--query", "chases", "--exclude-flags", "gore")
        chase = result["structures"][0]
        self.assertEqual(([a["id"] for a in chase["artworks"]], chase["excluded_by_flags"]),
                         (["gentle"], ["both"]))

    def test_structure_with_only_excluded_works_is_uncovered(self):
        result = run_yaml("--query", "silent contemplation appetite", "--exclude-flags", "gore")
        coverage = {s["structure"]: s["coverage"] for s in result["structures"]}
        self.assertEqual(coverage, {"quiet": "uncovered", "feast": "covered"})

    def test_unrelated_query_is_no_match_not_nearest(self):
        result = run_yaml("--query", "zebra quartz")
        self.assertEqual(result["status"], "no-match")
        self.assertNotIn("structures", result)

    def test_scoring_is_declared_lexical(self):
        self.assertIn("not semantic", run_yaml("--query", "chases")["scoring"])

    def test_browse_lists_roles_and_covering_works(self):
        rows = {r["structure"]: r for r in run_yaml("--browse")}
        self.assertEqual((rows["feast"]["works"], rows["quiet"]["works"], rows["chase"]["roles"]),
                         (["both", "feaster"], [], ["hunter", "prey"]))

    def test_browse_honours_exclusions(self):
        rows = {r["structure"]: r for r in run_yaml("--browse", "--exclude-flags", "gore")}
        self.assertEqual((rows["feast"]["works"], rows["feast"]["excluded_by_flags"]),
                         (["feaster"], ["both"]))

    def test_structures_filter_still_works_and_rejects_unknown(self):
        found = run_yaml("--structures", "feast", "--exclude-flags", "gore")
        self.assertEqual([w["id"] for w in found], ["feaster"])
        self.assertIn("no match", run("--structures", "quiet"))
        with self.assertRaises(SystemExit) as ctx:
            run("--structures", "nonsense")
        self.assertIn("unknown structures", str(ctx.exception))


class CommittedCorpusTests(unittest.TestCase):
    index = yaml.safe_load((PROJECT / "skills/art-meme/index.yaml").read_text())

    def uses(self, wid):
        work_ = next(w for w in self.index["works"] if w["id"] == wid)
        return {u["structure"]: u["bindings"] for u in work_["uses"]}

    def test_catlin_is_a_pursuit_not_a_race_or_alliance(self):
        w = next(w for w in self.index["works"] if w["id"] == "catlin-comanche-osage")
        self.assertIn("graphic-violence", w["content_flags"])
        self.assertIn("not a race", w["what_is_happening"])
        self.assertEqual(self.uses("catlin-comanche-osage"),
                         {"the-pursuit": {"the-pursuer": "pursuer", "the-pursued": "pursued"}})
        self.assertTrue(w["source"]["asset"].endswith("1985.66.471 - Smithsonian American Art Museum.jpg"))

    def discover(self, query, *flags):
        with patch.object(match, "load_index", return_value=self.index):
            return match.discover(self.index, query, set(flags), 30)

    def assert_returned_under(self, wid, structure, bindings, query, *flags):
        result = self.discover(query, *flags)
        entry = next(s for s in result["structures"] if s["structure"] == structure)
        art = next(a for a in entry["artworks"] if a["id"] == wid)
        self.assertEqual(art["bindings"], bindings)

    def test_new_multi_use_paintings_surface_under_both_structures(self):
        for wid, first, second, q in [
            ("goya-thirdmay", "the-reckoning", "grim-necessary-work",
             "firing squad condemned executes grim necessary work"),
            ("titian-sisyphus", "the-eternal-task", "grim-necessary-work",
             "eternal task boulder grim necessary work"),
        ]:
            uses = self.uses(wid)
            self.assertEqual(set(uses), {first, second})
            for structure in (first, second):
                self.assert_returned_under(wid, structure, uses[structure], q)

    def test_grim_work_offers_distinct_paintings_and_respects_exclusions(self):
        ids = lambda *f: {a["id"] for s in self.discover("grim necessary work", *f)["structures"]
                          if s["structure"] == "grim-necessary-work" for a in s["artworks"]}
        self.assertGreaterEqual(ids(), {"gentileschi-judith", "goya-thirdmay", "titian-sisyphus"})
        self.assertEqual(ids("graphic-violence") & {"goya-thirdmay", "gentileschi-judith"}, set())
        self.assertIn("titian-sisyphus", ids("graphic-violence"))

    def test_older_multi_use_paintings_keep_both_structures(self):
        self.assertEqual(set(self.uses("homer-gulfstream")), {"denial-amid-disaster", "the-distant-hope"})
        self.assertEqual(set(self.uses("goya-saturn")), {"feral-consumption", "self-destruction"})


if __name__ == "__main__":
    unittest.main()

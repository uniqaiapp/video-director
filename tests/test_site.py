import json, os, re, shutil, subprocess, sys, unittest
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import storyboard as sb  # noqa: E402
import site as _unused  # noqa: F401,E402  (stdlib site; the generator is imported by path below)
import importlib.util  # noqa: E402

spec = importlib.util.spec_from_file_location("vd_site", os.path.join(ROOT, "scripts", "site.py"))
vd = importlib.util.module_from_spec(spec)
spec.loader.exec_module(vd)


class SiteTests(unittest.TestCase):
    def test_docs_up_to_date(self):
        r = subprocess.run([sys.executable, os.path.join(ROOT, "scripts", "site.py"), "--check"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_page_count_and_seo(self):
        files = vd.render_all()
        pages = [k for k in files if k.endswith("index.html")]
        self.assertEqual(len(pages), 20)
        titles, descs = set(), set()
        for k in pages:
            h = files[k]
            t = re.search(r"<title>(.*?)</title>", h).group(1)
            d = re.search(r'name="description" content="(.*?)"', h).group(1)
            self.assertTrue(140 <= len(d) <= 160, (k, len(d)))
            self.assertNotIn(t, titles)
            self.assertNotIn(d, descs)
            titles.add(t); descs.add(d)
            self.assertEqual(h.count('rel="canonical"'), 1)
            self.assertIn("assets/social-preview.png", h)
            self.assertEqual(("FAQPage" in h), k == "index.html")

    def test_uniq_links_tagged(self):
        for k, h in vd.render_all().items():
            for u in re.findall(r'href="(https://uniqai\.app[^"]*)"', h):
                self.assertIn("utm_campaign=video-director", u, k)

    def test_no_claim_that_uniqai_runs_wan_seedance_runway(self):
        models = r"(Wan|Seedance|Runway)"
        bad = [r"UniqAI[^.|]*\b(runs|offers|hosts|supports|has)\b[^.|]*\b%s\b" % models,
               r"\b%s\b[^.|]*\bon UniqAI\b" % models,
               r"\b(runs|offers|hosts)\b[^.|]*\b%s\b[^.|]*UniqAI" % models]
        for k, h in vd.render_all().items():
            if not (k.endswith(".html") or k.endswith(".txt")):
                continue
            text = re.sub(r"<[^>]+>", "|", h)
            for pat in bad:
                self.assertIsNone(re.search(pat, text), (k, pat))

    def test_no_bad_articles(self):
        for k, h in vd.render_all().items():
            self.assertIsNone(re.search(r"\ba (8|11|18)[- ]", h), k)
            self.assertNotIn("to to", h, k)

    def test_js_matches_python(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node not installed")
        r = subprocess.run([node, os.path.join(ROOT, "tests", "parity.js")], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        got = json.loads(r.stdout)
        n = 0
        for slug in vd.load_examples():
            board = sb.load(os.path.join(ROOT, "examples", slug + ".json"))
            for k in sb.MODEL_ORDER:
                p = sb.render(board, k)
                e, w = sb.check_board(board, k)
                j = got[slug][k]
                for f in ("prompt", "negative", "notes"):
                    self.assertEqual(j[f], p[f], (slug, k, f))
                self.assertEqual(j["errors"], e, (slug, k))
                self.assertEqual(j["warns"], w, (slug, k))
                n += 1
        self.assertEqual(n, 72)


if __name__ == "__main__":
    unittest.main()

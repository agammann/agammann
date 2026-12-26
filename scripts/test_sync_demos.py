"""Offline contract, sync and rendered-page tests. Uses installed Chrome or Chromium."""
from contextlib import ExitStack
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

import sync_demos as s


def repo(i, name=None, **kw):
    name = name or f"project-{i}"
    return {**dict(id=i, name=name, owner=dict(login=s.OWNER, id=161159040),
                   full_name=f"{s.OWNER}/{name}", visibility="public", private=False,
                   fork=False, homepage=None, has_pages=False), **kw}


def demo(i):
    return dict(id=i, repo=f"project-{i}", name=f"Project {i}", task="Compute a sample",
                url=f"https://demo.example.org/{i}/", category="Data & files")


def feed():
    return dict(version=1, demos=[demo(i) for i in range(1, 75)])


README = (s.ROOT / "README.md").read_bytes().decode()


class SyncTests(unittest.TestCase):
    def test_contract(self):
        current = json.loads((s.ROOT / "demos.json").read_bytes())
        s.validate(current)
        for mutate in [dict(id=True), dict(id=-1), dict(repo="other/name"), dict(extra=1),
                       dict(category="Other"), dict(name=""), dict(url=demo(2)["url"]),
                       dict(name="PROJECT 2"), dict(repo="._-"), dict(name=" test"), dict(task="test "),
                       dict(task="a\u202eb"), dict(name="a\u2066b"), dict(name="a>b"), dict(task="a\x00b")]:
            data = feed()
            data["demos"][0].update(mutate)
            with self.assertRaises(ValueError):
                s.validate(data)

    def test_add_and_repeat(self):
        repos = {i: repo(i) for i in range(1, 76)}
        md = """[Interactive demo](https://new.example.org/?x=1&amp;y=2#run)
<!-- demo {"name":"Studio","task":"Mix two tracks","category":"Media & design"} -->"""
        with TemporaryDirectory() as directory, patch.object(s, "snapshot", return_value=repos), \
                patch.object(s, "readme_for", return_value=md) as raw, \
                patch.object(s, "Checker", return_value=Mock(return_value="ok")) as checker:
            root = Path(directory)
            catalog, profile = root / "demos.json", root / "README.md"
            catalog.write_bytes(s.encode(feed()))
            original = "🌈\r\n" + s.update_readme(README, 74) + "\nOther changes\n"
            profile.write_bytes(original.encode())
            s.sync(root)
            rows = json.loads(catalog.read_bytes())["demos"]
            self.assertEqual(rows[:74], feed()["demos"])
            self.assertEqual(len(rows), 75)
            self.assertEqual(rows[-1], dict(id=75, repo="project-75", name="Studio",
                                           task="Mix two tracks", category="Media & design",
                                           url="https://new.example.org/?x=1&y=2#run"))
            self.assertEqual(profile.read_bytes(), original.replace("all 74", "all 75").encode())
            with patch.object(Path, "write_bytes", side_effect=AssertionError):
                s.sync(root)
            raw.assert_called_once_with("project-75")
            checker.return_value.assert_called_once_with(rows[-1]["url"], "project-75")

    def test_markers(self):
        for damaged in [README.replace(s.START, ""), README + s.END, README.replace(s.END, "bad"),
                        README.replace(s.START, s.END), README.replace("Try all", "Edited"),
                        README.replace(s.END, "extra\n" + s.END)]:
            with self.assertRaises(ValueError):
                s.update_readme(damaged, 3)

    def test_removal_rename(self):
        check = Mock(side_effect=AssertionError)
        result = s.reconcile(feed(), {1: repo(1, "NewName")}, check)
        self.assertEqual(result["demos"], [dict(demo(1), repo="NewName")])

    def test_eligibility(self):
        for name in ["DEADLINE_LENS", "boot-budget", "bot.BUDGET", "easy-street",
                     "clearcell", "second.look", "Together", "together_group_WAITLIST"]:
            self.assertTrue(s.eligible(repo(1, name)))
        for i in [1485316752, 1485339176, 1485310628, 1421563445, 1412832914, 1414020357]:
            self.assertTrue(s.eligible(repo(i, "renamed")))
        for r in [repo(1, s.OWNER), repo(1, s.OWNER.upper()), repo(1, private=True),
                  repo(1, visibility="internal"), repo(1, fork=True),
                  repo(1, "json", owner={"login": "serde-rs"})]:
            self.assertFalse(s.eligible(r))

    def test_snapshot(self):
        records = [repo(1, s.OWNER)] + [repo(i, fork=True) for i in range(2, 101)]
        records += [repo(101), repo(102, "BOT_Budget"), repo(1485316752)]
        user = dict(records[0]["owner"], public_repos=103)
        with patch.object(s, "read_public", side_effect=[json.dumps(x) for x in
                          (user, records[:100], records[100:])]) as api:
            self.assertEqual(s.snapshot(), {r["id"]: r for r in records[100:]})
            self.assertEqual([c.args[0] for c in api.call_args_list],
                             [s.API] + [f"{s.API}/repos?type=owner&per_page=100&page={n}" for n in (1, 2)])
        for bad in [[], records[-2:], [records[1]] * 3, {"message": "rate limited"},
                    [repo(101, fork=None), *records[-2:]], [repo(101, private=True), *records[-2:]]]:
            with patch.object(s, "read_public", side_effect=[json.dumps(x) for x in
                              (user, records[:100], bad)]), self.assertRaises(ValueError):
                s.snapshot()

    def test_abort_before_writing(self):
        for snapshots in [[OSError("rate limit")], [{}, {1: repo(1)}]]:
            with patch.object(s, "snapshot", side_effect=snapshots), \
                    patch.object(Path, "write_bytes", side_effect=AssertionError), \
                    self.assertRaises((OSError, ValueError)):
                s.sync(s.ROOT)

    def test_candidates_and_fallback(self):
        check = Mock(side_effect=["HTTP 404", "no controls", "no controls", "ok"])
        md = """[Docs](https://docs.example.org/)
[Interactive demo](https://localhost/)
[Live demo](https://static.example.org/)
[Try the interactive browser preview](https://app.example.org/)
<!-- demo {"task":"<markup>","category":"Other"} -->"""
        with patch.object(s, "readme_for", return_value=md):
            row = s.discover(repo(9, homepage="https://other.example.org/", has_pages=True), set(), check)
        self.assertEqual([c.args[0] for c in check.call_args_list],
                         ["https://static.example.org/", "https://app.example.org/", "https://other.example.org/",
                          "https://agammann.github.io/project-9/"])
        self.assertEqual(row["category"], "Code & testing")
        self.assertEqual(row["task"], "Try project-9 in your browser")

    def test_parenthesized_destinations(self):
        url = "https://studio.example.org/view(v2)/"
        nested = url + "?mix=(a(b)c)&amp;x=1#run"
        for md, expected in [
            (f"[Live demo]({url})", url),
            (f'[Open demo](<{url}> "Studio")', url),
            (f'[Try Studio]({nested} "Mix (demo)")', nested.replace("&amp;", "&")),
            (f'[Notes](https://example.org/ "[Demo](https://example.org/)") [Demo]({url})', url),
            (f"[Demo]({url}docs/)\n[Demo](https://studio.example.org/broken(v2)\n[Demo]({url})", url),
        ]:
            check = Mock(return_value="ok")
            with self.subTest(md=md), patch.object(s, "readme_for", return_value=md):
                row = s.discover(repo(9), set(), check)
                check.assert_called_once_with(expected, "project-9")
                self.assertEqual(row["url"], expected)

    def test_fenced_examples(self):
        sample = '[Demo](https://sample.example.org/)\n<!-- demo {"name":"Example"} -->'
        url = "https://studio.example.org/"
        real = f'[Demo]({url})\n<!-- demo {{"name":"Studio"}} -->'
        for block in [f"~~~md\n{sample}\n~~~", f"   ````md\n```\n~~~\n{sample}\n  `````"]:
            check = Mock(return_value="ok")
            with self.subTest(block=block), patch.object(s, "readme_for", return_value=block + "\n" + real):
                row = s.discover(repo(9), set(), check)
                check.assert_called_once_with(url, "project-9")
                self.assertEqual(row["name"], "Studio")
        with patch.object(s, "readme_for", return_value="~~~md\n" + sample):
            self.assertIsNone(s.discover(repo(9), set(), Mock(side_effect=AssertionError)))

    def test_custom_label_for_own_directory_demo(self):
        url = f"https://{s.SITE}/boot-budget/"
        md = f"""[Related project]({url.rstrip('/')}-extra/)
![Screenshot]({url}#image)
[Compare build sizes]({url})"""
        check = Mock(return_value="ok")
        with patch.object(s, "readme_for", return_value=md):
            row = s.discover(repo(1485316752, "boot-budget"), set(), check)
        self.assertEqual(row["url"], url)
        check.assert_called_once_with(url, "boot-budget")

    def test_no_demo_or_duplicate(self):
        with patch.object(s, "readme_for", return_value="[Screenshot](https://some.example.org/)"):
            for homepage in (None, "https://DEMO.example.org/1", "https://github.com/serde-rs/json"):
                self.assertIsNone(s.discover(repo(99, homepage=homepage), s.validate(feed()),
                                             Mock(side_effect=AssertionError)))

    def test_new_links_and_names(self):
        md = """[Demo](https://app.example.org/?q=1#play)
[Open demo](https://app.example.org/?q=1#edit)
<!-- demo {"name":"PROJECT 1","task":"Choose a beat"} -->"""
        old = dict(version=1, demos=[demo(1), dict(demo(2), name="STUDIO")])
        repos = {1: repo(1), 2: repo(2), 3: repo(3, "Mixer"), 4: repo(4, "Studio"), 5: repo(5, "---")}
        check = Mock(return_value="ok")
        with patch.object(s, "readme_for", return_value=md) as read:
            rows = s.reconcile(old, repos, check)["demos"]
        self.assertEqual(read.call_count, 2)
        self.assertEqual([d["name"] for d in rows[2:]], ["Mixer", "Studio (2)"])
        self.assertEqual([d["url"] for d in rows[2:]], ["https://app.example.org/?q=1#" + x
                                                        for x in ("play", "edit")])
        self.assertTrue(all(d["task"] == "Choose a beat" for d in rows[2:]))
        self.assertEqual(check.call_count, 2)

    def test_api_token_boundary(self):
        with patch.object(s, "build_opener") as opener:
            client = opener.return_value
            response = client.open.return_value.__enter__.return_value
            response.status, response.read.return_value = 200, b"ok"
            for url in (s.API, s.LIST + "1"):
                s.read_public(url, 10, token="dummy")
                self.assertEqual(client.open.call_args.args[0].get_header("Authorization"), "Bearer dummy")
            s.readme_for("new")
            self.assertFalse(client.open.call_args.args[0].has_header("Authorization"))
            opener.assert_called_with(s.NoRedirect)
            for url in (s.API + "/events", s.LIST + "1&extra", "https://app.example.org/"):
                with self.assertRaises(ValueError):
                    s.read_public(url, 10, token="dummy")
        with patch.dict(s.os.environ, DEMO_API_TOKEN="dummy"), \
                patch.object(s, "snapshot", side_effect=OSError) as snapshot, self.assertRaises(OSError):
            try:
                s.sync(s.ROOT)
            finally:
                snapshot.assert_called_once_with("dummy")
                self.assertNotIn("DEMO_API_TOKEN", s.os.environ)

    def test_neon_recurs_while_eligible(self):
        rid = 1373791852
        neon = dict(demo(rid), repo="neon", name="Neon", url="https://neon.alx21.chatgpt.site/")
        self.assertTrue(s.eligible(repo(rid, "neon")))
        self.assertFalse(s.eligible(repo(rid, "neon", private=True)))
        current = dict(version=1, demos=[neon])
        check = Mock(side_effect=AssertionError)
        self.assertEqual(s.reconcile(current, {rid: repo(rid, "neon")}, check), current)
        self.assertFalse(s.reconcile(current, {}, check)["demos"])
        with TemporaryDirectory() as tmp, patch.object(s, "public_address", return_value="8.8.8.8"), \
                patch.object(s, "getproxies", return_value={"https": "http://proxy"}), \
                patch.object(s, "build_opener") as opener:
            path = Path(tmp) / "demo-health.json"
            client = opener.return_value
            response = client.open.return_value
            response.status = 200
            response.headers = {"Content-Type": "text/html; charset=utf-8"}
            response.read.return_value = b"<html><canvas></canvas></html>"
            for month in ("2026-12", "2027-01"):
                path.write_bytes(s.health(path, [neon], month))
                self.assertEqual(json.loads(path.read_bytes())["issues"], {})
                request = client.open.call_args.args[0]
                self.assertEqual(request.full_url, neon["url"])
                self.assertFalse(request.has_header("Authorization"))
                response.read.assert_called_with(65536)
            self.assertEqual(client.open.call_count, 2)
            response.status, response.headers = 302, {"Location": "https://app.lan/"}
            with self.assertRaises(ValueError):
                s.document(neon["url"], "neon", probe=True)
            self.assertEqual(client.open.call_count, 3)

    def test_monthly(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "demo-health.json"
            rows = [demo(1), demo(2)]
            path.write_text('{"month":"2026-12","issues":{"retired":"HTTP 404"}}')
            with patch.object(s, "document", side_effect=[None, ValueError("HTTP 404"),
                                                         OSError("old name"), None, None]) as probe:
                path.write_bytes(s.health(path, rows, "2026-12"))
                self.assertEqual(json.loads(path.read_bytes())["issues"], {"2": "HTTP 404"})
                self.assertNotIn(b"retired", path.read_bytes())
                self.assertIsNone(s.health(path, rows, "2026-12"))
                changed = [rows[0], dict(rows[1], repo="renamed")]
                path.write_bytes(s.health(path, changed, "2026-12"))
                self.assertNotIn(b"old name", path.read_bytes())
                path.write_bytes(s.health(path, changed[1:], "2026-12"))
                self.assertEqual(json.loads(path.read_bytes())["checked"], 1)
                self.assertEqual(probe.call_count, 5)
                probe.assert_called_with(rows[1]["url"], "renamed", probe=True)



class BrowserTests(unittest.TestCase):
    def test_unsafe(self):
        for url in ["http://demo.example.org", "https://user:pass@app.example.org", "https://localhost/",
                    "https://127.0.0.1", "https://[::1]", "https://app.example.org:8000",
                    "https://app.example.org\\@safe.example.org/", "https://example.org/?token=abc",
                    "https://app.home/", "https://app.localhost/", "https://app.lan/",
                    "https://other.github.io/app/", "https://evil.agammann.github.io/app/",
                    f"https://{s.SITE}/?a#b", f"https://{s.SITE}/index.html#try",
                    "https://example.org/app.zip", "https://example.org/docs/"]:
            with self.assertRaises(ValueError):
                s.demo_url(url)
        for ip in ["10.0.0.1", "169.254.169.254", "127.0.0.1", "::1", "fc00::1", "224.0.0.1"]:
            with patch.object(s.socket, "getaddrinfo", return_value=[(0, 0, 0, "", (ip, 443))]), \
                    self.assertRaises(ValueError):
                s.public_address("app.example.org")
        with patch.object(s, "fetch", return_value="https://127.0.0.1") as fetch, \
                self.assertRaises(ValueError):
            s.document("https://app.example.org/", "new")
        fetch.assert_called_once()

    def test_blocked_origins(self):
        with patch.object(s, "public_address", side_effect=ValueError) as address, \
                patch.object(s.socket, "create_connection", side_effect=AssertionError):
            with self.assertRaises(ValueError):
                s.fetch("https://private.example.org/", "new")
            address.assert_called_once()
            for url in ["https://agammann.github.io/BOOT-Budget/",
                        "https://raw.githubusercontent.com/serde-rs/json/master/README.md",
                        f"https://{s.SITE}/{s.OWNER}/"]:
                with self.assertRaises(ValueError):
                    s.fetch(url, "new")
            address.assert_called_once()

    def test_transport(self):
        with patch.object(s, "public_address", return_value="8.8.8.8"), \
                patch.object(s.socket, "create_connection") as connect, \
                patch.object(s.ssl, "create_default_context") as tls, \
                patch.object(s.http.client, "HTTPSConnection") as connection:
            client = connection.return_value
            response = client.getresponse.return_value.__enter__.return_value
            response.status = 200
            response.headers = {"Content-Type": "text/html", "Set-Cookie": "x"}
            response.read.return_value = b"<html>"
            final, body = s.document("https://app.example.org?q=a#part", "new")
            connect.assert_called_once_with(("8.8.8.8", 443), timeout=6)
            self.assertEqual(tls.return_value.wrap_socket.call_args.kwargs["server_hostname"], "app.example.org")
            self.assertEqual(client.request.call_args.args, ("GET", "/?q=a"))
            self.assertEqual(body["headers"], {"content-type": "text/html"})
            self.assertTrue(final.endswith("#part"))
            url = f"https://{s.SITE}/second-look/"
            self.assertEqual(s.document(url, "second-look")[0], url)

    def test_response(self):
        for bad in [ValueError("HTTP 404"), dict(headers={"content-type": "image/png"})]:
            with patch.object(s, "fetch", side_effect=[bad]):
                self.assertNotEqual(s.Checker(None)("https://app.example.org/", "new"), "ok")

    def test_render(self):
        good = '<button onclick="document.title=1">Run sample</button>'
        url = "https://app.example.org/"
        response = dict(headers={"content-type": "text/html"},
                        body=('<h1>Explore a simulated playground</h1><main></main>'
                              '<script>document.querySelector("main").innerHTML=\'' + good + "'</script>").encode())
        with ExitStack() as stack, patch.object(s, "fetch", return_value=response):
            check = s.Checker(stack)
            self.assertEqual(check(url, "new"), "ok")
            page = check.browser.new_page()
            page.add_init_script(s.OBSERVE)
            page.goto("about:blank")
            for markup in ["", "<h1>Only a static page of text</h1>", "<button>Run</button>",
                           "<h1>404 Not Found</h1>" + good, "<input type=password>" + good,
                           "<h1>Sign in</h1>" + good, "<h1>Coming soon</h1>" + good,
                           "<h1>Documentation</h1>" + good, "<nav>" + good + "</nav>",
                           "<button onclick='void 0'>Accept cookies</button>",
                           good.replace("button ", "button hidden "), good.replace("button ", "button disabled ")]:
                page.set_content("<p>Here is some explanatory text</p>" + markup)
                self.assertFalse(page.evaluate(s.INTERACTIVE), markup)


if __name__ == "__main__":
    unittest.main()

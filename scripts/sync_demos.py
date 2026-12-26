"""Refresh the agammann demo feed. Only browser checks need Playwright."""
import argparse
from contextlib import ExitStack
from datetime import datetime, timezone
import hashlib
import html
import http.client
import ipaddress
import json
import os
from pathlib import Path
import re
import shutil
import socket
import ssl
import time
from urllib.parse import unquote, urljoin, urlsplit
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, Request, build_opener, getproxies

ROOT = Path(__file__).resolve().parents[1]
OWNER = "agammann"
API = f"https://api.github.com/users/{OWNER}"
LIST = API + "/repos?type=owner&per_page=100&page="
SITE = "project-demos.alx21.chatgpt.site"
CATEGORIES = {"Work & teams", "Accessibility", "Media & design", "AI & learning",
              "Data & files", "Code & testing", "Community & play"}
START, END = "<!-- demos:start -->", "<!-- demos:end -->"
FIELDS = {"id", "repo", "url", "name", "task", "category"}
NETWORK_ERRORS = (OSError, ValueError, http.client.HTTPException)


def require(ok, message):
    if not ok:
        raise ValueError(message)


def positive(n):
    return type(n) is int and 0 < n < 2**53


def github_name(s):
    return isinstance(s, str) and re.fullmatch(r"[a-zA-Z0-9_.-]{1,100}", s) and s not in (".", "..")


def slug(s):
    return github_name(s) and any(c.isalnum() for c in s)


def plain(value):
    return (isinstance(value, str) and value and value == value.strip()
            and value.isprintable() and not re.search("[<>]", value))


def excluded(name):
    return re.sub("[^a-z0-9]", "", name.lower()) == OWNER


def eligible(r):
    return (r["owner"]["login"] == OWNER and r["visibility"] == "public"
            and r["private"] is False and r["fork"] is False
            and slug(r["name"]) and not excluded(r["name"]))


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def read_public(url, limit, *, more=None, token=None):
    request = Request(url, headers={"User-Agent": "agammann-demo-sync"})
    if token:
        require(url == API or re.fullmatch(re.escape(LIST) + r"[1-9][0-9]*", url),
                "Unexpected authenticated destination")
        request.add_unredirected_header("Authorization", f"Bearer {token}")
    with build_opener(NoRedirect).open(request, timeout=15) as response:
        data = response.read(limit + 1)
        require(response.status == 200 and len(data) <= limit, "Incomplete or oversized response")
        if more is not None:
            has_next = 'rel="next"' in response.headers.get("Link", "")
            require(has_next == more, "Pagination disagrees with public count")
        return data


def snapshot(token=None):
    # Cross-check the independently reported public count, including forks.
    user = json.loads(read_public(API, 65536, token=token))
    count = user["public_repos"]
    require(user["login"] == OWNER and user["id"] == 161159040 and positive(count),
            "Invalid owner or count")
    repos, names = {}, set()
    for offset in range(0, count, 100):
        url = LIST + str(offset // 100 + 1)
        page = json.loads(read_public(url, 4_000_000, token=token, more=offset + 100 < count))
        require(type(page) is list and len(page) == min(count - offset, 100),
                "Incomplete repository page")
        for r in page:
            rid, name = r["id"], r["name"]
            require(positive(rid) and github_name(name) and rid not in repos and name.lower() not in names
                    and r["owner"]["login"] == OWNER and r["owner"]["id"] == user["id"]
                    and r["full_name"] == f"{OWNER}/{name}"
                    and r["private"] is False and r["visibility"] == "public"
                    and type(r["fork"]) is bool and type(r["has_pages"]) is bool
                    and (r["homepage"] is None or isinstance(r["homepage"], str)),
                    "Duplicate or invalid public owner record")
            names.add(name.lower())
            repos[rid] = r
    require(OWNER in names, "Profile missing from snapshot")
    return {i: r for i, r in repos.items() if eligible(r)}


def clean_url(url):
    require(isinstance(url, str) and len(url) <= 2048 and url.startswith("https://")
            and not re.search(r'[^\x21-\x7e]|[\\<>"\x60]|%(?![\da-fA-F]{2})', url), "bad URL")
    p = urlsplit(url)
    host = p.hostname or ""
    require(p.netloc.lower() in {host, host + ":443"} and len(host) <= 253
            and re.fullmatch(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}", host)
            and not host.endswith((".local", ".test", ".invalid", ".localhost", ".internal", ".arpa",
                                   ".lan", ".home", ".corp", ".localdomain", ".private", ".example", ".onion"))
            and host != "github.io" and (not host.endswith(".github.io") or host == f"{OWNER}.github.io")
            and not re.search(r"(?i)(?:^|[?&#])(?:[\w-]*token|password|api[_-]?key|[\w-]*signature|auth|access_key|secret)=",
                              unquote(url)), "bad host or credentials")
    decoded = unquote(p.path)
    require(not p.path.startswith("//") and not re.search(r"[\\\x00-\x1f\x7f]", decoded)
            and not any(s in (".", "..") for s in decoded.split("/")), "ambiguous path")
    return p


def demo_url(url):
    p = clean_url(url)
    host, path = p.hostname, unquote(p.path).lower()
    require(not any(host == site or host.endswith("." + site) for site in (
        "github.com", "githubusercontent.com", "gitlab.com", "bitbucket.org", "npmjs.com",
        "readthedocs.io", "youtube.com", "youtu.be", "pypi.org", "github.dev"))
        and not host.startswith(("docs.", "accounts.", "login."))
        and not re.search(r"/(docs?|documentation|login|log-?in|sign-?in|auth|downloads?|screenshots?)(/|$)"
                          r"|\.(zip|gz|dmg|exe|pdf|png|jpe?g|webp|gif|mp4|svg)$", path)
        and not (host == SITE and path.strip("/") in ("", "index.html", "index.htm")), "not a demo URL")
    return (host, path.rstrip("/") or "/", p.query, p.fragment)


def public_address(host):
    ips = [ipaddress.ip_address(a[4][0]) for a in socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)]
    require(ips and all(ip.is_global and not ip.is_multicast and not ip.is_reserved
                        and not ip.is_link_local and not ip.is_loopback
                        and (ip.version == 4 or not (ip.ipv4_mapped or ip.sixtofour or ip.teredo))
                        for ip in ips), "nonpublic address")
    return str(min(ips, key=lambda ip: ip.version))


def response_data(response, url, probe):
    headers = response.headers
    if response.status in (301, 302, 303, 307, 308):
        return urljoin(url, headers.get("Location") or "")
    require(response.status == 200, f"HTTP {response.status}")
    require("attachment" not in headers.get("Content-Disposition", "").lower(), "download")
    body = response.read(65536 if probe else 5_000_001)
    require(len(body) <= 5_000_000, "oversized resource")
    keep = {"content-type", "content-security-policy", "access-control-allow-origin",
            "content-encoding", "x-content-type-options"}
    return dict(body=body, headers={k.lower(): v for k, v in headers.items() if k.lower() in keep})


def fetch(url, repo, *, probe=False):
    """Pin direct connections to a validated IP. Retain HTTPS SNI and hostname validation."""
    p = clean_url(url)
    host = p.hostname
    project = unquote(p.path).strip("/").split("/")[0]
    if host.endswith(".github.io"):
        require(host == f"{OWNER}.github.io" and project.lower() == repo.lower(),
                "different Pages project")
    if host == SITE:
        require(not excluded(project), "excluded project")
    require(not (host in ("github.com", "githubusercontent.com")
                 or host.endswith((".github.com", ".githubusercontent.com"))), "repository origin")
    ip = public_address(host)
    headers = {"User-Agent": "agammann-demo-sync"}
    if probe:
        headers["Accept"] = "text/html"
        # Managed Cloud requires its HTTPS proxy. Only delegate DNS for known hosting providers.
        if (host.endswith(".chatgpt.site") or host == f"{OWNER}.github.io") and getproxies().get("https"):
            try:
                response = build_opener(NoRedirect).open(Request(url, headers=headers), timeout=8)
            except HTTPError as error:
                response = error
            with response:
                return response_data(response, url, probe)
    conn = http.client.HTTPSConnection(host, timeout=6)
    try:
        with socket.create_connection((ip, 443), timeout=6) as sock:
            conn.sock = ssl.create_default_context().wrap_socket(sock, server_hostname=host)
            target = (p.path or "/") + ("?" + p.query if p.query else "")
            conn.request("GET", target, headers=headers)
            with conn.getresponse() as response:
                return response_data(response, url, probe)
    finally:
        conn.close()


def document(url, repo, *, probe=False):
    for _ in range(6):
        demo_url(url)
        result = fetch(url, repo, probe=probe)
        if isinstance(result, dict):
            mime = result["headers"].get("content-type", "").split(";")[0].lower().strip()
            require(mime == "text/html" and result["body"].strip(), "not HTML")
            return url, result
        url = result
    raise ValueError("redirect limit")


# Observe handlers without firing events. Support delegated handlers in UI frameworks.
OBSERVE = """(() => {
  const wired = new WeakSet()
  const add = EventTarget.prototype.addEventListener
  EventTarget.prototype.addEventListener = function(type, fn, ...args) {
    if (/^(click|input|change|submit|pointerdown|keydown)$/.test(type) && fn) wired.add(this)
    return add.call(this, type, fn, ...args)
  }
  window.demoWired = node => {
    for (let el = node; el; el = el.parentNode)
      if (wired.has(el) || el.onclick || el.oninput || el.onchange || el.onsubmit) return true
    return false
  }
})()"""

INTERACTIVE = r"""() => {
  if (!document.body) return false
  const text = document.body.innerText.trim()
  const heading = document.title + ' ' + (document.querySelector('h1')?.innerText || '')
  if (text.length < 20 || document.querySelector('input[type=password]') ||
      /\b(40[0134]|5\d\d|error|forbidden|access denied|not found|unauthorized|sign ?in|log ?in|sign ?up|docs|documentation|readme|welcome to nginx|vite \+ react|create next app)\b/i.test(heading) ||
      /coming soon|under construction|sign in required|authentication required|just a moment|domain is for sale|this site is parked|default page|apache2 .*default|page not found|site can.t be reached|nothing here|bad gateway|service unavailable|sign in to continue|log in to continue|verify you are human|enable cookies|there isn.t a github pages site|edit src\/app/i.test(text.slice(0,1000)))
    return false
  const controls = document.querySelectorAll(
    'button,input,select,textarea,[role=button],[role=slider],[role=switch],[contenteditable=true]')
  let actions = 0, inputs = 0, strong = false
  for (const el of controls) {
    if (el.closest('nav,footer,[inert],[aria-disabled=true],[aria-hidden=true],[role=navigation],[role=search],a') ||
        el.matches(':disabled,[readonly],[type=hidden],[type=search],[type=email]') ||
        !el.checkVisibility({opacityProperty:true,visibilityProperty:true}) ||
        !el.getClientRects().length || !window.demoWired(el)) continue
    const label = el.getAttribute('aria-label') || el.innerText || el.placeholder || el.value || ''
    if (/cookie|accept|reject|consent|dismiss|close|menu|theme|dark mode|sign.?up|log.?in|sign.?in|register|subscribe|download|search|github|copy|share|docs|learn more|contact|privacy|next page|previous page|free trial|buy now|get started|request demo|book a demo|newsletter|send message/i.test(label))
      continue
    if (el.matches('button,[role=button],[type=button],[type=submit]')) {
      if (!label.trim()) continue
      actions++
      if (/\b(run|play|start|simulate|generate|calculate|convert|shuffle|preview|load example|add|create|analyze|draw|build|roll|solve|compare|reset|try demo)\b/i.test(label))
        strong = true
    } else inputs++
  }
  return strong || (inputs >= 1 && actions >= 1) || inputs >= 2
}"""


def render(browser, url, response, repo):
    # No direct Chrome egress. Serve a single document plus bounded, validated GETs.
    with browser.new_context(service_workers="block", accept_downloads=False) as context:
        context.add_init_script(OBSERVE)
        context.route_web_socket("**/*", lambda ws: ws.close())
        page = context.new_page()
        deadline = time.monotonic() + 18
        budget = 20_000_000
        requests = 0
        served = False

        def serve(route):
            nonlocal budget, requests, served
            req = route.request
            requests += 1
            if not served and req.is_navigation_request() and req.frame == page.main_frame:
                served = True
                return route.fulfill(**response)
            if (req.method == "GET" and req.resource_type in {"script", "stylesheet", "xhr", "fetch", "font"}
                    and requests <= 60 and budget > 0 and time.monotonic() < deadline):
                try:
                    resource = fetch(req.url, repo)
                    if isinstance(resource, dict):
                        budget -= len(resource["body"])
                        return route.fulfill(**resource)
                except NETWORK_ERRORS:
                    pass
            route.abort()

        context.route("**/*", serve)
        page.goto(url, wait_until="domcontentloaded", timeout=20000)
        page.wait_for_function(INTERACTIVE, timeout=5000, polling=300)
        page.wait_for_timeout(600)
        require(page.evaluate(INTERACTIVE) and demo_url(page.url)[:3] == demo_url(url)[:3],
                "unstable page")


class Checker:
    def __init__(self, stack):
        self.stack = stack
        self.browser = None

    def __call__(self, url, repo):
        try:
            final, response = document(url, repo)
        except NETWORK_ERRORS as error:
            if isinstance(error, ValueError) and re.fullmatch(r"HTTP [0-9]{3}", str(error)):
                return str(error)
            return "URL or network"
        from playwright.sync_api import Error, TimeoutError, sync_playwright
        if self.browser is None:
            pw = self.stack.enter_context(sync_playwright())
            self.browser = pw.chromium.launch(
                executable_path=shutil.which("google-chrome") or shutil.which("chromium"),
                chromium_sandbox=True, env={"HOME": os.environ["HOME"]},
                args=["--proxy-server=http://blocked.invalid:443", "--proxy-bypass-list=<-loopback>",
                      "--host-resolver-rules=MAP * ~NOTFOUND", "--disable-quic",
                      "--force-webrtc-ip-handling-policy=disable_non_proxied_udp"])
            self.stack.callback(self.browser.close)
        try:
            render(self.browser, final, response, repo)
        except TimeoutError:
            return "timeout or no controls"
        except (Error, ValueError):
            return "render failed"
        return "ok"


def readme_for(repo):
    for filename in ("README.md", "readme.md"):
        url = f"https://raw.githubusercontent.com/{OWNER}/{repo}/HEAD/{filename}"
        try:
            return read_public(url, 512_000).decode()
        except NETWORK_ERRORS:
            continue
    return ""


def _unfenced_lines(readme):
    fence = None
    for line in readme.splitlines():
        marker = re.match(r" {0,3}(`{3,}|~{3,})(.*)", line)
        if fence:
            if marker and marker[1].startswith(fence) and not marker[2].strip(" \t"):
                fence = None
        elif marker and (marker[1][0] == "~" or "`" not in marker[2]):
            fence = marker[1]
            yield ""
        else:
            yield line


def _readme_links(prose):
    start = re.compile(r"(?i)(?<!!)\[([^\]\n]+)\]\(\s*(?:<(https://[^\s<>]+)>|(?=https://))")
    end = re.compile(r'(?: "[^"\n]*")?\s*\)')
    offset = 0
    while match := start.search(prose, offset):
        label, url = match.groups()
        offset = pos = match.end()
        if url is None:
            # Only an unmatched ')' ends a bare destination.
            depth = 0
            while pos < len(prose) and not prose[pos].isspace():
                if prose[pos] == "(":
                    depth += 1
                elif prose[pos] == ")":
                    if not depth:
                        break
                    depth -= 1
                pos += 1
            if depth:
                continue
            url = prose[offset:pos]
        if close := end.match(prose, pos):
            offset = close.end()
            yield label, url


def discover(r, used, check):
    name = r["name"]
    if not eligible(r):
        return None
    readme = "\n".join(_unfenced_lines(readme_for(name)))
    meta = re.search(r"<!--\s*demo\s+(\{[^\n]{1,500}\})\s*-->", readme)
    try:
        data = json.loads(meta[1]) if meta else {}
    except ValueError:
        data = {}

    def field(key, default, limit):
        value = data.get(key) if isinstance(data, dict) else None
        if plain(value) and len(value) <= limit:
            return value
        return default

    prose = re.sub(r"(?s)<!--.*?-->|`[^\n`]*`", "", readme)
    links = _readme_links(prose)
    # Project-specific calls to action can link straight to the matching hosted demo.
    hosted = re.escape(f"https://{SITE}/{name}") + r"/?(?:[?#].*)?"
    urls = [html.unescape(link) for label, link in links
            if re.fullmatch(r"(?:(?:live |open |interactive )?demo|try(?: .+)?)", label, re.I)
            or re.fullmatch(hosted, link, re.I)]
    if r["homepage"]:
        urls.append(r["homepage"])
    if r["has_pages"]:
        urls.append(f"https://{OWNER}.github.io/{name}/")
    for url in dict.fromkeys(urls):
        try:
            key = demo_url(url)
        except ValueError:
            continue
        if key in used:
            continue
        status = check(url, name)
        print(f"Candidate {status}")
        if status == "ok":
            category = field("category", "", 40)
            return dict(id=r["id"], repo=name, url=url, name=field("name", name, 100),
                        task=field("task", f"Try {name} in your browser", 140),
                        category=category if category in CATEGORIES else "Code & testing")
    print("Skipped until next sync")


def validate(feed):
    require(set(feed) == {"version", "demos"} and type(feed["version"]) is int
            and feed["version"] == 1 and type(feed["demos"]) is list, "Invalid catalog")
    ids, slugs, names, urls = set(), set(), set(), set()
    for d in feed["demos"]:
        require(set(d) == FIELDS and positive(d["id"]) and slug(d["repo"])
                and d["category"] in CATEGORIES
                and all(plain(d[k]) for k in ("name", "task")),
                "Invalid demo")
        key = demo_url(d["url"])
        require(d["id"] not in ids and d["repo"].lower() not in slugs
                and d["name"].casefold() not in names and key not in urls,
                "Duplicate demo")
        ids.add(d["id"])
        slugs.add(d["repo"].lower())
        names.add(d["name"].casefold())
        urls.add(key)
    return urls


def reconcile(feed, repos, check):
    validate(feed)
    rows = [dict(d, repo=repos[d["id"]]["name"]) for d in feed["demos"] if d["id"] in repos]
    result = dict(version=1, demos=rows)
    used = validate(result)
    names = {d["name"].casefold() for d in rows}
    known = {d["id"] for d in rows}
    for rid, repo in repos.items():
        if rid not in known:
            new = discover(repo, used, check)
            if new:
                if new["name"].casefold() in names:
                    new["name"] = new["repo"]
                    number = 1
                    while new["name"].casefold() in names:
                        number += 1
                        suffix = f" ({number})"
                        new["name"] = new["repo"][:100 - len(suffix)] + suffix
                names.add(new["name"].casefold())
                rows.append(new)
                used.add(demo_url(new["url"]))
    validate(result)
    return result


def update_readme(text, count):
    pattern = (r"(?m)^" + re.escape(START) + r"\r?\n\*\*\[▶ Try all ([0-9]+) demos in your browser\]"
               r"\(https://project-demos\.alx21\.chatgpt\.site/\)\*\* · No installation required\.\r?\n"
               + re.escape(END) + r"\r?$")
    match = re.search(pattern, text)
    require(match and text.count("<!-- demos:") == 2, "Damaged README demo markers or CTA")
    return text[:match.start(1)] + str(count) + text[match.end(1):]


def encode(data):
    return (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode()


def health(path, rows, month):
    # Invalidate the monthly cache when a project disappears, moves or changes URL.
    targets = [(d["id"], d["repo"], d["url"]) for d in rows]
    digest = hashlib.sha256(encode(targets)).hexdigest()
    if path.exists():
        prior = json.loads(path.read_bytes())
        if prior.get("month") == month and prior.get("targets") == digest:
            return None
    issues = {}
    for rid, repo, url in targets:
        try:
            document(url, repo, probe=True)
        except NETWORK_ERRORS as error:
            reason = str(error)
            issues[str(rid)] = reason if re.fullmatch(r"HTTP [0-9]{3}|not HTML|download|redirect limit",
                                                      reason) else "URL or network"
    return encode(dict(month=month, targets=digest, checked=len(rows), issues=issues))


def sync(root, monthly=False):
    token = os.environ.pop("DEMO_API_TOKEN", None)
    catalog, profile, report = root / "demos.json", root / "README.md", root / "demo-health.json"
    feed = json.loads(catalog.read_bytes())
    validate(feed)
    text = profile.read_bytes().decode()
    update_readme(text, len(feed["demos"]))
    repos = snapshot(token)
    if any(d["id"] not in repos for d in feed["demos"]):
        require(repos == snapshot(token), "Snapshot changed during removal")
    del token
    with ExitStack() as stack:
        check = Checker(stack)
        updated = reconcile(feed, repos, check)
        rows = updated["demos"]
        writes = {profile: update_readme(text, len(rows)).encode()}
        if updated != feed:
            writes[catalog] = encode(updated)
        if monthly:
            month = datetime.now(timezone.utc).strftime("%Y-%m")
            writes[report] = health(report, rows, month)
    print(f"{len(repos)} eligible repositories, {len(rows)} demos")
    for path, content in writes.items():
        if content is not None and (not path.exists() or path.read_bytes() != content):
            path.write_bytes(content)
            print(f"Updated {path.name}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--monthly", action="store_true", help="check existing demos once per UTC month")
    sync(ROOT, parser.parse_args().monthly)

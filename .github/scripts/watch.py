"""Do Citrello's website and server answer? Run every ten minutes by .github/workflows/watch.yml, on GitHub's computers, so
it also notices when everything at the other end has stopped (the server checks its own database and storage itself).
Emails once when a page stops answering and once when all answer again: the last run's result says which.

  python .github/scripts/watch.py             check, and email if RESEND_API_KEY and WATCH_TO are set
  python .github/scripts/watch.py --selftest  only the logic, with no network
"""
import json
import os
import sys
import time
import urllib.error
import urllib.request

PAGES = [  # address, words that must be in it, what stops working for people
    ("https://citrello.app/", "Citrello", "the website"),
    ("https://citrello.app/check", "Citrello", "the free reference checker"),
    ("https://citrello.app/app/", "Citrello", "the app"),
    ("https://citrello.app/word/taskpane", "Citrello", "Citrello in Word"),
    ("https://mcp.citrello.app/api/auth/config", "google_client_id", "the server: signing in, Claude, ChatGPT and Word"),
]


def ask(url, words):
    """Why this page doesn't work, or "" when it does."""
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "citrello-watch", "Cache-Control": "no-cache"})
        with urllib.request.urlopen(req, timeout=20) as r:
            return "" if words in r.read(3_000_000).decode("utf-8", "replace") else "it answers, but with something else"
    except urllib.error.HTTPError as e:
        return f"it answers with error {e.code}"
    except Exception as e:  # no connection, too slow
        return f"no answer ({type(e).__name__})"


def problems(ask=ask, wait=time.sleep):
    """The pages that didn't work three times in a row, 20 seconds apart."""
    left = PAGES
    for go in range(3):
        if go:
            wait(20)
        found = [(p, ask(p[0], p[1])) for p in left]
        left, why = [p for p, w in found if w], {p[0]: w for p, w in found if w}
        if not left:
            return []
    return [(what, url, why[url]) for url, _, what in left]


def message(bad, was_down):
    if bad and not was_down:
        return ("Citrello is down", "These don't answer:\n\n" + "\n\n".join(f"{what}\n{url}\n{why}" for what, url, why in bad) +
                "\n\nWhat to do: open your Claude session and say \"Citrello is down\", with this email. Cloudflare's own problems are listed at "
                "https://www.cloudflarestatus.com\n\nYou get another email when everything answers again.")
    if was_down and not bad:
        return ("Citrello answers again", "The website and the server all answer again.")
    return None


def last_run_failed():
    repo, me = os.environ["GITHUB_REPOSITORY"], os.environ.get("GITHUB_RUN_ID")
    req = urllib.request.Request(f"https://api.github.com/repos/{repo}/actions/workflows/watch.yml/runs?status=completed&per_page=10",
                                 headers={"Authorization": f"Bearer {os.environ['GH_TOKEN']}", "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=20) as r:
        runs = [x["conclusion"] for x in json.load(r)["workflow_runs"] if str(x["id"]) != me and x["conclusion"] in ("success", "failure")]
    return bool(runs) and runs[0] == "failure"


def send(subject, text):
    body = {"from": "Citrello <hello@citrello.app>", "to": [os.environ["WATCH_TO"]], "subject": subject, "text": text}
    req = urllib.request.Request("https://api.resend.com/emails", data=json.dumps(body).encode(), method="POST",
                                 headers={"Authorization": f"Bearer {os.environ['RESEND_API_KEY']}", "Content-Type": "application/json", "User-Agent": "citrello-watch"})
    urllib.request.urlopen(req, timeout=20).close()


def selftest():
    down = {"https://citrello.app/check"}
    bad = problems(lambda u, w: "error" if u in down else "", lambda s: None)
    assert [b[0] for b in bad] == ["the free reference checker"]
    tries = []
    assert problems(lambda u, w: tries.append(u) or ("error" if len(tries) <= len(PAGES) else ""), lambda s: None) == []  # a hiccup
    assert message(bad, False)[0] == "Citrello is down" and message(bad, True) is None
    assert message([], True)[0] == "Citrello answers again" and message([], False) is None
    print("ok")


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        selftest()
        sys.exit()
    if os.environ.get("TEST_EMAIL") == "true":
        send("Test: Citrello's alerts work", "This is only a test. You'll get an email like this if Citrello stops working, and another when it's back. Nothing to do now.")
        print("Test email sent.")
    bad = problems()
    for what, url, why in bad:
        print(f"::error::{what}: {why} ({url})")
    if os.environ.get("RESEND_API_KEY") and os.environ.get("WATCH_TO"):
        m = message(bad, last_run_failed())
        if m:
            send(*m)
            print("Emailed:", m[0])
    print("Not working:" if bad else "Everything answers.", ", ".join(b[0] for b in bad))
    sys.exit(1 if bad else 0)  # the next run reads this

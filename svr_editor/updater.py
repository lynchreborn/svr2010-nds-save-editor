"""Checks the GitHub repo's latest release. Works only while the repo (or its releases) is public."""
import json
import re
import ssl
import urllib.error
import urllib.request

from .version import APP_VERSION, LATEST_RELEASE_API


class UpdateError(Exception):
    pass


def parse_version(v):
    """'v1.2.3' / '1.2' -> (1, 2, 3) ; anything odd -> (0,)"""
    nums = re.findall(r"\d+", str(v or ""))
    return tuple(int(n) for n in nums[:3]) or (0,)


def is_newer(latest, current=APP_VERSION):
    a, b = parse_version(latest), parse_version(current)
    n = max(len(a), len(b))
    return a + (0,) * (n - len(a)) > b + (0,) * (n - len(b))


def latest_release(timeout=8):
    """-> {'version', 'url', 'notes', 'name'}. Raises UpdateError with a readable reason."""
    req = urllib.request.Request(LATEST_RELEASE_API, headers={
        "Accept": "application/vnd.github+json", "User-Agent": f"SvR2010SaveEditor/{APP_VERSION}"})
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=ssl.create_default_context()) as r:
            data = json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise UpdateError("No public release was found. The repository may be private or has no releases yet.")
        if e.code == 403:
            raise UpdateError("GitHub is rate-limiting update checks right now. Try again later.")
        raise UpdateError(f"GitHub answered {e.code} {e.reason}.")
    except (urllib.error.URLError, OSError, ValueError) as e:
        raise UpdateError(f"Couldn't reach GitHub ({getattr(e, 'reason', e)}). Check your internet connection.")
    tag = data.get("tag_name") or data.get("name") or ""
    return {"version": tag, "name": data.get("name") or tag, "url": data.get("html_url") or "",
            "notes": (data.get("body") or "").strip()}

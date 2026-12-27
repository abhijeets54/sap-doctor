"""Where a fix was looked up: SAP's own documentation, the SAP Community, blogs. The user sees it before they approve.

SAP Doctor does not search by itself. The assistant does, with its own web search. Here it has to say what it found.
"""
from __future__ import annotations

import re
from urllib.parse import urlsplit

from .errors import Refused

MOST = 6
OFFICIAL, COMMUNITY, OTHER = "SAP", "SAP Community", "other website"
NOTHING = "NOTHING LOOKED UP"                      # shown in red in the approval window
WANTED = ("Look this fix up on the web first and give the pages in 'sources': SAP Help Portal and SAP Notes, then SAP Community and "
          "blogs (doctor_guide with area sources). If you have no web search or found nothing that fits, say so in 'no_sources'.")


def plain(text, longest: int) -> str:
    """One line without control characters, so that a text cannot look like another part of the fix."""
    line = " ".join("".join(c if c.isprintable() else " " for c in str(text or "")).split())
    return line if len(line) <= longest else line[:longest - 3].rstrip() + "..."


def kind(host: str) -> str:
    """Who writes there. Members write the SAP Community, also on the older addresses of it."""
    host = host.lower().rstrip(".")
    if ("." + host).endswith((".community.sap.com", ".scn.sap.com", ".blogs.sap.com", ".answers.sap.com", ".archive.sap.com")):
        return COMMUNITY
    return OFFICIAL if host == "sap.com" or host.endswith(".sap.com") else OTHER


def checked(sources: list[dict] | None, no_sources: str, wanted: bool) -> dict:
    """The part of a plan that says where it was looked up."""
    out = []
    for n, s in enumerate(sources or [], 1):
        url, title, says = str(s.get("url") or "").strip(), plain(s.get("title"), 120), plain(s.get("says"), 300)
        try:
            parts = urlsplit(url)
            good = parts.scheme in ("https", "http") and parts.hostname and "." in parts.hostname and "@" not in parts.netloc \
                and re.fullmatch(r"[\x21-\x7e]{1,500}", url)
        except ValueError:
            good = False
        if not good:
            raise Refused("BAD_SOURCE", f"Source {n}: give the full address of the page, such as https://help.sap.com/docs/...")
        if not title or not says:
            raise Refused("BAD_SOURCE", f"Source {n}: give the title of the page, and in 'says' what it says about this fix.")
        if url not in (o["url"] for o in out):
            out.append({"kind": kind(parts.hostname), "title": title, "says": says, "url": url})
    if len(out) > MOST:
        raise Refused("BAD_SOURCE", f"Give the {MOST} pages that matter most.")
    why = plain(no_sources, 300)
    if wanted and not out and not why:
        raise Refused("LOOK_IT_UP", WANTED)
    order = [OFFICIAL, COMMUNITY, OTHER]
    return {"sources": sorted(out, key=lambda o: order.index(o["kind"])), "no_sources": "" if out else why}


def lines(plan: dict) -> list[str]:
    """For the approval window, the terminal and the report. Empty if looking up is switched off and nothing was given."""
    if found := plan.get("sources"):
        out = ["Looked up on the web by the assistant"]
        for s in found:
            out += [f"  - {s['kind']}: {s['title']}", f"      {s['says']}", f"      {s['url']}"]
        return out
    return [f"{NOTHING} on the web: {plan['no_sources']}"] if plan.get("no_sources") else []

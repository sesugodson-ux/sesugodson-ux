#!/usr/bin/env python3
"""Refresh data/stats.json from the GitHub GraphQL API (stdlib only).

Needs GITHUB_TOKEN. The workflow's built-in token sees your public contributions;
to include private ones, add a classic PAT with `read:user` as the repo secret
STATS_TOKEN and enable "Private contributions" in your profile settings.
"""
import datetime as dt
import json
import os
import sys
import urllib.request
from pathlib import Path

LOGIN = os.environ.get("GH_LOGIN", "sesugodson-ux")
OUT = Path(__file__).resolve().parents[1] / "data" / "stats.json"
EXTRA_REPOS: list[str] = []   # extra repo names to make available to FEATURED in render_cards.py

REPO = "name description url stargazerCount forkCount pushedAt primaryLanguage{name color}"
QUERY = """
query($login:String!){
  user(login:$login){
    contributionsCollection{ contributionCalendar{ weeks{ contributionDays{ date contributionCount } } } }
    pinnedItems(first:6, types:REPOSITORY){ nodes{ ... on Repository{ %s } } }
    repositories(first:12, ownerAffiliations:OWNER, privacy:PUBLIC, isFork:false,
                 orderBy:{field:STARGAZERS, direction:DESC}){ nodes{ %s } }
  }
}""" % (REPO, REPO)


def gql(query: str, variables: dict) -> dict:
    token = os.environ.get("GITHUB_TOKEN")
    if not token:
        sys.exit("GITHUB_TOKEN is not set")
    req = urllib.request.Request(
        "https://api.github.com/graphql",
        data=json.dumps({"query": query, "variables": variables}).encode(),
        headers={"Authorization": f"bearer {token}", "Content-Type": "application/json", "User-Agent": "profile-cards"},
    )
    out = json.load(urllib.request.urlopen(req, timeout=60))
    if out.get("errors"):
        sys.exit(f"GraphQL error: {out['errors']}")
    return out["data"]


def shape(n: dict, pinned: bool) -> dict:
    lang = n.get("primaryLanguage") or {}
    return dict(name=n["name"], description=n.get("description"), url=n["url"], stars=n["stargazerCount"],
                forks=n["forkCount"], pushed=n["pushedAt"], language=lang.get("name"), color=lang.get("color"), pinned=pinned)


def build(user: dict) -> dict:
    days = [{"date": d["date"], "count": d["contributionCount"]}
            for w in user["contributionsCollection"]["contributionCalendar"]["weeks"] for d in w["contributionDays"]]
    days = [d for d in days if d["date"] <= dt.datetime.now(dt.timezone.utc).date().isoformat()]  # drop future cells
    repos, seen = [], set()
    for n in user["pinnedItems"]["nodes"]:
        if n and n["name"] not in seen:
            repos.append(shape(n, True)); seen.add(n["name"])
    for n in user["repositories"]["nodes"]:
        if n["name"] not in seen:
            repos.append(shape(n, False)); seen.add(n["name"])
    return {"login": LOGIN, "generated": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), "days": days, "repos": repos}


if __name__ == "__main__":
    data = build(gql(QUERY, {"login": LOGIN})["user"])
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(data, separators=(",", ":")))
    print(f"{len(data['days'])} days, {len(data['repos'])} repos -> {OUT}")

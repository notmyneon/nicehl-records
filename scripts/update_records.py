"""Refresh the current season only; historical files are read-only."""
import datetime as dt
import json
import math
import os
from pathlib import Path
import re
import statistics
import time
import unicodedata
import urllib.request
import urllib.parse
import urllib.error
from decimal import Decimal
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
FAN = "https://www.fantrax.com/fxea/general/"
NHL = "https://api-web.nhle.com/v1/"
LEAGUE = "nkff39cwmqn26z64"
HISTORY = "dh8whnfikbr76sso"
SEASON = "2026-27"
EAST = ZoneInfo("America/New_York")
UTC = dt.timezone.utc

def read(name):
    return json.loads((DATA / name).read_text(encoding="utf-8"))

def write(name, value):
    path = DATA / name
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)

def get(base, endpoint, **params):
    if base == FAN:
        key = os.environ.get("FANTRAX_API_KEY", "").strip()
        if not key:
            raise RuntimeError("Missing FANTRAX_API_KEY repository secret")
        params["apiKey"] = key
    url = base + endpoint + ("?" + urllib.parse.urlencode(params) if params else "")
    for attempt in range(3):
        try:
            req = urllib.request.Request(url, headers={"User-Agent":"NiceHL Record Book/1.0","Accept":"application/json"})
            with urllib.request.urlopen(req, timeout=45) as response:
                result = json.load(response)
            if not isinstance(result, dict) or result.get("error"):
                raise RuntimeError(f"{endpoint}: API response unavailable or invalid")
            return result
        except urllib.error.HTTPError as exc:
            if exc.code not in {429,500,502,503,504} or attempt == 2:
                raise RuntimeError(f"{endpoint}: HTTP {exc.code}") from None
            delay = exc.headers.get("Retry-After","")
            wait = int(delay) if delay.isdigit() else 5 * (attempt+1)
            if wait > 120:
                raise RuntimeError(f"{endpoint}: server requested a longer retry interval") from None
            time.sleep(max(3,wait))
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            if attempt == 2:
                raise RuntimeError(f"{endpoint}: {type(exc).__name__}") from None
            time.sleep(5 * (attempt+1))

def stamp(value):
    t = dt.datetime.fromisoformat(value.replace("Z","+00:00"))
    if t.tzinfo is None:
        raise ValueError("Missing time zone in scoring-period dates")
    return t

def normalise(s):
    return "".join(c for c in unicodedata.normalize("NFKD", s.casefold()) if c.isascii() and c.isalnum())

def amount(v):
    if type(v) not in (int,float) or not math.isfinite(v):
        raise ValueError("Invalid matchup score")
    return Decimal(str(v))

def numeric(d):
    return int(d) if d == d.to_integral_value() else float(d)

def convert_matchups(payload, period, teams):
    if payload.get("period") != period or len(payload.get("matchups",[])) != 8:
        raise ValueError(f"Period {period}: expected eight matchups")
    used = set()
    result = []
    for match in payload["matchups"]:
        converted = {}
        for side in ("away","home"):
            p = match[side]
            tid = p["teamId"]
            if tid not in teams or tid in used:
                raise ValueError(f"Period {period}: duplicate or unknown team")
            used.add(tid)
            score = amount(p["score"])
            raw = score
            categories = match.get("categories")
            if isinstance(categories,list) and categories and all(isinstance(c.get(side),dict) and "points" in c[side] for c in categories):
                raw = sum((amount(c[side]["points"]) for c in categories),Decimal(0))
                # Official score controls wins and records. Category contribution
                # totals allow the existing tie-break display to retain raw points.
            converted[side] = dict(fantraxTeamId=tid,name=teams[tid]["name"],
                fantasyPoints=numeric(raw),adjustment=numeric(score-raw),score=numeric(score))
        a,h = converted["away"]["score"],converted["home"]["score"]
        if a == h:
            raise ValueError(f"Period {period}: tied official score ({a}); verify Fantrax tie-break result before publication")
        converted["winner"] = "away" if a > h else "home"
        converted["margin"] = numeric(abs(amount(a)-amount(h)))
        result.append(converted)
    if used != set(teams):
        raise ValueError(f"Period {period}: incomplete team coverage")
    return result

def schedule_games(first, last):
    found = {}
    cursor = first
    while cursor <= last:
        payload = get(NHL,"schedule/" + str(cursor))
        days = payload["gameWeek"]
        if not days:
            raise ValueError("Empty NHL schedule")
        delivered = {dt.date.fromisoformat(d["date"]) for d in days}
        required = {cursor+dt.timedelta(days=i) for i in range(7) if cursor+dt.timedelta(days=i) <= last}
        if not required.issubset(delivered):
            raise ValueError("Missing days from NHL schedule")
        for day in days:
            for game in day["games"]:
                if game["gameType"] == 2:
                    found[int(game["id"])] = game
        cursor += dt.timedelta(days=7)
    return found

def format_date(d):
    return f"{d:%a %b} {d.day}, {d.year}"

def volume(periods, games):
    stats={}
    for p in periods:
        n,b,e = p
        begin,end = b.astimezone(EAST),e.astimezone(EAST)
        first,last = begin.date(),end.date()
        selected=[]
        for game in games.values():
            when=stamp(game["startTimeUTC"])
            if not b <= when <= e:
                continue
            if game.get("gameState") not in {"OFF","FINAL"}:
                if game.get("gameScheduleState") in {"PPD","CNCL"}:
                    continue
                raise ValueError(f"Period {n}: NHL game {game['id']} is not final")
            selected.append(when.astimezone(EAST).date())
        if not selected:
            raise ValueError(f"Period {n}: no completed NHL games")
        # The API period ends just before the next period's opening game.
        # Do not include the rollover date when no previous-period game was played there.
        if end.time() < dt.time(23,59) and last not in selected and last > first:
            last -= dt.timedelta(days=1)
        counts={}
        d=first
        while d<=last:
            counts[str(d)]=selected.count(d)
            d+=dt.timedelta(days=1)
        if sum(counts.values()) != len(selected):
            raise ValueError(f"Period {n}: NHL calendar boundary mismatch")
        days=len(counts)
        empty=[d for d,c in counts.items() if not c]
        stats[str(n)]={"period":n,"dateRange":f"({format_date(first)} - {format_date(last)})","startDate":str(first),"endDate":str(last),"calendarDays":days,
          "activeNhlDays":days-len(empty),"inactiveNhlDays":len(empty),"nhlGames":len(selected),"dailyGameCounts":counts,"inactiveDates":empty}
    normal=[x["nhlGames"] for x in stats.values() if x["calendarDays"]==7]
    if not normal:
        raise ValueError("No completed seven-day period for schedule-adjusted records")
    baseline=statistics.median(normal)
    for row in stats.values():
        row["normalSevenDayGames"]=baseline
        row["adjustmentFactor"]=round(baseline/row["nhlGames"],8)
    return dict(normalSevenDayGames=baseline,exactSevenDayPeriodCount=len(normal),minimumExactSevenDayGames=min(normal),maximumExactSevenDayGames=max(normal),periods=stats)

def main():
    now=dt.datetime.now(UTC)
    info=get(FAN,"getLeagueInfo",leagueId=LEAGUE,excludePlayerInfo="true")
    if info.get("leagueHistoryId")!=HISTORY or info.get("scoringSystem",{}).get("type")!="HEAD_TO_HEAD_POINTS_BASED":
        raise ValueError("Unexpected league or scoring system")
    franchises=read("franchises.json")["franchises"]
    aliases={normalise(a["name"]):f["id"] for f in franchises for a in f["aliases"]}
    teams=info["teamInfo"]
    if len(teams)!=16 or any(tid!=t["id"] for tid,t in teams.items()):
        raise ValueError("Unexpected league team IDs")
    unmapped=[t["name"] for t in teams.values() if normalise(t["name"]) not in aliases]
    if unmapped:
        raise ValueError("Unmapped franchise names: "+", ".join(unmapped))
    if len({aliases[normalise(t["name"])] for t in teams.values()})!=16:
        raise ValueError("Multiple current teams map to the same historical franchise")
    last=info["playoffs"]["lastRegularSeasonPeriod"]
    available=sorted((p["number"],stamp(p["startDate"]),stamp(p["endDate"])) for p in info["scoringPeriods"] if p["number"]<=last)
    if [n for n,_,_ in available]!=list(range(1,last+1)) or available[0][1].astimezone(EAST).year!=2026:
        raise ValueError("Missing or wrong-season scoring periods")
    for i,(n,b,e) in enumerate(available):
        if e<b or (i and b<=available[i-1][2]):
            raise ValueError("Invalid overlapping scoring periods")
    finished=[p for p in available if p[2]+dt.timedelta(hours=6)<=now]
    if not finished:
        raise ValueError("No completed regular-season scoring periods")
    outfile=f"nicehl-{SEASON}-regular-season.json"
    if (DATA/outfile).exists():
        previous=read(outfile)
        if len(previous["weeks"])>len(finished):
            raise ValueError("Completed week coverage regressed")
    games=schedule_games(finished[0][1].astimezone(EAST).date(),finished[-1][2].astimezone(EAST).date())
    vol=volume(finished,games)
    rows=[]
    for n,b,e in finished:
        scores=get(FAN,"getMatchupScores",leagueId=LEAGUE,period=n)
        matches=convert_matchups(scores,n,teams)
        rows.append(dict(scoringPeriod=n,dateRange=vol["periods"][str(n)]["dateRange"],matchups=matches))
        print(f"Validated period {n}: {len(matches)} matchups, {vol['periods'][str(n)]['nhlGames']} NHL games",flush=True)
    manifest=read("seasons.json")
    historical=[x for x in manifest["seasons"] if x["id"]!=SEASON]
    if not historical or not all((DATA/x["file"]).exists() for x in historical):
        raise ValueError("Historical manifest incomplete")
    manifest["seasons"]=[dict(id=SEASON,label="2026–27",file=outfile,complete=len(finished)==last)]+historical
    manifest["defaultSeason"]=SEASON
    schedule=read("nhl-schedule-volume.json")
    schedule["seasons"][SEASON]=vol
    schedule["generated"]=str(now.date())
    schedule["sources"]=[x for x in schedule.get("sources",[]) if SEASON not in x.get("seasons",[])]
    schedule["sources"].append(dict(seasons=[SEASON],name="Official NHL schedule API; in-season baseline from completed seven-day periods"))
    dataset=dict(league=dict(leagueId=LEAGUE,leagueHistoryId=HISTORY,name=info["leagueName"],season=SEASON,seasonName=SEASON+" Reg Season",sport="NHL",teamCount=len(teams),scoringPeriodCount=last),teams=[dict(fantraxTeamId=tid,name=t["name"]) for tid,t in sorted(teams.items())],weeks=rows)
    write(outfile,dataset)
    write("nhl-schedule-volume.json",schedule)
    write("seasons.json",manifest)
    print(f"Validated {len(rows)} completed periods, {len(rows)*8} matchups; existing historical seasons unchanged.",flush=True)

if __name__=="__main__":
    main()

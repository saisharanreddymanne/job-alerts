#!/usr/bin/env python3
"""
Job watcher: polls company career APIs, finds NEW jobs matching your keywords,
and sends a push notification (ntfy.sh) for each one.

No third-party packages needed (standard library only).

Env vars:
  NTFY_TOPIC   - your private ntfy topic name (required to get notifications)
  NTFY_SERVER  - optional, defaults to https://ntfy.sh
  SEEN_FILE    - optional, defaults to seen.json
"""
import html
import json
import re
import os
import sys
import time
import urllib.parse
import urllib.request
import urllib.error

CONFIG_FILE = os.environ.get("CONFIG_FILE", "config.json")
SEEN_FILE = os.environ.get("SEEN_FILE", "seen.json")
NTFY_SERVER = os.environ.get("NTFY_SERVER", "https://ntfy.sh").rstrip("/")
NTFY_TOPIC = os.environ.get("NTFY_TOPIC", "").strip()
UA = "Mozilla/5.0 (job-alerts personal script)"


# ---------------------------------------------------------------- helpers
def http_json(url, data=None, timeout=25, retries=3):
    for attempt in range(retries):
        try:
            return _http_json(url, data, timeout)
        except urllib.error.HTTPError as e:
            if e.code in (429, 502, 503) and attempt < retries - 1:
                time.sleep(4 * (attempt + 1))
                continue
            raise


def _http_json(url, data=None, timeout=25):
    headers = {"User-Agent": UA, "Accept": "application/json"}
    body = None
    if data is not None:
        body = json.dumps(data).encode()
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=body, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def title_matches(title, cfg):
    """Whole-word, case-insensitive: any include keyword and no exclude keyword."""
    def has(k):
        return re.search(r"(?<![a-z0-9])" + re.escape(k.lower()) + r"(?![a-z0-9])", title.lower()) is not None
    exclude = list(cfg.get("exclude_keywords", []))
    if cfg.get("exclude_senior_titles"):
        exclude += ["senior", "sr", "sr."]
    return (any(has(k) for k in cfg.get("include_keywords", []))
            and not any(has(k) for k in exclude))


def location_ok(location, cfg):
    """True if ANY of the job's locations (separated by ';') is in the US."""
    if location and ";" in location:
        return any(_one_location_ok(p, cfg) for p in location.split(";"))
    return _one_location_ok(location, cfg)


def _one_location_ok(location, cfg):
    countries = cfg.get("countries") or []
    if not countries or not location:
        return True
    loc = location.lower().strip()
    if any(w in loc for w in NON_US):
        return False
    if re.fullmatch(r"\d+ locations", loc):  # Workday multi-location: can't tell, keep it
        return True
    if any(re.search(r"(?<![a-z])" + re.escape(c.lower()) + r"(?![a-z])", loc) for c in countries):
        return True
    if any(n in loc for n in US_STATE_NAMES):
        return True
    return any(re.search(r"(^|[ ,])" + s.lower() + r"($|[ ,])", loc) for s in US_STATES)


US_STATES = ("AL AK AZ AR CA CO CT DE FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV "
             "NH NJ NM NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY DC").split()
US_STATE_NAMES = [
    "alabama", "alaska", "arizona", "arkansas", "california", "colorado", "connecticut", "delaware",
    "florida", "georgia", "hawaii", "idaho", "illinois", "indiana", "iowa", "kansas", "kentucky",
    "louisiana", "maine", "maryland", "massachusetts", "michigan", "minnesota", "mississippi",
    "missouri", "montana", "nebraska", "nevada", "new hampshire", "new jersey", "new mexico",
    "new york", "north carolina", "north dakota", "ohio", "oklahoma", "oregon", "pennsylvania",
    "rhode island", "south carolina", "south dakota", "tennessee", "texas", "utah", "vermont",
    "virginia", "washington", "wisconsin", "wyoming",
]
NON_US = ("india", "bangalore", "bengaluru", "hyderabad", "chennai", "pune", "mumbai", "delhi", "gurgaon",
          "london", "dublin", "ireland", "united kingdom", "canada", "toronto", "vancouver", "mexico",
          "japan", "tokyo", "singapore", "germany", "berlin", "munich", "france", "paris", "brazil",
          "australia", "sydney", "netherlands", "amsterdam", "spain", "poland", "israel", "china",
          "philippines", "costa rica", "colombia", "argentina", "korea")


# ---------------------------------------------------------------- sources
def fetch_amazon(cfg):
    a = cfg.get("amazon", {})
    if not a.get("enabled"):
        return []
    jobs = []
    for q in a.get("queries", []):
        params = {
            "base_query": q,
            "sort": "recent",
            "result_limit": 100,
            "offset": 0,
        }
        if a.get("country_code"):
            params["normalized_country_code[]"] = a["country_code"]
        url = "https://www.amazon.jobs/en/search.json?" + urllib.parse.urlencode(params)
        data = http_json(url)
        for j in data.get("jobs", []):
            jobs.append({
                "id": f"amazon:{j.get('id_icims') or j.get('id')}",
                "company": "Amazon",
                "title": j.get("title", ""),
                "location": j.get("normalized_location") or j.get("location", ""),
                "url": "https://www.amazon.jobs" + j.get("job_path", ""),
                "posted": j.get("posted_date", ""),
                "desc": (j.get("basic_qualifications") or "") + "\n" + (j.get("preferred_qualifications") or ""),
            })
    return jobs


def fetch_workday(site, search_text):
    url = f"https://{site['host']}/wday/cxs/{site['tenant']}/{site['site']}/jobs"
    payload = {"appliedFacets": {}, "limit": 20, "offset": 0, "searchText": search_text}
    data = http_json(url, data=payload)
    out = []
    for j in data.get("jobPostings", []):
        path = j.get("externalPath", "")
        out.append({
            "id": f"wd:{site['tenant']}:{path}",
            "company": site["name"],
            "title": j.get("title", ""),
            "location": j.get("locationsText", ""),
            "url": f"https://{site['host']}/en-US/{site['site']}{path}",
            "posted": j.get("postedOn", ""),
            "detail": f"https://{site['host']}/wday/cxs/{site['tenant']}/{site['site']}{path}",
        })
    return out


def fetch_greenhouse(board):
    data = http_json(f"https://boards-api.greenhouse.io/v1/boards/{board['board']}/jobs")
    return [{
        "id": f"gh:{board['board']}:{j['id']}",
        "company": board["name"],
        "title": j.get("title", ""),
        "location": (j.get("location") or {}).get("name", ""),
        "url": j.get("absolute_url", ""),
        "posted": j.get("first_published") or j.get("updated_at", ""),
        "detail": f"https://boards-api.greenhouse.io/v1/boards/{board['board']}/jobs/{j['id']}",
    } for j in data.get("jobs", [])]


def fetch_lever(co):
    data = http_json(f"https://api.lever.co/v0/postings/{co['company']}?mode=json")
    return [{
        "id": f"lever:{co['company']}:{j['id']}",
        "company": co["name"],
        "title": j.get("text", ""),
        "location": (j.get("categories") or {}).get("location", ""),
        "url": j.get("hostedUrl", ""),
        "posted": "",
        "desc": (j.get("descriptionPlain") or "") + "\n" + "\n".join(
            html_to_text(l.get("content", "")) for l in (j.get("lists") or [])),
    } for j in data]

def fetch_ashby(co):
    data = http_json(f"https://api.ashbyhq.com/posting-api/job-board/{co['board']}")
    out = []
    for j in data.get("jobs", []):
        if not j.get("isListed", True):
            continue
        country = (((j.get("address") or {}).get("postalAddress") or {}).get("addressCountry") or "")
        locs = [f"{j.get('location', '')}, {country}".strip(", ")] + [
            (s.get("location") or "") for s in (j.get("secondaryLocations") or [])]
        out.append({
            "id": f"ashby:{co['board']}:{j['id']}",
            "company": co["name"],
            "title": j.get("title", ""),
            "location": "; ".join(l for l in locs if l)[:200],
            "url": j.get("jobUrl", ""),
            "posted": j.get("publishedAt", ""),
            "desc": j.get("descriptionPlain", ""),
        })
    return out


def fetch_oracle(cfg):
    out = []
    for q in cfg.get("oracle", {}).get("queries", []):
        url = ("https://eeho.fa.us2.oraclecloud.com/hcmRestApi/resources/latest/recruitingCEJobRequisitions"
               "?onlyData=true&expand=requisitionList&finder=findReqs;siteNumber=CX_45001,"
               f"keyword={urllib.parse.quote(q)},sortBy=POSTING_DATES_DESC,limit=25")
        items = http_json(url).get("items") or [{}]
        for j in items[0].get("requisitionList", []):
            out.append({
                "id": f"oracle:{j['Id']}",
                "company": "Oracle",
                "title": j.get("Title", ""),
                "location": j.get("PrimaryLocation", "") + (", US" if j.get("PrimaryLocationCountry") == "US" else ""),
                "url": f"https://careers.oracle.com/jobs/#en/sites/jobsearch/job/{j['Id']}",
                "posted": j.get("PostedDate", ""),
                "desc": (j.get("ShortDescriptionStr") or "") + " " + (j.get("ExternalQualificationsStr") or ""),
            })
        time.sleep(1)
    return out


def http_text(url, timeout=25):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "en-US"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


def fetch_google(cfg):
    """Google Careers page embeds its results as JSON (AF_initDataCallback ds:1)."""
    out = []
    for q in cfg.get("google", {}).get("queries", []):
        url = ("https://www.google.com/about/careers/applications/jobs/results?"
               + urllib.parse.urlencode({"q": q, "location": "United States", "sort_by": "date"}))
        page = http_text(url)
        i = page.find("AF_initDataCallback({key: 'ds:1'")
        if i < 0:
            raise ValueError("Google page layout changed")
        data, _ = json.JSONDecoder().raw_decode(page[page.find("data:", i) + 5:])
        for j in (data[0] or []):
            locs = [l[0] for l in (j[9] or []) if l]
            out.append({
                "id": f"google:{j[0]}",
                "company": "Google",
                "title": j[1],
                "location": "; ".join(locs[:3]),
                "url": f"https://www.google.com/about/careers/applications/jobs/results/{j[0]}",
                "posted": "",
                "desc": ((j[4] or [None, ""])[1] or "") + " " + ((j[19] or [None, ""])[1] or ""),
            })
        time.sleep(1)
    return out


def fetch_apple(cfg):
    """Apple Jobs page embeds results in __staticRouterHydrationData."""
    out = []
    for q in cfg.get("apple", {}).get("queries", []):
        url = ("https://jobs.apple.com/en-us/search?"
               + urllib.parse.urlencode({"search": q, "sort": "newest", "location": "united-states-USA"}))
        page = http_text(url)
        m = re.search(r'__staticRouterHydrationData\s*=\s*JSON\.parse\(("(?:[^"\\]|\\.)*")\)', page)
        if not m:
            raise ValueError("Apple page layout changed")
        d = json.loads(json.loads(m.group(1)))
        for j in d["loaderData"]["search"]["searchResults"]:
            locs = [f"{l.get('name')}, {l.get('countryName')}" for l in j.get("locations", [])]
            out.append({
                "id": f"apple:{j['positionId']}",
                "company": "Apple",
                "title": j.get("postingTitle", ""),
                "location": "; ".join(locs[:3]),
                "url": f"https://jobs.apple.com/en-us/details/{j['positionId']}/{j.get('transformedPostingTitle', '')}",
                "posted": j.get("postDateInGMT", ""),
                "desc": j.get("jobSummary", ""),
            })
        time.sleep(1)
    return out


def fetch_microsoft(cfg):
    out = []
    for q in cfg.get("microsoft", {}).get("queries", []):
        url = ("https://apply.careers.microsoft.com/api/pcsx/search?"
               + urllib.parse.urlencode({"domain": "microsoft.com", "query": q, "location": "United States",
                                         "start": 0, "sort_by": "timestamp"}))
        for j in http_json(url, retries=1).get("data", {}).get("positions", []):
            out.append({
                "id": f"msft:{j['id']}",
                "company": "Microsoft",
                "title": j.get("name", ""),
                "location": "; ".join((j.get("standardizedLocations") or j.get("locations") or [])[:3]),
                "url": f"https://apply.careers.microsoft.com/careers/job/{j['id']}",
                "posted": j.get("postedTs", ""),
            })
    return out


def fetch_netflix(cfg):
    out = []
    for q in cfg.get("netflix", {}).get("queries", []):
        url = ("https://explore.jobs.netflix.net/api/apply/v2/jobs?"
               + urllib.parse.urlencode({"domain": "netflix.com", "query": q, "sort_by": "timestamp"}))
        for j in http_json(url).get("positions", []):
            out.append({
                "id": f"netflix:{j['id']}",
                "company": "Netflix",
                "title": j.get("name", ""),
                "location": j.get("location", "").replace(",", ", "),
                "url": j.get("canonicalPositionUrl") or f"https://explore.jobs.netflix.net/careers/job/{j['id']}",
                "posted": j.get("t_create", ""),
            })
        time.sleep(1)
    return out


def collect(cfg):
    tasks = [("Amazon", lambda: fetch_amazon(cfg))]
    for name, fn in (("Google", fetch_google), ("Apple", fetch_apple), ("Microsoft", fetch_microsoft),
                     ("Netflix", fetch_netflix), ("Oracle", fetch_oracle)):
        if cfg.get(name.lower(), {}).get("enabled"):
            tasks.append((name, lambda fn=fn: fn(cfg)))
    # Workday sites rate-limit quickly, so each run checks only a few (company, search) pairs,
    # rotating so every pair is covered every few runs.
    texts = cfg.get("workday_search_texts") or [""]
    pairs = [(s, t) for s in cfg.get("workday", []) for t in texts]
    per_run = cfg.get("workday_checks_per_run", 4)
    if pairs:
        start = (int(time.time() // 300) * per_run) % len(pairs)
        chosen = [pairs[(start + i) % len(pairs)] for i in range(min(per_run, len(pairs)))]
        for s, t in chosen:
            tasks.append((f"{s['name']} ({t})", lambda s=s, t=t: (time.sleep(2), fetch_workday(s, t))[1]))
    for b in cfg.get("greenhouse", []):
        tasks.append((b["name"], lambda b=b: fetch_greenhouse(b)))
    for c in cfg.get("lever", []):
        tasks.append((c["name"], lambda c=c: fetch_lever(c)))
    for c in cfg.get("ashby", []):
        tasks.append((c["name"], lambda c=c: fetch_ashby(c)))

    all_jobs, failed, ok = [], [], []
    for name, fn in tasks:
        try:
            jobs = fn()
            all_jobs.extend(jobs)
            ok.append(name)
            print(f"  ok   {name:<14} {len(jobs)} jobs")
        except Exception as e:  # one broken site must not stop the rest
            failed.append(name)
            print(f"  FAIL {name:<14} {type(e).__name__}: {e}")
    unique = {j["id"]: j for j in all_jobs}  # same job can come back from several searches
    return list(unique.values()), failed, ok



# ---------------------------------------------------------------- fit checks
def html_to_text(s):
    s = html.unescape(s or "")
    s = re.sub(r"<[^>]+>", " ", s)
    return re.sub(r"\s+", " ", html.unescape(s))


def load_description(job):
    """Job description text. Fetched only for NEW matches, so it's a few calls per run."""
    if job.get("desc"):
        return html_to_text(job["desc"])
    url = job.get("detail")
    if not url:
        return ""
    data = http_json(url)
    if "jobPostingInfo" in data:            # Workday
        return html_to_text(data["jobPostingInfo"].get("jobDescription", ""))
    return html_to_text(data.get("content", ""))   # Greenhouse


YEARS_RE = re.compile(
    r"(?<![\d.])(\d{1,2})\s*(?:\+|plus)?\s*(?:(?:-|–|to)\s*\d{1,2}\s*)?\+?\s*years?(?:'|’)?\s+(?:of\b|experience|exp\b|work|professional|relevant|in\b)",
    re.I)


def years_required(text):
    """First 'N+ years ... experience' in the posting = the main requirement. None if not stated."""
    for m in YEARS_RE.finditer(text or ""):
        n = int(m.group(1))
        if 1 <= n <= 15:
            return n
    return None


def skills_found(text, cfg):
    t = (text or "").lower()
    return [s for s in cfg.get("my_skills", [])
            if re.search(r"(?<![a-z0-9])" + re.escape(s.lower()) + r"(?![a-z0-9])", t)]


def assess(job, cfg):
    """Returns (keep, note). Keeps the job when the description can't be read, so nothing is lost silently."""
    try:
        text = load_description(job)
    except Exception as e:
        return True, "couldn't read description"
    yrs = years_required(text)
    max_y = cfg.get("max_years_required")
    if max_y is not None and yrs is not None and yrs > max_y:
        return False, f"asks {yrs}+ yrs"
    skills = skills_found(text, cfg)
    parts = [f"Asks {yrs}+ yrs" if yrs is not None else "Years not stated"]
    if skills:
        parts.append("Your skills: " + ", ".join(skills[:6]))
    return True, " · ".join(parts)


# ---------------------------------------------------------------- notify
def notify(job):
    if not NTFY_TOPIC:
        print("  (NTFY_TOPIC not set - skipping notification)")
        return
    lines = [job["title"], job["location"]] + ([job["note"]] if job.get("note") else [])
    body = "\n".join(lines).encode("utf-8")
    req = urllib.request.Request(
        f"{NTFY_SERVER}/{NTFY_TOPIC}",
        data=body,
        headers={
            "Title": f"New role at {job['company']}".encode("ascii", "ignore").decode(),
            "Click": job["url"],
            "Tags": "briefcase",
            "Priority": "high",
        },
    )
    urllib.request.urlopen(req, timeout=15).read()


# ---------------------------------------------------------------- main
def in_active_hours(cfg):
    """Only run on the configured days/hours (in your time zone). Manual runs always go."""
    win = cfg.get("active_hours")
    manual = (os.environ.get("GITHUB_EVENT_NAME") == "workflow_dispatch"
              and os.environ.get("RESPECT_HOURS") != "true")
    if not win or manual:
        return True
    from datetime import datetime
    from zoneinfo import ZoneInfo
    now = datetime.now(ZoneInfo(win.get("timezone", "America/Los_Angeles")))
    days = win.get("weekdays", [0, 1, 2, 3, 4])  # Mon=0
    return now.weekday() in days and win.get("start_hour", 6) <= now.hour < win.get("end_hour", 20)


def main():
    with open(CONFIG_FILE) as f:
        cfg = json.load(f)
    if not in_active_hours(cfg):
        print("Outside active hours - nothing to do.")
        return

    first_run = not os.path.exists(SEEN_FILE)
    seen, seeded = set(), set()
    if not first_run:
        with open(SEEN_FILE) as f:
            state = json.load(f)
        if isinstance(state, list):          # older format: list of ids
            seen = set(state)
            seeded = {"Amazon", "Google", "Apple", "Microsoft", "Netflix", "Salesforce", "Adobe", "NVIDIA",
                      "Stripe", "Airbnb", "Databricks"}
        else:
            seen, seeded = set(state["ids"]), set(state["companies"])

    print("Fetching jobs...")
    jobs, failed, ok = collect(cfg)
    matches = [j for j in jobs if title_matches(j["title"], cfg) and location_ok(j["location"], cfg)]
    new = [j for j in matches if j["id"] not in seen]
    # A company checked successfully for the first time: save its current openings quietly
    fresh = [j for j in new if j["company"] not in seeded]
    if fresh and not first_run:
        print(f"Newly added companies - saving {len(fresh)} existing roles without alerts: "
              + ", ".join(sorted({j['company'] for j in fresh})))
    new = [j for j in new if j["company"] in seeded]
    print(f"{len(jobs)} jobs fetched, {len(matches)} match, {len(new)} new")

    if first_run:
        print("First run: saving current matches as 'already seen' (no notifications).")
        if NTFY_TOPIC:
            try:
                notify({"company": "job-alerts", "title": f"Watcher is live. Tracking {len(matches)} current matching roles.",
                        "location": "You'll get a ping for each new one.", "url": "https://ntfy.sh"})
            except Exception as e:
                print("  notify failed:", e)
    else:
        sent = 0
        for j in new:
            keep, note = assess(j, cfg)
            if not keep:
                print(f"  skip {j['company']}: {j['title']} ({note})")
                continue
            if sent >= 15:  # cap per run so a bad keyword can't spam you
                break
            j["note"] = note
            sent += 1
            print(f"  NEW  {j['company']}: {j['title']} ({j['location']}) [{note}] {j['url']}")
            try:
                notify(j)
                time.sleep(0.5)
            except Exception as e:
                print("  notify failed:", e)

    if os.environ.get("TEST_NOTIFY") == "true" and not first_run:
        try:
            notify({"company": "job-alerts", "title": f"Test: watcher is running. {len(matches)} matching roles tracked, {len(new)} new this run.",
                    "location": "Real alerts arrive as new roles open.", "url": f"https://github.com/{os.environ.get('GITHUB_REPOSITORY', '')}/actions"})
        except Exception as e:
            print("  test notify failed:", e)

    seen.update(j["id"] for j in matches)
    seeded.update(ok)
    with open(SEEN_FILE, "w") as f:
        json.dump({"ids": sorted(seen), "companies": sorted(seeded)}, f)

    if failed and not jobs:
        sys.exit("Every source failed - check network/endpoints.")


if __name__ == "__main__":
    main()

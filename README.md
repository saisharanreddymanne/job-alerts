# Job alerts

This checks big-tech career sites every 5 minutes, around the clock, and sends a phone notification for each new role that matches your keywords. To limit checks to certain days and hours, set `active_hours` in `config.json`, for example `{"timezone": "America/Los_Angeles", "weekdays": [0,1,2,3,4], "start_hour": 6, "end_hour": 20}`.

## Setup (about 5 minutes)

1. **Phone:** install the free **ntfy** app (iOS or Android). Tap **+** and subscribe to a topic name that's hard to guess, e.g. `bie-alerts-k7q2x9`. Anyone who knows the name can read the topic, so keep it private.
2. **GitHub:** create a new **public** repository and upload everything in this folder, including the hidden `.github` folder.
   Use a public repo because Actions minutes are free there. A private repo would use about 8,600 minutes a month, and the free plan includes 2,000. The repo holds only code and keywords. Your topic name stays in a secret.
3. Go to **Settings → Secrets and variables → Actions → New repository secret**. Set the name to `NTFY_TOPIC` and the value to your topic name.
4. Go to **Actions → Job alerts → Run workflow** to run it once by hand. To check that notifications work, tick **Send a test notification** before clicking Run.
   The first run sends one "Watcher is live" message and saves every current match as already seen. After that, you get one ping per **new** role. Tap the ping to open the job.

## Reliable 5-minute timer (cron-job.org)
GitHub's built-in scheduler skips most runs that are set for every 5 minutes. A free cron-job.org job starts the workflow on time instead.
1. On GitHub, go to Settings → Developer settings → Personal access tokens → **Fine-grained tokens** → Generate new token.
   - Choose **Only select repositories** and pick `job-alerts`.
   - Under Repository permissions, set **Actions** to **Read and write**.
   - Choose an expiration of up to 1 year, then copy the token.
2. On cron-job.org, create an account, then click **Create cronjob**:
   - **URL:** `https://api.github.com/repos/saisharanreddymanne/job-alerts/actions/workflows/job-alerts.yml/dispatches`
   - **Schedule:** custom, every 5 minutes, Monday–Friday, hours 6–19, time zone America/Los_Angeles
   - **Advanced → Request method:** POST
   - **Headers:** `Authorization: Bearer <your token>`, `Accept: application/vnd.github+json`, `Content-Type: application/json`
   - **Request body:** `{"ref":"main","inputs":{"respect_hours":"true"}}`
3. Save, then click **Test run**. A response of **204** means it worked, and a new run appears under Actions.

## How matching works
1. **Title.** A role is considered if its title is one of your target titles (`include_keywords`), or another analytics-type title (`resume_match.broad_title_keywords`: analyst, analytics, insights, data scientist, …). Titles containing `exclude_keywords` are skipped.
2. **Description.** For each new role, the script reads the job description:
   - Roles asking for more than `max_years_required` years (5) are skipped.
   - Each mention of one of your resume tools (SQL, Python, Looker, Tableau, BigQuery, …) scores 2 points, and each responsibility (funnel, KPI, dashboards, root cause, stakeholders, …) scores 1 point.
   - Target titles need `min_score_direct` (4) points. Other titles need `min_score_broad` (12) points, so a role with a different name still gets through when its work matches your resume.
3. Each alert shows the fit (Fair / Good / Strong, with the score), the years asked, and the resume terms it matched.

To change what counts, edit the `tools` and `themes` lists or the score thresholds in `config.json`. When you change the title rules, the roles already open are saved quietly, so you won't be flooded.

## Companies
Checked every run: Amazon, Google, Apple, Netflix, Oracle, Adobe, Cisco, Airbnb, DoorDash, Stripe, Databricks, Anthropic, OpenAI, Snowflake, Palantir, Spotify, Block, Pinterest, Coinbase, Datadog, Cloudflare, Reddit, Figma, Roblox, Instacart, Lyft, Robinhood, MongoDB and Dropbox. Adobe and Cisco are read from their own careers sites (careers.adobe.com, careers.cisco.com), not Workday.

Best effort: Microsoft's site often rate-limits. NVIDIA, Broadcom, Salesforce, Intel, PayPal and Workday only list jobs on Workday, which often rate-limits too. They're checked in rotation.

Not possible: Meta, Tesla, IBM, AMD, Qualcomm, Uber and ServiceNow. Intel's and PayPal's careers sites block automated visitors as well. Set up job alerts on these companies' careers sites instead.

## Good to know
- GitHub doesn't guarantee schedule timing. Runs are often 5 to 15 minutes late.
- If a repo has no commits for 60 days, GitHub turns off its scheduled workflows. Any small commit turns them back on.
- If one site fails, the script logs it in the Actions run and keeps checking the others.

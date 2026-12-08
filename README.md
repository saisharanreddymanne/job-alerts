# Job alerts

This checks big-tech career sites every 5 minutes, **weekdays 6 AM–8 PM Pacific**, and sends a phone notification for each new role that matches your keywords. You can change the days and hours under `active_hours` in `config.json`.

## Setup (about 5 minutes)

1. **Phone:** install the free **ntfy** app (iOS or Android). Tap **+** and subscribe to a topic name that's hard to guess, e.g. `bie-alerts-k7q2x9`. Anyone who knows the name can read the topic, so keep it private.
2. **GitHub:** create a new **public** repository and upload everything in this folder, including the hidden `.github` folder.
   Use a public repo because Actions minutes are free there. A private repo would use about 8,600 minutes a month, and the free plan includes 2,000. The repo holds only code and keywords. Your topic name stays in a secret.
3. Go to **Settings → Secrets and variables → Actions → New repository secret**. Set the name to `NTFY_TOPIC` and the value to your topic name.
4. Go to **Actions → Job alerts → Run workflow** to run it once by hand. Every manual run also sends a test ping, so you can confirm notifications work.
   The first run sends one "Watcher is live" message and saves every current match as already seen. After that, you get one ping per **new** role. Tap the ping to open the job.

## Customize (`config.json`)
- `max_years_required` (default 5): skips roles whose description asks for more years than this. If the description doesn't say, the role is kept.
- `exclude_senior_titles`: set to `true` to drop every Senior/Sr title regardless of years.
- `my_skills`: each alert lists which of these the job description mentions.
- `include_keywords` / `exclude_keywords`: whole-word title matching. Add `"business intelligence"` to also catch BI Analyst roles.
- `countries`: remove the list to see roles in every country.
- Add companies:
  - **Greenhouse:** if the jobs page URL looks like `boards.greenhouse.io/<board>`, add `{ "name": "...", "board": "<board>" }`.
  - **Lever:** for `jobs.lever.co/<company>`, add `{ "name": "...", "company": "<company>" }`.
  - **Workday:** for `<host>/en-US/<site>`, the `tenant` is the first part of the host.

## Companies
Amazon, Google, Apple, Microsoft, Netflix, Salesforce, Stripe, Airbnb and Databricks. NVIDIA and Adobe are included but often block automated requests. Meta doesn't offer a feed this script can read.

## Good to know
- GitHub doesn't guarantee schedule timing. Runs are often 5 to 15 minutes late.
- If a repo has no commits for 60 days, GitHub turns off its scheduled workflows. Any small commit turns them back on.
- If one site fails, the script logs it in the Actions run and keeps checking the others.

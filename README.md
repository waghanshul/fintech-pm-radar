# Fintech PM Radar

A free, self-updating one-page site listing **early-career product roles at fintech companies**
(Associate Product Manager, Product Associate, Product Analyst, Associate Product Owner,
Specialist – Product Management, Assistant Manager – Product, PM-1) that are in **India**,
**remote in India**, or **global remote**.

Everything runs on GitHub for free: GitHub Actions checks the sources every 4 hours and
GitHub Pages hosts the site. Nothing needs installing.

## How it works

1. `companies.json` lists fintech companies and where their jobs are published.
2. Every 4 hours, `.github/workflows/scrape.yml` runs `python -m scraper.run`, which:
   - reads each company's public job feed (Greenhouse, Lever, Ashby, Workday, SmartRecruiters),
   - twice a day also reads Remotive, Remote OK and (optionally) Adzuna India,
   - keeps only early-career product titles in India / India-remote / global-remote
     (plus plain "Product Manager" roles whose description asks for 2 years or less),
   - for job-site listings, keeps only fintech roles,
   - reads the experience requirement from the description,
   - records when each role was first found and removes roles that have closed,
   - writes `docs/data/jobs.json` and `docs/data/health.json` and commits them.
3. `docs/index.html` shows the roles with filters, "new since last visit", links to check
   by hand, and a source-health panel.

## What it can't do

- **LinkedIn, Naukri, Indeed, Glassdoor** don't allow automated searching, so the site
  links to ready-made searches on them instead.
- Companies whose career sites have no readable feed are listed under "Check these by hand".
- Experience is read from free text and can be missing or approximate.

## One-time setup (all in the browser)

1. **Turn on the site:** repo **Settings → Pages → Build and deployment → Source: Deploy from a branch**,
   branch **main**, folder **/docs**, Save. The site appears at
   `https://<your-username>.github.io/fintech-pm-radar/` within a few minutes.
2. **Run the first check:** **Actions → Check for new roles → Run workflow**.
3. *(Optional)* **Adzuna India** (adds listings from many Indian job sites): create a free key at
   developer.adzuna.com, then add repo secrets `ADZUNA_APP_ID` and `ADZUNA_APP_KEY`
   (**Settings → Secrets and variables → Actions → New repository secret**).
4. *(Optional)* **Telegram alerts for new roles:** create a bot with @BotFather, send it any message,
   get your chat id from `https://api.telegram.org/bot<TOKEN>/getUpdates`, then add secrets
   `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID`.

## Adding a company

Edit `companies.json` on GitHub (pencil icon) and copy a line with the same `ats`:

| ats | What to fill | Where to find it |
| --- | --- | --- |
| `greenhouse` | `slug` | `job-boards.greenhouse.io/<slug>` |
| `lever` | `slug` | `jobs.lever.co/<slug>` |
| `ashby` | `slug` | `jobs.ashbyhq.com/<slug>` |
| `smartrecruiters` | `slug` | `jobs.smartrecruiters.com/<slug>` |
| `workday` | `host`, `tenant`, `site` | `<tenant>.wd5.myworkdayjobs.com/<site>` → host is the part before the first `/` |
| `manual` | `careers` link | any careers page; shown as a link to check by hand |

Saving the file starts a check automatically. If a source shows red in **Source health**,
its slug is probably wrong.

## Finding more companies

`probe/master_list.txt` lists about 385 fintech companies (banks, small finance banks, payments
banks, NBFCs, payments, lending, KYC/RegTech, wealth, insurtech, crypto, banking tech; India and
global) as `Company | segment | category | domain | region`. Editing it runs **Find company job boards**,
which tries likely slugs on Greenhouse, Lever, Ashby, SmartRecruiters and Workable and writes the feeds that answered
(with how many India jobs each has) to `probe/results.json`. Review the hits, since a slug can
belong to an unrelated company, then add the real ones to `companies.json`. Companies with no feed are listed on the site as links to check by hand, grouped by category.

## Notes

- Scheduled workflows on public repos pause after 60 days without repo activity. Each run
  commits new data, which counts as activity, so this normally never happens.
- Some remote listings come from Remote OK and Remotive; the site credits them.
- Run the offline tests with `python -m unittest discover -s tests -t .`

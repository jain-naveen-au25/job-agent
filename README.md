# Job Agent

Finds Software Engineer jobs that fit your resume. For each good match it tailors your
resume to the posting, finds a recruiter email, writes a short outreach email, and saves it
to your **Gmail Drafts**. It never sends anything: you review each draft and press Send.

Claude runs through your **Claude Code subscription** (`claude -p`), so you don't need an API key.

## How it works

```
search  ->  Adzuna, JSearch (Google Jobs: LinkedIn/Naukri/Indeed), Remotive, Greenhouse/Lever boards, [LinkedIn guest]
score   ->  cheap filters (age, seniority, keywords), then Claude scores fit 0-100 in batches
prepare ->  for the top jobs at or above min_score:
              tailored resume (PDF + DOCX, truthful edits only)
              recruiter email (address in the post, else Hunter.io)
              outreach email -> Gmail draft with the PDF attached
```

Everything is tracked in `data/jobs.db`, so no job is processed twice. Output for each job goes to
`output/<Company>__<Title>/`:
- `Your_Name_Resume.pdf` and `.docx`
- `email_draft.eml`
- `job.md`: score, apply link, contact, and the keywords you're **missing**, which the agent deliberately did not add

`output/report.csv` lists every job and its status.

## Setup (about 10 minutes)

1. **Python 3.10+** and **Claude Code** installed and logged in (`claude` should work in your terminal).
2. Install and configure:
   ```bash
   pip install -r requirements.txt
   cp config.example.yaml config.yaml     # set roles, locations, resume path
   cp .env.example .env                   # add keys
   ```
   Put your resume in this folder (PDF, DOCX, .tex or .md).
3. Keys (all have free tiers; each one is optional, and a source without its key is skipped):
   - **Adzuna**: developer.adzuna.com
   - **JSearch**: rapidapi.com, subscribe to JSearch. This is the best way to get LinkedIn and Naukri postings without scraping.
   - **Hunter.io**: recruiter emails (25 lookups a month free)
   - **Gmail App Password**: turn on 2-Step Verification, then myaccount.google.com/apppasswords
4. Check that the resume parsed correctly:
   ```bash
   python main.py profile
   ```

## Use

```bash
python main.py run --limit 5     # search + score + prepare the top 5
python main.py list              # see everything tracked
python main.py list --status drafted
```

Or run the steps one at a time: `search`, `score`, `prepare`. Then open Gmail → Drafts, read
each draft, and send the ones you like.

### Dashboard

```bash
python main.py dashboard          # then open http://127.0.0.1:5000  (--port to change)
```

- **Search saved jobs** by title, company, location or skills; filter by status, source, score,
  shortlist; sort by score, date or company.
- **Find new jobs**: type your own titles/keywords and locations, pick sources, and search the job
  boards live. New results are saved and shown under "Last search only".
- **Score new jobs with Claude**, then open any job to **Prepare application** (tailored resume +
  recruiter email + Gmail draft), **Skip/Restore** it, or **Shortlist** it (★). Prepared files
  (PDF, DOCX, email, job.md) open from the job panel.

It listens on 127.0.0.1 only and has no login, so keep it on your own machine. Slow steps run one at a
time in the background, with a live log.

To run it every morning, schedule it with cron (Linux/macOS) or Task Scheduler (Windows):
`0 9 * * * cd /path/to/job-agent && python main.py run --limit 5`

## Notes

- **Truthfulness:** the tailoring prompt may only reorder, trim and rephrase what's already in your
  resume. It can't add skills, metrics or employers. Still, skim each PDF before you send it.
- **LinkedIn source** (`linkedin.enabled`, off by default): reads logged-out public listings slowly and
  never touches your account. It's against LinkedIn's terms, and they may block your IP. JSearch usually
  makes it unnecessary. Naukri isn't scraped (bot protection); JSearch covers it.
- **Recruiter emails:** the agent never guesses addresses. Jobs without a found contact still get a
  tailored resume and email (`status: prepared`), and you can apply through the link.
- **Claude usage:** a run costs about 1 call per 8 jobs scored, plus 2 calls per prepared job.
  `max_per_run` keeps it bounded.

## Tests

```bash
python -m pytest -q
```
The tests run the full pipeline with a fake `claude` CLI and a fake job source.

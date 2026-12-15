"""Job agent CLI.

  python main.py profile    # read the resume and show the extracted profile
  python main.py search     # pull new jobs from the enabled sources
  python main.py score      # filter and score new jobs with Claude
  python main.py prepare    # tailor the resume, find a recruiter, save Gmail drafts
  python main.py run        # search + score + prepare
  python main.py list       # show tracked jobs
  python main.py dashboard  # web dashboard at http://127.0.0.1:5000
"""
import argparse
import json

from agent.config import load_settings
from agent.pipeline import Agent


def main():
    ap = argparse.ArgumentParser(description="Find jobs, tailor your resume, draft recruiter emails.")
    ap.add_argument("command", choices=["profile", "search", "score", "prepare", "run", "list", "dashboard"])
    ap.add_argument("--limit", type=int, help="max jobs to prepare this run")
    ap.add_argument("--status", help="filter for `list` (new, scored, skipped, prepared, drafted, error)")
    ap.add_argument("--port", type=int, default=5000, help="port for `dashboard`")
    args = ap.parse_args()

    if args.command == "dashboard":
        from agent.web import serve
        serve(load_settings("."), port=args.port)
        return

    agent = Agent(load_settings("."))
    if args.command == "profile":
        print(json.dumps({k: v for k, v in agent.profile.items() if not k.startswith("_")}, indent=2))
    elif args.command == "search":
        agent.search()
    elif args.command == "score":
        agent.score()
    elif args.command == "prepare":
        agent.prepare(args.limit)
    elif args.command == "run":
        agent.search()
        agent.score()
        agent.prepare(args.limit)
    elif args.command == "list":
        for j in agent.store.all():
            if args.status and j.status != args.status:
                continue
            print(f"{j.status:9} {str(j.score or '-'):>3}  {j.title[:45]:45}  {j.company[:25]:25}  {j.contact_email}")


if __name__ == "__main__":
    main()

# Self-heal: from bug report to deployed fix

Status: **design interview in progress, no code written**. Last updated 2026-12-29.

## Goal

The owner describes a bug. An AI coding session fixes it and opens a pull request. If the owner
approves the fix, it is deployed automatically.

## To continue this session

Resume the interview from "Open questions": ask one question at a time, give a recommended answer
with each, and look in the codebase instead of asking when the answer is there. Don't start
building until the owner confirms the full design.

This repo is public. Keep secrets, logs, chat content and personal details out of this file.

## What exists today

- The app has four parts that must stay running: backend, frontend, Slack bot, Postgres (pgvector).
  Cron jobs run inside the backend and the bot holds a Socket Mode connection, so neither can
  scale to zero.
- `docker-compose.yml` runs all four. `release-images.yml` builds amd64 and arm64 images to GHCR
  when a `lifeos-{be,fe,bot}-v*` tag is pushed. Nothing deploys them.
- CI (`ci.yml`) runs linting and security scans, but not `pytest`. Recent runs fail on
  `npm audit` and the Prettier check.
- Migrations run when the backend starts, so rolling back an image does not roll back the schema.
- Slack messages already reach the chat agent, so one agent tool could take bug reports from both
  web chat and Slack.
- The branch starts from `origin/master` and does not include `feat/improve_thinking`.

## Decisions

1. **Hosting: one AWS EC2 `t4g.small` in Singapore (`ap-southeast-1`)** running everything in
   Docker Compose, with nightly database backups to S3.
   - Why: Render costs too much, and per-service platforms charge for each of the four parts.
     AWS lists `t4g.small` as free for 750 hours a month until 2027-12-31. Disk and public IPv4
     are extra (roughly $6.50 a month, an unverified estimate). After the trial, about $22.
   - Ruled out: Amplify (can't run the backend, bot or database). Oracle Always Free (can reclaim
     idle servers).
   - Fallbacks: Hetzner CX23 (EU only, 4 GB) or Lightsail 2 GB ($12). Both can run the same
     Compose setup.
   - Watch: 2 GB of memory is tight, so add swap and measure before switching over. Set CPU
     credits to `standard` and add a budget alert.

## Proposed, not yet confirmed

- Deploy from GitHub Actions using short-lived AWS credentials (OIDC) and Systems Manager, with no
  open SSH port.
- On approval: merge, build images tagged with the commit, back up the database, pull and restart,
  check health, and return to the previous images if the check fails.
- Never run the coding session on the production server, next to its data and secrets.
- Only the owner can start a coding session. Public issues and pull requests must never start one.

## Open questions

1. Where does the coding session run, and which agent and billing does it use?
2. Where are bugs reported: web chat, Slack, GitHub, or several of these?
3. What context goes with a report (logs, traces, conversation), and how is private data kept out
   of a public repo? Should the repo become private?
4. What must pass before a fix can be approved? This includes repairing CI, running `pytest`, and
   requiring a test that reproduces the bug.
5. Where does the owner approve, and what do they see there? What happens when they ask for changes?
6. How are migrations, failed deploys and rollbacks handled?
7. What may the session not change (auth, workflows, migrations, its own guardrails)?
8. What are the limits on cost, time, retries and simultaneous fixes?
9. How are status updates sent, and where is the state of each fix stored?
10. Later: should the app detect errors and start fixes itself, or only act on reports?

# Ruck Tracker

A ruck journal with one goal: 1,500 miles in 2027.

The app shows the goal, the pace to hit it, and a page for each ruck. It runs at home in Docker. A Cloudflare Tunnel puts it on the internet.

## What works today

- The Trailhead page: miles done, miles to go, days left, miles needed each day, and ahead or behind an even pace.
- A countdown before the goal year starts.
- The `rucks` table and its migration.

See [the plan](#the-plan) for what comes next.

## Where the miles come from

An Apple Watch records each ruck. The watch saves the workout to Apple Health on the phone. An app on the phone sends each workout to this app.

The first version of this project was a script that pulled hikes from the Strava API. The Strava API rules from June 2026 let an app show that data to the athlete only. A public page needs a different source, so this app reads Apple Health and does not read Strava.

## Run it

You need Docker.

```
docker compose up -d --build
```

Open http://localhost:8200.

The database is one SQLite file: `data/ruck.db`. The `data` folder stays on the host and is not in git. Back it up.

The port is open to this PC only. The tunnel is the way in from outside.

## Work on it

You need [uv](https://docs.astral.sh/uv/) and Python 3.13.

```
uv sync
uv run pytest
```

To run the app without Docker:

```
uv run alembic upgrade head
uv run uvicorn app.main:create_app --factory --reload --port 8200
```

## Settings

Each setting is an environment variable. Copy `.env.example` to `.env` to change one.

| Variable | Default | What it does |
| --- | --- | --- |
| `DATABASE_URL` | `sqlite:///./data/ruck.db` | Where the database is. |
| `RUCK_TZ` | `America/New_York` | The timezone that decides which day a ruck belongs to. |
| `GOAL_YEAR` | `2027` | The year of the goal. |
| `GOAL_MILES` | `1500` | The miles to reach. |
| `SITE_TITLE` | `Fifteen Hundred` | The name on the sign at the top of each page. |
| `SITE_TAGLINE` | `a ruck journal` | The handwritten line next to the sign. |

## Layout

```
app/
  main.py        The web app and its pages.
  config.py      Settings from the environment.
  goal.py        The maths for the yearly goal. No database, no clock.
  trail.py       Positions for the trail drawing on the Trailhead page.
  rucks.py       Questions the pages ask about rucks.
  models.py      Database tables.
  db.py          Database setup.
  units.py       Metres to miles and back.
  templates/     The pages.
  static/        The stylesheet and images.
migrations/      Database changes, in order.
tests/           The tests.
```

## Change the database

Change the table in `app/models.py`. Then make a migration:

```
uv run alembic revision --autogenerate -m "Describe the change"
```

Read the new file in `migrations/versions/` before you use it. A test checks that the migrations and the models agree.

## How the pace works

An even pace is the goal divided by the days in the year. For 1,500 miles in 2027 that is 4.11 miles a day.

The pace marker shows where an even pace stands when the day starts. A morning with no ruck yet is not behind. The ruck of the day puts you ahead.

## The plan

- [x] The goal and the Trailhead page
- [ ] Add a ruck by hand: date, miles, pack weight, log entry
- [ ] Take workouts from Apple Health
- [ ] A page for each ruck, with photos
- [ ] Routes: private until a ruck is marked to share
- [ ] Gear: miles on each pair of shoes, pack weight
- [ ] Charts
- [ ] Sign-in for the edit pages, with Cloudflare Access
- [ ] The tunnel and the public address

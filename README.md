# Ruck Tracker

A ruck journal with one goal: 1,500 miles in 2027.

The app shows the goal, the pace to hit it, and a page for each ruck. It runs at home in Docker. A Cloudflare Tunnel puts it on the internet.

It is live at https://ruck.americanbuttcouncil.org.

## What works today

- The Trailhead page: miles done, miles to go, days left, miles needed each day, and ahead or behind an even pace.
- A countdown before the goal year starts.
- The log: each ruck of a year, by month, with the miles for each month.
- A page for each ruck: miles, pack weight, time, pace, climb and the log entry.
- The desk at `/admin`: add a ruck by hand, change it, delete it.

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

## See it with a busy year

The demo is a second copy of the app with made-up rucks. It does not touch the real database.

```
docker compose -f docker-compose.demo.yml up -d --build
```

Open http://localhost:8210. Stop it with `docker compose -f docker-compose.demo.yml down`.

## Put it on the internet

A Cloudflare Tunnel carries a public address to this PC. The tunnel dials out to Cloudflare, so the router needs no open port. Cloudflare Access guards `/admin`.

You need a domain on Cloudflare. These steps use `ruck.example.com`.

1. Create the tunnel. In the Cloudflare dashboard, go to **Networking** > **Tunnels** and create a tunnel. Cloudflare shows a command with a long token. Put the token in `secrets/tunnel-token.txt`. The file holds the token and nothing else. The `secrets` folder is not in git.
2. Start the tunnel:

   ```
   docker compose --profile tunnel up -d --build
   ```

   Set `COMPOSE_PROFILES=tunnel` in `.env` to start the tunnel with each `docker compose up`.
3. Create the Access application. Go to **Zero Trust** > **Access controls** > **Applications** and create a self-hosted application. Add the public hostname `ruck.example.com` with the path `admin`. Add one Allow policy that includes only your email.
4. Add the route. Open the tunnel and select **Add route**. Add a published application with the subdomain `ruck` and the service URL `http://web:8200`.
5. Open `https://ruck.example.com/admin`. Cloudflare sends you to a sign-in address. The host of that address is the team domain. The `kid` value in that address is the AUD tag. Put both in `.env` with your email:

   ```
   EDIT_AUTH=access
   ACCESS_TEAM_DOMAIN=myteam.cloudflareaccess.com
   ACCESS_AUD=the AUD tag
   ACCESS_EMAILS=you@example.com
   ```

   `ACCESS_EMAILS` takes more than one address, with a comma between them.
6. Start the app again: `docker compose up -d`. Then sign in at `/admin`.

The Access application comes before the route. The desk is then never on the internet without its guard. Until step 6, the app also refuses each `/admin` request that comes through Cloudflare.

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

## Who can edit

Each visitor can read the pages. Only the owner can use the desk at `/admin`.

`EDIT_AUTH` sets how the desk checks the visitor:

- `access` is the default. Cloudflare Access asks the visitor to sign in. Access then adds a signed token to each request, and the desk checks that token.
- `local` trusts the PC. Use it only while the port is closed to the network. In this mode the desk still refuses a request that arrives through Cloudflare.

In `access` mode the desk opens only when all of these are true:

- Cloudflare signed the token with its own key.
- The token is for this Access application. `ACCESS_AUD` names it.
- The token is from this Cloudflare team. `ACCESS_TEAM_DOMAIN` names it.
- The token is not expired.
- The email in the token is in `ACCESS_EMAILS`.

The desk stays locked while one of those three settings has no value.

The Access policy also decides who can sign in. The email check in the app is a second lock, for the day the policy has a mistake.

The desk also refuses a form that a different website sends.

## What stays private

The pages show the date of a ruck and not its start time. The app does not store heart rate.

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
| `EDIT_AUTH` | `access` | How the desk checks the visitor. See [Who can edit](#who-can-edit). |
| `ACCESS_TEAM_DOMAIN` | empty | The Cloudflare Access team, like `myteam.cloudflareaccess.com`. |
| `ACCESS_AUD` | empty | The AUD tag of the Access application that guards `/admin`. |
| `ACCESS_EMAILS` | empty | The emails that may edit, with a comma between them. |
| `RUCK_TODAY` | empty | Pretend today is this date, as `2027-06-15`. For the demo. |
| `RUCK_DEMO` | empty | Set it to `1` to show a "demo data" label on each page. |

## Layout

```
app/
  main.py        Builds the web app.
  pages.py       The pages each visitor can open.
  admin.py       The desk: the edit pages at /admin.
  auth.py        Who may use the desk.
  access.py      Checks the sign-in token from Cloudflare Access.
  forms.py       Reads and checks the add-a-ruck form.
  config.py      Settings from the environment.
  goal.py        The maths for the yearly goal. No database, no clock.
  trail.py       Positions for the trail drawing on the Trailhead page.
  rucks.py       Questions the pages ask about rucks.
  models.py      Database tables.
  db.py          Database setup.
  units.py       Metres, miles, feet and durations.
  formatting.py  How numbers, dates and text look on the pages.
  demo.py        Made-up rucks for the demo.
  templates/     The pages.
  static/        The stylesheet and images.
migrations/      Database changes, in order.
tools/           Scripts that make the drawings.
secrets/         The tunnel token. Not in git.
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
- [x] Add a ruck by hand: date, miles, pack weight, log entry
- [x] The log and a page for each ruck
- [ ] Take workouts from Apple Health
- [ ] Photos on a ruck page
- [ ] Routes: private until a ruck is marked to share
- [ ] Gear: miles on each pair of shoes, pack weight
- [ ] Charts
- [x] Sign-in for the edit pages, with Cloudflare Access
- [x] The tunnel and the public address

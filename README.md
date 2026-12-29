# Ruck Tracker

A ruck journal with one goal: 1,500 miles in 2027.

The app shows the goal, the pace to hit it, and a page for each ruck. It runs at home in Docker. A Cloudflare Tunnel puts it on the internet.

It is live at https://ruck.americanbuttcouncil.org.

## What works today

- The Trailhead page: miles done, miles to go, days left, miles needed each day, and ahead or behind an even pace.
- A countdown before the goal year starts.
- The log: each ruck of a year, by month, with the miles for each month.
- Small pictures on each line of the Trailhead and of the log: the map of the route, then the first photos.
- A page for each ruck: miles, pack weight, time, pace, climb, the log entry and the photos.
- The map of a route on the page of its ruck, when the desk shares it. The route lies on a real map from OpenStreetMap.
- The tally at `/tally`: three charts of the year and four records.
- The gear at `/gear`: the miles on each pair of shoes, the pack weight, and the rest of the kit.
- A link to the Instagram page in the footer of each page. Set `INSTAGRAM_HANDLE` to show it.
- The desk at `/admin`: add a ruck by hand, change it, delete it, and add photos to it. Add and change gear.
- The import: the phone posts workouts from Apple Health, and each hike becomes a ruck.
- The climb of a ruck from the import, worked out from terrain files.
- A pull of a past year from Strava. A past year can have its own goal.
- Copies of the database and of the photos: the app makes them after each change to a ruck.

See [the plan](#the-plan) for what comes next.

## Where the miles come from

The Strava app records each ruck as a Hike. The Send to Health setting in Strava copies the activity to Apple Health on the phone. The Health Auto Export app on the phone sends each workout to this app. See [Take workouts from Apple Health](#take-workouts-from-apple-health).

The import gives the date, miles, time and route. Strava does not send the climb to Apple Health, so the import works it out from terrain files. See [The climb](#the-climb).

The import sets the pack weight to `DEFAULT_PACK_LB`, 45 pounds. Change the weight and add the log entry at the desk.

The first version of this project was a script that pulled hikes from the Strava API. The Strava API rules from June 2026 let an app show that data to the athlete only. New rucks come from Apple Health for that reason. One script still calls the Strava API: it pulls the rucks of a past year. See [Pull a past year from Strava](#pull-a-past-year-from-strava). Read the Strava API rules before you run it.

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

Each made-up ruck has a made-up route. Each route is a loop from a state park in Kentucky. About one route in three has its map on the page of its ruck. The demo gets real map tiles too, so it needs the internet for a map.

About one made-up ruck in three has pictures. Each picture is a drawing that the demo makes: a sky, a sun and three ridges. It is not a photo, and it shows no real place.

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

## After a restart

The two containers have `restart: unless-stopped`. Docker starts them again when Docker starts.

- On a PC, Docker Desktop must start by itself. In its settings, on the General page, tick "Start Docker Desktop when you sign in to your computer".
- Docker Desktop starts when a person signs in to Windows. After a restart of the PC, the site is down until that sign-in.
- The phone sends the last two days on each run. A ruck from a short stop arrives on the next run.
- The demo has no restart rule. Start it by hand.

A restart of the PC on 2026-12-29 proved it. Two minutes after Windows started, the app and the tunnel were up and the site answered from outside. Nobody started them by hand.

## Move it to another machine

The app runs on a PC for now. It moves to the Synology NAS later. Each folder in `docker-compose.yml` is a relative path, so the move is a copy.

1. Stop the app on the old machine: `docker compose down`. Two machines with the same tunnel token both take visitors.
2. Copy the folder to the new machine. Include `data`, `photos`, `terrain`, `secrets` and `.env`. Git tracks none of them. The `tiles` folder can stay behind. The app gets the tiles again.
3. Set `BACKUP_PATH` in `.env` to a folder on the new machine. Send that folder off the machine with a sync tool.
4. Start the app on the new machine: `docker compose up -d --build`.

Cloudflare needs no change. The token says which tunnel it is, and the tunnel still sends visitors to `http://web:8200`.

## Take workouts from Apple Health

The import is at `/ingest/apple-health`. It is off until `INGEST_TOKEN` has a value.

1. Make a token of 24 characters or more. This PowerShell line makes one and puts it on the clipboard:

   ```
   $b = New-Object byte[] 32; [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($b); [Convert]::ToBase64String($b) -replace '[+/=]', '' | Set-Clipboard
   ```

2. Put the token in `.env` as `INGEST_TOKEN`. Start the app again: `docker compose up -d`.
3. In the Strava app, open Settings, then Manage Apps and Devices, then Health. Turn on Send to Health.
4. On the phone, install Health Auto Export. Make an automation:
   - Destination: REST API. Format: JSON.
   - URL: `https://ruck.example.com/ingest/apple-health`.
   - HTTP header: the key is `Authorization`. The value is `Bearer`, a space, then the token.
   - Data type: Workouts. Turn on Include Route Data. Turn off Include Workout Metrics.
   - Export version: Version 2.
   - Sync frequency: 1 hour.
5. Record a Hike in Strava, then tap Run Now. The desk lists each workout that came in, under "From Apple Health".

Run Now sends the workouts of yesterday and today. Use Manual Upload in Health Auto Export for older dates.

What the import does with a workout:

- A workout is a ruck when its name has a word from `RUCK_WORKOUT_TYPES`. The default is `hiking`.
- The import skips other workouts. The desk lists them with the reason.
- The same workout twice makes one ruck. The phone sends the last two days on each run.
- A new ruck gets the pack weight from `DEFAULT_PACK_LB`.
- The import does not change a ruck after it makes it. An edit at the desk stays.
- A deleted ruck does not come back.

The answer to each import is JSON: how many workouts came in, and how many are new rucks.

## Pull a past year from Strava

New rucks come from Apple Health. This script is for the years before that.

1. Make an API application at `strava.com/settings/api`. Authorize it with the scope `activity:read_all`. Keep the refresh token.
2. Put `STRAVA_CLIENT_ID`, `STRAVA_CLIENT_SECRET` and `STRAVA_REFRESH_TOKEN` in `.env`. Start the app again.
3. Count the hikes first. This saves nothing:

   ```
   docker exec ruck-tracker python -m app.strava 2025 --dry-run
   ```

4. Pull the year:

   ```
   docker exec ruck-tracker python -m app.strava 2025
   ```

The pull saves each hike the same way the import does:

- It keeps the start, the miles, the time and the route. It keeps no title, no description and no heart rate.
- It works out the climb from the terrain files.
- It sets the pack weight to `DEFAULT_PACK_LB`.
- The route stays private until the ruck is marked to share.

Good to know:

- Strava allows 100 requests each 15 minutes and 1,000 each day. Each route is one request. The pull waits when it must. A year of 300 hikes takes about an hour.
- A second pull adds only what is new. A pull that stops keeps what it saved.
- The pull prints counts only.
- The time of a ruck is the elapsed time of Strava. `--time moving` uses the moving time.
- `--compare` checks the pull against the import. It finds each ruck from Apple Health in Strava and counts the numbers that agree. It saves nothing.
- Strava can give a new refresh token. The pull keeps it in `data/refresh_token.txt`.
- Set `PAST_GOALS=2025=1500` to give the year its goal. The tally of that year then draws the even pace, and the Trailhead links to it.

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

The import has no sign-in page, because a program calls it. It checks the token in the `Authorization` header instead. It checks the token before it reads the body.

## The climb

Strava sends no climb to Apple Health. The route it sends has positions only, with no altitude. The import reads the height of the ground under each point of the route from terrain files. Then it adds up the rises.

- A rise counts when it is 3 metres or more.
- A dip under 3 metres does not end a rise.
- A workout that brings its own climb keeps it.
- The number is an estimate. Expect it near the Strava number, not equal to it.
- A climb typed at the desk stays.

A terrain file covers one degree of latitude by one degree of longitude. Its name is the south-west corner of that square. `N39W085` and `N38W085` cover Northern Kentucky and Cincinnati. Get them with:

```
python tools/get_terrain.py N39W085 N38W085
```

The files go in `terrain/`. One file is 25 MB. Git does not track them. The app reads them from the disk. It does not use the network for the climb.

When a route needs a file that is not there, the ruck has no climb. The desk names the missing file. Get the file, then type the climb at the desk.

The files are the "skadi" tiles of the Terrain Tiles set on the AWS Open Data registry. United States 3DEP (formerly NED) and global GMTED2010 and SRTM terrain data courtesy of the U.S. Geological Survey.

## The map of a route

Each ruck from the import has a route. The route is private. To show it, open the ruck at the desk, tick **Show this map on the page of the ruck**, and save. Clear the box to take the map off the page.

The server draws the map as SVG: the line of the route over a picture of the real map. The page uses no script. The page holds no latitude and no longitude, because the drawing has its own numbers.

The map shows the whole route, from the start to the end. A reader who knows the area can see where the ruck starts. A route under 150 metres is too short for a map.

### The real map

The picture under the route comes from map tiles. A tile is a square picture of the map, 256 pixels wide. The app gets the tiles under a route from a tile server, joins them, and cuts out the piece that the map shows.

- Docker Compose sets `MAP_TILE_URL` to `osm`. That is the tile server of OpenStreetMap.
- The app gets the tiles when a person first sees the map: on the page of the ruck, or on a line of a list. The first view takes a second or two.
- The app keeps each tile and each picture in `tiles/`. It asks the server for a tile one time. Git does not track the folder.
- The address of a picture has a long random name, like the address of a photo.
- The picture takes a little of the paper colour of the site.
- The page shows the credit under the map: © OpenStreetMap contributors.

The tile server of OpenStreetMap is free and has rules: https://operations.osmfoundation.org/policies/tiles/. The app follows them. It names itself in each request, it keeps what it gets, and it gets no tile ahead of time. Do not add a step that gets tiles for maps that nobody looks at.

To use a different tile server, set `MAP_TILE_URL` to its https address with `{z}`, `{x}` and `{y}`. Set `MAP_CREDIT` to the credit that the server asks for.

With no tile server, the line lies on the contour lines of the ground. The contour lines come from the terrain files. The map also uses them when the tile server is out of reach. It tries the server again after 5 minutes.

### The small map in a list

A line of the Trailhead or of the log shows a small map of its route, when the desk shared the route. Then come the first photos of the ruck. See [Photos](#photos).

- The small map shows the same ground as the map. Its line has fewer points.
- A line has room for four pictures. A wide map takes the room of two.
- The small map lies on a small copy of the picture of the real map.
- The browser asks for that picture when its line comes near the screen. The app makes the picture at the first ask.
- The app makes one picture at a time. It refuses a picture when 30 wait. A program that asks for each picture of a long list gets few.
- Until the picture is there, the small map is the line alone. The app gives the browser one clear pixel.
- A picture that is not ready in 30 seconds shows on the next visit.

### Hide the start and the end

Set `HIDE_ROUTE_ENDS=1` to leave the ground near each start and each end off each map.

A route starts and ends at a place. Each place has a circle. With the setting on, no map draws a point inside a circle.

- The radius of a circle is 800 metres. That is about half a mile.
- The centre of a circle is not the place. It is 160 to 400 metres away, in a random direction.
- A circle never moves. Each later route from the same place gets the same cut.
- Each circle cuts each route, also a route that only passes through.
- A route gets no map when no circle hides its start or its end.
- The frame fits the visible part alone.

The import makes the circles in each case. At start-up, `python -m app.places` makes them for each saved route. So the circles are ready when the setting goes on.

The setting does not hide a place fully. The page shows the miles of the ruck. The miles less the length of the line give the length of the hidden part. With many shared routes from one place, a reader can work out the area around that place.

## Photos

Add photos on the form of a ruck at the desk. The form takes up to 20 photos at a time. It reads JPEG, HEIC, PNG and WebP pictures.

The app does not keep the file from the phone. It reads the picture and writes two new JPEG files:

- A large file, 2000 pixels on its long side.
- A small file, 720 pixels on its long side.

The new files hold the picture and its colour profile. They do not hold the place, the time or the camera details that a phone adds. The app turns a sideways picture upright first.

The files go in `photos/`. Each photo gets a random name, so nobody can guess its address.

The page of a ruck shows the photos as square prints. A click opens the whole picture. One photo alone shows whole.

Change a caption or remove a photo on the same form. The Save button saves the ruck, the captions and the removals together.

The app removes the hidden details. It does not judge what the picture shows. A photo of the front door still shows the front door.

## Copies of the database

The app copies the database after each change to a ruck: a new ruck from the import, and each save or delete at the desk.

- A copy is a whole SQLite file, named for the day: `ruck-2027-01-01.db`.
- A later copy on the same day replaces the first. A day with no change has no copy.
- The app keeps the copies of the newest 30 days.
- The app keeps the first copy of each month for always.
- The app checks each copy before it replaces the last one.
- The desk shows the day of the newest copy. It says so when a copy failed.

The app copies the photos at the same time, to `photos/` in the same folder.

- The app copies each new photo once. A photo file never changes.
- A photo that is missing from the site stays in the copies. An empty photo folder costs no copy.
- A photo that the desk removed moves to `photos-removed/`. It stays there for 30 days.

The app copies the map pictures at the same time, to `maps/` in the same folder.

- The app copies each new map picture once. A map picture never changes.
- The copies leave out the tiles. The app gets a tile again when a new map needs it.

The copies go in `backups/`. Keep them on a different disk from the database. Set `BACKUP_PATH` in `.env` to a folder on that disk, then start the app again:

```
docker compose up -d
```

Copy the database, the photos and the map pictures by hand:

```
docker exec ruck-tracker python -m app.backup
```

Give the copy of the database a name to keep it for always:

```
docker exec ruck-tracker python -m app.backup before-0003
```

Bring a copy back:

1. Stop the app: `docker compose stop web`.
2. Put the copy in `data/` with the name `ruck.db`.
3. Put the files from `photos/` of the copies in `photos/` of the project.
4. Put what is in `maps/` of the copies in `tiles/` of the project.
5. Start the app: `docker compose up -d`.

## What stays private

The pages show the date of a ruck and not its start time.

The import keeps the GPS route of a ruck in the database. A route is private until the desk shares it. A shared route is a map on the page of its ruck. The map shows the whole route, from the start to the end. A setting can leave the ground near each start and each end off each map. See [The map of a route](#the-map-of-a-route). Deleting a ruck deletes its route.

The app sends a route to no service. The climb comes from terrain files on the disk. For the real map, the app asks the tile server for the tiles under a route. The tile server sees which tiles and the internet address of this machine. It does not see the route.

The app does not store heart rate. The import ignores each value it does not need.

The app removes the place and the time from each photo before it saves the photo. A removed photo is gone from its address at once.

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
| `INSTAGRAM_HANDLE` | empty | The Instagram page of the rucks: the handle, or the address of the page. The footer links to it. Empty means no link. Docker Compose sets it to `amidnighthike`. |
| `INSTAGRAM_NAME` | `a midnight hike` | The words of the link. |
| `EDIT_AUTH` | `access` | How the desk checks the visitor. See [Who can edit](#who-can-edit). |
| `ACCESS_TEAM_DOMAIN` | empty | The Cloudflare Access team, like `myteam.cloudflareaccess.com`. |
| `ACCESS_AUD` | empty | The AUD tag of the Access application that guards `/admin`. |
| `ACCESS_EMAILS` | empty | The emails that may edit, with a comma between them. |
| `INGEST_TOKEN` | empty | The token the phone sends with each import. At least 24 characters. |
| `RUCK_WORKOUT_TYPES` | `hiking` | A workout is a ruck when its name has one of these words. Put a comma between them. |
| `DEFAULT_PACK_LB` | `45` | The pack weight of a ruck from the import, in pounds. `0` leaves it empty. |
| `TERRAIN_DIR` | `terrain` | The folder with the terrain files for the climb. |
| `HIDE_ROUTE_ENDS` | empty | Set it to `1` to leave the ground near each start and each end of a route off its map. |
| `MAP_TILE_URL` | empty | The tile server for the real map under a route: `osm`, or an https address with `{z}`, `{x}` and `{y}`. Docker Compose sets it to `osm`. Empty means contour lines. |
| `MAP_CREDIT` | `© OpenStreetMap contributors` | Who made the map tiles. The page shows it under each real map. |
| `TILE_DIR` | `tiles` | The folder for the map tiles and the map pictures. |
| `PHOTO_DIR` | `photos` | The folder for the photos. Docker Compose sets it. |
| `BACKUP_DIR` | `backups` | The folder for the copies of the database and of the photos. Docker Compose sets it. |
| `BACKUP_PATH` | `./backups` | Docker Compose only: the folder on the PC that holds the copies. |
| `STRAVA_CLIENT_ID` | empty | The id of a Strava API application. Only the pull of a past year uses it. |
| `STRAVA_CLIENT_SECRET` | empty | The secret of that application. |
| `STRAVA_REFRESH_TOKEN` | empty | The refresh token of that application, with the scope `activity:read_all`. |
| `PAST_GOALS` | empty | The goal of each past year, as `2025=1500`. Put a comma between two years. |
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
  forms.py       Reads and checks the forms of the desk: a ruck, and an item of gear.
  ingest.py      The import: takes workouts from the phone and saves the rucks.
  health.py      Reads the JSON that the Health Auto Export app sends.
  terrain.py     The height of the ground, and the climb of a route over it.
  places.py      Hidden places: the circles that no map draws inside.
  sketch.py      The map of a route: its line and the contour lines of the ground. Also the small map for a list.
  peek.py        The small pictures on a line of a list: the map of the route, then the first photos.
  tiles.py       The real map under a route: gets map tiles and joins them into one picture.
  photos.py      Photos: read a picture, remove its hidden details, write the two files.
  backup.py      Copies of the database and of the photos.
  config.py      Settings from the environment.
  goal.py        The maths for the yearly goal. No database, no clock.
  trail.py       Positions for the trail drawing on the Trailhead page.
  strava.py      Pulls the rucks of a past year from the Strava API.
  tally.py       Numbers and positions for the charts on the tally page.
  rucks.py       Questions the pages ask about rucks.
  gear.py        Questions the pages ask about gear, and the miles on each pair of shoes.
  models.py      Database tables.
  db.py          Database setup.
  units.py       Metres, miles, feet and durations.
  formatting.py  How numbers, dates and text look on the pages.
  demo.py        Made-up rucks, routes, pictures and gear for the demo.
  templates/     The pages.
  static/        The stylesheet and images.
migrations/      Database changes, in order.
tools/           Scripts that make the drawings and get the terrain files.
terrain/         The terrain files for the climb. Not in git.
photos/          The photos of the rucks. Not in git.
backups/         The copies of the database and of the photos. Not in git.
secrets/         The tunnel token. Not in git.
tests/           The tests.
```

## Change the database

Change the table in `app/models.py`. Then make a migration:

```
uv run alembic revision --autogenerate -m "Describe the change"
```

Read the new file in `migrations/versions/` before you use it. A test checks that the migrations and the models agree.

Do not let a migration rebuild the `rucks` table. Alembic's batch mode drops the old table, and SQLite then deletes the photos and the route of each ruck. A plain `op.add_column` is safe.

Copy the database before the app starts with a new migration:

```
docker exec ruck-tracker python -m app.backup before-0003
```

## The tally

The tally page draws one year. It opens on the goal year. `/tally?year=2026` shows another year.

- **Miles against the pace.** The total at the end of each day, as a line. The dashed line is an even pace to the goal.
- **Week by week.** One bar for each week. The dashed line is the miles a week that hold an even pace. A week starts on Sunday. The first and last weeks of a year can be short.
- **Days out.** One square for each day, in twelve small months. A darker square is a longer day: under 3 miles, 3 to 6, 6 to 9, 9 or more. A square links to the longest ruck of its day.
- **Records.** The longest ruck, the biggest week, the longest streak of days, and the climb of each ruck added up.

Only the goal year has a pace line. A year with no ruck has no charts.

The server draws each chart as SVG. The page runs no JavaScript.

- A position across is a percentage of the width, so one drawing fits a phone and a desktop. The text keeps its size.
- Hold the pointer on a week or a day to read its numbers.
- "The numbers" under each chart has the same numbers as a table.
- `app/tally.py` holds the maths. It has no database and no clock.

The four greens are one hue, from light to dark. They pass the checks for a reader who does not see red and green apart. Change them in the `--tally-` lines of `app/static/css/site.css`.

## The gear

The gear page lists the shoes, the pack and the rest of the kit. Add and change gear at `/admin/gear`.

- **Shoes.** Each ruck can have one pair. The miles on a pair are the miles before the log, plus the miles of its rucks.
- **The pair worn now.** One pair has this mark. A new ruck gets that pair: from the import, and on the add-a-ruck form. Change the pair of one ruck on its form.
- **Good for.** Give a pair the miles it is good for, and the page shows a meter and the miles left.
- **A new pair, after the fact.** Tick "Put this pair on each ruck that has no pair" on the gear form. The app marks each ruck from the first day of the pair to its last day.
- **Retire a pair.** Give it a last day. It keeps its miles and moves to the bottom of the page.
- **Delete an item.** The rucks stay. A ruck with that pair has no pair after it.
- **The pack.** Three numbers from the pack weight of each ruck: the weight now, the heaviest, and the ton-miles. One ton-mile is 2,000 pounds carried for one mile.
- **Other items.** A pack or another item has a name, a note and a weight. The weight is for the reader. The app does not add the weights up.

`app/gear.py` holds the questions and the maths.

## How the pace works

An even pace is the goal divided by the days in the year. For 1,500 miles in 2027 that is 4.11 miles a day.

The pace marker shows where an even pace stands when the day starts. A morning with no ruck yet is not behind. The ruck of the day puts you ahead.

## The plan

- [x] The goal and the Trailhead page
- [x] Add a ruck by hand: date, miles, pack weight, log entry
- [x] The log and a page for each ruck
- [x] Take workouts from Apple Health
- [x] The climb from terrain files
- [x] Copies of the database
- [x] Photos on a ruck page
- [x] Routes: private until a ruck is marked to share
- [x] Gear: miles on each pair of shoes, pack weight
- [x] Charts: the tally page
- [x] A link to the Instagram page
- [x] Sign-in for the edit pages, with Cloudflare Access
- [x] The tunnel and the public address
- [x] Pull a past year from Strava
- [ ] Move the app to the Synology NAS

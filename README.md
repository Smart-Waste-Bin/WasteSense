# WasteSense

Smart Waste Bin is a low-cost IoT system that tells waste collectors which bins are full and plans the shortest route to empty only those bins. The repo is split into these parts:

## Folders

| Folder | What goes here |
| --- | --- |
| `Firmware/` | Code that runs on the bin's microcontroller: reading the sensors (e.g. fill level) and sending the data to the backend. |
| `Backend/` | The server and API. Receives data from the bins, stores it in the database and serves it to the web and mobile apps. |
| `Backend/Infra/mosquitto/` | MQTT broker config, ACL and the scripts that make dev passwords and certs. |
| `Frontend/` | The user-facing apps. |
| `Frontend/Web/` | Web dashboard for monitoring the bins. |
| `Frontend/Mobile/` | Mobile app for users and collectors. |
| `Docs/` | Shared docs. `Docs/contract.md` says how the bin, backend and apps talk to each other (MQTT topics, API, WebSocket). |

Each folder will get its own README with setup steps once code is added.

## Local setup

This starts the database (PostgreSQL + PostGIS), the MQTT broker and the backend with one command.
**Docker is required.** Without it you would have to install and configure PostgreSQL, PostGIS,
Mosquitto (with certs and passwords) and Python yourself. We don't support that.

Steps 1 to 6 are for the **first time only**. After that, see "Every day" below.

1. Install [Docker Desktop](https://www.docker.com/products/docker-desktop/) and [Git](https://git-scm.com/).
   On Windows, the commands below work in PowerShell, Git Bash or WSL.

2. Clone the repo:
   ```bash
   git clone https://github.com/Smart-Waste-Bin/WasteSense.git
   cd WasteSense
   ```

3. Get the settings file. Ask Joshua for the shared `.env` (sent privately) and put it in the
   repo root, next to `docker-compose.yml`. It is never committed and never posted in a group chat.
   The whole team uses the same `.env`, so everyone has the same passwords.
   The root `.env` is the only settings file. Docker and the backend both read it.

   Working alone, outside the team? Make your own and replace every `change-me` value:
   ```bash
   cp .env.example .env
   ```

4. Start everything:
   ```bash
   docker compose up
   ```
   The first start takes a while (images download and the backend image builds; about 15 minutes
   on a slow connection). Later starts take seconds.

   You don't make any certs or MQTT passwords yourself. A one-off `mqtt-setup` container runs first
   and then exits:

   | Made automatically by `docker compose up` | Comes from `.env` |
   | --- | --- |
   | Dev TLS certs in `Backend/Infra/mosquitto/certs/` (only if missing) | The MQTT passwords (`MQTT_PASSWORD`, `MQTT_SIM_PASSWORD`, `MQTT_TEST_DEVICE_PASSWORD`) |
   | The broker's password file `Backend/Infra/mosquitto/passwd`, rebuilt on every start | The database password and the JWT secret |

   Both made files are gitignored and dev only. If an MQTT password in `.env` changes, run
   `docker compose down` and then `docker compose up` so the broker picks it up.

   The scripts in `Backend/Infra/mosquitto/` (`make-dev-certs`, `make-passwords`) still work if you
   want to make these files by hand, but you don't need them.

5. Check it works (in a second terminal):
   - Open http://localhost:8000/api/health. It should show `{"status":"ok"}`.
   - Publish as a test device, with a password. This works (no output, no error):
     ```bash
     docker compose exec mqtt mosquitto_pub -h localhost -u BIN-001 -P <device-password> -t bins/BIN-001/readings -m 42
     ```
     Use `MQTT_TEST_DEVICE_PASSWORD` from `.env` in place of `<device-password>`.
   - Publish with no password. The broker refuses it (`Connection Refused: not authorised`):
     ```bash
     docker compose exec mqtt mosquitto_pub -h localhost -t bins/BIN-001/readings -m 42
     ```

6. Build the database tables and load the sample data (users, truck, Kumasi bins, depot, settings):
   ```bash
   docker compose exec backend alembic upgrade head
   docker compose exec backend python -m scripts.seed
   ```
   The seed user passwords are the `SEED_*_PASSWORD` values in `.env`. The bins and depot come
   from `Backend/scripts/data/bins.csv` and `depot.json`; the seed refuses to run while they still
   have `PLACEHOLDER` or `CHECK` coordinates. Running the seed again is safe: it updates the rows, it does
   not duplicate them.
   See `Docs/database/README.md` for what each table stores.

7. Run the tests:
   ```bash
   docker compose exec backend pytest
   ```

### Every day

```bash
git pull
docker compose up -d
```

Run these again only when needed:

| When | Run |
| --- | --- |
| Someone added a migration (new file in `Backend/alembic/versions/`) | `docker compose exec backend alembic upgrade head` |
| The seed data changed (`Backend/scripts/data/`) | `docker compose exec backend python -m scripts.seed` |
| `requirements.txt`, `requirements-dev.txt` or the `Dockerfile` changed | `docker compose up -d --build` |

### If something goes wrong

- **`password authentication failed for user "smartbin"`**: your database was made with an older
  `.env`. The database keeps its first password. Wipe your local data and start again:
  `docker compose down -v`, `docker compose up -d`, then steps 6 and 7.
- **The backend or broker won't start**: run `docker compose logs mqtt-setup mqtt backend`.
  The most common cause is a missing or misplaced `.env`.

### Changing the database

1. Change or add models in `Backend/app/models/` (new model files must be imported in
   `Backend/app/models/__init__.py`).
2. Make a migration:
   ```bash
   docker compose exec backend alembic revision --autogenerate -m "add xyz to bins"
   ```
3. **Always read and fix the generated file in `Backend/alembic/versions/` before committing.**
   Autogenerate misses or gets wrong: CHECK constraints, partial indexes, PostGIS columns,
   server defaults, and renames (it sees a drop + add, which loses data).
4. Apply it with `docker compose exec backend alembic upgrade head`, and check it can be undone:
   `alembic downgrade -1`, then `alembic upgrade head` again.
5. `docker compose exec backend alembic check` must say no new operations (CI runs it).

To stop: `docker compose down`. To also wipe the database: `docker compose down -v`.

## Hosted server

The team backend also runs on AWS at `http://3.9.30.110:8000`, and the web dashboard at
`http://3.9.30.110`, so the apps and the ESP32 bins can use it without Docker on your laptop.
It runs `main`, but it does not update by itself when `main` changes. After new code is merged,
update the backend and the web dashboard with:

```bash
ssh -i smartbin-key.pem ubuntu@3.9.30.110 "~/update.sh"
```

Only Joshua has `smartbin-key.pem`, so ask him to run it. How the server was set up and how to
point the web app or a bin at it: [`Docs/hosting.md`](Docs/hosting.md).

## CI

GitHub Actions runs `.github/workflows/ci.yml` on every push, on every pull request into `main`,
and when started by hand.

Only the checks for the folders that changed run. This is true everywhere, `main` included.
Checks for folders you didn't touch show as "skipped", and skipped counts as passing.
If you change `docker-compose.yml`, `.env.example` or anything in `.github/`, every check runs.

| Check | What it does | Runs when this changes |
| --- | --- | --- |
| `lint-python` | Runs `ruff check` and `ruff format --check` on the Python code. | `Backend/` |
| `typecheck-python` | Runs `mypy` with the config in `Backend/pyproject.toml`. | `Backend/` |
| `test` | Starts the database, broker and backend with Docker and runs `pytest` with coverage. | `Backend/` |
| `migrations` | Runs `alembic upgrade head` then `alembic check` against a fresh database. | `Backend/` |
| `docker-build` | Builds the backend Docker image. | `Backend/` |
| `firmware` | Compiles the firmware with `pio run` (no board needed). | `Firmware/` |
| `frontend (Web)` | Runs the web app's npm scripts. | `Frontend/Web/` |
| `frontend (Mobile)` | Runs the mobile app's npm scripts. | `Frontend/Mobile/` |

The last job, `ci-ok`, fails if any of the checks above failed. It is the only check
branch protection requires, so a failing check blocks the merge into `main`.

Frontend: CI runs the npm scripts lint, typecheck, test and build (Web only) if they exist in package.json.

To run everything (e.g. before a demo or at the end of a sprint): go to
Actions -> CI -> Run workflow, and set `run_all` to true.

# Hosted server (AWS)

The team backend and the web dashboard run on one AWS server, so the mobile app, the ESP32 bins
and anyone with a browser can use the same API, database and MQTT broker without running Docker
on their laptops.

| What | Value |
| --- | --- |
| Web dashboard | `http://3.9.30.110` |
| API | `http://3.9.30.110:8000` (health check: `http://3.9.30.110:8000/api/health`) |
| WebSocket | `ws://3.9.30.110:8000/ws` |
| MQTT broker | `3.9.30.110`, port `1883` (plain, password required) |
| Code on the server | `~/WasteSense`, a clone of `main` |

The server runs the same `docker-compose.yml` as our laptops: database, MQTT broker, backend and
the bin simulator. Anything created in the apps (bins, users, alerts) is saved on this server and
everyone sees it. The web dashboard is built from `main` and served by an nginx container
(`smartbin-web`) on port 80.

## What I did

The backend is several parts that run together: the API, a PostGIS database, an MQTT broker the
bins send data to, and a simulator for the virtual bins. They are already packaged with Docker
Compose. The bins talk to the broker over MQTT, not ordinary web traffic, so I needed a full
server with open ports, not a simple web hosting service.

1. Rented a virtual server on AWS (EC2): a small Ubuntu Linux machine in London that runs 24/7,
   paid for with the AWS free-plan credits.
2. Set up a spending alert, so AWS emails me if anything ever starts costing real money.
3. Gave it a fixed public IP address (an Elastic IP), `3.9.30.110`, so the apps and the ESP32
   bins always know where to find it.
4. Opened only the ports it needs in AWS's firewall (a security group): 80 for the web dashboard,
   8000 for the API, 1883 and 8883 for MQTT, and 22 for SSH from my own IP only. The database port stays closed.
5. Connected to the server with SSH using a private key file, and installed Docker on it.
6. Downloaded the code from GitHub (`main`) onto the server and made a separate `.env` with new,
   strong passwords for the database, the MQTT broker and the login tokens.
7. Started everything with `docker compose up`, the same setup we use on our laptops.
8. Built the web dashboard on the server with its API address set to `http://3.9.30.110:8000`,
   and served it with nginx on port 80, so anyone can open it at `http://3.9.30.110` without
   running `npm run dev`.
9. Set the server to update itself: every 2 minutes it checks GitHub, and when `main` changes it
   pulls the new code and updates both the backend and the web dashboard.

## Setup details

1. **EC2 instance (the server).** Ubuntu Server 24.04 LTS, type `t3.small` (2 vCPU, 2 GB RAM),
   30 GB gp3 disk, region Europe (London) `eu-west-2`. `t3.micro` (1 GB RAM) is too small for the
   database, backend and simulator together.
2. **Zero-spend budget.** AWS Budgets sends an email as soon as anything costs real money.
3. **Elastic IP.** A fixed public address (`3.9.30.110`) so it stays the same after a restart.
4. **Security group `smartbin-sg` (the firewall).** Inbound rules:

   | Port | Used by | Open to |
   | --- | --- | --- |
   | 22 | SSH, to manage the server | Joshua's IP only |
   | 80 | Web dashboard | everyone |
   | 8000 | API and WebSocket | everyone |
   | 1883 | MQTT (plain) | everyone |
   | 8883 | MQTT over TLS | everyone |

   Port 5432 (the database) is not open, so the database can't be reached from outside.
5. **Key pair `smartbin-key`.** The private key `smartbin-key.pem` is the only way to log in with
   SSH. Joshua keeps it. It is never committed or shared in a group chat.
6. **On the server:** Docker installed, 2 GB of swap added (the instance has only 2 GB of RAM),
   the repo cloned from `main`, and `docker compose up -d --build` run.
7. **Server `.env`.** Made from `.env.example`, with new random values for the database, MQTT and
   JWT secrets. The seed user passwords are the same as in the team `.env`, so the test accounts
   log in the same way on laptops and on the server. Ask Joshua for the device password the ESP32
   bins use. `CORS_ORIGINS` includes `http://3.9.30.110` so the hosted dashboard can call the API.
8. **Web dashboard.** Built with a throwaway `node:22-alpine` container into
   `Frontend/Web/dist`, with `VITE_API_URL=http://3.9.30.110:8000`. The nginx container
   `smartbin-web` (`--restart unless-stopped`) serves that folder on port 80. Its config,
   `~/nginx-web.conf`, sends every unknown path to `index.html`, so links like `/bins` work
   after a page refresh.
9. **Starts by itself after a reboot.** `~/WasteSense/docker-compose.override.yml` (on the server
   only, not in the repo) sets `restart: unless-stopped` on db, mqtt, backend and simulator.
   Docker reads it automatically, so after a Stop/Start or Reboot in AWS everything comes back
   within about a minute. Laptops are not affected.

## Using it

### Web dashboard

Open `http://3.9.30.110`. Chrome may show a "Not secure" warning first because the site has no
HTTPS yet; choose to continue to the site.

To run your own copy with `npm run dev` against the hosted backend, create
`Frontend/Web/.env.local` (gitignored) with:

```text
VITE_API_URL=http://3.9.30.110:8000
```

Then restart `npm run dev`. Without this file the web app uses the backend on your own laptop.
The server already allows requests from `http://localhost:5173`, so nothing else is needed.

### ESP32 bins

Connect to `3.9.30.110` on port `1883`, with the bin ID as the username (for example `BIN-001`)
and the device password. Use port `1883`, not `8883`, for now (see the limits below).

## Updating the server

The server updates itself. Every 2 minutes it checks GitHub, and when `main` has a new commit it
runs `~/update.sh`: pull `main`, rebuild and restart the backend (`docker compose up -d --build`),
then rebuild the web dashboard. A merge to `main` is live a few minutes later. Migrations run
automatically when the backend starts, and the database data is kept.

- The check is a cron job (`crontab -l` on the server) that runs `~/auto-update.sh`. A lock stops
  two updates running at once.
- Each update is logged in `~/update.log` on the server. If a change doesn't show up, look there:
  `ssh -i smartbin-key.pem ubuntu@3.9.30.110 "tail -30 ~/update.log"`.
- To update right away without waiting: `ssh -i smartbin-key.pem ubuntu@3.9.30.110 "~/update.sh"`.

## Cost

About $24 a month if it runs 24/7 (server about $17, Elastic IP $3.65, disk about $2.50; the first
100 GB of traffic a month is free). This is paid from the AWS free-plan credits. The free plan
ends when the credits run out or after 6 months, whichever is first. The remaining credits and
end date are in Billing and Cost Management -> Credits.

## Current limits

- **Plain HTTP only.** There is no HTTPS yet, so browsers show the dashboard as "Not secure",
  passwords travel unencrypted, and `COOKIE_SECURE` stays `false` on the server.
- **MQTT TLS (8883) does not work for the bins yet.** The broker's certificate is the dev one and
  is only valid for `localhost` and `mqtt`, not for `3.9.30.110`.
- **SSH is open to one IP.** If Joshua's IP changes, the new IP has to be added to the SSH rule in
  `smartbin-sg` before he can log in.

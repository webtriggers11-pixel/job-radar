# Job Assistant

Finds and scores jobs every night, sends the best 5 to Telegram each morning and tracks what you do with them. Specs are in `Docs/`.

## Daily schedule (Asia/Kolkata)

| Time | What happens |
|---|---|
| 02:00 | Collect jobs, remove duplicates, filter, score, expire old jobs |
| 08:30 | Up to 5 jobs in Telegram, or one "no jobs" message |
| 21:00 | One reminder, only if today's jobs have no action |
| Sunday 11:00 | Your saved jobs |

The times are in `backend/private/profile.yaml` under `schedule`. `/pause` stops all of it, and `/resume` starts it again. If the server was off at 02:00, the run starts as soon as the worker starts, and any message due today follows. Problems with a run are reported in Telegram.

## Server setup

You need a Linux server with Docker and the Compose plugin, and outbound internet. The database is the existing PostgreSQL 17 container (SSL), so Compose runs only the app.

| Host port | Use |
|---|---|
| 9001 | API (`/health`, `/api`), bound to 127.0.0.1 |
| 9002 | Dashboard (Next.js), bound to 127.0.0.1 |
| 9443 | Caddy, HTTPS on the server IP, only with `--profile https` |

Compose uses the project name `jobradar-app`, so its containers are `jobradar-app-api-1`, `jobradar-app-worker-1` and `jobradar-app-frontend-1`.

1. **Install Docker** (Ubuntu or Debian):

   ```bash
   curl -fsSL https://get.docker.com | sh
   sudo usermod -aG docker $USER   # log out and back in
   ```

2. **Get the code:**

   ```bash
   git clone <your repository URL> job-radar
   cd job-radar
   ```

3. **Create `.env`** in the repository root and make it readable only by you:

   ```text
   DATABASE_URL=postgresql+psycopg://jobradar:PASSWORD@host.docker.internal:5435/jobradar?sslmode=require
   ALERTS_GMAIL_ADDRESS=
   ALERTS_GMAIL_APP_PASSWORD=
   TELEGRAM_BOT_TOKEN=
   TELEGRAM_CHAT_ID=
   GROQ_API_KEY=
   GROQ_MODEL=openai/gpt-oss-20b
   GEMINI_API_KEY=
   GEMINI_MODEL=gemini-flash-latest
   ADZUNA_APP_ID=
   ADZUNA_APP_KEY=
   TZ=Asia/Kolkata
   DASHBOARD_PASSWORD_HASH=
   SESSION_SECRET=
   COOKIE_SECURE=true
   DASHBOARD_ADDRESS=140.238.167.251:9443
   DASHBOARD_IP=140.238.167.251
   DASHBOARD_HTTPS_PORT=9443
   ```

   ```bash
   chmod 600 .env
   ```

   On the server the database is the `job-radar-postgres` container on host port 5435; `host.docker.internal` reaches it from inside the app containers. Leave out `PG_BIN_DIR`; it is not used.

   Set the dashboard password on the laptop. It asks for the password and writes the hash and session secret into `.env`:

   ```bash
   cd backend && venv/Scripts/python -m scripts.hash_password --write ../.env
   ```

   Then copy that `.env` to the server.

4. **Copy your private profile** from the laptop. It is git-ignored, so `git clone` does not bring it:

   ```bash
   mkdir -p backend/private
   # on the laptop:
   scp backend/private/profile.yaml SERVER:job-radar/backend/private/
   ```

5. **Build and set up the database:**

   ```bash
   docker compose build
   docker compose run --rm api python migrate.py status
   docker compose run --rm api python migrate.py apply
   docker compose run --rm api pytest -q        # optional; uses a throwaway test schema
   ```

6. **Stop any other copy of the bot.** Telegram allows only one reader per bot, so stop the worker on the laptop first.

7. **Start it:**

   ```bash
   docker compose up -d
   docker compose logs -f worker      # wait for "Telegram bot polling"
   ```

   Then send `/status` to the bot, and check the API on the server with `curl http://127.0.0.1:9001/health`.

8. **HTTPS for the dashboard on the server IP** (no domain needed). Open TCP port 9443 in the Oracle Cloud Security List (ingress, source 0.0.0.0/0) and in the server firewall:

   ```bash
   sudo iptables -I INPUT 6 -p tcp -m state --state NEW --dport 9443 -j ACCEPT
   sudo netfilter-persistent save
   docker compose --profile https up -d
   ```

   Open `https://140.238.167.251:9443`. Caddy makes its own certificate for the IP, so the browser warns once ("Not secure" or "Your connection is not private"): choose Advanced, then Proceed. The connection is still encrypted. Then log in.

   Instead of Caddy you can use an SSH tunnel: `ssh -L 9002:127.0.0.1:9002 SERVER`, open `http://127.0.0.1:9002`, and set `COOKIE_SECURE=false`, because the tunnel is plain http.

Task 1.6 is done when it runs for 3 days with no manual help. Check `/status` each day; it shows the last run and its error count.

## Updating

```bash
git pull
docker compose build
docker compose run --rm api python migrate.py apply
docker compose --profile https up -d
```

## Commands by hand

```bash
docker compose run --rm api python -m app.collect          # collect once
docker compose run --rm api python -m app.score --dry-run  # show filter reasons
docker compose run --rm api python -m app.score            # score waiting jobs
docker compose run --rm api python -m app.score --recompute  # after changing locations or the Rough cap
```

## Troubleshooting

| Problem | Check |
|---|---|
| Dashboard login loops back to the login page | The cookie is HTTPS-only. Use `https://140.238.167.251:9443`, or set `COOKIE_SECURE=false` for a tunnel. |
| `https://...:9443` does not open | `docker compose --profile https ps`, `docker compose logs caddy`, and check port 9443 in the Oracle Security List and iptables. |
| Dashboard says login is not set up | `DASHBOARD_PASSWORD_HASH` and `SESSION_SECRET` are missing from `.env`. Restart `api` after adding them. |
| Too many failed logins | Wait 15 minutes, or restart `api`. |
| Bot does not answer | `docker compose logs worker`. Only one bot copy may run, and only `TELEGRAM_CHAT_ID` gets answers. |
| "Gmail login failed" | 2-Step Verification is on and the app password is current |
| "all AI providers rate limited" | The Groq free plan allows about 100 calls a day. The rest are scored next night. A working Gemini key adds a backup. |

Never commit `.env` or `backend/private/`.

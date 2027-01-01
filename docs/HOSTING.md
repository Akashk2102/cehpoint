# Hosting the service

The service runs as one container next to a PostgreSQL database with pgvector 0.8 or newer. The
hosting platform provides HTTPS.

## On Render

[render.yaml](../render.yaml) describes the web service and its database. Both use Render's free plan.

1. Put this project in a GitHub or GitLab repository of your own. Do not add `.env`: git ignores it.
2. In the [Render dashboard](https://dashboard.render.com), choose **New**, then **Blueprint**, and select
   the repository.
3. Check what will be created and choose **Apply**. Render makes the secrets by itself.
4. When the service is live, open its **Environment** page and copy `ADMIN_PASSWORD`.
5. Open the `https://….onrender.com` address and sign in as `admin` with that password.

The first start creates the tables and then loads the 20 sample people in the background, so the number
of people grows while you watch. With the free plan's limits this took under a minute on our computer.

**What the free plan means**

- The service goes to sleep after 15 minutes without visitors. The next visit takes about a minute.
- The jobs run whenever the service wakes up, and then on schedule while it is awake.
- The free database is deleted some time after 30 days unless you upgrade it. Render keeps no backups of it.
- There is no terminal. Create agent keys in the console. To reset the sample data, run the reset
  command on your own computer against a database you can reach.

To deploy a newer version, push it and choose **Manual Deploy**. To remove everything, delete the
service and the database in the dashboard.

**To use the sample agent or your own agents with the hosted service,** create a key in the console and use
the public address:

```python
MemoryClient("https://your-service.onrender.com", api_key="amk_...")
```

## On another platform

Build the `Dockerfile` and set these variables. This has been tested with the setup described below, but
not on platforms other than the ones named here.

| Variable | Value |
| --- | --- |
| `DATABASE_URL` | `postgres://user:password@host:port/name`. `postgresql://` works too. Add `?sslmode=require` if the database needs it. It replaces the `POSTGRES_` variables. |
| `PORT` | Usually set by the platform. Otherwise 8000. |
| `ADMIN_USERNAME`, `ADMIN_PASSWORD` | Your sign-in. The password needs at least 12 characters. |
| `SESSION_SECRET`, `FINGERPRINT_KEY` | Two different random values of at least 32 characters. |
| `SINGLE_SERVICE` | `true`: also create the tables and run the scheduled jobs in this container. |
| `LOAD_SAMPLE_DATA` | `true`: load the sample people once. Leave it out for real use. |
| `TRUSTED_PROXIES` | How many proxies are in front, usually `1`. |

- **Use a direct database connection,** not a pooled one. The jobs rely on a lock that a pool in
  transaction mode does not keep.
- **`TRUSTED_PROXIES` must not be too high.** It tells the service which address in `X-Forwarded-For` to
  believe. If it is too high, visitors can pretend to have another address and get around the sign-in
  limit. If it is too low, visitors share one limit, which is safe.
- **Run one copy only.** Rate limits are counted in the memory of each copy.
- **On a page that embeds the service,** such as the preview on Hugging Face, signing in does not work.
  Open the service at its own address.
- `sslmode=require` encrypts the database connection but does not check the server's certificate.

## On your own server

Run Docker Compose as in the README, set `TRUSTED_PROXIES=1` in `.env`, and put a web server with HTTPS in
front. With [Caddy](https://caddyserver.com) the whole configuration is:

```
memory.example.com {
    reverse_proxy 127.0.0.1:8000
}
```

## What was tested

Before release, the container was started with `DATABASE_URL`, `PORT` and the settings in `render.yaml`,
limited to the free plan's 512 MB of memory and 0.1 processor, behind Caddy with HTTPS. Sign-in, agent
keys, recall, the sample agent and erasure were checked through the HTTPS address. This was done on a
local computer. It is not proof that a particular platform works.

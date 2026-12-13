# RMSC Rockies companion snapshot worker

This is a standalone Railway container, not a replacement for the webcam app.
It captures one JPEG every 10 minutes from each of three public Angelcam players:
Coldfear Backcountry Cam, Cooke City Exxon Cam 1 and Cam 2.
It reopens the existing public player to obtain a fresh expiring stream address,
then extracts a frame with ffmpeg. It does not bypass accounts, DRM or sharing restrictions.
If a camera owner disables public access, capture fails safely.

## Deploy on Railway

1. Extract this ZIP. Create a separate GitHub repository, then upload all files
   **inside** `rockies-capture-worker` to its root. Include `.dockerignore`.
   Do not upload this into your webcam site's source repository.
2. In Railway, create a new project/service from that GitHub repository.
   Railway detects the root `Dockerfile`. Keep its default start command.
3. Set these service variables:
   - `CAPTURE_INTERVAL_SECONDS`: `600`
   - `MAX_SNAPSHOT_AGE_SECONDS`: `1200`
   - `DATA_DIR`: `/data`
   Railway supplies `PORT`; the worker listens on it.
4. Keep **one replica**, running continuously. Do not configure a Railway cron job
   or sleeping/serverless mode: this container must serve the latest JPEG between captures.
5. Optional: attach a Railway volume mounted at `/data` to preserve the latest
   three JPEGs across redeploys. This worker does not store 90 days of pictures.
   Without a volume, it recaptures on startup.
6. Review and deploy the service. Generate a public domain in the service's
   networking settings. HTTPS is provided by Railway.
7. Open `/health` on that domain: it should return `{"status":"ready"}`.
   Open `/status`: each camera should have `"fresh":true` after successful capture.
   Deployment health only checks that the HTTP service is up; it does NOT prove
   every camera is working, and Railway does not continuously monitor that healthcheck.
8. Open these three pictures on your actual domain:
   `/coldfear.jpg`, `/cooke-city-1.jpg`, `/cooke-city-2.jpg`.
   A camera with no successful capture, or one older than 20 minutes, returns 503
   instead of silently archiving the same stale picture forever.

## Connect to The Rockies AFTER deployment

Send the actual Railway HTTPS domain to your Lovable webcam project.
Add `archiveSrc` for the corresponding camera, using that domain plus the JPEG
path above. Keep the existing `src`, `type`, and name unchanged. This preserves
live playback and favorite identities. No camera entries are changed by this package.

The existing app capture job then fetches these public pictures every 10 minutes
and retains frames with your existing 24h/3d/7d/30d/90d strategy. No Cloud database
password or service key belongs in this worker. Initial history starts after
publishing the archiveSrc changes and a successful scheduled capture.

The worker and app schedules are independent: occasional repeated frames can occur
near capture boundaries. Check actual frame freshness, not merely HTTP success.
This worker cannot detect a frozen upstream scene if Angelcam still streams it.

## Security and operation

Only the three configured public webcam pictures and non-sensitive freshness
status are exposed. No public upload, remote capture, or URL proxy endpoint exists.
Source URLs and short-lived stream tokens are not included in responses or logs.
`cameras.json` contains the existing public embed URLs; no private API credentials.
Use only cameras whose public sharing and reuse terms allow this usage.

Logs report only camera ID and `captured`/`failed`. For persistent failures, check
whether the original public player still works. Public embed tokens and provider
markup can change; update the config/resolver if necessary. This first version
supports Angelcam only; YouTube and other providers are not included.

Railway billing is separate from Lovable and depends on the current plan and actual
CPU, RAM, network and optional volume usage. This package does not guarantee a
$3–$5 total monthly bill. Check Railway's current pricing and set billing controls
before leaving it running: https://railway.com/pricing

## Local checks

Requires Python 3.12 and ffmpeg (Python 3.11+ should also work).

```sh
python -m unittest -v test_worker.py
DATA_DIR=./frames python worker.py --once
DATA_DIR=./frames PORT=8099 python worker.py
```

Docker, if installed:

```sh
docker build -t rockies-capture .
docker run --rm -p 8099:8080 -e PORT=8080 rockies-capture
```

The container Docker build and actual Railway deployment must be checked on your
Railway account; creating this ZIP does not deploy or incur Railway charges.

## Railway references

- https://docs.railway.com/builds/dockerfiles
- https://docs.railway.com/services
- https://docs.railway.com/deployments/healthchecks

# RMSC capture worker — expanded edition

This is an update for your **existing `rmsc-cam-capturer` GitHub repository and Railway service**, not a new service and not code for the Rockies website repository.

## Update your existing deployment

1. Extract the ZIP and open the `rockies-capture-worker` folder.
2. Open your **rmsc-cam-capturer** repository on GitHub. Choose **Add file → Upload files**. Drag the replacement `worker.py`, `Dockerfile`, `cameras.json`, `test_worker.py`, and `README.md` into the upload area. These have the same filenames as before. Commit the changes, including the final confirmation in GitHub's popup. There is no need to edit individual Python lines.
3. `railway.json` and `.dockerignore` are included too, but unchanged; you can upload them along with the others. On Mac, Command + Shift + period shows `.dockerignore`.
4. In Railway, open the existing service **rmsc-cam-capturer**. Deploy the latest GitHub commit if it does not deploy automatically. Keep the existing domain and variables:
   - `CAPTURE_INTERVAL_SECONDS=600`
   - `MAX_SNAPSHOT_AGE_SECONDS=1200`
   - `DATA_DIR=/data`
   Railway supplies `PORT`. Keep one replica running continuously, not a cron-only or sleeping service. An optional volume at `/data` preserves current JPEGs across redeploys.
5. Wait for the latest deployment to become active, then open:
   - https://rmsc-cam-capturer-production.up.railway.app/status
   - https://rmsc-cam-capturer-production.up.railway.app/krem2-silver-mountain.jpg
   - https://rmsc-cam-capturer-production.up.railway.app/big-sky-andesite.jpg
6. Confirm the original three pictures still work: `/coldfear.jpg`, `/cooke-city-1.jpg`, `/cooke-city-2.jpg`.
7. Send the `/status` result back to Lovable. Connect only newly verified fresh JPEGs to the corresponding Rockies cameras, preserving their existing live players and favorite identities. Those new worker addresses are **not yet connected in the app**. Publish the app changes and confirm scheduled archive frames afterward.

## What changed

- Preserves the three original Angelcam sources and public JPEG paths.
- Adds KREM 2 Silver Mountain (WetMet). Reopens its public player for every capture because the signed HLS address expires.
- Adds public YouTube Live support via yt-dlp, bundled EJS scripts and Deno. Channel embeds resolve the channel's current live broadcast. Only `is_live` videos are accepted; recorded or upcoming broadcasts are rejected.
- Includes every current Rockies YouTube candidate: 15 video-ID players, two channel-live players, and Mountain Top Resort's external YouTube link — **18 YouTube candidates**. The initial shortlist missed the three South Dakota players and two channel-live players.
- Up to three captures run concurrently, with bounded network/process timeouts. A failed camera does not prevent successful captures from being served.
- Keeps the Cooke City fix: a nonzero ffmpeg exit is accepted only if a newly created, size-checked JPEG has valid start/end markers. Old partial files are removed before extraction. Failed captures preserve the previous successful picture but never serve it beyond the freshness limit.

## Actual verification, December 13, 2026

All 17 regression tests passed. Actual local captures succeeded for the three original Angelcam cameras, **KREM 2 Silver Mountain**, and **Big Sky Andesite Snow Stake**.

The other 17 YouTube candidates did not produce a JPEG in this environment. Sample diagnostics found public-access/bot restrictions for Steamboat Champagne, Big Sky Headwaters and Schweitzer Rowdy Grouse; NewsCenter 1 Spearfish was reported unavailable. This does not establish that all remaining failures have the same cause or that they will succeed on Railway. Each must be checked on the deployed service. They remain configured as candidates, not confirmed working cameras.

A disabled embed does not itself establish that a separate snapshot is permitted. Only use sources whose sharing/reuse terms allow this. The worker uses no account cookies, private credentials, DRM bypass or login workaround. If public capture is rejected, it fails safely; it cannot guarantee captures for every YouTube feed.

The Docker image could not be built here because Docker is unavailable. Railway must verify the image build and actual captures from its own network. The tested local yt-dlp version is pinned in the Dockerfile; future YouTube changes may require updating that version and rebuilding.

## Output paths

The worker contains 22 camera entries (3 Angelcam + 1 WetMet + 18 YouTube candidates). Append these paths to your existing Railway domain:

| Camera | JPEG path |
|---|---|
| Coldfear Backcountry | `/coldfear.jpg` |
| Cooke City Exxon Cam 1 | `/cooke-city-1.jpg` |
| Cooke City Exxon Cam 2 | `/cooke-city-2.jpg` |
| KREM 2 Silver Mountain | `/krem2-silver-mountain.jpg` |
| Cooke City Sinclair / UYSC | `/cooke-sinclair.jpg` |
| Big Sky Everett's 8800 | `/big-sky-everetts.jpg` |
| Big Sky Headwaters Snow Stake | `/big-sky-headwaters.jpg` |
| Big Sky Andesite Snow Stake | `/big-sky-andesite.jpg` |
| West Yellowstone Rendezvous Ski Trail | `/west-yellowstone.jpg` |
| McCall Cam 2 | `/mccall-cam-2.jpg` |
| McCall Gordon Titus Parking Lot | `/mccall-parking-lot.jpg` |
| Schweitzer Rowdy Grouse | `/schweitzer-rowdy-grouse.jpg` |
| Schweitzer Lakeview Triple | `/schweitzer-lakeview.jpg` |
| Togwotee Pass Cam 5 | `/togwotee-cam-5.jpg` |
| Lava Mountain CD Trail Bar & Grill | `/lava-mountain.jpg` |
| Steamboat Champagne Powder | `/steamboat-champagne.jpg` |
| Steamboat Mid-Mountain Snow Stake | `/steamboat-mid-mountain.jpg` |
| Winter Park YouTube Snow Stake | `/winter-park-snow-stake.jpg` |
| Mountain Top Resort | `/mountain-top-resort.jpg` |
| Spearfish Weather Cam | `/spearfish-weather.jpg` |
| NewsCenter 1 Spearfish | `/newscenter1-spearfish.jpg` |
| Sturgis Motorcycle Rally | `/sturgis-rally.jpg` |

Black Hills **Trailshead Lodge** does not need Railway: its direct CameraFTP companion snapshot was connected separately in the Rockies app. Its original live player remains unchanged. Its archives begin after publishing and successful scheduled capture.

## Health, freshness and cost

`/health` means the HTTP server is running, not that every camera works. `/status` reports each camera's `fresh` flag without exposing source URLs or tokens. JPEGs with no successful capture, or a capture older than 20 minutes, return **503**; successful JPEG responses have `Cache-Control: no-store`. No remote upload/capture or arbitrary URL proxy is exposed.

This worker holds only the latest JPEG for each camera. The Rockies app stores the time-lapse archive with its existing 24h/3d/7d/30d/90d retention. No Lovable Cloud credentials belong in this worker. Initial history starts after publishing companion-source changes and a successful scheduled capture.

Capture is attempted on a 10-minute cycle, not guaranteed to finish exactly every 10 minutes. Slow/offline streams can lengthen a cycle. The app and worker schedules are independent, so occasional repeated pictures near a boundary are possible. Fresh capture time cannot prove that an upstream camera's scene is not frozen.

YouTube extraction, Deno and additional decoders use more CPU/RAM/network than the original three-camera worker. No monthly price or free-tier eligibility is guaranteed. Monitor Railway usage and set spending controls before leaving the expanded service running: https://railway.com/pricing

## Checks

Local Python 3.12+, ffmpeg, yt-dlp 2026.12.12 with default extras, and Deno are required:

```sh
python -m pip install 'yt-dlp[default]==2026.12.12'
python -m unittest -v test_worker.py
DATA_DIR=./frames python worker.py --once
```

`--once` exits 1 if any camera fails, even if other cameras capture successfully. Normal server mode keeps working pictures available independently. Camera configuration is read at startup; commit changes and redeploy to apply edits.

```sh
docker build -t rmsc-capture .
docker run --rm -p 8099:8080 -e PORT=8080 rmsc-capture
```

References:
- https://github.com/yt-dlp/yt-dlp/wiki/EJS
- https://github.com/yt-dlp/yt-dlp/blob/master/README.md
- https://docs.railway.com/builds/dockerfiles
- https://docs.railway.com/deployments/healthchecks

## Home computer uploads (YouTube cameras)

YouTube blocks cloud servers, so cameras marked `"push": true` in `cameras.json`
are **not** captured by Railway. Instead, a home computer uploads their pictures.

1. In Railway → your service → **Variables**, add `UPLOAD_TOKEN` set to a long
   random password (for example, 40 random letters and numbers). Keep it private;
   the home script will use the same value.
2. Uploads go to `POST https://<your-railway-domain>/upload/<camera-id>` with the
   header `Authorization: Bearer <UPLOAD_TOKEN>` and the JPEG as the body.
3. Only cameras marked `"push": true` accept uploads; Angelcam and WetMet cameras
   can never be overwritten. Without `UPLOAD_TOKEN` set, every upload is refused.
4. Uploaded pictures are served at `/<camera-id>.jpg` and show as fresh in
   `/status` for `MAX_SNAPSHOT_AGE_SECONDS`, like captured ones.

Test from a terminal (replace the values):

    curl -X POST -H "Authorization: Bearer YOUR_TOKEN" \
      --data-binary @frame.jpg \
      https://<your-railway-domain>/upload/steamboat-mid-mountain

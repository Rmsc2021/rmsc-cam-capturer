"""Public companion snapshots; never expose source URLs or stream tokens."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import hmac
import html
import json
import os
import re
import signal
import subprocess
import threading
import time
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

STOP = threading.Event()
USER_AGENT = 'Mozilla/5.0 (compatible; RMSCFrameCapture/1.0)'


def source_kind(source):
    url = urllib.parse.urlparse(source)
    if url.scheme != 'https' or url.username or url.password:
        raise ValueError('Only public HTTPS sources are supported')
    if url.hostname == 'v.angelcam.com' and url.path == '/iframe':
        return 'angelcam'
    if url.hostname == 'api.wetmet.net' and url.path == '/widgets/stream/frame.php':
        return 'wetmet'
    if url.hostname in ('www.youtube.com', 'youtube.com') and (
            url.path in ('/watch', '/embed/live_stream') or
            re.fullmatch(r'/live/[A-Za-z0-9_-]{11}', url.path) or
            re.fullmatch(r'/channel/[A-Za-z0-9_-]+/live', url.path)):
        return 'youtube'
    raise ValueError('Unsupported public player source')


def load_cameras(path):
    cameras = json.loads(Path(path).read_text())
    if not isinstance(cameras, list) or not cameras or len(cameras) > 100:
        raise ValueError('Configure between 1 and 100 cameras')
    ids = set()
    for cam in cameras:
        if not re.fullmatch(r'[a-z0-9-]{1,64}', cam['id']) or cam['id'] in ids:
            raise ValueError('Camera IDs must be unique safe slugs')
        ids.add(cam['id'])
        if not isinstance(cam.get('push', False), bool):
            raise ValueError('push must be true or false')
        source_kind(cam['source'])
    return cameras


def allowed_stream(candidate, kind):
    parsed = urllib.parse.urlparse(candidate)
    suffix = {'angelcam': '.angelcam.com', 'wetmet': '.wetmet.net',
              'youtube': '.googlevideo.com'}[kind]
    return (parsed.scheme == 'https' and parsed.hostname
            and parsed.hostname.endswith(suffix)
            and not parsed.username and not parsed.password
            and (kind == 'youtube' or parsed.path.endswith('.m3u8')))


def resolve_youtube(source):
    url = urllib.parse.urlparse(source)
    if url.path == '/embed/live_stream':
        channel = urllib.parse.parse_qs(url.query).get('channel', [''])[0]
        if not re.fullmatch(r'[A-Za-z0-9_-]+', channel):
            raise ValueError('Invalid YouTube channel')
        source = 'https://www.youtube.com/channel/' + channel + '/live'
    # No cookies, login, DRM overrides, or fallback to recorded videos.
    command = ['yt-dlp', '--no-playlist', '--no-progress', '--no-warnings',
               '--ignore-config', '--js-runtimes', 'deno', '--socket-timeout', '10',
               '--retries', '0', '--extractor-retries', '0', '--skip-download',
               '--dump-single-json', '-f', 'best[ext=mp4]/best', source]
    result = subprocess.run(command, stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, timeout=35)
    if result.returncode != 0 or len(result.stdout) > 5_000_000:
        raise ValueError('Public YouTube live stream unavailable')
    info = json.loads(result.stdout)
    if not isinstance(info, dict) or info.get('live_status') != 'is_live':
        raise ValueError('YouTube camera is not currently live')
    stream = info.get('url', '')
    if not allowed_stream(stream, 'youtube'):
        raise ValueError('Unexpected YouTube video host')
    return stream


def resolve_stream(source):
    kind = source_kind(source)
    if kind == 'youtube':
        return resolve_youtube(source)
    # Reopen the public player each run: its HLS authorization expires.
    request = urllib.request.Request(source, headers={'User-Agent': USER_AGENT})
    with urllib.request.urlopen(request, timeout=20) as response:
        if urllib.parse.urlparse(response.url).hostname != urllib.parse.urlparse(source).hostname:
            raise ValueError('Unexpected player redirect')
        page = response.read(2_000_001)
        if len(page) > 2_000_000:
            raise ValueError('Player response too large')
    page = page.decode('utf-8', errors='replace')
    for candidate in re.findall(r"[\"'](https[^'\"\s<>]+)[\"']", page):
        try:
            decoded = html.unescape(json.loads('"' + candidate + '"'))
        except (ValueError, json.JSONDecodeError):
            continue
        if allowed_stream(decoded, kind):
            return decoded
    raise ValueError('No public HLS stream available')


def capture(cam, directory):
    target = directory / (cam['id'] + '.jpg')
    temporary = directory / (cam['id'] + '.partial.jpg')
    try:
        temporary.unlink(missing_ok=True)
        stream = resolve_stream(cam['source'])
        command = ['ffmpeg', '-nostdin', '-hide_banner', '-loglevel', 'error',
                   '-rw_timeout', '15000000', '-user_agent', USER_AGENT, '-protocol_whitelist',
                   'https,tls,tcp,crypto', '-i', stream, '-frames:v', '1',
                   '-vf', 'scale=1280:-2', '-q:v', '3', '-an', '-y', str(temporary)]
        result = subprocess.run(command, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL, timeout=45)
        if not temporary.exists():
            raise ValueError('Frame extraction failed')
        data = temporary.read_bytes()
        if not valid_jpeg(data):
            raise ValueError('Invalid captured JPEG')
        os.replace(temporary, target)
        print(json.dumps({'camera': cam['id'], 'result': 'captured'}), flush=True)
        return True
    except Exception:
        # Do not log exception text: subprocess/network errors can contain tokens.
        print(json.dumps({'camera': cam['id'], 'result': 'failed'}), flush=True)
        return False
    finally:
        temporary.unlink(missing_ok=True)


MAX_UPLOAD_BYTES = 5_000_000


def valid_jpeg(data):
    return (1000 <= len(data) <= MAX_UPLOAD_BYTES and data.startswith(b'\xff\xd8')
            and data.endswith(b'\xff\xd9'))


def token_ok(header, expected):
    if not expected or not header or not header.startswith('Bearer '):
        return False
    return hmac.compare_digest(hashlib.sha256(header[7:].encode()).digest(),
                               hashlib.sha256(expected.encode()).digest())


def save_upload(cam_id, data, directory):
    target = directory / (cam_id + '.jpg')
    temporary = directory / (cam_id + '.upload.partial.jpg')
    temporary.write_bytes(data)
    os.replace(temporary, target)


def fresh_snapshot(path, max_age, now=None):
    try:
        age = (time.time() if now is None else now) - path.stat().st_mtime
        if age < -60 or age > max_age:
            return None
        return path.read_bytes()
    except FileNotFoundError:
        return None


def make_handler(cameras, directory, max_age, upload_token=None):
    allowed = {cam['id'] for cam in cameras}
    pushed = {cam['id'] for cam in cameras if cam.get('push')}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass  # Never echo arbitrary request URLs into logs.

        def do_GET(self):
            self.respond(False)

        def do_HEAD(self):
            self.respond(True)

        def do_POST(self):
            route = urllib.parse.urlparse(self.path).path
            cam_id = route[len('/upload/'):] if route.startswith('/upload/') else None
            if cam_id not in pushed:
                return self.reply(404, b'{"error":"not found"}')
            if not token_ok(self.headers.get('Authorization'), upload_token):
                return self.reply(401, b'{"error":"unauthorized"}')
            try:
                length = int(self.headers.get('Content-Length', '0'))
            except ValueError:
                length = 0
            if length < 1000 or length > MAX_UPLOAD_BYTES:
                return self.reply(413, b'{"error":"bad size"}')
            data = self.rfile.read(length)
            if not valid_jpeg(data):
                return self.reply(400, b'{"error":"not a jpeg"}')
            save_upload(cam_id, data, directory)
            print(json.dumps({'camera': cam_id, 'result': 'uploaded'}), flush=True)
            self.reply(200, b'{"status":"stored"}')

        def reply(self, status, body):
            self.send_response(status)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            self.wfile.write(body)

        def respond(self, head):
            route = urllib.parse.urlparse(self.path).path
            status, content_type, body = 404, 'application/json', b'{"error":"not found"}'
            if route == '/health':
                status, body = 200, b'{"status":"ready"}'
            elif route == '/status':
                body = json.dumps({cam_id: {'fresh': fresh_snapshot(
                    directory / (cam_id + '.jpg'), max_age) is not None}
                    for cam_id in sorted(allowed)}).encode()
                status = 200
            elif route.endswith('.jpg') and route[1:-4] in allowed:
                frame = fresh_snapshot(directory / (route[1:]), max_age)
                if frame is None:
                    status, body = 503, b'{"error":"fresh snapshot unavailable"}'
                else:
                    status, content_type, body = 200, 'image/jpeg', frame
            self.send_response(status)
            self.send_header('Content-Type', content_type)
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('Access-Control-Allow-Origin', '*')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.end_headers()
            if not head:
                self.wfile.write(body)

    return Handler


def capture_round(cameras, directory):
    # Pushed cameras (YouTube) are captured by the home computer, not here.
    cameras = [cam for cam in cameras if not cam.get('push')]
    if not cameras:
        return True
    # Bound concurrent decoders; one offline stream cannot block every other camera.
    with ThreadPoolExecutor(max_workers=3) as pool:
        results = list(pool.map(lambda cam: False if STOP.is_set() else capture(cam, directory), cameras))
    return all(results)


def run_loop(cameras, directory, interval):
    while not STOP.is_set():
        started = time.monotonic()
        capture_round(cameras, directory)
        STOP.wait(max(1, interval - (time.monotonic() - started)))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--once', action='store_true', help='Capture once without HTTP server')
    args = parser.parse_args()
    cameras = load_cameras(os.environ.get('CAMERAS_FILE', 'cameras.json'))
    directory = Path(os.environ.get('DATA_DIR', '/data'))
    directory.mkdir(parents=True, exist_ok=True)
    interval = int(os.environ.get('CAPTURE_INTERVAL_SECONDS', '600'))
    max_age = int(os.environ.get('MAX_SNAPSHOT_AGE_SECONDS', '1200'))
    if interval < 60 or max_age < interval:
        raise ValueError('Interval must be >=60 seconds and max age >= interval')
    if args.once:
        raise SystemExit(0 if capture_round(cameras, directory) else 1)
    server = ThreadingHTTPServer(('0.0.0.0', int(os.environ.get('PORT', '8080'))),
                                make_handler(cameras, directory, max_age,
                                             os.environ.get('UPLOAD_TOKEN') or None))
    thread = threading.Thread(target=run_loop, args=(cameras, directory, interval), daemon=True)
    thread.start()

    def shutdown(*_args):
        STOP.set()
        threading.Thread(target=server.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, shutdown)
    signal.signal(signal.SIGINT, shutdown)
    try:
        server.serve_forever()
    finally:
        STOP.set()
        thread.join(timeout=90)
        server.server_close()


if __name__ == '__main__':
    main()

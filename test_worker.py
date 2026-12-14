import json
import os
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest.mock import patch, MagicMock
from http.server import ThreadingHTTPServer
import worker


class WorkerTests(unittest.TestCase):
    def test_escaped_stream_url_is_resolved(self):
        response = MagicMock()
        response.url = 'https://v.angelcam.com/iframe?v=public'
        response.read.return_value = b"player.load({'hls':'https://e1\\u002Dna8.angelcam.com/cameras/1/streams/hls/playlist.m3u8?token\\u003Dx'});"
        response.__enter__.return_value = response
        with patch('urllib.request.urlopen', return_value=response):
            self.assertEqual(worker.resolve_stream(response.url),
                             'https://e1-na8.angelcam.com/cameras/1/streams/hls/playlist.m3u8?token=x')

    def test_foreign_stream_host_rejected(self):
        response = MagicMock()
        response.url = 'https://v.angelcam.com/iframe?v=public'
        response.read.return_value = b"'https://example.com/playlist.m3u8'"
        response.__enter__.return_value = response
        with patch('urllib.request.urlopen', return_value=response):
            with self.assertRaises(ValueError):
                worker.resolve_stream(response.url)

    def test_stale_frames_not_served(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'cam.jpg'
            path.write_bytes(b'photo')
            os.utime(path, (1000, 1000))
            self.assertEqual(worker.fresh_snapshot(path, 1200, now=2200), b'photo')
            self.assertIsNone(worker.fresh_snapshot(path, 1200, now=2201))

    def test_failure_keeps_last_successful_frame(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'cam.jpg'
            path.write_bytes(b'last success')
            with patch('worker.resolve_stream', side_effect=ValueError('offline')):
                self.assertFalse(worker.capture({'id': 'cam', 'source': 'unused'}, Path(tmp)))
            self.assertEqual(path.read_bytes(), b'last success')

    def test_http_endpoints_and_staleness(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            cameras = [{'id': 'cam'}]
            server = ThreadingHTTPServer(('127.0.0.1', 0), worker.make_handler(cameras, directory, 1200))
            thread = threading.Thread(target=server.serve_forever)
            thread.start()
            base = 'http://127.0.0.1:' + str(server.server_port)
            try:
                with urllib.request.urlopen(base + '/health') as res:
                    self.assertEqual(res.status, 200)
                with self.assertRaises(urllib.error.HTTPError) as exc:
                    urllib.request.urlopen(base + '/cam.jpg')
                self.assertEqual(exc.exception.code, 503)
                (directory / 'cam.jpg').write_bytes(b'jpeg fixture')
                with urllib.request.urlopen(base + '/cam.jpg?t=123') as res:
                    self.assertEqual(res.read(), b'jpeg fixture')
                    self.assertEqual(res.headers['Cache-Control'], 'no-store')
                with urllib.request.urlopen(base + '/status') as res:
                    self.assertEqual(json.load(res), {'cam': {'fresh': True}})
                with self.assertRaises(urllib.error.HTTPError):
                    urllib.request.urlopen(base + '/cameras.json')
            finally:
                server.shutdown()
                thread.join()
                server.server_close()

    def test_duplicate_ids_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'config.json'
            path.write_text(json.dumps([{'id': 'same', 'source': 'https://v.angelcam.com/iframe?v=a'}] * 2))
            with self.assertRaises(ValueError):
                worker.load_cameras(path)


class ExpandedWorkerTests(unittest.TestCase):
    def response(self, url, content):
        response = MagicMock()
        response.url = url
        response.read.return_value = content
        response.__enter__.return_value = response
        return response

    def test_wetmet_expiring_stream_is_resolved_fresh_each_time(self):
        source = 'https://api.wetmet.net/widgets/stream/frame.php?ruc=162-04-01'
        responses = [self.response(source, b'"https://wmso-us-ea1.wetmet.net/live/162-04-01/playlist.m3u8?token=first&amp;x=1"'),
                     self.response(source, b'"https://wmso-us-ea1.wetmet.net/live/162-04-01/playlist.m3u8?token=second"')]
        with patch('urllib.request.urlopen', side_effect=responses):
            self.assertTrue(worker.resolve_stream(source).endswith('?token=first&x=1'))
            self.assertTrue(worker.resolve_stream(source).endswith('?token=second'))

    def test_wetmet_cannot_resolve_an_angelcam_or_private_host(self):
        source = 'https://api.wetmet.net/widgets/stream/frame.php?ruc=162-04-01'
        for stream in ['https://example.com/a.m3u8', 'https://localhost/a.m3u8', 'http://wmso.wetmet.net/a.m3u8']:
            with patch('urllib.request.urlopen', return_value=self.response(source, ('"'+stream+'"').encode())):
                with self.assertRaises(ValueError):
                    worker.resolve_stream(source)

    def test_public_live_youtube_stream_resolves_without_cookies(self):
        result = MagicMock(returncode=0, stdout=json.dumps({'live_status': 'is_live',
                   'url': 'https://rr1.googlevideo.com/videoplayback?public=1'}).encode())
        with patch('subprocess.run', return_value=result) as run:
            self.assertEqual(worker.resolve_stream('https://www.youtube.com/watch?v=Vz_BJ5NJOM0'),
                             'https://rr1.googlevideo.com/videoplayback?public=1')
        args = run.call_args.args[0]
        self.assertIn('--ignore-config', args)
        self.assertNotIn('--cookies', args)
        self.assertNotIn('--cookies-from-browser', args)

    def test_youtube_channel_embed_uses_current_live_channel(self):
        result = MagicMock(returncode=0, stdout=json.dumps({'live_status': 'is_live',
                    'url': 'https://rr1.googlevideo.com/videoplayback'}).encode())
        with patch('subprocess.run', return_value=result) as run:
            worker.resolve_stream('https://www.youtube.com/embed/live_stream?channel=UC123')
        self.assertEqual(run.call_args.args[0][-1], 'https://www.youtube.com/channel/UC123/live')

    def test_youtube_recordings_upcoming_and_foreign_hosts_are_rejected(self):
        for info in [{'live_status': 'was_live', 'url': 'https://rr1.googlevideo.com/video'},
                     {'live_status': 'is_upcoming', 'url': 'https://rr1.googlevideo.com/video'},
                     {'live_status': 'is_live', 'url': 'https://example.com/video'}]:
            result = MagicMock(returncode=0, stdout=json.dumps(info).encode())
            with patch('subprocess.run', return_value=result):
                with self.assertRaises(ValueError):
                    worker.resolve_stream('https://www.youtube.com/watch?v=Vz_BJ5NJOM0')

    def test_youtube_access_failure_does_not_archive_old_recording(self):
        with patch('subprocess.run', return_value=MagicMock(returncode=1, stdout=b'')):
            with self.assertRaises(ValueError):
                worker.resolve_stream('https://www.youtube.com/watch?v=Vz_BJ5NJOM0')

    def test_nonzero_ffmpeg_exit_accepts_valid_new_jpeg(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            jpeg = b'\xff\xd8' + b'x' * 1500 + b'\xff\xd9'
            def extract(*args, **kwargs):
                (directory / 'cam.partial.jpg').write_bytes(jpeg)
                return MagicMock(returncode=69)
            with patch('worker.resolve_stream', return_value='https://e1.angelcam.com/a.m3u8'), patch('subprocess.run', side_effect=extract):
                self.assertTrue(worker.capture({'id': 'cam', 'source': 'unused'}, directory))
            self.assertEqual((directory / 'cam.jpg').read_bytes(), jpeg)
            self.assertFalse((directory / 'cam.partial.jpg').exists())

    def test_old_partial_file_cannot_be_promoted_after_failed_extraction(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            (directory / 'cam.partial.jpg').write_bytes(b'\xff\xd8' + b'x'*1500 + b'\xff\xd9')
            with patch('worker.resolve_stream', return_value='https://e1.angelcam.com/a.m3u8'), patch('subprocess.run', return_value=MagicMock(returncode=1)):
                self.assertFalse(worker.capture({'id': 'cam', 'source': 'unused'}, directory))
            self.assertFalse((directory / 'cam.jpg').exists())

    def test_truncated_capture_preserves_last_success(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            (directory / 'cam.jpg').write_bytes(b'last success')
            def extract(*args, **kwargs):
                (directory / 'cam.partial.jpg').write_bytes(b'\xff\xd8' + b'x'*1500)
                return MagicMock(returncode=0)
            with patch('worker.resolve_stream', return_value='https://e1.angelcam.com/a.m3u8'), patch('subprocess.run', side_effect=extract):
                self.assertFalse(worker.capture({'id': 'cam', 'source': 'unused'}, directory))
            self.assertEqual((directory / 'cam.jpg').read_bytes(), b'last success')

    def test_config_includes_originals_and_all_rockies_candidates(self):
        cameras = worker.load_cameras(Path(__file__).with_name('cameras.json'))
        ids = {cam['id'] for cam in cameras}
        self.assertEqual(len(cameras), 43)
        self.assertTrue({'coldfear', 'cooke-city-1', 'cooke-city-2', 'krem2-silver-mountain',
                         'steamboat-champagne', 'big-sky-headwaters', 'schweitzer-rowdy-grouse',
                         'west-yellowstone', 'mccall-parking-lot', 'mountain-top-resort'}.issubset(ids))

    def test_unknown_source_and_credentials_are_rejected(self):
        for url in ['https://localhost/cam', 'https://private.example/cam',
                    'https://user:password@v.angelcam.com/iframe?v=a']:
            with self.assertRaises(ValueError):
                worker.source_kind(url)

class UploadTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        cams = [{'id': 'yt', 'source': 'https://www.youtube.com/watch?v=abcdefghijk', 'push': True},
                {'id': 'ac', 'source': 'https://v.angelcam.com/iframe?v=x'}]
        self.server = ThreadingHTTPServer(('127.0.0.1', 0), worker.make_handler(cams, self.dir, 1200, 'secret'))
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.base = 'http://127.0.0.1:%d' % self.server.server_port
        self.jpeg = b'\xff\xd8' + b'0' * 2000 + b'\xff\xd9'

    def tearDown(self):
        self.server.shutdown(); self.server.server_close(); self.tmp.cleanup()

    def post(self, cam, body, token='secret'):
        req = urllib.request.Request(self.base + '/upload/' + cam, data=body, method='POST',
                                     headers={'Authorization': 'Bearer ' + token} if token else {})
        try:
            return urllib.request.urlopen(req).status
        except urllib.error.HTTPError as e:
            return e.code

    def test_valid_upload_is_served(self):
        self.assertEqual(self.post('yt', self.jpeg), 200)
        self.assertEqual(urllib.request.urlopen(self.base + '/yt.jpg').read(), self.jpeg)

    def test_wrong_or_missing_token_rejected(self):
        self.assertEqual(self.post('yt', self.jpeg, 'nope'), 401)
        self.assertEqual(self.post('yt', self.jpeg, None), 401)
        self.assertFalse((self.dir / 'yt.jpg').exists())

    def test_non_push_camera_cannot_be_overwritten(self):
        self.assertEqual(self.post('ac', self.jpeg), 404)

    def test_non_jpeg_rejected(self):
        self.assertEqual(self.post('yt', b'x' * 2000), 400)

    def test_disabled_without_token(self):
        handler = worker.make_handler([{'id': 'yt', 'source': 'https://www.youtube.com/watch?v=abcdefghijk', 'push': True}], self.dir, 1200, None)
        self.assertFalse(worker.token_ok('Bearer ', None))

    def test_capture_round_skips_pushed(self):
        with patch('worker.capture') as cap:
            worker.capture_round([{'id': 'yt', 'source': 'x', 'push': True}], self.dir)
            cap.assert_not_called()


class RegionalConfigTests(unittest.TestCase):
    def test_combined_list_preserves_rockies_and_adds_twelve(self):
        cams = worker.load_cameras(Path(__file__).with_name('cameras.json'))
        self.assertEqual(len(cams), 43)
        self.assertEqual(sum(bool(c.get('push')) for c in cams), 31)
        self.assertEqual(next(c['source'] for c in cams if c['id']=='mountain-top-resort'),
                         'https://www.youtube.com/watch?v=UjljNlk4JSo')

    def test_configuration_limit_stays_bounded(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/'cameras.json'
            cams = [dict(id='cam-'+str(i),source='https://www.youtube.com/watch?v=abcdefghijk',push=True) for i in range(101)]
            path.write_text(json.dumps(cams[:100]))
            self.assertEqual(len(worker.load_cameras(path)),100)
            path.write_text(json.dumps(cams))
            with self.assertRaises(ValueError): worker.load_cameras(path)




class NortheastConfigTests(unittest.TestCase):
    def test_milford_pa_is_cloud_captured_wetmet(self):
        cams = worker.load_cameras(Path(__file__).with_name('cameras.json'))
        cam = next(c for c in cams if c['id'] == 'milford-pa')
        self.assertEqual(cam['source'], 'https://api.wetmet.net/widgets/stream/frame.php?ruc=115-21-01&width=640&height=360')
        self.assertEqual(worker.source_kind(cam['source']), 'wetmet')
        self.assertFalse(cam.get('push', False))

    def test_bushkill_falls_is_cloud_captured_wetmet(self):
        cams = worker.load_cameras(Path(__file__).with_name('cameras.json'))
        cam = next(c for c in cams if c['id'] == 'bushkill-falls')
        self.assertEqual(cam['source'], 'https://api.wetmet.net/widgets/stream/frame.php?ruc=242-01-01&width=640&height=360')
        self.assertEqual(worker.source_kind(cam['source']), 'wetmet')
        self.assertFalse(cam.get('push', False))

    def test_lake_wallenpaupack_is_cloud_captured_wetmet(self):
        cams = worker.load_cameras(Path(__file__).with_name('cameras.json'))
        cam = next(c for c in cams if c['id'] == 'lake-wallenpaupack')
        self.assertEqual(cam['source'], 'https://api.wetmet.net/widgets/stream/frame.php?ruc=115-07-01&width=640&height=360')
        self.assertEqual(worker.source_kind(cam['source']), 'wetmet')
        self.assertFalse(cam.get('push', False))

    def test_skytop_lodge_is_cloud_captured_wetmet(self):
        cams = worker.load_cameras(Path(__file__).with_name('cameras.json'))
        cam = next(c for c in cams if c['id'] == 'skytop-lodge')
        self.assertEqual(cam['source'], 'https://api.wetmet.net/widgets/stream/frame.php?ruc=237-01-01&width=640&height=360')
        self.assertEqual(worker.source_kind(cam['source']), 'wetmet')
        self.assertFalse(cam.get('push', False))

class IslandLakeConfigTests(unittest.TestCase):
    def test_island_lake_lodge_accepts_mac_push_only(self):
        cams = worker.load_cameras(Path(__file__).with_name('cameras.json'))
        cam = next(c for c in cams if c['id'] == 'island-lake-lodge')
        self.assertEqual(cam['source'], 'https://www.youtube.com/watch?v=Z70zFAoxYhg')
        self.assertTrue(cam['push'])
        with patch('worker.capture') as capture:
            worker.capture_round([cam], Path('/unused'))
            capture.assert_not_called()

    def test_island_lake_authenticated_upload_is_served(self):
        cams = worker.load_cameras(Path(__file__).with_name('cameras.json'))
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            server = ThreadingHTTPServer(('127.0.0.1', 0),
                worker.make_handler(cams, directory, 1200, 'local-test-only'))
            thread = threading.Thread(target=server.serve_forever)
            thread.start()
            base = 'http://127.0.0.1:' + str(server.server_port)
            jpeg = b'\xff\xd8' + b'local-fixture' * 200 + b'\xff\xd9'
            try:
                request = urllib.request.Request(base + '/upload/island-lake-lodge',
                    data=jpeg, method='POST', headers={'Authorization': 'Bearer local-test-only'})
                with urllib.request.urlopen(request) as response:
                    self.assertEqual(response.status, 200)
                with urllib.request.urlopen(base + '/island-lake-lodge.jpg') as response:
                    self.assertEqual(response.read(), jpeg)
                with urllib.request.urlopen(base + '/status') as response:
                    self.assertTrue(json.load(response)['island-lake-lodge']['fresh'])
            finally:
                server.shutdown()
                thread.join()
                server.server_close()

if __name__ == '__main__':
    unittest.main()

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


if __name__ == '__main__':
    unittest.main()

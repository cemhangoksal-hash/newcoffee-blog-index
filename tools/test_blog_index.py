import contextlib
import io
import json
import pathlib
import tempfile
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError, URLError

import blog_index as index

URL = index.BASE + "/blog/example"

def response(payload=b"example", url=URL):
    r = Mock()
    r.__enter__ = Mock(return_value=r)
    r.__exit__ = Mock(return_value=False)
    r.geturl.return_value = url
    r.read.return_value = payload
    return r

class ReadTests(unittest.TestCase):
    def setUp(self):
        p = patch.object(index.urllib.request, "urlopen")
        self.open = p.start()
        self.addCleanup(p.stop)
        p = patch.object(index.time, "sleep")
        self.sleep = p.start()
        self.addCleanup(p.stop)

    def test_normal_requests_are_not_retried(self):
        self.open.return_value = response()
        self.assertEqual(index.read(URL), b"example")
        self.assertEqual(self.open.call_count, 1)
        self.assertEqual(self.open.call_args.kwargs["timeout"], 30)
        self.assertEqual(self.sleep.call_args_list, [unittest.mock.call(.5)])

    def test_observed_wrapped_timeout_then_success(self):
        self.open.side_effect = [URLError(TimeoutError("timed out")), response()]
        warning = io.StringIO()
        with contextlib.redirect_stderr(warning):
            self.assertEqual(index.read(URL), b"example")
        self.assertEqual(self.open.call_count, 2)
        self.assertIn("/blog/example: timeout on attempt 1/3", warning.getvalue())
        self.assertEqual(self.sleep.call_args_list, [unittest.mock.call(.5), unittest.mock.call(2)])

    def test_read_timeout_then_success(self):
        r = response()
        r.read.side_effect = TimeoutError()
        self.open.side_effect = [r, response()]
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(index.read(URL), b"example")
        self.assertEqual(self.open.call_count, 2)

    def test_ongoing_timeout_never_replaces_existing_index(self):
        self.open.side_effect = TimeoutError()
        with tempfile.TemporaryDirectory() as tmp:
            out = pathlib.Path(tmp) / "blogs.json"
            original = b'{"items":[{"url":"https://newcoffee.com.tr/blog/old"}]}'
            out.write_bytes(original)
            with patch.object(index, "OUTPUT", out), patch("sys.argv", ["blog_index.py"]), contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaisesRegex(TimeoutError, "timeout after 3 attempts; index not replaced"):
                    index.main()
            self.assertEqual(out.read_bytes(), original)
            self.assertFalse(out.with_suffix(".tmp").exists())
        self.assertEqual(self.open.call_count, 3)

    def test_http_errors_keep_existing_behavior(self):
        for code in (403,404,429,503):
            with self.subTest(code=code):
                self.open.reset_mock()
                self.open.side_effect = HTTPError(URL, code, "test", {}, None)
                with self.assertRaises(HTTPError) as err:
                    index.read(URL)
                self.assertEqual(err.exception.code, code)
                self.assertEqual(self.open.call_count, 1)

    def test_other_url_error_is_not_retried(self):
        self.open.side_effect = URLError("certificate error")
        with self.assertRaises(URLError):
            index.read(URL)
        self.assertEqual(self.open.call_count, 1)

    def test_cross_domain_redirect_is_not_retried(self):
        self.open.return_value = response(url="https://example.org/blog/example")
        with self.assertRaisesRegex(ValueError, "Unexpected redirect"):
            index.read(URL)
        self.assertEqual(self.open.call_count, 1)

    def test_invalid_local_input_is_not_fetched(self):
        with self.assertRaisesRegex(ValueError, "Invalid storefront URL"):
            index.read("https://example.org/")
        self.open.assert_not_called()

    def test_large_payload_is_not_retried(self):
        self.open.return_value = response(b"a" * 20_000_001)
        with self.assertRaisesRegex(ValueError, "Response too large"):
            index.read(URL)
        self.assertEqual(self.open.call_count, 1)

if __name__ == "__main__":
    unittest.main()

"""Offline verification of bounded, secret-free Q16 diagnostics."""

import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from q16_secure_private_archive_download import curl_to_file, download

ASSET = "https://api.github.com/repos/minseogiiiii/private/releases/assets/123"
TAG = "https://api.github.com/repos/minseogiiiii/private/releases/tags/frozen"
REPO = "https://api.github.com/repos/minseogiiiii/private"
SIGNED = "https://storage.example.test/private.zip?sig=PRIVATE_URL_MARKER"
TOKEN = "PRIVATE_TOKEN_MARKER"


class DiagnosticTests(unittest.TestCase):
    def test_status_matrix(self):
        for url, stage in ((ASSET, "GITHUB_ASSET"), (TAG, "GITHUB_TAG"),
                           (REPO, "GITHUB_REPOSITORY"), (SIGNED, "HTTPS_STORAGE")):
            for code in ("401", "403", "404", "429", "500", "503"):
                with (
                    self.subTest(stage=stage, code=code),
                    patch(
                        "subprocess.run",
                        return_value=subprocess.CompletedProcess(
                            [], 22, code, TOKEN + SIGNED
                        ),
                    ) as run,
                ):
                    with self.assertRaises(ValueError) as error:
                        curl_to_file(
                            url, Path("unused"), ["Authorization: Bearer " + TOKEN], 100
                        )
                    self.assertEqual(
                        str(error.exception),
                        f"Q16_PRIVATE_{stage}_HTTP_{code}_CURL_22",
                    )
                    args, kwargs = run.call_args
                    self.assertNotIn(TOKEN, repr(args))
                    self.assertNotIn(url, repr(args))
                    self.assertIn(TOKEN, kwargs["input"])
                    self.assertIn(url, kwargs["input"])
                    self.assertEqual(args[0][:2], ["curl", "--disable"])
                    self.assertIn("=https", args[0])

    def test_non_http_transport_failure(self):
        with (
            patch(
                "subprocess.run",
                return_value=subprocess.CompletedProcess([], 6, "000", TOKEN),
            ),
            self.assertRaisesRegex(ValueError, "HTTP_000_CURL_6"),
        ):
            curl_to_file(ASSET, Path("unused"), [], 100)

    def test_partial_response_not_accepted(self):
        with (
            patch(
                "subprocess.run",
                return_value=subprocess.CompletedProcess([], 0, "206", ""),
            ),
            self.assertRaisesRegex(ValueError, "HTTP_206_CURL_0"),
        ):
            curl_to_file(ASSET, Path("unused"), [], 100)

    def test_success(self):
        with patch(
            "subprocess.run",
            return_value=subprocess.CompletedProcess([], 0, "200", ""),
        ):
            curl_to_file(ASSET, Path("unused"), [], 100)

    def test_untrusted_stdout_is_not_echoed(self):
        with (
            patch(
                "subprocess.run",
                return_value=subprocess.CompletedProcess([], 22, TOKEN, SIGNED),
            ),
            self.assertRaisesRegex(
                ValueError, "^Q16_PRIVATE_GITHUB_ASSET_STATUS_UNAVAILABLE$"
            ),
        ):
            curl_to_file(ASSET, Path("unused"), [], 100)

    def test_timeout_is_sanitized(self):
        with (
            patch(
                "subprocess.run",
                side_effect=subprocess.TimeoutExpired([TOKEN], 1),
            ),
            self.assertRaisesRegex(ValueError, "^Q16_PRIVATE_GITHUB_ASSET_TIMEOUT$"),
        ):
            curl_to_file(ASSET, Path("unused"), [], 100)

    def test_config_injection_rejected(self):
        with patch("subprocess.run") as run:
            with self.assertRaisesRegex(ValueError, "CONFIG_CONTROL_CHARACTER"):
                curl_to_file(
                    ASSET, Path("unused"), ["Authorization: Bearer x\nurl = bad"], 100
                )
            run.assert_not_called()

    def test_download_failure_removes_partial_file(self):
        def fail(url, target, headers, max_bytes):
            target.write_bytes(b"partial")
            raise ValueError("Q16_PRIVATE_GITHUB_ASSET_HTTP_403_CURL_22")

        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "archive.zip"
            with (
                patch.dict("os.environ", {"Q13_PRIVATE_RELEASE_URL": ASSET,
                                          "Q13_GITHUB_ARCHIVE_TOKEN": TOKEN}),
                patch(
                    "q16_secure_private_archive_download.curl_to_file", side_effect=fail
                ),
                self.assertRaisesRegex(ValueError, "HTTP_403"),
            ):
                download(target)
            self.assertFalse(target.exists())


if __name__ == "__main__":
    unittest.main()

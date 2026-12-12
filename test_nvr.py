import unittest
from urllib.parse import parse_qs, urlsplit

from cameras import publisher
from nvr_ops import recording_query


class ArchiveQueryTests(unittest.TestCase):
    paths = {"cam-01", "cam-02-view"}
    example = "path=cam-02-view&start=2026-12-12T18%3A20%3A30Z&duration=30"

    def test_archive_only_accepts_browser_view_paths(self):
        self.assertEqual(recording_query("list", "path=cam-02-view", self.paths), "/list?path=cam-02-view")
        for query in ("path=cam-02", "path=..%2Fadmin", "path=cam-01&path=cam-02-view"):
            with self.subTest(query=query), self.assertRaises(ValueError):
                recording_query("list", query, self.paths)

    def test_play_and_download_use_appropriate_containers(self):
        for action, container in (("play", "fmp4"), ("download", "mp4")):
            route = urlsplit(recording_query(action, self.example, self.paths))
            self.assertEqual(route.path, "/get")
            self.assertEqual(parse_qs(route.query)["format"], [container])

    def test_duration_and_timezone_validation(self):
        for duration in ("900", "NaN", "inf", "-10"):
            with self.subTest(duration=duration), self.assertRaises(ValueError):
                recording_query("play", self.example.replace("duration=30", f"duration={duration}"), self.paths)
        with self.assertRaises(ValueError):
            recording_query("download", self.example.replace("30Z", "30"), self.paths)


class PublisherTests(unittest.TestCase):
    def test_hardware_and_software_arguments(self):
        for codec, software in (("h264", "libx264"), ("hevc", "libx265")):
            cpu = publisher("cam-01", ["-i", "input"], codec, "drawtext=a")
            gpu = publisher("cam-01", ["-i", "input"], codec, "drawtext=a", "/dev/dri/renderD128")
            self.assertIn(software, cpu)
            self.assertNotIn("-vaapi_device", cpu)
            self.assertIn(f"{codec}_vaapi", gpu)
            self.assertIn("drawtext=a,format=nv12,hwupload", gpu)
            self.assertEqual(cpu[-1], gpu[-1])


if __name__ == "__main__":
    unittest.main()

import subprocess
import tempfile
import unittest
from pathlib import Path

import imageio_ffmpeg
from PIL import Image

from media_prep import instagram_delivery_copy
from providers import ProviderError


class MediaPreparation(unittest.IsolatedAsyncioTestCase):
    async def test_incompatible_images_fit_and_original_remains(self):
        with tempfile.TemporaryDirectory() as folder:
            for size, expected in [
                ((450, 1200), (1080, 1350)),
                ((1600, 400), (1080, 566)),
                ((800, 800), (800, 800)),
            ]:
                with self.subTest(size=size):
                    path = Path(folder) / "original.jpg"
                    Image.new("RGB", size, "blue").save(path)
                    async with instagram_delivery_copy(path) as output:
                        with Image.open(output) as image:
                            self.assertEqual(image.size, expected)
                    self.assertEqual(output.exists(), output == path)
                    with Image.open(path) as original:
                        self.assertEqual(original.size, size)

    async def test_landscape_and_portrait_reels_and_short_error(self):
        with tempfile.TemporaryDirectory() as folder:
            ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
            for dimensions, duration in [
                ("640x360", "3.5"), ("360x640", "3.5"), ("640x360", "1")
            ]:
                with self.subTest(dimensions=dimensions, duration=duration):
                    path = Path(folder) / "original.mp4"
                    subprocess.run(
                        [
                            ffmpeg, "-loglevel", "error", "-f", "lavfi",
                            "-i", f"color=c=blue:s={dimensions}:d={duration}",
                            "-c:v", "libx264", "-y", str(path),
                        ],
                        check=True,
                        timeout=10,
                    )
                    if duration == "1":
                        with self.assertRaisesRegex(ProviderError, "3 seconds"):
                            async with instagram_delivery_copy(path):
                                self.fail("Short media was accepted")
                    else:
                        async with instagram_delivery_copy(path) as output:
                            probe = subprocess.run(
                                [ffmpeg, "-hide_banner", "-i", str(output),
                                 "-frames:v", "1", "-f", "null", "-"],
                                check=True, capture_output=True, text=True, timeout=10,
                            )
                            self.assertIn("720x1280", probe.stderr)
                            self.assertIn("Video: h264", probe.stderr)
                        self.assertFalse(output.exists())
                    self.assertEqual(list(Path(folder).iterdir()), [path])

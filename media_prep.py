"""Create an Instagram delivery copy without modifying the uploaded media."""

import asyncio
import logging
import secrets
from contextlib import asynccontextmanager
from pathlib import Path

from PIL import Image, ImageOps
import imageio_ffmpeg

from providers import ProviderError

REEL_WIDTH = 720
REEL_HEIGHT = 1280
REEL_MAX_SECONDS = 900


def prepare_photo(source: Path, destination: Path) -> Path:
    try:
        with Image.open(source, formats=("JPEG",)) as original:
            image = ImageOps.exif_transpose(original).convert("RGB")
            if (
                5 * image.width >= 4 * image.height
                and 100 * image.width <= 191 * image.height
            ):
                return source

            # Keep the complete image and extend the canvas to the nearest feed ratio.
            if 5 * image.width < 4 * image.height:
                width, height = 1080, 1350
            else:
                width, height = 1080, 566
            fitted = ImageOps.contain(image, (width, height), Image.Resampling.LANCZOS)
            canvas = Image.new("RGB", (width, height), "white")
            canvas.paste(
                fitted, ((width - fitted.width) // 2, (height - fitted.height) // 2)
            )
            canvas.save(destination, format="JPEG", quality=91)
            return destination
    except (OSError, ValueError) as exc:
        raise ProviderError(
            message="Instagram could not prepare the photo. Check the file and available disk space."
        ) from exc


async def prepare_reel(source: Path, destination: Path):
    try:
        ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
        # The stored input is an MP4. Prevent its container from following external references.
        process = await asyncio.create_subprocess_exec(
            ffmpeg,
            "-hide_banner",
            "-nostdin",
            "-loglevel",
            "error",
            "-progress",
            "pipe:1",
            "-protocol_whitelist",
            "file,pipe",
            "-f",
            "mov",
            "-enable_drefs",
            "0",
            "-use_absolute_path",
            "0",
            "-threads",
            "2",
            "-i",
            str(source),
            "-map",
            "0:V:0",
            "-map",
            "0:a:0?",
            "-map_metadata",
            "-1",
            "-map_chapters",
            "-1",
            "-vf",
            (
                f"scale={REEL_WIDTH}:{REEL_HEIGHT}:force_original_aspect_ratio=decrease:"
                f"force_divisible_by=2,pad={REEL_WIDTH}:{REEL_HEIGHT}:(ow-iw)/2:(oh-ih)/2:"
                "color=black,setsar=1,fps=30"
            ),
            "-t",
            str(REEL_MAX_SECONDS + 1),
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-preset",
            "veryfast",
            "-crf",
            "23",
            "-maxrate",
            "2.4M",
            "-bufsize",
            "4.8M",
            "-threads",
            "2",
            "-c:a",
            "aac",
            "-ar",
            "48000",
            "-ac",
            "2",
            "-b:a",
            "128k",
            "-use_editlist",
            "0",
            "-movflags",
            "+faststart",
            "-y",
            str(destination),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )
    except (OSError, RuntimeError) as exc:
        raise ProviderError(
            message="Instagram video encoder is unavailable. Check the imageio-ffmpeg installation in Render build logs."
        ) from exc

    try:
        progress, _ = await asyncio.wait_for(process.communicate(), timeout=600)
    except TimeoutError as exc:
        raise ProviderError(
            message="Instagram video preparation timed out on this computer. Try a shorter MP4."
        ) from exc
    finally:
        if process.returncode is None:
            try:
                process.kill()
            except ProcessLookupError:
                pass
            await process.wait()

    if process.returncode != 0 or not destination.is_file():
        raise ProviderError(
            message="Could not convert this video to an Instagram Reel. Try opening the MP4 locally or exporting it again."
        )
    if destination.stat().st_size > 300_000_000:
        raise ProviderError(
            message="The prepared Reel is over 300 MB. Upload a shorter MP4."
        )
    times = [
        int(line.partition(b"=")[2])
        for line in progress.splitlines()
        if line.startswith(b"out_time_us=") and line.partition(b"=")[2].isdigit()
    ]
    duration = max(times, default=0) / 1_000_000
    if duration < 2.95 or duration > REEL_MAX_SECONDS + 0.1:
        raise ProviderError(
            message="Instagram Reels must be between 3 seconds and 15 minutes. Trim the MP4 and upload again."
        )


@asynccontextmanager
async def instagram_delivery_copy(source: Path):
    destination = source.with_name(secrets.token_hex(22) + source.suffix)
    try:
        if source.suffix == ".mp4":
            await prepare_reel(source, destination)
            yield destination
        else:
            # Finish disk I/O before the context exits, including on graceful shutdown.
            task = asyncio.create_task(
                asyncio.to_thread(prepare_photo, source, destination)
            )
            try:
                prepared = await asyncio.shield(task)
            except asyncio.CancelledError:
                try:
                    await task
                except ProviderError:
                    pass
                raise
            yield prepared
    finally:
        try:
            destination.unlink(missing_ok=True)
        except OSError:
            logging.warning("Could not remove a temporary Instagram delivery file.")

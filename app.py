import os
import base64
import binascii
import re
import uuid
import time
import shutil
import zipfile
import threading
import subprocess
import warnings
import instaloader

from pathlib import Path
from collections import deque
from urllib.parse import urlparse, parse_qs
from urllib.request import (
    Request,
    build_opener,
    HTTPRedirectHandler
)

from PIL import Image
from flask import (
    Flask,
    request,
    jsonify,
    send_file,
    send_from_directory,
    render_template
)

from yt_dlp import YoutubeDL
from yt_dlp.utils import DownloadError
from tools_data import TOOLS


app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 16384

# ==========================================
# CONFIGURATION
# ==========================================

ROOT = Path(__file__).resolve().parent

DOWNLOADS = ROOT / "downloads"
DOWNLOADS.mkdir(exist_ok=True)

IMAGE_EXTENSIONS = {
    ".jpg", ".jpeg", ".png", ".webp"
}

VIDEO_EXTENSIONS = {
    ".mp4", ".webm"
}

AUDIO_EXTENSIONS = {
    ".mp3", ".m4a"
}

ALLOWED_HOSTS = {
    "instagram.com",
    "www.instagram.com",
    "m.instagram.com"
}

MAX_IMAGE_SIZE = 25 * 1024 * 1024
MAX_VIDEO_SIZE = 100 * 1024 * 1024
MAX_AUDIO_SIZE = 30 * 1024 * 1024
MAX_JOB_SIZE = 150 * 1024 * 1024
MAX_STORAGE_SIZE = 600 * 1024 * 1024

MAX_ITEMS = 20
FILE_EXPIRY = 600

RATE_LIMIT = 6
RATE_WINDOW = 60

Image.MAX_IMAGE_PIXELS = 25000000

download_slots = threading.BoundedSemaphore(1)

active_jobs = set()
active_lock = threading.Lock()

rate_records = {}
rate_lock = threading.Lock()

cleanup_lock = threading.Lock()
cleanup_started = False


# ==========================================
# FFMPEG CONFIGURATION
# ==========================================

def find_ffmpeg():

    configured = os.environ.get("FFMPEG_PATH")

    if configured and Path(configured).is_file():
        return configured

    system_ffmpeg = shutil.which("ffmpeg")

    if system_ffmpeg:
        return system_ffmpeg

    try:

        import imageio_ffmpeg

        return imageio_ffmpeg.get_ffmpeg_exe()

    except Exception:

        return None


def check_ffmpeg():
    executable = find_ffmpeg()
    if not executable:
        return None
    try:
        subprocess.run([executable, "-version"],
                       stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL,
                       timeout=5, check=True)
        return executable
    except (OSError, subprocess.SubprocessError):
        return None


FFMPEG = check_ffmpeg()


# ==========================================
# SECURITY HEADERS
# ==========================================

@app.after_request
def security_headers(response):

    response.headers["X-Content-Type-Options"] = "nosniff"

    response.headers["X-Frame-Options"] = "SAMEORIGIN"

    response.headers["Referrer-Policy"] = (
        "strict-origin-when-cross-origin"
    )

    if request.path.startswith(
        ("/api/", "/media/", "/preview/")
    ):

        response.headers["Cache-Control"] = "no-store"

        response.headers["X-Robots-Tag"] = (
            "noindex, nofollow"
        )

    return response


# ==========================================
# RATE LIMIT
# ==========================================

def rate_allowed():

    ip = request.remote_addr or "unknown"

    now = time.monotonic()

    with rate_lock:

        for key in list(rate_records):

            history = rate_records[key]

            while history and now - history[0] >= RATE_WINDOW:

                history.popleft()

            if not history:

                del rate_records[key]

        if ip not in rate_records:

            if len(rate_records) >= 5000:

                return False

            rate_records[ip] = deque()

        history = rate_records[ip]

        if len(history) >= RATE_LIMIT:

            return False

        history.append(now)

        return True


# ==========================================
# STORAGE MANAGEMENT
# ==========================================

def storage_size():

    total = 0

    for path in DOWNLOADS.iterdir():

        try:

            if path.is_file():

                total += path.stat().st_size

        except OSError:

            pass

    return total


def job_size(job_id):

    total = 0

    for path in DOWNLOADS.glob(job_id + "*"):

        try:

            if path.is_file():

                total += path.stat().st_size

        except OSError:

            pass

    return total


def remove_job(job_id):

    for path in DOWNLOADS.glob(job_id + "*"):

        try:

            if path.is_file():

                path.unlink(missing_ok=True)

        except OSError:

            pass


def cleanup_files():

    now = time.time()

    with active_lock:

        for path in DOWNLOADS.iterdir():

            try:

                if not path.is_file():

                    continue

                if any(
                    path.name.startswith(job)
                    for job in active_jobs
                ):

                    continue

                if now - path.stat().st_mtime > FILE_EXPIRY:

                    path.unlink(missing_ok=True)

            except OSError:

                pass


def cleanup_worker():

    while True:

        try:

            cleanup_files()

        except Exception:

            app.logger.exception("Cleanup failed")

        time.sleep(60)


@app.before_request
def initialize_cleanup():

    global cleanup_started

    with cleanup_lock:

        if cleanup_started:

            return

        thread = threading.Thread(
            target=cleanup_worker,
            daemon=True
        )

        thread.start()

        cleanup_started = True


# ==========================================
# INSTAGRAM URL VALIDATION
# ==========================================

def validate_instagram_url(raw_url):

    if not isinstance(raw_url, str):

        raise ValueError("Invalid Instagram link.")

    raw_url = raw_url.strip()

    if not raw_url or len(raw_url) > 2048:

        raise ValueError("Invalid Instagram link.")

    if not raw_url.lower().startswith(
        ("http://", "https://")
    ):

        raw_url = "https://" + raw_url

    parsed = urlparse(raw_url)

    if parsed.hostname not in ALLOWED_HOSTS:

        raise ValueError("Invalid Instagram domain.")

    if parsed.username or parsed.password:

        raise ValueError("Invalid Instagram link.")

    if parsed.port not in (None, 80, 443):

        raise ValueError("Invalid Instagram port.")

    path = parsed.path

    # Decode only the documented shape of the shared Highlight token.
    share_match = re.fullmatch(r"/s/([A-Za-z0-9_-]{1,100}={0,2})/?", path)
    if share_match:
        token = share_match.group(1).rstrip("=")
        try:
            decoded = base64.b64decode(
                token + "=" * (-len(token) % 4), altchars=b"-_", validate=True
            ).decode("ascii")
        except (ValueError, UnicodeError, binascii.Error):
            raise ValueError("Invalid Highlight share link.") from None
        match = re.fullmatch(r"highlight:([0-9]{1,30})", decoded)
        if not match:
            raise ValueError("Unsupported Instagram share link.")
        path = "/stories/highlights/" + match.group(1) + "/"

    post_match = re.fullmatch(
        r"/(p|reel|reels|tv)/"
        r"([A-Za-z0-9_-]{1,64})/?",
        path
    )

    story_match = re.fullmatch(
        r"/stories/([A-Za-z0-9._]{1,30})/"
        r"([0-9]{1,30})/?",
        path
    )

    highlight_match = re.fullmatch(
        r"/stories/highlights/"
        r"([0-9]{1,30})/?",
        path
    )

    audio_match = re.fullmatch(
        r"/reels/audio/"
        r"([0-9]{1,30})/?",
        path
    )

    if not any((
        post_match,
        story_match,
        highlight_match,
        audio_match
    )):

        raise ValueError(
            "Please enter a valid Instagram media link."
        )

    if post_match and post_match.group(1) == "reels":

        path = "/reel/" + post_match.group(2) + "/"

    # Preserve only the selector; discard unrelated tracking parameters.
    query = ""
    if highlight_match:
        values = parse_qs(parsed.query, keep_blank_values=True).get("story_media_id", [])
        if values:
            if len(values) != 1 or not re.fullmatch(r"[0-9]{1,30}(?:_[0-9]{1,30})?", values[0]):
                raise ValueError("Invalid Highlight media ID.")
            query = "?story_media_id=" + values[0]
    return "https://www.instagram.com" + path + query


# ==========================================
# SAFE CDN DOWNLOAD
# ==========================================

def validate_cdn_url(url):

    parsed = urlparse(url)

    host = (parsed.hostname or "").lower()

    if parsed.scheme != "https":

        raise ValueError("Invalid media protocol.")

    if parsed.username or parsed.password:

        raise ValueError("Invalid media URL.")

    if parsed.port not in (None, 443):

        raise ValueError("Invalid media port.")

    if not (
        host.endswith(".cdninstagram.com")
        or host.endswith(".fbcdn.net")
    ):

        raise ValueError("Invalid media host.")


class SafeRedirectHandler(HTTPRedirectHandler):

    def redirect_request(
        self,
        req,
        fp,
        code,
        msg,
        headers,
        newurl
    ):

        validate_cdn_url(newurl)

        return super().redirect_request(
            req,
            fp,
            code,
            msg,
            headers,
            newurl
        )


cdn_opener = build_opener(
    SafeRedirectHandler()
)


def download_cdn_file(
    url,
    path,
    max_size,
    expected_type,
    deadline
):

    validate_cdn_url(url)

    if max_size <= 0:

        raise ValueError("Download size limit reached.")

    req = Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0",
            "Accept-Encoding": "identity"
        }
    )

    total = 0

    try:

        with cdn_opener.open(
            req,
            timeout=15
        ) as response:

            validate_cdn_url(response.geturl())

            content_type = response.headers.get(
                "Content-Type", ""
            ).lower()

            if not content_type.startswith(expected_type):

                raise ValueError("Invalid media content.")

            length = response.headers.get(
                "Content-Length"
            )

            if length and int(length) > max_size:

                raise ValueError("Media is too large.")

            with path.open("wb") as output:

                while True:

                    if time.monotonic() > deadline:

                        raise TimeoutError(
                            "Download timed out."
                        )

                    chunk = response.read(65536)

                    if not chunk:

                        break

                    total += len(chunk)

                    if total > max_size:

                        raise ValueError(
                            "Media is too large."
                        )

                    output.write(chunk)

        if total == 0:

            raise ValueError("Empty media file.")

        return path

    except Exception:

        path.unlink(missing_ok=True)

        raise


# ==========================================
# ORIGINAL PHOTO DOWNLOAD
# ==========================================

def save_photo(
    url,
    base_path,
    remaining,
    deadline
):

    temporary = base_path.with_suffix(".tmp")

    download_cdn_file(
        url,
        temporary,
        min(MAX_IMAGE_SIZE, remaining),
        "image/",
        deadline
    )

    try:

        with warnings.catch_warnings():

            warnings.simplefilter(
                "error",
                Image.DecompressionBombWarning
            )

            with Image.open(temporary) as image:

                formats = {
                    "JPEG": ".jpg",
                    "PNG": ".png",
                    "WEBP": ".webp"
                }

                extension = formats.get(image.format)

                if not extension:

                    raise ValueError(
                        "Unsupported image format."
                    )

                if image.width * image.height > 25000000:

                    raise ValueError(
                        "Image dimensions are too large."
                    )

                image.verify()

            with Image.open(temporary) as image:

                image.load()

        final_path = base_path.with_suffix(extension)

        temporary.replace(final_path)

        return final_path

    except Exception:

        temporary.unlink(missing_ok=True)

        raise


# ==========================================
# VIDEO DOWNLOAD
# ==========================================

def save_video(
    url,
    base_path,
    remaining,
    deadline
):

    temporary = base_path.with_suffix(".tmp")

    download_cdn_file(
        url,
        temporary,
        min(MAX_VIDEO_SIZE, remaining),
        "video/",
        deadline
    )

    try:

        with temporary.open("rb") as file:

            header = file.read(32)

        if len(header) < 12 or header[4:8] != b"ftyp":

            raise ValueError(
                "Unsupported video format."
            )

        final_path = base_path.with_suffix(".mp4")

        temporary.replace(final_path)

        return final_path

    except Exception:

        temporary.unlink(missing_ok=True)

        raise


# ==========================================
# POST AND CAROUSEL EXTRACTION
# ==========================================

def download_post(shortcode, job_id, deadline):

    loader = instaloader.Instaloader(
        quiet=True,
        max_connection_attempts=1,
        request_timeout=15
    )

    files = []

    failed = 0

    total = 0

    try:

        post = instaloader.Post.from_shortcode(
            loader.context,
            shortcode
        )

        if post.typename == "GraphSidecar":

            nodes = post.get_sidecar_nodes()

        else:

            nodes = [post]

        for index, node in enumerate(nodes, start=1):

            if (
                index > MAX_ITEMS
                or time.monotonic() > deadline
            ):

                failed += 1

                break

            remaining = MAX_JOB_SIZE - total

            if remaining <= 0:

                failed += 1

                break

            base_path = DOWNLOADS / (
                f"{job_id}-{index}"
            )

            try:

                if node.is_video:

                    if not node.video_url:

                        raise ValueError(
                            "Video unavailable."
                        )

                    path = save_video(
                        node.video_url,
                        base_path,
                        remaining,
                        deadline
                    )

                else:

                    photo_url = (
                        node.display_url
                        if post.typename == "GraphSidecar"
                        else post.url
                    )

                    path = save_photo(
                        photo_url,
                        base_path,
                        remaining,
                        deadline
                    )

                total += path.stat().st_size

                files.append(path)

            except Exception as error:

                failed += 1

                app.logger.warning(
                    "Media item failed: %s",
                    type(error).__name__
                )

        return files, failed

    except Exception:

        remove_job(job_id)

        raise


# ==========================================
# YT-DLP FALLBACK
# ==========================================

def highlight_entry_matches(entry, media_id):
    """Match a resolved Instagram video by exact media ID or its shortcode."""
    if not isinstance(entry, dict) or entry.get("_type", "video") != "video":
        return False
    if not str(entry.get("extractor_key", "")).lower().startswith("instagram"):
        return False
    # Instagram shortcodes are base-64 representations of numeric media IDs.
    alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"
    number = int(media_id)
    shortcode = ""
    while number:
        number, remainder = divmod(number, 64)
        shortcode = alphabet[remainder] + shortcode
    entry_id = str(entry.get("id", ""))
    return bool(shortcode) and (
        entry_id == media_id or entry_id == shortcode
        or re.fullmatch(re.escape(media_id) + r"_[0-9]{1,30}", entry_id) is not None
    )


class InstagramAudienceRestricted(Exception):
    """Instagram explicitly reports an audience restriction."""


def download_available_media(
    url,
    job_id,
    deadline,
    audio_only=False
):

    parsed = urlparse(url)
    selected_media = parse_qs(parsed.query).get("story_media_id", [None])[0]
    selected_id = selected_media.split("_", 1)[0] if selected_media else None
    extraction_url = parsed._replace(query="", fragment="").geturl()

    def progress_hook(data):

        if time.monotonic() > deadline:

            raise RuntimeError(
                "Download timed out."
            )

        downloaded = data.get(
            "downloaded_bytes", 0
        ) or 0

        if downloaded > MAX_VIDEO_SIZE:

            raise RuntimeError(
                "File is too large."
            )

        if job_size(job_id) > MAX_JOB_SIZE:

            raise RuntimeError(
                "Job size limit reached."
            )

    options = {

        # Instagram may expose separate DASH video and audio streams.
        # Prefer a known audio/video pair, even when "best" also lists
        # progressive MP4 URLs with unknown codec information.
        # Keep progressive and genuinely silent video fallbacks.
        "format": (
            "bestaudio[ext=m4a]/bestaudio/best[ext=mp4]/best"
            if audio_only else (
                "bestvideo[ext=mp4][vcodec^=avc]+bestaudio[ext=m4a]/"
                "bestvideo[ext=mp4]+bestaudio[ext=m4a]/"
                "bestvideo[ext=mp4]+bestaudio/"
                "bestvideo+bestaudio/"
                "best[ext=mp4]/best/bestvideo[ext=mp4]/bestvideo"
                if FFMPEG else "best[ext=mp4]/best/bestvideo[ext=mp4]/bestvideo"
            )
        ),

        "outtmpl": str(
            DOWNLOADS /
            f"{job_id}-%(autonumber)03d.%(ext)s"
        ),

        "noplaylist": not urlparse(url).path.startswith(
            "/stories/highlights/"
        ),

        "playlistend": MAX_ITEMS,

        "quiet": True,

        "no_warnings": True,

        "socket_timeout": 15,

        "retries": 1,

        "fragment_retries": 1,

        "max_filesize": MAX_VIDEO_SIZE,

        "progress_hooks": [progress_hook],

        "restrictfilenames": True,

        "cachedir": False

    }

    if FFMPEG:
        # Use the same executable as the successful standalone FFmpeg tests,
        # including the executable bundled by imageio-ffmpeg on Windows.
        options["ffmpeg_location"] = str(Path(FFMPEG).resolve())
        if not audio_only:
            options["merge_output_format"] = "mp4"
            # The merger normally stream-copies both tracks. Keep video
            # untouched but encode the audio as AAC, matching the tested
            # merge and improving compatibility with MP4 players.
            options["postprocessor_args"] = {
                "merger+ffmpeg_o": [
                    "-c:a", "aac", "-b:a", "128k",
                    "-movflags", "+faststart"
                ]
            }

    try:

        with YoutubeDL(options) as ydl:

            if selected_id:
                # Resolve metadata first; never download the entire collection
                # as a fallback for a specific item.
                info = ydl.extract_info(extraction_url, download=False)
                if not isinstance(info, dict):
                    return []
                entries = info.get("entries") if info.get("_type") in ("playlist", "multi_video") else [info]
                matches = []
                for index, entry in enumerate(entries or []):
                    if index >= MAX_ITEMS or time.monotonic() > deadline:
                        return []
                    if highlight_entry_matches(entry, selected_id):
                        matches.append(entry)
                if len(matches) != 1:
                    return []
                if time.monotonic() > deadline:
                    return []
                ydl.process_ie_result(matches[0], download=True)
            else:
                ydl.extract_info(extraction_url, download=True)

    except Exception as error:

        app.logger.warning(
            "Media extraction failed: %s",
            type(error).__name__
        )

        remove_job(job_id)

        if isinstance(error, DownloadError):
            detail = str(error).lower().replace("’", "'")
            if (
                "this content isn't available to everyone" in detail
                or "it can't be seen by certain audiences" in detail
            ):
                raise InstagramAudienceRestricted() from None

        return []

    files = []

    total = 0

    allowed = VIDEO_EXTENSIONS | AUDIO_EXTENSIONS

    for path in sorted(
        DOWNLOADS.glob(job_id + "-*")
    ):

        if (
            not path.is_file()
            or path.suffix.lower() not in allowed
        ):

            path.unlink(missing_ok=True)

            continue

        size = path.stat().st_size

        if (
            size <= 0
            or size > MAX_VIDEO_SIZE
            or total + size > MAX_JOB_SIZE
        ):

            path.unlink(missing_ok=True)

            continue

        total += size

        files.append(path)

    if selected_id and len(files) != 1:
        remove_job(job_id)
        return []
    return files


# ==========================================
# AUDIO EXTRACTION
# ==========================================

def extract_audio(
    source,
    audio_format,
    audio_quality,
    job_id,
    deadline
):

    if not FFMPEG:
        return None

    remaining_time = deadline - time.monotonic()

    if remaining_time <= 0:
        return None

    remaining_size = min(
        MAX_AUDIO_SIZE,
        MAX_JOB_SIZE - job_size(job_id)
    )

    if remaining_size <= 0:
        return None

    output = DOWNLOADS / (
        source.stem +
        "-audio." +
        audio_format
    )

    command = [

        FFMPEG,

        "-nostdin",

        "-hide_banner",

        "-loglevel", "error",

        "-y",

        "-protocol_whitelist", "file",

        "-i", str(source),

        "-map", "0:a:0",

        "-vn",

        "-sn",

        "-dn",

        "-threads", "1"

    ]

    if audio_format == "mp3":

        command.extend([

            "-c:a", "libmp3lame",

            "-b:a", audio_quality + "k"

        ])

    else:

        command.extend([

            "-c:a", "aac",

            "-b:a", "192k",

            "-movflags", "+faststart"

        ])

    command.extend([

        "-fs", str(remaining_size),

        str(output)

    ])

    try:

        subprocess.run(

            command,

            stdout=subprocess.DEVNULL,

            stderr=subprocess.DEVNULL,

            timeout=min(45, remaining_time),

            check=True

        )

        if (
            not output.is_file()
            or output.stat().st_size <= 0
            or output.stat().st_size >= remaining_size
        ):

            raise RuntimeError(
                "Audio output is unavailable or too large."
            )

        # Check that the generated audio can be decoded.

        subprocess.run(

            [

                FFMPEG,

                "-nostdin",

                "-v", "error",

                "-xerror",

                "-protocol_whitelist", "file",

                "-i", str(output),

                "-f", "null",

                "-"

            ],

            stdout=subprocess.DEVNULL,

            stderr=subprocess.DEVNULL,

            timeout=min(15, max(0.1, deadline - time.monotonic())),

            check=True

        )

        return output

    except Exception:

        output.unlink(missing_ok=True)

        return None


# ==========================================
# RESPONSE ITEM CREATION
# ==========================================

def enrich_preview(item, job_id, deadline):
    """Best-effort local metadata and poster; never fail a valid download."""
    if not FFMPEG or item.get("type") not in {"video", "audio"}:
        return
    remaining = deadline - time.monotonic()
    if remaining <= 0.2:
        return
    source = DOWNLOADS / item["preview_url"].rsplit("/", 1)[-1]
    poster = None
    try:
        command = [FFMPEG, "-nostdin", "-hide_banner", "-loglevel", "info",
                   "-protocol_whitelist", "file", "-threads", "1", "-i", str(source)]
        if (item["type"] == "video"
                and job_size(job_id) + 524288 <= MAX_JOB_SIZE
                and storage_size() + 524288 <= MAX_STORAGE_SIZE):
            poster = DOWNLOADS / (source.stem + "-poster.jpg")
            command += ["-y", "-ss", "0.1", "-map", "0:v:0", "-an", "-sn", "-dn",
                        "-frames:v", "1", "-vf", "scale=480:480:force_original_aspect_ratio=decrease",
                        "-threads", "1", "-q:v", "5", "-f", "image2", "-update", "1", str(poster)]
        # Without an output, FFmpeg reports input metadata and exits nonzero.
        result = subprocess.run(command, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                                timeout=min(4, remaining), check=False)
        match = re.search(rb"Duration:\s*(\d+):(\d{2}):(\d{2}(?:\.\d+)?)", result.stderr)
        if match:
            hours, minutes, seconds = match.groups()
            duration = int(hours) * 3600 + int(minutes) * 60 + float(seconds)
            if 0 < duration <= 86400:
                item["duration_seconds"] = duration
        if poster is not None and result.returncode == 0 and poster.is_file():
            if 0 < poster.stat().st_size <= 524288:
                with Image.open(poster) as image:
                    image.verify()
                item["poster_url"] = f"/preview/{poster.name}"
    except Exception:
        pass
    finally:
        if poster is not None and "poster_url" not in item:
            try:
                poster.unlink(missing_ok=True)
            except OSError:
                pass


def create_media_item(path, index):

    extension = path.suffix.lower()

    if extension in IMAGE_EXTENSIONS:

        media_type = "photo"

    elif extension in AUDIO_EXTENSIONS:

        media_type = "audio"

    else:

        media_type = "video"

    item = {

        "name": f"Media {index}",

        "type": media_type,

        "format": extension.lstrip("."),

        "size_bytes": path.stat().st_size,

        "download_url": f"/media/{path.name}",

        "preview_url": f"/preview/{path.name}"

    }
    if media_type == "photo":
        try:
            with Image.open(path) as image:
                width, height = image.size
                if image.getexif().get(274) in (5, 6, 7, 8):
                    width, height = height, width
                item.update(width=width, height=height)
        except Exception:
            pass  # Metadata failure must not prevent the download.
    return item


# ==========================================
# ZIP CREATION
# ==========================================

def create_zip(files, filename):

    archive = DOWNLOADS / filename

    required = sum(
        path.stat().st_size
        for path in files
    )

    if storage_size() + required + 65536 > MAX_STORAGE_SIZE:

        raise RuntimeError(
            "Not enough temporary storage."
        )

    try:

        with zipfile.ZipFile(

            archive,

            "w",

            compression=zipfile.ZIP_STORED

        ) as zip_file:

            for index, path in enumerate(
                files,
                start=1
            ):

                extension = path.suffix.lower()

                if extension in IMAGE_EXTENSIONS:

                    kind = "photo"

                elif extension in AUDIO_EXTENSIONS:

                    kind = "audio"

                else:

                    kind = "video"

                zip_file.write(

                    path,

                    arcname=(
                        f"{kind}-{index}{extension}"
                    )

                )

        return archive

    except Exception:

        archive.unlink(missing_ok=True)

        raise


# ==========================================
# HOMEPAGE
# ==========================================

@app.route("/")
def home():

    return render_template("index.html")


def seo_downloader(slug):
    return render_template("downloader.html", tool=TOOLS[slug])


for slug, tool in TOOLS.items():
    app.add_url_rule(
        tool["path"],
        endpoint="seo_" + slug.replace("-", "_"),
        view_func=lambda slug=slug: seo_downloader(slug),
        methods=["GET"]
    )


# ==========================================
# DOWNLOAD API
# ==========================================

@app.route("/api/download", methods=["POST"])
def download():

    data = request.get_json(silent=True)

    if not isinstance(data, dict):

        return jsonify(
            error="Invalid request."
        ), 400

    if data.get("permission_confirmed") is not True:

        return jsonify(
            error="Please confirm content permission."
        ), 400

    try:

        url = validate_instagram_url(
            data.get("url")
        )

    except ValueError as error:

        return jsonify(
            error=str(error)
        ), 400

    selected_type = data.get("type", "Reel")

    allowed_types = {

        "Reel",

        "Post",

        "Video",

        "Story",

        "Highlight",

        "Audio",
        "ReelAudio"

    }

    if not isinstance(selected_type, str) or selected_type not in allowed_types:

        return jsonify(
            error="Invalid media type."
        ), 400

    audio_only = (

        data.get("audio_only") is True

        or selected_type in ("Audio", "ReelAudio")

    )

    include_audio = (

        data.get("include_audio") is True

        or audio_only

    )

    audio_format = data.get(
        "audio_format",
        "mp3"
    )

    audio_quality = str(
        data.get("audio_quality", "192")
    )

    if audio_format not in ("mp3", "m4a"):

        return jsonify(
            error="Invalid audio format."
        ), 400

    if (
        audio_format == "mp3"
        and audio_quality not in ("128", "192", "320")
    ):

        return jsonify(
            error="Invalid audio quality."
        ), 400

    if urlparse(url).path.startswith("/reels/audio/"):
        return jsonify(error=(
            "Direct Instagram audio pages are not supported by the current extractor. "
            "Use an authorized Reel or video link containing the audio instead."
        )), 422

    if selected_type == "ReelAudio" and not re.fullmatch(
        r"/reel/[A-Za-z0-9_-]{1,64}/?", urlparse(url).path
    ):
        return jsonify(error="Reel Audio requires an authorized Instagram Reel link (/reel/...)."), 400

    if audio_only and not FFMPEG:

        return jsonify(
            error="Audio conversion is temporarily unavailable."
        ), 503

    if not rate_allowed():

        return jsonify(
            error="Too many requests. Please wait one minute."
        ), 429

    if not download_slots.acquire(blocking=False):

        return jsonify(
            error="Server is busy. Please try again shortly."
        ), 503

    job_id = uuid.uuid4().hex

    deadline = time.monotonic() + 130

    success = False

    with active_lock:

        active_jobs.add(job_id)

    try:

        cleanup_files()

        if storage_size() + MAX_JOB_SIZE * 2 > MAX_STORAGE_SIZE:

            return jsonify(
                error="Temporary server storage is busy."
            ), 503

        parsed = urlparse(url)

        files = []

        failed = 0

        audio_warning = ""

        warnings_list = []

        # Direct post and carousel extraction.

        if parsed.path.startswith("/p/"):

            try:

                shortcode = parsed.path.split("/")[2]

                files, failed = download_post(
                    shortcode,
                    job_id,
                    deadline
                )

            except Exception as error:

                app.logger.warning(
                    "Post extraction failed: %s",
                    type(error).__name__
                )

                remove_job(job_id)

        # Fallback for reels, videos, stories,
        # highlights and accessible audio sources.

        if not files:

            files = download_available_media(

                url,

                job_id,

                deadline,

                audio_only=audio_only

            )

        if not files:

            if parsed.path.startswith(
                "/stories/highlights/"
            ):

                message = (
                    "The selected Highlight item could not be verified or downloaded. "
                    "No other items were downloaded."
                    if parse_qs(parsed.query).get("story_media_id")
                    else "Highlight unavailable or restricted."
                )

            elif parsed.path.startswith("/stories/"):

                message = (
                    "Story unavailable, expired or requires Instagram login. "
                    "This service cannot access login-restricted Stories."
                )

            elif audio_only:

                message = (
                    "An accessible audio source could not be found."
                )

            else:

                message = (
                    "Instagram media unavailable. "
                    "Please try another authorized public post."
                )

            return jsonify(
                error=message
            ), 422

        if job_size(job_id) > MAX_JOB_SIZE:

            return jsonify(
                error="Total download size is too large."
            ), 413

        items = []

        audio_items = []

        audio_files = []

        media_files = []

        audio_failures = 0

        # Process each media item.

        for index, path in enumerate(
            files,
            start=1
        ):

            extension = path.suffix.lower()

            item = create_media_item(
                path,
                index
            )

            if extension not in AUDIO_EXTENSIONS:

                media_files.append(path)

            # Extract available audio.

            if include_audio and extension in (
                VIDEO_EXTENSIONS | AUDIO_EXTENSIONS
            ):

                audio_path = extract_audio(

                    path,

                    audio_format,

                    audio_quality,

                    job_id,

                    deadline

                )

                if audio_path:

                    audio_item = create_media_item(
                        audio_path,
                        index
                    )

                    audio_item["type"] = "audio"

                    audio_items.append(audio_item)

                    audio_files.append(audio_path)

                    item["audio"] = audio_item

                    item["audio_tracks"] = [
                        audio_item
                    ]

                else:

                    audio_failures += 1

            if not audio_only and extension not in AUDIO_EXTENSIONS:

                items.append(item)

        # Ordinary photo-only posts have no extracted audio stream to warn about.
        # Keep warnings for video/audio sources and explicit audio-only requests.
        if include_audio and (audio_only or any(
            path.suffix.lower() in (VIDEO_EXTENSIONS | AUDIO_EXTENSIONS)
            for path in files
        )):

            if not FFMPEG:

                audio_warning = (
                    "Audio conversion is temporarily unavailable."
                )

            elif not audio_files:

                audio_warning = (
                    "No separate audio track could be extracted."
                )

            elif audio_failures:

                audio_warning = (
                    "Audio could not be extracted from some media."
                )

        if audio_only:

            if not audio_files:

                return jsonify(
                    error=(
                        "No accessible audio track "
                        "could be converted."
                    )
                ), 422

            items = audio_items

            main_files = audio_files

            # Remove source files in audio-only mode.

            for path in files:

                path.unlink(missing_ok=True)

        else:

            main_files = media_files

            if not main_files and audio_files:

                main_files = audio_files

                items = audio_items

        if not main_files:

            return jsonify(
                error="No downloadable media was found."
            ), 422

        if failed:

            warnings_list.append(
                "Some media items could not be downloaded."
            )

        audio_zip_url = None

        # Main download or ZIP.

        if len(main_files) > 1:

            try:

                archive = create_zip(

                    main_files,

                    f"{job_id}.zip"

                )

                download_url = f"/media/{archive.name}"

                filename = (
                    "instadownload-dr-audio.zip"
                    if audio_only
                    else "instadownload-dr-media.zip"
                )

                if audio_only:

                    audio_zip_url = download_url

            except Exception:

                download_url = (
                    f"/media/{main_files[0].name}"
                )

                filename = (
                    "instadownload-dr"
                    + main_files[0].suffix
                )

                warnings_list.append(
                    "ZIP unavailable. Download files individually."
                )

        else:

            download_url = (
                f"/media/{main_files[0].name}"
            )

            filename = (
                "instadownload-dr"
                + main_files[0].suffix
            )

        # Separate audio ZIP.

        if not audio_only and len(audio_files) > 1:

            try:

                audio_archive = create_zip(

                    audio_files,

                    f"{job_id}-audio.zip"

                )

                audio_zip_url = (
                    f"/media/{audio_archive.name}"
                )

            except Exception:

                warnings_list.append(
                    "Audio ZIP unavailable. Download audio individually."
                )

        # Optional preview enrichment, bounded across the entire request.
        # Audio items are shared with nested audio references in the response.
        preview_deadline = min(deadline, time.monotonic() + 8)
        seen_previews = set()
        for preview_item in items + audio_items:
            key = preview_item.get("preview_url")
            if key not in seen_previews:
                seen_previews.add(key)
                enrich_preview(preview_item, job_id, preview_deadline)

        # Reset expiry after processing.

        for path in DOWNLOADS.glob(job_id + "*"):

            if path.is_file():

                os.utime(path, None)

        result = {

            "message": "Download Ready",

            "download_url": download_url,

            "filename": filename,

            "count": len(main_files),

            "items": items,

            "audio_items": audio_items,

            "audio_count": len(audio_items),

            "audio_zip_url": audio_zip_url,

            "audio_warning": audio_warning,

            "failed_count": failed,

            "audio_failed_count": audio_failures,

            # Partial describes the requested primary media, not optional audio
            # or ZIP packaging. Those have their own warning fields.
            "partial": bool(failed or (audio_only and audio_failures)),

            "expires_in": FILE_EXPIRY

        }

        if warnings_list:

            result["warning"] = " ".join(
                warnings_list
            )

        success = True

        return jsonify(result)

    except InstagramAudienceRestricted:

        return jsonify(error=(
            "This content is restricted by Instagram for certain audiences. "
            "Our service cannot access it. Please try another authorized public post."
        )), 422

    except Exception:

        app.logger.exception(
            "Download processing failed"
        )

        return jsonify(
            error="Download failed. Please try again."
        ), 500

    finally:

        if not success:

            remove_job(job_id)

        with active_lock:

            active_jobs.discard(job_id)

        download_slots.release()


# ==========================================
# MEDIA FILE VALIDATION
# ==========================================

def get_media_path(filename):

    pattern = (

        r"[a-f0-9]{32}"

        r"(?:-[0-9]+)?"

        r"(?:-audio|-poster)?"

        r"\.(jpg|jpeg|png|webp|mp4|webm|mp3|m4a|zip)"

    )

    if not re.fullmatch(pattern, filename):

        return None

    path = DOWNLOADS / filename

    try:

        if not path.is_file() or path.is_symlink():

            return None

        if time.time() - path.stat().st_mtime > FILE_EXPIRY:

            return None

    except OSError:

        return None

    return path


# ==========================================
# MEDIA DOWNLOAD
# ==========================================

@app.route("/media/<filename>")
def media(filename):

    path = get_media_path(filename)

    if path is None:

        return jsonify(
            error="File not found or expired."
        ), 404

    try:

        return send_file(

            path,

            as_attachment=True,

            download_name=(
                "instadownload-dr-" + path.name
            ),

            max_age=0

        )

    except FileNotFoundError:

        return jsonify(
            error="File expired."
        ), 404


# ==========================================
# MEDIA AND AUDIO PREVIEW
# ==========================================

@app.route("/preview/<filename>")
def preview(filename):

    path = get_media_path(filename)

    if path is None:

        return jsonify(
            error="File not found or expired."
        ), 404

    allowed = (

        IMAGE_EXTENSIONS

        | VIDEO_EXTENSIONS

        | AUDIO_EXTENSIONS

    )

    if path.suffix.lower() not in allowed:

        return jsonify(
            error="Preview unavailable."
        ), 400

    try:

        return send_file(

            path,

            conditional=True,

            max_age=0

        )

    except FileNotFoundError:

        return jsonify(
            error="File expired."
        ), 404


# ==========================================
# SEO FILES
# ==========================================

@app.route("/sitemap.xml")
def sitemap():

    return send_from_directory(

        app.root_path,

        "sitemap.xml",

        mimetype="application/xml"

    )


@app.route("/robots.txt")
def robots():

    return send_from_directory(

        app.root_path,

        "robots.txt",

        mimetype="text/plain"

    )


# ==========================================
# LEGAL PAGES
# ==========================================

@app.route("/about")
def about_page():

    return render_template(

        "page.html",

        title="About Us",

        page="about"

    )


@app.route("/privacy")
def privacy_page():

    return render_template(

        "page.html",

        title="Privacy Policy",

        page="privacy"

    )


@app.route("/contact")
def contact_page():

    return render_template(

        "page.html",

        title="Contact Us",

        page="contact"

    )


@app.route("/terms")
def terms_page():

    return render_template(

        "page.html",

        title="Terms and Conditions",

        page="terms"

    )


@app.route("/dmca")
def dmca_page():

    return render_template(

        "page.html",

        title="Copyright and DMCA Policy",

        page="dmca"

    )


# ==========================================
# IMAGE TOOLS
# ==========================================

@app.route("/image-compressor")
def image_compressor():

    return render_template(
        "compressor.html"
    )


@app.route("/image-resizer")
def image_resizer():

    return render_template(
        "resizer.html"
    )

@app.route("/instagram-bio-generator")
def instagram_bio_generator():
    return render_template("bio-generator.html")

@app.route("/stylish-name-generator")
def stylish_name_generator():
    return render_template("stylish-name-generator.html")

@app.route("/creative-tools")
def creative_home():
    return render_template("creative-home.html")
# ==========================================
# SERVER HEALTH
# ==========================================

@app.route("/health")
def health():

    return jsonify({

        "status": "ok",
        "version": "4.3.1",
        "seo_tools": len(TOOLS),
        "audio_conversion_available": bool(FFMPEG)

    })


# ==========================================
# ERROR HANDLING
# ==========================================

@app.errorhandler(413)
def request_too_large(error):

    return jsonify(
        error="Request is too large."
    ), 413


# ==========================================
# START APPLICATION
# ==========================================

if __name__ == "__main__":

    app.run(

        host="0.0.0.0",

        port=int(
            os.environ.get("PORT", 5000)
        ),

        debug=False

    )

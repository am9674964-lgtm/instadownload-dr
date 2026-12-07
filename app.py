
import os
import re
import uuid
import time
import zipfile
import threading
import warnings
import instaloader

from pathlib import Path
from collections import deque
from urllib.parse import urlparse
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


app = Flask(__name__)

app.config["MAX_CONTENT_LENGTH"] = 16384

# ==========================================
# CONFIGURATION
# ==========================================

DOWNLOADS = Path(__file__).resolve().parent / "downloads"
DOWNLOADS.mkdir(exist_ok=True)

ALLOWED_HOSTS = {
    "instagram.com",
    "www.instagram.com",
    "m.instagram.com"
}

IMAGE_EXTENSIONS = {
    ".jpg", ".jpeg", ".png", ".webp"
}

VIDEO_EXTENSIONS = {
    ".mp4", ".webm"
}

MAX_IMAGE_SIZE = 25 * 1024 * 1024
MAX_VIDEO_SIZE = 100 * 1024 * 1024
MAX_JOB_SIZE = 150 * 1024 * 1024
MAX_STORAGE_SIZE = 500 * 1024 * 1024

FILE_EXPIRY = 600
MAX_ITEMS = 20

Image.MAX_IMAGE_PIXELS = 25000000

download_slots = threading.BoundedSemaphore(1)

active_jobs = set()
active_lock = threading.Lock()

rate_lock = threading.Lock()
rate_records = {}

RATE_LIMIT = 6
RATE_WINDOW = 60

cleanup_lock = threading.Lock()
cleanup_started = False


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
# RATE LIMITING
# ==========================================

def rate_allowed():

    # Do not trust arbitrary forwarded IP headers.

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
# TEMPORARY FILE CLEANUP
# ==========================================

def cleanup_files():

    now = time.time()

    with active_lock:

        for file in DOWNLOADS.iterdir():

            try:

                if not file.is_file():
                    continue

                if any(
                    file.name.startswith(job)
                    for job in active_jobs
                ):
                    continue

                if now - file.stat().st_mtime > FILE_EXPIRY:
                    file.unlink(missing_ok=True)

            except OSError:
                pass


def cleanup_worker():

    while True:

        try:
            cleanup_files()

        except Exception:
            app.logger.exception("Cleanup failed")

        time.sleep(60)


def start_cleanup():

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


@app.before_request
def initialize_cleanup():

    start_cleanup()


def storage_size():

    total = 0

    for file in DOWNLOADS.iterdir():

        try:

            if file.is_file():
                total += file.stat().st_size

        except OSError:
            pass

    return total


def remove_job(job_id):

    for file in DOWNLOADS.glob(job_id + "*"):

        try:

            if file.is_file():
                file.unlink(missing_ok=True)

        except OSError:
            pass


# ==========================================
# INSTAGRAM URL VALIDATION
# ==========================================

def validate_instagram_url(raw_url):

    if not isinstance(raw_url, str):
        raise ValueError("Invalid Instagram link.")

    raw_url = raw_url.strip()

    if not raw_url or len(raw_url) > 2048:
        raise ValueError("Invalid Instagram link.")

    match = re.search(
        r"(?:https?://)?(?:www\.|m\.)?"
        r"instagram\.com/[^\s<>\"']+",
        raw_url,
        re.IGNORECASE
    )

    if not match:
        raise ValueError(
            "Please paste a valid Instagram link."
        )

    url = match.group(0)

    if not url.lower().startswith(
        ("http://", "https://")
    ):
        url = "https://" + url

    parsed = urlparse(url)

    if parsed.hostname not in ALLOWED_HOSTS:
        raise ValueError("Invalid Instagram domain.")

    if parsed.username or parsed.password:
        raise ValueError("Invalid Instagram link.")

    if parsed.port not in (None, 443, 80):
        raise ValueError("Invalid Instagram port.")

    path = parsed.path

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

    if not post_match and not story_match:
        raise ValueError(
            "Please use a direct Post, Reel or Story link."
        )

    if post_match and post_match.group(1) == "reels":

        path = "/reel/" + post_match.group(2) + "/"

    return "https://www.instagram.com" + path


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


cdn_opener = build_opener(SafeRedirectHandler())


def download_cdn_file(
    url,
    path,
    max_size,
    expected_type
):

    validate_cdn_url(url)

    req = Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0",
            "Accept-Encoding": "identity"
        }
    )

    total = 0

    deadline = time.monotonic() + 45

    try:

        with cdn_opener.open(req, timeout=15) as response:

            validate_cdn_url(response.geturl())

            content_type = response.headers.get(
                "Content-Type", ""
            ).lower()

            if not content_type.startswith(expected_type):
                raise ValueError("Invalid media content.")

            content_length = response.headers.get(
                "Content-Length"
            )

            if content_length:

                if int(content_length) > max_size:
                    raise ValueError("Media is too large.")

            with path.open("wb") as output:

                while True:

                    if time.monotonic() > deadline:
                        raise TimeoutError(
                            "Media download timed out."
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
# ORIGINAL QUALITY PHOTO DOWNLOAD
# ==========================================

def save_photo(url, base_path, max_size):

    temporary = base_path.with_suffix(".tmp")

    download_cdn_file(
        url,
        temporary,
        min(MAX_IMAGE_SIZE, max_size),
        "image/"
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
# VIDEO DOWNLOAD FROM CDN
# ==========================================

def save_video(url, base_path, max_size):

    temporary = base_path.with_suffix(".tmp")

    download_cdn_file(
        url,
        temporary,
        min(MAX_VIDEO_SIZE, max_size),
        "video/"
    )

    try:

        with temporary.open("rb") as file:

            header = file.read(32)

        if len(header) < 12 or header[4:8] != b"ftyp":
            raise ValueError("Unsupported video format.")

        final_path = base_path.with_suffix(".mp4")

        temporary.replace(final_path)

        return final_path

    except Exception:

        temporary.unlink(missing_ok=True)

        raise


# ==========================================
# PHOTO AND CAROUSEL EXTRACTION
# ==========================================

def download_post(shortcode, job_id):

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

            if index > MAX_ITEMS:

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

                    video_url = node.video_url

                    if not video_url:
                        raise ValueError(
                            "Video unavailable."
                        )

                    path = save_video(
                        video_url,
                        base_path,
                        remaining
                    )

                else:

                    if post.typename == "GraphSidecar":

                        photo_url = node.display_url

                    else:

                        photo_url = post.url

                    path = save_photo(
                        photo_url,
                        base_path,
                        remaining
                    )

                total += path.stat().st_size

                files.append(path)

            except Exception as error:

                failed += 1

                app.logger.warning(
                    "Carousel item failed: %s",
                    type(error).__name__
                )

        return files, failed

    except Exception:

        remove_job(job_id)

        raise


# ==========================================
# YT-DLP VIDEO FALLBACK
# ==========================================

def download_video(url, job_id):

    deadline = time.monotonic() + 60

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
                "Video is too large."
            )

    options = {
        "format": "best[ext=mp4]/best",
        "outtmpl": str(
            DOWNLOADS / f"{job_id}.%(ext)s"
        ),
        "noplaylist": True,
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

    try:

        with YoutubeDL(options) as ydl:

            ydl.extract_info(
                url,
                download=True
            )

    except Exception as error:

        app.logger.warning(
            "Video extraction failed: %s",
            type(error).__name__
        )

        remove_job(job_id)

        return []

    files = []

    for file in DOWNLOADS.glob(job_id + ".*"):

        if file.suffix.lower() not in VIDEO_EXTENSIONS:

            file.unlink(missing_ok=True)

            continue

        if (
            not file.is_file()
            or file.stat().st_size == 0
            or file.stat().st_size > MAX_VIDEO_SIZE
        ):

            file.unlink(missing_ok=True)

            continue

        files.append(file)

    return files


# ==========================================
# HOMEPAGE
# ==========================================

@app.route("/")
def home():

    return render_template("index.html")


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

    try:

        url = validate_instagram_url(
            data.get("url")
        )

    except ValueError as error:

        return jsonify(
            error=str(error)
        ), 400

    if not rate_allowed():

        return jsonify(
            error="Too many requests. Please wait one minute."
        ), 429

    if not download_slots.acquire(blocking=False):

        return jsonify(
            error="Server is busy. Please try again shortly."
        ), 503

    job_id = uuid.uuid4().hex

    success = False

    with active_lock:

        active_jobs.add(job_id)

    try:

        cleanup_files()

        if storage_size() + MAX_JOB_SIZE * 2 > MAX_STORAGE_SIZE:

            return jsonify(
                error="Server storage is temporarily busy."
            ), 503

        parsed = urlparse(url)

        files = []
        failed = 0

        if parsed.path.startswith("/p/"):

            try:

                shortcode = parsed.path.split("/")[2]

                files, failed = download_post(
                    shortcode,
                    job_id
                )

            except Exception as error:

                app.logger.warning(
                    "Post extraction failed: %s",
                    type(error).__name__
                )

                remove_job(job_id)

        if not files:

            files = download_video(
                url,
                job_id
            )

        if not files:

            if parsed.path.startswith("/stories/"):

                return jsonify(
                    error="Story unavailable or login required."
                ), 422

            return jsonify(
                error=(
                    "Instagram media unavailable. "
                    "Please try another authorized public post."
                )
            ), 422

        total = sum(
            file.stat().st_size
            for file in files
        )

        if total > MAX_JOB_SIZE:

            return jsonify(
                error="Total download size is too large."
            ), 413

        items = []

        for index, file in enumerate(files, start=1):

            is_photo = (
                file.suffix.lower() in IMAGE_EXTENSIONS
            )

            items.append({
                "name": f"Media {index}",
                "type": "photo" if is_photo else "video",
                "download_url": f"/media/{file.name}",
                "preview_url": f"/preview/{file.name}"
            })

        if len(files) > 1:

            archive = DOWNLOADS / f"{job_id}.zip"

            with zipfile.ZipFile(
                archive,
                "w",
                compression=zipfile.ZIP_STORED
            ) as z:

                for index, file in enumerate(
                    files,
                    start=1
                ):

                    media_type = (
                        "photo"
                        if file.suffix.lower() in IMAGE_EXTENSIONS
                        else "video"
                    )

                    z.write(
                        file,
                        arcname=(
                            f"{media_type}-{index}"
                            f"{file.suffix}"
                        )
                    )

            filename = "instadownload-dr-media.zip"

            download_url = f"/media/{archive.name}"

        else:

            filename = (
                "instadownload-dr" + files[0].suffix
            )

            download_url = f"/media/{files[0].name}"

        # Start expiry period after processing finishes.

        for file in DOWNLOADS.glob(job_id + "*"):

            if file.is_file():
                os.utime(file, None)

        result = {
            "message": "Download Ready",
            "download_url": download_url,
            "filename": filename,
            "count": len(files),
            "items": items,
            "failed_count": failed,
            "partial": failed > 0,
            "expires_in": FILE_EXPIRY
        }

        if failed:

            result["warning"] = (
                "Some media items could not be downloaded."
            )

        success = True

        return jsonify(result)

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

    if not re.fullmatch(
        r"[a-f0-9]{32}(-[0-9]+)?"
        r"\.(jpg|jpeg|png|webp|mp4|webm|zip)",
        filename
    ):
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
# DOWNLOAD FILE DELIVERY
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
# PHOTO AND VIDEO PREVIEW
# ==========================================

@app.route("/preview/<filename>")
def preview(filename):

    path = get_media_path(filename)

    if path is None:

        return jsonify(
            error="File not found or expired."
        ), 404

    if path.suffix.lower() not in (
        IMAGE_EXTENSIONS | VIDEO_EXTENSIONS
    ):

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

    return render_template("compressor.html")


@app.route("/image-resizer")
def image_resizer():

    return render_template("resizer.html")


# ==========================================
# REQUEST ERROR HANDLING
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
        port=int(os.environ.get("PORT", 5000)),
        debug=False
    )

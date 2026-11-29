import os
import re
import uuid
import time
from pathlib import Path
from urllib.parse import urlparse
from urllib.request import Request, urlopen
from html.parser import HTMLParser
from flask import Flask, request, jsonify, send_file, render_template
from yt_dlp import YoutubeDL

app = Flask(__name__)

DOWNLOADS = Path(__file__).resolve().parent / "downloads"
DOWNLOADS.mkdir(exist_ok=True)

ALLOWED_HOSTS = {
    "instagram.com",
    "www.instagram.com",
    "m.instagram.com"
}

class PhotoParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.image = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "meta" and attrs.get("property") == "og:image":
            self.image = attrs.get("content")


def download_photo(url, job_id):
    req = Request(url, headers={
        "User-Agent": "Mozilla/5.0"
    })

    with urlopen(req, timeout=15) as response:
        html = response.read(3000000).decode(
            "utf-8", errors="ignore"
        )

    parser = PhotoParser()
    parser.feed(html)

    if not parser.image:
        return None

    parsed = urlparse(parser.image)
    host = parsed.hostname or ""

    if parsed.scheme != "https":
        return None

    if not (
        host.endswith(".cdninstagram.com")
        or host.endswith(".fbcdn.net")
    ):
        return None

    req = Request(parser.image, headers={
        "User-Agent": "Mozilla/5.0"
    })

    with urlopen(req, timeout=15) as response:
        content_type = response.headers.get(
            "Content-Type", ""
        )

        extensions = {
            "image/jpeg": ".jpg",
            "image/png": ".png",
            "image/webp": ".webp"
        }

        ext = extensions.get(
            content_type.split(";")[0]
        )

        if not ext:
            return None

        data = response.read(25000001)

        if len(data) > 25000000:
            return None

    path = DOWNLOADS / f"{job_id}{ext}"
    path.write_bytes(data)

    return path


@app.route("/")
def home():
    return render_template("index.html")


@app.route("/api/download", methods=["POST"])
def download():

    data = request.get_json(silent=True) or {}
    url = data.get("url", "").strip()

    try:
        parsed = urlparse(url)

        if (
            parsed.scheme != "https"
            or parsed.hostname not in ALLOWED_HOSTS
            or not parsed.path.startswith(
                ("/p/", "/reel/", "/reels/", "/stories/", "/tv/")
            )
        ):
            raise ValueError()

    except Exception:
        return jsonify({
            "error": "Invalid Instagram URL"
        }), 400

    # Remove unnecessary tracking parameters
    url = "https://www.instagram.com" + parsed.path

    # Delete old download files
    for file in DOWNLOADS.iterdir():
        try:
            if time.time() - file.stat().st_mtime > 600:
                file.unlink()
        except OSError:
            pass

    job_id = uuid.uuid4().hex

    options = {
        "format": "best[ext=mp4]/best",
        "outtmpl": str(
            DOWNLOADS / f"{job_id}.%(ext)s"
        ),
        "noplaylist": True,
        "quiet": True,
        "socket_timeout": 15,
        "retries": 1,
        "max_filesize": 100 * 1024 * 1024
    }

    try:
        with YoutubeDL(options) as ydl:
            ydl.extract_info(url, download=True)

    except Exception as error:
        app.logger.warning(
            "Instagram extraction failed: %s",
            type(error).__name__
        )

    files = [
        file for file in DOWNLOADS.glob(job_id + ".*")
        if file.suffix.lower() in (
            ".mp4", ".webm", ".jpg",
            ".jpeg", ".png", ".webp"
        )
    ]

    # Photo Post fallback
    if not files and parsed.path.startswith("/p/"):
        try:
            photo = download_photo(url, job_id)

            if photo:
                files = [photo]

        except Exception:
            pass

    if not files:

        if parsed.path.startswith("/stories/"):
            return jsonify({
                "error": (
                    "Story unavailable. Instagram may "
                    "require login or the story has expired."
                )
            }), 422

        return jsonify({
            "error": (
                "Download unavailable. Instagram may "
                "have restricted access to this media."
            )
        }), 422

    file = files[0]

    return jsonify({
        "message": "Download Ready",
        "download_url": f"/download/{job_id}",
        "filename": "instadownload-dr" + file.suffix
    })


@app.route("/download/<job_id>")
def get_file(job_id):

    if not re.fullmatch(r"[a-f0-9]{32}", job_id):
        return jsonify({"error": "Invalid ID"}), 400

    files = [
        file for file in DOWNLOADS.glob(job_id + ".*")
        if file.suffix.lower() in (
            ".mp4", ".webm", ".jpg",
            ".jpeg", ".png", ".webp"
        )
    ]

    if not files:
        return jsonify({"error": "File not found"}), 404

    return send_file(
        files[0],
        as_attachment=True,
        download_name="instadownload-dr" + files[0].suffix
    )


if __name__ == "__main__":
    app.run(
        host="0.0.0.0",
        port=int(os.environ.get("PORT", 10000)),
        debug=False
    )

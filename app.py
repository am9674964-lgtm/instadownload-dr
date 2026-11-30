
import os
import re
import uuid
import time
import zipfile
import instaloader

from pathlib import Path
from urllib.parse import urlparse
from urllib.request import Request, urlopen
from PIL import Image
from flask import Flask, request, jsonify
from flask import send_from_directory
from yt_dlp import YoutubeDL
from flask import render_template
app = Flask(__name__)

DOWNLOADS = Path(__file__).resolve().parent / "downloads"
DOWNLOADS.mkdir(exist_ok=True)

ALLOWED_HOSTS = {
    "instagram.com",
    "www.instagram.com",
    "m.instagram.com"
}


def save_photo(url, path):

    parsed = urlparse(url)
    host = parsed.hostname or ""

    if parsed.scheme != "https":
        raise ValueError("Invalid image URL")

    if not (
        host.endswith(".cdninstagram.com")
        or host.endswith(".fbcdn.net")
    ):
        raise ValueError("Invalid image host")

    req = Request(url, headers={
        "User-Agent": "Mozilla/5.0"
    })

    with urlopen(req, timeout=20) as response:

        content_type = response.headers.get(
            "Content-Type", ""
        )

        if not content_type.startswith("image/"):
            raise ValueError("Invalid image")

        data = response.read(25000001)

        if len(data) > 25000000:
            raise ValueError("Image too large")

    path.write_bytes(data)

    try:
        with Image.open(path) as image:
            image.verify()

        with Image.open(path) as image:
            image.load()
            image.convert("RGB").save(
                path,
                format="JPEG",
                quality=98
            )

    except Exception:
        path.unlink(missing_ok=True)
        raise

    return path


def download_post(shortcode, job_id):

    loader = instaloader.Instaloader(
        quiet=True,
        max_connection_attempts=1,
        request_timeout=15
    )

    post = instaloader.Post.from_shortcode(
        loader.context,
        shortcode
    )

    files = []

    if post.typename == "GraphSidecar":

        for index, node in enumerate(
            post.get_sidecar_nodes(), start=1
        ):

            if not node.is_video:

                path = DOWNLOADS / (
                    f"{job_id}-{index}.jpg"
                )

                save_photo(node.display_url, path)
                files.append(path)

    elif not post.is_video:

        path = DOWNLOADS / f"{job_id}-1.jpg"

        save_photo(post.url, path)
        files.append(path)

    return files


@app.route("/")
def home():
    return render_template("index.html")


@app.route("/api/download", methods=["POST"])
def download():

    
    data = request.get_json(silent=True) or {}
    raw_url = str(data.get("url") or "").strip()

    match = re.search(
        r"(?:https?://)?(?:www\.|m\.)?instagram\.com/[^\s<>\"']+",
        raw_url,
        re.IGNORECASE
    )

    if not match:
        return jsonify(
            error="Please paste a valid Instagram link."
        ), 400

    url = match.group(0)

    if not url.lower().startswith(("https://", "http://")):
        url = "https://" + url

    parsed = urlparse(url)

    if parsed.hostname not in ALLOWED_HOSTS:
        return jsonify(
            error="Invalid Instagram domain."
        ), 400

    if not parsed.path.startswith(
        ("/p/", "/reel/", "/reels/", "/stories/", "/tv/")
    ):
        return jsonify(
            error="Please use a direct Post, Reel or Story link."
        ), 400

    url = "https://www.instagram.com" + parsed.path


    for file in DOWNLOADS.iterdir():
        try:
            if time.time() - file.stat().st_mtime > 600:
                file.unlink()
        except OSError:
            pass

    job_id = uuid.uuid4().hex
    files = []

    # Photo and Carousel download

    if parsed.path.startswith("/p/"):

        try:
            shortcode = parsed.path.split("/")[2]

            files = download_post(
                shortcode,
                job_id
            )

        except Exception as error:
            app.logger.warning(
                "Photo extraction failed: %s",
                str(error)
            )

            for file in DOWNLOADS.glob(job_id + "-*"):
                file.unlink(missing_ok=True)

            files = []

    # Existing video download

    if not files:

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
                ydl.extract_info(
                    url,
                    download=True
                )

        except Exception as error:
            app.logger.warning(
                "Video extraction failed: %s",
                str(error)
            )

        files = [
            file
            for file in DOWNLOADS.glob(job_id + ".*")
            if file.suffix.lower() in (
                ".mp4", ".webm", ".jpg",
                ".jpeg", ".png", ".webp"
            )
        ]

    if not files:

        if parsed.path.startswith("/stories/"):
            return jsonify(
                error="Story unavailable or login required."
            ), 422

        return jsonify(
            error="Instagram media unavailable. Please try another public post."
        ), 422

    # Individual download links

    items = []

    for index, file in enumerate(files, start=1):

        items.append({
            "name": f"Media {index}",
            "type": (
                "photo"
                if file.suffix.lower() in (
                    ".jpg", ".jpeg", ".png", ".webp"
                )
                else "video"
            ),
            "download_url": f"/media/{file.name}",
            "preview_url": f"/preview/{file.name}"
        })

    # Multiple photos ZIP download

    if len(files) > 1:

        archive = DOWNLOADS / f"{job_id}.zip"

        with zipfile.ZipFile(
            archive,
            "w",
            zipfile.ZIP_DEFLATED
        ) as z:

            for index, file in enumerate(
                files, start=1
            ):
                z.write(
                    file,
                    arcname=f"photo-{index}{file.suffix}"
                )

        filename = "instadownload-dr-photos.zip"
        download_url = f"/media/{archive.name}"

    else:

        filename = "instadownload-dr" + files[0].suffix
        download_url = f"/media/{files[0].name}"

    return jsonify({
        "message": "Download Ready",
        "download_url": download_url,
        "filename": filename,
        "count": len(files),
        "items": items
    })


def get_media_path(filename):

    if not re.fullmatch(
        r"[a-f0-9]{32}(-[0-9]+)?\.(jpg|jpeg|png|webp|mp4|webm|zip)",
        filename
    ):
        return None

    path = DOWNLOADS / filename

    if not path.is_file():
        return None

    return path


@app.route("/media/<filename>")
def media(filename):

    path = get_media_path(filename)

    if path is None:
        return jsonify(error="File not found"), 404

    return send_file(
        path,
        as_attachment=True,
        download_name="instadownload-dr-" + path.name
    )


@app.route("/preview/<filename>")
def preview(filename):

    path = get_media_path(filename)

    if path is None:
        return jsonify(error="File not found"), 404

    if path.suffix.lower() not in (
        ".jpg", ".jpeg", ".png", ".webp"
    ):
        return jsonify(error="Preview unavailable"), 400

    return send_file(path)



@app.route("/sitemap.xml")
def sitemap():
    return send_from_directory(
        app.root_path, "sitemap.xml",
        mimetype="application/xml"
    )


@app.route("/robots.txt")
def robots():
    return send_from_directory(
        app.root_path, "robots.txt",
        mimetype="text/plain"
    )

@app.route("/about")
def about_page():
    return render_template(
        "page.html", title="About Us", page="about"
    )


@app.route("/privacy")
def privacy_page():
    return render_template(
        "page.html", title="Privacy Policy", page="privacy"
    )


@app.route("/contact")
def contact_page():
    return render_template(
        "page.html", title="Contact Us", page="contact"
    )


@app.route("/terms")
def terms_page():
    return render_template(
        "page.html", title="Terms and Conditions", page="terms"
    )


@app.route("/dmca")
def dmca_page():
    return render_template(
        "page.html", title="Copyright and DMCA Policy", page="dmca"
    )



@app.route("/image-compressor")
def image_compressor():
    return render_template("compressor.html")


@app.route("/image-resizer")
def image_resizer():
    return render_template("resizer.html")





if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)))

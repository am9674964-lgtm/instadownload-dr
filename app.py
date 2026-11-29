import os, re, uuid, time
from pathlib import Path
from flask import Flask, request, jsonify, send_file, render_template
from yt_dlp import YoutubeDL

BASE = Path(__file__).resolve().parent
DOWNLOADS = BASE / "downloads"
DOWNLOADS.mkdir(exist_ok=True)

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 2 * 1024 * 1024

ALLOWED_HOSTS = {"instagram.com", "www.instagram.com", "m.instagram.com"}
last_request = {}

def valid_instagram_url(value):
    from urllib.parse import urlparse
    try:
        p = urlparse(value)
        return p.scheme == "https" and p.hostname in ALLOWED_HOSTS and p.path.startswith(("/reel/", "/reels/", "/p/", "/tv/", "/stories/"))
    except Exception:
        return False

@app.get("/")
def home():
    return render_template("index.html")

@app.post("/api/download")
def download():
    ip = request.headers.get("X-Forwarded-For", request.remote_addr or "unknown").split(",")[0].strip()
    now = time.time()
    if now - last_request.get(ip, 0) < 8:
        return jsonify(error="Please wait a few seconds before trying again."), 429
    last_request[ip] = now

    data = request.get_json(silent=True) or {}
    url = (data.get("url") or "").strip()
    if not valid_instagram_url(url):
        return jsonify(error="Please enter a valid public Instagram Reel, Post, or Story URL."), 400

    job_id = uuid.uuid4().hex
    output_template = str(DOWNLOADS / f"{job_id}.%(ext)s")
    options = {
        "outtmpl": output_template,
        "format": "best[ext=mp4]/best",
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "socket_timeout": 15,
        "retries": 1,
        "fragment_retries": 1,
        "max_filesize": 100 * 1024 * 1024,
        "restrictfilenames": True,
        # No cookies, credentials, browser profile, or private-account access.
    }
    try:
        with YoutubeDL(options) as ydl:
            info = ydl.extract_info(url, download=True)
            title = (info.get("title") or "instagram-media")[:100]
        candidates = list(DOWNLOADS.glob(job_id + ".*"))
        candidates = [p for p in candidates if p.is_file() and p.suffix not in {".part", ".ytdl"}]
        if not candidates:
            raise RuntimeError("No downloadable media file was returned.")
        file_path = candidates[0]
        return jsonify(
            message="Media is ready.",
            download_url=f"/download/{job_id}",
            filename=f"{re.sub(r'[^A-Za-z0-9._-]+', '_', title).strip('_') or 'instagram-media'}{file_path.suffix}"
        )
    except Exception:
        for p in DOWNLOADS.glob(job_id + ".*"):
            try: p.unlink()
            except OSError: pass
        return jsonify(error="Download unavailable. The post may be private, restricted, expired, or Instagram may require access that this site does not request."), 422

@app.get("/download/<job_id>")
def get_file(job_id):
    if not re.fullmatch(r"[a-f0-9]{32}", job_id):
        return jsonify(error="Invalid download ID."), 400
    matches = [p for p in DOWNLOADS.glob(job_id + ".*") if p.is_file() and p.suffix not in {".part", ".ytdl"}]
    if not matches:
        return jsonify(error="File not found or already removed."), 404
    return send_file(matches[0], as_attachment=True, download_name=matches[0].name)

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=False)

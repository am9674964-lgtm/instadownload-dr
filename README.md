# Insta Download Dr

A small Flask website prototype for downloading publicly accessible Instagram media.

## Run locally
1. Install Python 3.10+.
2. Open a terminal in this folder.
3. Create and activate a virtual environment (recommended).
4. Install dependencies:
   `pip install -r requirements.txt`
5. Start:
   `python app.py`
6. Open `http://127.0.0.1:5000`.

## Important
- This is a starter project, not a deployed public website.
- It does not ask for Instagram passwords, use browser cookies, or bypass private-account restrictions.
- Instagram may block or change access at any time; some public posts may not be downloadable.
- Download only media you own or have permission to save, and follow Instagram's terms and applicable law.
- For public hosting, use HTTPS, a production WSGI server, persistent storage, request limits, malware scanning, and scheduled cleanup of old files. Do not expose Flask's development server.
- `ffmpeg` may be needed by yt-dlp for certain media formats.

from pathlib import Path
import ast

source = Path("app.py")
destination = Path("app_v4.py")

code = source.read_text(encoding="utf-8-sig")

def replace_once(old, new):
    global code

    if code.count(old) != 1:
        raise RuntimeError(
            "Expected V3 code not found. Update stopped."
        )

    code = code.replace(old, new, 1)


# 1. Import SEO tool data

replace_once(
    "from yt_dlp import YoutubeDL",
    """from yt_dlp import YoutubeDL
from tools_data import TOOLS"""
)


# 2. Register all seven SEO pages

replace_once(
    '    return render_template("index.html")',
    '''    return render_template("index.html")


# ==========================================
# INDIVIDUAL SEO DOWNLOADER PAGES
# ==========================================

def seo_downloader(slug):

    tool = TOOLS[slug]

    return render_template(
        "downloader.html",
        tool=tool
    )


for slug, tool in TOOLS.items():

    app.add_url_rule(
        tool["path"],
        endpoint="seo_" + slug.replace("-", "_"),
        view_func=lambda slug=slug: seo_downloader(slug),
        methods=["GET"]
    )
'''
)


# 3. Improve FFmpeg availability check

replace_once(
    "FFMPEG = find_ffmpeg()",
    '''def check_ffmpeg():

    executable = find_ffmpeg()

    if not executable:
        return None

    try:

        subprocess.run(
            [executable, "-version"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=5,
            check=True
        )

        return executable

    except Exception:

        return None


FFMPEG = check_ffmpeg()
'''
)


# 4. Prevent optional audio failures
# from breaking the main media download

replace_once(
    '''    if not FFMPEG:

        raise RuntimeError(
            "Audio conversion is unavailable."
        )''',
    '''    if not FFMPEG:

        return None'''
)

replace_once(
    '''    if remaining_time <= 0:

        raise TimeoutError(
            "Audio conversion timed out."
        )''',
    '''    if remaining_time <= 0:

        return None'''
)

replace_once(
    '''    if remaining_size <= 0:

        raise RuntimeError(
            "Audio storage limit reached."
        )''',
    '''    if remaining_size <= 0:

        return None'''
)


# 5. Validate media type safely

replace_once(
    "    if selected_type not in allowed_types:",
    '''    if (
        not isinstance(selected_type, str)
        or selected_type not in allowed_types
    ):'''
)


# 6. Restrict audio verification to local files

replace_once(
    '''                "-xerror",

                "-i", str(output),''',
    '''                "-xerror",

                "-protocol_whitelist", "file",

                "-i", str(output),'''
)


# 7. Improve audio verification timeout

replace_once(
    '''            timeout=15,

            check=True

        )

        return output''',
    '''            timeout=min(
                15,
                max(0.1, deadline - time.monotonic())
            ),

            check=True

        )

        return output'''
)


# 8. Improve health endpoint information

replace_once(
    '''        "status": "ok",

        "audio_conversion_available": bool(FFMPEG)''',
    '''        "status": "ok",

        "version": "4.0",

        "seo_tools": len(TOOLS),

        "audio_conversion_available": bool(FFMPEG)'''
)


# 9. Validate Python syntax before saving

ast.parse(code)

destination.write_text(
    code,
    encoding="utf-8"
)

print("=" * 50)
print("APP.PY V4 GENERATED SUCCESSFULLY")
print("=" * 50)
print("Original file:", source.resolve())
print("Updated file:", destination.resolve())
print("Python syntax: OK")
print("Original app.py has not been modified.")

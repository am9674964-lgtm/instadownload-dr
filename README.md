
# Insta Download Dr

Insta Download Dr is an independent Flask-based website providing Instagram media download tools and browser-based image utilities.

## Website

https://instadownload-dr.onrender.com/

## Features

### Instagram Media Tools

- Instagram Reels Downloader
- Instagram Photo Downloader
- Instagram Video Downloader
- Instagram Story Downloader
- Instagram Highlights Downloader
- Instagram Audio Downloader (authorized Reel/video audio extraction)
- Instagram Reel Audio Downloader (Reel links, audio only)
- Carousel Media Download
- Multiple Media Downloads
- ZIP Download Support
- Media Preview
- Automatic separate DASH video/audio merging for supported Instagram media (FFmpeg required)
- Separate Audio Download
- MP3 and M4A Audio Conversion
- MP3 Quality Options: 128, 192 and 320 kbps

Media availability depends on Instagram access restrictions, source formats and extractor support.

V4.3 combines the V4.2.2 heading/contrast accessibility changes with the DASH stream-selection and merge update. MP4 video is stream-copied when merging; audio is encoded to AAC. H.264 video is preferred when available for compatibility. Some source video codecs may still require a compatible player. Audio-only requests prefer a separate audio stream. The separate MP3/M4A conversion settings remain unchanged.

Local validation is required before deployment. Test an authorized Reel with separate DASH streams in Reels (with and without separate audio enabled), Reel Audio MP3, Reel Audio M4A, and a previously working Reel, photo/carousel, and Highlight. Stories requiring login and direct Instagram audio pages remain unsupported. Music on photo-only posts is not newly supported by this change. The existing PNG optimizer is retained.

### Image Compressor

- JPG, PNG and WebP support
- Adjustable image quality
- Target file size in KB
- Optional dimension reduction
- Before and after preview
- Transparent background support
- Browser-based image processing

### Image Resizer

- Custom width and height
- Percentage-based resizing
- Aspect ratio lock
- Fit, Crop and Stretch modes
- Social media image presets
- Full HD and 4K UHD dimensions
- Custom background colors
- JPG, PNG and WebP output
- Browser-based image processing

## Technology Stack

### Backend

- Python
- Flask
- yt-dlp
- Instaloader
- Pillow
- FFmpeg
- imageio-ffmpeg
- Gunicorn

### Frontend

- HTML5
- CSS3
- JavaScript
- Jinja2
- Canvas API

### Hosting

- Render
- GitHub

## Project Structure

```text
instadownload-dr/
|
|-- app.py
|-- requirements.txt
|-- README.md
|-- robots.txt
|-- sitemap.xml
|
|-- templates/
|   |-- index.html
|   |-- page.html
|   |-- compressor.html
|   |-- resizer.html
|
|-- downloads/
    |-- Temporary media files
```

The downloads directory is generated during runtime and should not be committed to GitHub.

## Run Locally

### Requirements

- Python 3.10 or newer
- pip
- Internet connection

### Clone Repository

```bash
git clone https://github.com/am9674964-lgtm/instadownload-dr.git
cd instadownload-dr
```

### Create Virtual Environment

```bash
python -m venv venv
```

### Activate on Windows

```bash
venv\Scripts\activate
```

### Activate on Linux or macOS

```bash
source venv/bin/activate
```

### Install Dependencies

```bash
pip install -r requirements.txt
```

### Start Application

```bash
python app.py
```

Open:

http://127.0.0.1:5000

## Render Deployment

### Build Command

```bash
pip install -r requirements.txt
```

### Start Command

```bash
gunicorn --workers 1 --threads 4 --timeout 180 --bind 0.0.0.0:$PORT app:app
```

### Health Check

```text
/health
```

FFmpeg availability and media extraction must be verified after deployment.

## Existing Website Pages

- Home: /
- Image Compressor: /image-compressor
- Image Resizer: /image-resizer
- About: /about
- Privacy Policy: /privacy
- Contact: /contact
- Terms and Conditions: /terms
- Copyright Policy: /dmca

## SEO

- Page titles
- Meta descriptions
- Canonical URLs
- Structured data on supported pages
- Mobile responsive design
- XML sitemap
- Robots.txt
- Google Search Console verification

## Security and Privacy

The updated backend is designed to provide:

- Instagram URL validation
- Request rate limiting
- File size restrictions
- Download filename validation
- Temporary media storage
- Automatic file cleanup
- Restricted concurrent processing
- Security response headers

These controls require testing before production use.

The Image Compressor and Image Resizer process selected images locally in the user's browser.

Instagram media requests are processed by the backend server.

The website does not request Instagram passwords or attempt to bypass private-account restrictions.

## Copyright and Responsible Use

Only download media that you own or have permission or another lawful right to download.

Users must comply with applicable copyright laws and relevant platform terms.

Insta Download Dr does not grant ownership or redistribution rights over downloaded content.

Public availability does not automatically grant permission to download or reuse media.

## Limitations

- Instagram may restrict automated media access.
- Stories and Highlights may not be downloadable.
- Direct Instagram audio-page links are not supported by the current extractor.
- Login-restricted Stories are not supported.
- Music attached to photo-only posts is not separately extracted.
- Reel Audio extracts the audio present in a Reel, not necessarily a full song.
- Some media files may not contain audio.
- Audio conversion requires a compatible FFmpeg installation.
- Target image compression sizes are not guaranteed.
- Optional browser PNG optimization tries a smaller lossless encoding of canvas pixels (up to 4 megapixels); original metadata and color profiles may not be preserved in re-encoded output. If no smaller same-format/same-size result is found, the original is kept.
- Animated images may lose animation during browser processing.
- Hosting resource limits may affect download availability.
- Rate limiting and temporary storage controls are process-local.

## Development Roadmap

- Complete existing repository updates
- Create individual SEO tool pages
- Improve internal website navigation
- Add Google Analytics
- Add cookie consent management
- Perform compatibility and security testing
- Deploy updated application to Render
- Verify all website features
- Update and submit XML sitemap

## Contact

For technical support, suggestions or copyright concerns:

abhijeetmorya55@gmail.com

## Disclaimer

Insta Download Dr is an independent project and is not affiliated with Instagram or Meta.

Instagram and Meta are trademarks of their respective owners.

## Copyright

Copyright 2026 Insta Download Dr.

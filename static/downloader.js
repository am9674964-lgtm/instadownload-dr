/* ==========================================
   INSTA DOWNLOAD DR
   V4 SHARED DOWNLOADER ENGINE
========================================== */

(() => {

    "use strict";

    const CONFIG = Object.freeze({

        api: "/api/download",

        timeout: 180000,

        defaultExpiry: 600,

        allowedHosts: [

            "instagram.com",

            "www.instagram.com",

            "m.instagram.com"

        ],

        allowedTypes: [

            "Reel",

            "Post",

            "Video",

            "Story",

            "Highlight",

            "Audio"

        ]

    });

    /* ======================================
       DOM ELEMENTS
    ====================================== */

    const form = document.getElementById("downloadForm");

    if (!form) return;

    const elements = {

        form,

        url: document.getElementById("instagramUrl"),

        paste: document.getElementById("pasteBtn"),

        clear: document.getElementById("clearBtn"),

        download: document.getElementById("downloadBtn"),

        includeAudio: document.getElementById("includeAudio"),

        audioFormat: document.getElementById("audioFormat"),

        audioQuality: document.getElementById("audioQuality"),

        audioSettings: document.getElementById("audioSettings"),

        permission: document.getElementById("permissionConfirmed"),

        status: document.getElementById("status"),

        results: document.getElementById("results"),

        loading: document.getElementById("loadingBox"),

        expiry: document.getElementById("expiryNote"),

        tabs: Array.from(
            document.querySelectorAll("[data-download-type]")
        )

    };

    if (

        !elements.url ||

        !elements.download ||

        !elements.status ||

        !elements.results ||

        !elements.permission

    ) {

        console.error("Downloader template is incomplete.");

        return;

    }

    /* ======================================
       APPLICATION STATE
    ====================================== */

    const state = {

        currentType: CONFIG.allowedTypes.includes(
            form.dataset.defaultType
        )
            ? form.dataset.defaultType
            : "Reel",

        busy: false,

        controller: null,

        requestId: 0,

        expiryTimer: null,

        expiresAt: 0,

        audioLinks: new Set()

    };

    const originalButtonText =
        elements.download.textContent.trim() || "Download";

    /* ======================================
       SAFE DOM HELPERS
    ====================================== */

    function createElement(tag, className, text) {

        const element = document.createElement(tag);

        if (className) {

            element.className = className;

        }

        if (text !== undefined && text !== null) {

            element.textContent = String(text);

        }

        return element;

    }

    function showStatus(message, type = "info") {

        elements.status.textContent = String(message || "");

        elements.status.className = "status";

        const classes = {

            success: "status-success",

            error: "status-error",

            warning: "status-warning",

            loading: "status-loading",

            info: "alert-info"

        };

        if (message && classes[type]) {

            elements.status.classList.add(classes[type]);

        }

        elements.status.hidden = !message;

    }

    /* ======================================
       INSTAGRAM URL VALIDATION
    ====================================== */

    function normalizeInstagramUrl(value) {

        let input = String(value || "").trim();

        if (!input || input.length > 2048) {

            return null;

        }

        if (!/^[a-z][a-z0-9+.-]*:/i.test(input)) {

            input = "https://" + input;

        }

        try {

            const url = new URL(input);

            if (

                !["http:", "https:"].includes(url.protocol) ||

                !CONFIG.allowedHosts.includes(
                    url.hostname.toLowerCase()
                ) ||

                url.username ||

                url.password ||

                url.port

            ) {

                return null;

            }

            const path = url.pathname;

            const mediaPattern =
                /^\/(?:p|reel|reels|tv)\/[A-Za-z0-9_-]+\/?$/;

            const storyPattern =
                /^\/stories\/[A-Za-z0-9._]+\/[0-9]+\/?$/;

            const highlightPattern =
                /^\/stories\/highlights\/[0-9]+\/?$/;

            const audioPattern =
                /^\/reels\/audio\/[0-9]+\/?$/;

            if (

                !mediaPattern.test(path) &&

                !storyPattern.test(path) &&

                !highlightPattern.test(path) &&

                !audioPattern.test(path)

            ) {

                return null;

            }

            url.protocol = "https:";

            url.hostname = "www.instagram.com";

            url.search = "";

            url.hash = "";

            if (/^\/reels\/[^/]+\/?$/.test(url.pathname)) {

                url.pathname = url.pathname.replace(
                    /^\/reels\//,
                    "/reel/"
                );

            }

            return url.toString();

        } catch {

            return null;

        }

    }

    /* ======================================
       SAFE MEDIA URL VALIDATION
    ====================================== */

    function safeMediaPath(value, expectedRoute) {

        if (typeof value !== "string") {

            return null;

        }

        const pattern =
            /^\/(media|preview)\/[a-f0-9]{32}(?:-[0-9]+)?(?:-audio)?\.(jpg|jpeg|png|webp|mp4|webm|mp3|m4a|zip)$/;

        const match = value.match(pattern);

        if (!match) {

            return null;

        }

        if (expectedRoute && match[1] !== expectedRoute) {

            return null;

        }

        return value;

    }

    function getExtension(path) {

        return String(path || "")
            .split(".")
            .pop()
            .toLowerCase();

    }

    /* ======================================
       FILE SIZE FORMATTER
    ====================================== */

    function formatBytes(bytes) {

        const size = Number(bytes);

        if (!Number.isFinite(size) || size <= 0) {

            return "";

        }

        const units = [

            "B",

            "KB",

            "MB",

            "GB"

        ];

        const index = Math.min(

            Math.floor(Math.log(size) / Math.log(1024)),

            units.length - 1

        );

        const value = size / Math.pow(1024, index);

        return `${value.toFixed(index === 0 ? 0 : 2)} ${units[index]}`;

    }

    /* ======================================
       DOWNLOAD TYPE MANAGEMENT
    ====================================== */

    function setDownloadType(type) {

        if (

            state.busy ||

            !CONFIG.allowedTypes.includes(type)

        ) {

            return;

        }

        state.currentType = type;

        elements.tabs.forEach(tab => {

            const active =
                tab.dataset.downloadType === type;

            tab.classList.toggle("active", active);

            if (tab.getAttribute("role") === "tab") {

                tab.setAttribute(
                    "aria-selected",
                    String(active)
                );

            }

        });

        const placeholders = {

            Reel: "Paste Instagram Reel link here...",

            Post: "Paste Instagram Photo or Post link here...",

            Video: "Paste Instagram Video link here...",

            Story: "Paste Instagram Story link here...",

            Highlight: "Paste Instagram Highlight link here...",

            Audio: "Paste Instagram Reel, Video or Audio link..."

        };

        elements.url.placeholder = placeholders[type];

        updateAudioSettings();

        resetResults();

        showStatus("");

    }

    /* ======================================
       AUDIO SETTINGS
    ====================================== */

    function updateAudioSettings() {

        const audioOnly = state.currentType === "Audio";

        if (elements.includeAudio) {

            elements.includeAudio.disabled =
                audioOnly || state.busy;

        }

        const includeAudio =

            audioOnly ||

            Boolean(elements.includeAudio?.checked);

        if (elements.audioSettings) {

            elements.audioSettings.hidden = !includeAudio;

        }

        if (elements.audioFormat) {

            elements.audioFormat.disabled =
                state.busy || !includeAudio;

        }

        if (elements.audioQuality) {

            const isM4A =
                elements.audioFormat?.value === "m4a";

            elements.audioQuality.disabled =

                state.busy ||

                !includeAudio ||

                isM4A;

        }

    }

    /* ======================================
       CLIPBOARD PASTE
    ====================================== */

    async function pasteLink() {

        if (state.busy) return;

        try {

            if (!navigator.clipboard?.readText) {

                throw new Error("Clipboard unavailable");

            }

            const text = await navigator.clipboard.readText();

            if (state.busy) return;

            if (!text.trim()) {

                showStatus("Your clipboard is empty.", "warning");

                return;

            }

            elements.url.value = text.trim();

            resetResults();

            elements.url.focus();

            showStatus("");

        } catch {

            elements.url.focus();

            showStatus(

                "Please paste your Instagram link manually using Ctrl + V.",

                "info"

            );

        }

    }

    /* ======================================
       CLEAR INPUT AND RESULTS
    ====================================== */

    function clearAll() {

        if (state.controller) {

            state.controller.abort();

        }

        state.requestId++;

        state.controller = null;

        setBusy(false);

        elements.url.value = "";

        elements.permission.checked = false;

        resetResults();

        showStatus("");

        elements.url.focus();

    }

    function resetResults() {

        stopExpiryTimer();

        elements.results.replaceChildren();

        elements.results.hidden = true;

        state.audioLinks.clear();

        if (elements.expiry) {

            elements.expiry.textContent = "";

            elements.expiry.hidden = true;

        }

    }

    /* ======================================
       LOADING STATE
    ====================================== */

    function setBusy(busy) {

        state.busy = busy;

        elements.download.disabled = busy;

        elements.url.disabled = busy;

        elements.permission.disabled = busy;

        if (elements.paste) {

            elements.paste.disabled = busy;

        }

        elements.tabs.forEach(tab => {

            if (tab.tagName === "BUTTON") {

                tab.disabled = busy;

            }

        });

        elements.form.setAttribute(
            "aria-busy",
            String(busy)
        );

        if (elements.loading) {

            elements.loading.hidden = !busy;

        }

        elements.download.replaceChildren();

        if (busy) {

            const spinner = createElement(
                "span",
                "spinner"
            );

            spinner.setAttribute("aria-hidden", "true");

            elements.download.append(

                spinner,

                document.createTextNode(" Processing...")

            );

        } else {

            elements.download.textContent =
                originalButtonText;

        }

        updateAudioSettings();

    }

    /* ======================================
       DOWNLOAD LINK CREATION
    ====================================== */

    function createDownloadLink(path, label, className) {

        const safePath = safeMediaPath(path, "media");

        if (!safePath) {

            return null;

        }

        const link = createElement(

            "a",

            className || "download-btn",

            label

        );

        link.href = safePath;

        link.setAttribute("download", "");

        return link;

    }

    /* ======================================
       AUDIO DOWNLOAD CARD
    ====================================== */

    function createAudioCard(audio, title = "Download Audio") {

        if (!audio || typeof audio !== "object") {

            return null;

        }

        const downloadPath = safeMediaPath(

            audio.download_url,

            "media"

        );

        if (!downloadPath) {

            return null;

        }

        const extension = getExtension(downloadPath);

        if (!["mp3", "m4a"].includes(extension)) {

            return null;

        }

        if (state.audioLinks.has(downloadPath)) {

            return null;

        }

        state.audioLinks.add(downloadPath);

        const card = createElement(

            "div",

            "audio-download-box"

        );

        card.append(

            createElement("h4", "", title)

        );

        const previewPath = safeMediaPath(

            audio.preview_url,

            "preview"

        );

        if (

            previewPath &&

            ["mp3", "m4a"].includes(
                getExtension(previewPath)
            )

        ) {

            const player = document.createElement("audio");

            player.controls = true;

            player.preload = "none";

            player.src = previewPath;

            player.className = "audio-player";

            player.setAttribute("aria-label", "Audio preview");

            card.append(player);

        }

        const details = [

            extension.toUpperCase(),

            formatBytes(audio.size_bytes)

        ].filter(Boolean).join(" • ");

        card.append(

            createElement("p", "media-meta", details)

        );

        const link = createDownloadLink(

            downloadPath,

            `Download ${extension.toUpperCase()}`

        );

        if (link) {

            card.append(link);

        }

        return card;

    }

    /* ======================================
       PHOTO AND VIDEO RESULT CARD
    ====================================== */

    function createMediaCard(item, index) {

        if (!item || typeof item !== "object") {

            return null;

        }

        const downloadPath = safeMediaPath(

            item.download_url,

            "media"

        );

        if (!downloadPath) {

            return null;

        }

        const extension = getExtension(downloadPath);

        if (["mp3", "m4a"].includes(extension)) {

            return createAudioCard(

                item,

                `Audio ${index + 1}`

            );

        }

        const photoFormats = [

            "jpg",

            "jpeg",

            "png",

            "webp"

        ];

        const videoFormats = [

            "mp4",

            "webm"

        ];

        const isPhoto = photoFormats.includes(extension);

        const isVideo = videoFormats.includes(extension);

        if (!isPhoto && !isVideo) {

            return null;

        }

        const card = createElement("article", "media-card");

        const previewPath = safeMediaPath(

            item.preview_url,

            "preview"

        );

        if (previewPath) {

            const previewExtension =
                getExtension(previewPath);

            if (

                isPhoto &&

                photoFormats.includes(previewExtension)

            ) {

                const image = document.createElement("img");

                image.src = previewPath;

                image.alt = `Instagram photo ${index + 1}`;

                image.loading = "lazy";

                image.decoding = "async";

                image.className = "media-preview";

                card.append(image);

            } else if (

                isVideo &&

                videoFormats.includes(previewExtension)

            ) {

                const video = document.createElement("video");

                video.controls = true;

                video.preload = "none";

                video.playsInline = true;

                video.src = previewPath;

                video.setAttribute(

                    "aria-label",

                    `Instagram video ${index + 1}`

                );

                card.append(video);

            }

        }

        const info = createElement("div", "media-info");

        info.append(

            createElement(

                "h3",

                "",

                `${isPhoto ? "Photo" : "Video"} ${index + 1}`

            )

        );

        const metadata = [

            extension.toUpperCase(),

            formatBytes(item.size_bytes)

        ].filter(Boolean).join(" • ");

        info.append(

            createElement("p", "media-meta", metadata)

        );

        const actions = createElement(

            "div",

            "media-actions"

        );

        const link = createDownloadLink(

            downloadPath,

            isPhoto ? "Download Photo" : "Download Video"

        );

        if (link) {

            actions.append(link);

        }

        const tracks = [];

        if (Array.isArray(item.audio_tracks)) {

            tracks.push(...item.audio_tracks.slice(0, 20));

        }

        if (item.audio && typeof item.audio === "object") {

            tracks.push(item.audio);

        }

        tracks.forEach((audio, audioIndex) => {

            const audioCard = createAudioCard(

                audio,

                `Audio ${audioIndex + 1}`

            );

            if (audioCard) {

                actions.append(audioCard);

            }

        });

        info.append(actions);

        card.append(info);

        return card;

    }

    /* ======================================
       DISPLAY DOWNLOAD RESULTS
    ====================================== */

    function renderResults(data) {

        resetResults();

        const fragment = document.createDocumentFragment();

        const heading = createElement(

            "h2",

            "section-title",

            "Your Download Is Ready"

        );

        fragment.append(heading);

        const grid = createElement("div", "media-grid");

        const items = Array.isArray(data.items)

            ? data.items.slice(0, 20)

            : [];

        let mediaCount = 0;

        items.forEach((item, index) => {

            const card = createMediaCard(item, index);

            if (card) {

                grid.append(card);

                mediaCount++;

            }

        });

        if (mediaCount > 0) {

            fragment.append(grid);

        }

        /* Additional audio files */

        const audioItems = [];

        if (Array.isArray(data.audio_items)) {

            audioItems.push(...data.audio_items.slice(0, 20));

        }

        if (Array.isArray(data.audio)) {

            audioItems.push(...data.audio.slice(0, 20));

        } else if (

            data.audio &&

            typeof data.audio === "object"

        ) {

            audioItems.push(data.audio);

        }

        const audioGrid = createElement("div", "media-grid");

        let additionalAudioCount = 0;

        audioItems.forEach((audio, index) => {

            const card = createAudioCard(

                audio,

                `Audio ${index + 1}`

            );

            if (card) {

                audioGrid.append(card);

                additionalAudioCount++;

            }

        });

        if (additionalAudioCount > 0) {

            fragment.append(

                createElement(

                    "h3",

                    "section-title",

                    "Available Audio Files"

                ),

                audioGrid

            );

        }

        /* Main download or ZIP */

        const mainPath = safeMediaPath(

            data.download_url,

            "media"

        );

        let fallbackAdded = false;

        if (mainPath) {

            const extension = getExtension(mainPath);

            if (extension === "zip") {

                const zipLink = createDownloadLink(

                    mainPath,

                    "Download All Media (ZIP)",

                    "zip-download"

                );

                if (zipLink) {

                    fragment.append(zipLink);

                    fallbackAdded = true;

                }

            } else if (

                mediaCount === 0 &&

                additionalAudioCount === 0

            ) {

                const fallback = createDownloadLink(

                    mainPath,

                    `Download ${extension.toUpperCase()}`

                );

                if (fallback) {

                    fragment.append(fallback);

                    fallbackAdded = true;

                }

            }

        }

        /* Audio ZIP */

        const audioZip = safeMediaPath(

            data.audio_zip_url,

            "media"

        );

        if (

            audioZip &&

            getExtension(audioZip) === "zip" &&

            audioZip !== mainPath

        ) {

            const link = createDownloadLink(

                audioZip,

                "Download All Audio (ZIP)",

                "zip-download"

            );

            if (link) {

                fragment.append(link);

                fallbackAdded = true;

            }

        }

        if (

            mediaCount === 0 &&

            additionalAudioCount === 0 &&

            !fallbackAdded

        ) {

            showStatus(

                "No valid downloadable media was returned.",

                "error"

            );

            return false;

        }

        /* Partial result warnings */

        if (data.partial) {

            fragment.append(

                createElement(

                    "p",

                    "alert-warning",

                    "Some media items could not be processed."

                )

            );

        }

        if (data.warning) {

            fragment.append(

                createElement(

                    "p",

                    "alert-warning",

                    String(data.warning).slice(0, 500)

                )

            );

        }

        if (data.audio_warning) {

            fragment.append(

                createElement(

                    "p",

                    "alert-warning",

                    String(data.audio_warning).slice(0, 500)

                )

            );

        }

        elements.results.append(fragment);

        elements.results.hidden = false;

        startExpiryTimer(data.expires_in);

        return true;

    }

    /* ======================================
       DOWNLOAD EXPIRY TIMER
    ====================================== */

    function stopExpiryTimer() {

        if (state.expiryTimer !== null) {

            clearInterval(state.expiryTimer);

            state.expiryTimer = null;

        }

    }

    function startExpiryTimer(seconds) {

        stopExpiryTimer();

        let duration = Number(seconds);

        if (!Number.isFinite(duration) || duration <= 0) {

            duration = CONFIG.defaultExpiry;

        }

        duration = Math.min(duration, 3600);

        state.expiresAt = Date.now() + duration * 1000;

        function update() {

            const remaining = Math.max(

                0,

                Math.ceil(

                    (state.expiresAt - Date.now()) / 1000

                )

            );

            const minutes = Math.floor(remaining / 60);

            const secs = remaining % 60;

            if (elements.expiry) {

                elements.expiry.hidden = false;

                elements.expiry.textContent =

                    `Download links expire in ${minutes}:${String(secs).padStart(2, "0")}`;

            }

            if (remaining <= 0) {

                stopExpiryTimer();

                elements.results
                    .querySelectorAll("video, audio")
                    .forEach(player => {

                        player.pause();

                        player.removeAttribute("src");

                        player.load();

                    });

                elements.results.replaceChildren();

                elements.results.hidden = true;

                if (elements.expiry) {

                    elements.expiry.textContent =

                        "Download links have expired.";

                }

                showStatus(

                    "Your download has expired. Please process the link again.",

                    "warning"

                );

            }

        }

        update();

        state.expiryTimer = setInterval(update, 1000);

    }

    /* ======================================
       ERROR MESSAGES
    ====================================== */

    function getErrorMessage(status, data) {

        if (status === 429) {

            return "Too many requests. Please wait and try again.";

        }

        if (status === 413) {

            return "The request or media file is too large.";

        }

        if (status === 503) {

            return "The server is busy. Please try again shortly.";

        }

        if ([502, 504].includes(status)) {

            return "The server is temporarily unavailable.";

        }

        const message = data?.error || data?.message;

        if (typeof message === "string" && message.trim()) {

            return message.slice(0, 500);

        }

        if (status === 422) {

            return "This Instagram media is unavailable or cannot be downloaded.";

        }

        return "Unable to process this request. Please try again.";

    }

    /* ======================================
       MAIN DOWNLOAD REQUEST
    ====================================== */

    async function handleDownload(event) {

        event.preventDefault();

        if (state.busy) return;

        const normalizedUrl = normalizeInstagramUrl(

            elements.url.value

        );

        if (!normalizedUrl) {

            showStatus(

                "Please enter a valid Instagram media link.",

                "error"

            );

            elements.url.focus();

            return;

        }

        if (!elements.permission.checked) {

            showStatus(

                "Please confirm that you have permission or a lawful right to download this media.",

                "warning"

            );

            elements.permission.focus();

            return;

        }

        resetResults();

        const audioOnly = state.currentType === "Audio";

        const includeAudio =

            audioOnly ||

            Boolean(elements.includeAudio?.checked);

        const format =

            elements.audioFormat?.value === "m4a"

                ? "m4a"

                : "mp3";

        let quality = elements.audioQuality?.value || "192";

        if (format === "m4a") {

            quality = "source";

        } else if (!["128", "192", "320"].includes(quality)) {

            quality = "192";

        }

        const payload = {

            url: normalizedUrl,

            type: state.currentType,

            audio_only: audioOnly,

            include_audio: includeAudio,

            audio_format: format,

            audio_quality: quality,

            permission_confirmed: true

        };

        const requestId = ++state.requestId;

        const controller = new AbortController();

        state.controller = controller;

        let timedOut = false;

        const timeoutId = setTimeout(() => {

            timedOut = true;

            controller.abort();

        }, CONFIG.timeout);

        setBusy(true);

        showStatus(

            "Processing your Instagram media. Please wait...",

            "loading"

        );

        try {

            const response = await fetch(CONFIG.api, {

                method: "POST",

                headers: {

                    "Content-Type": "application/json",

                    "Accept": "application/json"

                },

                body: JSON.stringify(payload),

                credentials: "same-origin",

                cache: "no-store",

                signal: controller.signal

            });

            let data = null;

            try {

                data = await response.json();

            } catch {

                data = null;

            }

            if (requestId !== state.requestId) {

                return;

            }

            if (!response.ok || !data || data.success === false) {

                showStatus(

                    getErrorMessage(response.status, data),

                    "error"

                );

                return;

            }

            const rendered = renderResults(data);

            if (rendered) {

                showStatus(

                    data.partial

                        ? "Available media is ready. Some items could not be processed."

                        : "Your media is ready to download.",

                    data.partial ? "warning" : "success"

                );

            }

        } catch (error) {

            if (requestId !== state.requestId) {

                return;

            }

            if (error.name === "AbortError") {

                showStatus(

                    timedOut

                        ? "The request took too long. Please try again later."

                        : "Request cancelled.",

                    "warning"

                );

            } else {

                showStatus(

                    "Network error. Please check your connection and try again.",

                    "error"

                );

            }

        } finally {

            clearTimeout(timeoutId);

            if (requestId === state.requestId) {

                state.controller = null;

                setBusy(false);

            }

        }

    }

    /* ======================================
       NAVIGATION DROPDOWNS
    ====================================== */

    function setupNavigation() {

        const dropdowns = Array.from(

            document.querySelectorAll(".nav-dropdown")

        );

        dropdowns.forEach(dropdown => {

            dropdown.addEventListener("toggle", () => {

                if (!dropdown.open) return;

                dropdowns.forEach(other => {

                    if (other !== dropdown) {

                        other.open = false;

                    }

                });

            });

        });

        document.addEventListener("click", event => {

            dropdowns.forEach(dropdown => {

                if (!dropdown.contains(event.target)) {

                    dropdown.open = false;

                }

            });

        });

        document.addEventListener("keydown", event => {

            if (event.key === "Escape") {

                dropdowns.forEach(dropdown => {

                    if (dropdown.open) {

                        dropdown.open = false;

                        dropdown.querySelector("summary")?.focus();

                    }

                });

            }

        });

    }

    /* ======================================
       EVENT LISTENERS
    ====================================== */

    elements.form.addEventListener(

        "submit",

        handleDownload

    );

    elements.paste?.addEventListener(

        "click",

        pasteLink

    );

    elements.clear?.addEventListener(

        "click",

        clearAll

    );

    elements.includeAudio?.addEventListener(

        "change",

        updateAudioSettings

    );

    elements.audioFormat?.addEventListener(

        "change",

        updateAudioSettings

    );

    elements.url.addEventListener("input", () => {

        if (!state.busy) {

            resetResults();

            showStatus("");

        }

    });

    elements.tabs.forEach(tab => {

        if (tab.tagName === "BUTTON") {

            tab.addEventListener("click", () => {

                setDownloadType(

                    tab.dataset.downloadType

                );

            });

        }

    });

    /* ======================================
       INITIALIZATION
    ====================================== */

    setDownloadType(state.currentType);

    setupNavigation();

    setBusy(false);

    resetResults();

    showStatus("");

    window.addEventListener("pagehide", () => {

        state.controller?.abort();

        stopExpiryTimer();

    });

})();

/* ==========================================
   END OF V4 DOWNLOADER ENGINE
========================================== */

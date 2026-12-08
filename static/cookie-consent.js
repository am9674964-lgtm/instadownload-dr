
(function () {

    "use strict";

    // ======================================
    // CONFIGURATION
    // ======================================

    const GA_ID = "G-W7SMF43ZZ6";

    const CONSENT_KEY = "insta_dr_cookie_consent_v4";

    const CONSENT_VERSION = 4;

    const CONSENT_DURATION =
        180 * 24 * 60 * 60 * 1000;

    const DISABLE_KEY = "ga-disable-" + GA_ID;

    let analyticsLoaded = false;

    let analyticsConfigured = false;

    let analyticsAllowed = false;

    let banner = null;

    let modal = null;

    let previousFocus = null;

    let memoryConsent = null;


    // ======================================
    // DEFAULT PRIVACY SETTINGS
    // ======================================

    window[DISABLE_KEY] = true;

    window.dataLayer = window.dataLayer || [];

    window.gtag = window.gtag || function () {

        window.dataLayer.push(arguments);

    };

    window.gtag("consent", "default", {

        analytics_storage: "denied",

        ad_storage: "denied",

        ad_user_data: "denied",

        ad_personalization: "denied"

    });


    // ======================================
    // CONSENT STORAGE
    // ======================================

    function readConsent() {

        try {

            const raw = localStorage.getItem(
                CONSENT_KEY
            );

            if (!raw) {

                return memoryConsent;

            }

            const consent = JSON.parse(raw);

            if (
                consent.version !== CONSENT_VERSION ||
                typeof consent.analytics !== "boolean" ||
                !Number.isFinite(consent.timestamp) ||
                Date.now() - consent.timestamp >
                    CONSENT_DURATION ||
                consent.timestamp > Date.now()
            ) {

                localStorage.removeItem(CONSENT_KEY);

                return null;

            }

            return consent;

        } catch (error) {

            return memoryConsent;

        }

    }


    function saveConsent(analytics) {

        const consent = {

            version: CONSENT_VERSION,

            essential: true,

            analytics: analytics === true,

            advertising: false,

            timestamp: Date.now()

        };

        memoryConsent = consent;

        try {

            localStorage.setItem(

                CONSENT_KEY,

                JSON.stringify(consent)

            );

        } catch (error) {

            console.warn(
                "Cookie preferences could not be stored."
            );

        }

        applyConsent(consent);

    }


    // ======================================
    // REMOVE ANALYTICS COOKIES
    // ======================================

    function removeAnalyticsCookies() {

        const cookies = document.cookie.split(";");

        const hostname = location.hostname;

        const parts = hostname.split(".");

        const domains = new Set([
            "",
            hostname,
            "." + hostname
        ]);

        for (
            let index = 1;
            index < parts.length - 1;
            index++
        ) {

            domains.add(
                "." + parts.slice(index).join(".")
            );

        }

        cookies.forEach(function (cookie) {

            const name = cookie
                .split("=")[0]
                .trim();

            const isAnalyticsCookie =

                name === "_ga" ||

                name.startsWith("_ga_") ||

                name === "_gid" ||

                name.startsWith("_gat") ||

                name.startsWith("_gac_") ||

                name.startsWith("_gcl_");

            if (!isAnalyticsCookie) {

                return;

            }

            domains.forEach(function (domain) {

                let value =

                    name + "=;" +

                    " Max-Age=0;" +

                    " Expires=Thu, 01 Jan 1970 00:00:00 GMT;" +

                    " Path=/; SameSite=Lax";

                if (domain) {

                    value += "; Domain=" + domain;

                }

                if (location.protocol === "https:") {

                    value += "; Secure";

                }

                document.cookie = value;

            });

        });

    }


    // ======================================
    // SAFE PAGE INFORMATION
    // ======================================

    function safePageLocation() {

        const allowedPaths = new Set([

            "/",

            "/instagram-reels-downloader",

            "/instagram-photo-downloader",

            "/instagram-video-downloader",

            "/instagram-story-downloader",

            "/instagram-highlights-downloader",

            "/instagram-audio-downloader",
            "/instagram-reels-audio-downloader",

            "/instagram-carousel-downloader",

            "/image-compressor",

            "/image-resizer",

            "/about",

            "/privacy",

            "/contact",

            "/terms",

            "/dmca"

        ]);

        const path = location.pathname;

        return location.origin + (

            allowedPaths.has(path)

                ? path

                : "/"

        );

    }


    // ======================================
    // PAGE VIEW TRACKING
    // ======================================

    function trackPageView() {

        if (
            !analyticsAllowed ||
            !analyticsConfigured ||
            window[DISABLE_KEY]
        ) {

            return;

        }

        window.gtag("event", "page_view", {

            send_to: GA_ID,

            page_location: safePageLocation(),

            page_title: document.title,

            page_referrer: ""

        });

    }


    // ======================================
    // LOAD GOOGLE ANALYTICS
    // ======================================

    function loadAnalytics() {

        if (!analyticsAllowed) {

            return;

        }

        window[DISABLE_KEY] = false;

        window.gtag("consent", "update", {

            analytics_storage: "granted",

            ad_storage: "denied",

            ad_user_data: "denied",

            ad_personalization: "denied"

        });

        if (analyticsConfigured) {

            trackPageView();

            return;

        }

        if (analyticsLoaded) {

            return;

        }

        analyticsLoaded = true;

        const script = document.createElement("script");

        script.id = "insta-dr-google-analytics";

        script.async = true;

        script.src =

            "https://www.googletagmanager.com/gtag/js?id=" +

            encodeURIComponent(GA_ID);

        script.onload = function () {

            if (!analyticsAllowed) {

                window[DISABLE_KEY] = true;

                analyticsLoaded = false;

                script.remove();

                return;

            }

            window.gtag("js", new Date());

            window.gtag("config", GA_ID, {

                send_page_view: false,

                allow_google_signals: false,

                allow_ad_personalization_signals: false,

                page_location: safePageLocation(),

                page_referrer: "",

                cookie_flags: "SameSite=Lax;Secure"

            });

            analyticsConfigured = true;

            trackPageView();

        };

        script.onerror = function () {

            analyticsLoaded = false;

            script.remove();

        };

        document.head.appendChild(script);

    }


    // ======================================
    // DISABLE GOOGLE ANALYTICS
    // ======================================

    function disableAnalytics() {

        analyticsAllowed = false;

        window[DISABLE_KEY] = true;

        window.gtag("consent", "update", {

            analytics_storage: "denied",

            ad_storage: "denied",

            ad_user_data: "denied",

            ad_personalization: "denied"

        });

        removeAnalyticsCookies();

    }


    // ======================================
    // APPLY CONSENT
    // ======================================

    function applyConsent(consent) {

        const previouslyAllowed = analyticsAllowed;

        analyticsAllowed = Boolean(

            consent && consent.analytics === true

        );

        if (analyticsAllowed) {

            if (!previouslyAllowed) {

                loadAnalytics();

            }

        } else {

            disableAnalytics();

        }

    }


    // ======================================
    // SAFE CUSTOM ANALYTICS EVENTS
    // ======================================

    const allowedEvents = new Set([

        "download_requested",

        "download_success",

        "download_failed",

        "audio_download_requested",

        "audio_download_success",

        "image_compressed",

        "image_resized"

    ]);

    const allowedTools = new Set([

        "reel",

        "post",

        "photo",

        "video",

        "story",

        "highlight",

        "audio",

        "carousel",
        "reel_audio",

        "image_compressor",

        "image_resizer"

    ]);


    window.instaDrTrackEvent = function (
        eventName,
        toolName
    ) {

        if (
            !analyticsAllowed ||
            !analyticsConfigured ||
            window[DISABLE_KEY]
        ) {

            return false;

        }

        if (!allowedEvents.has(eventName)) {

            return false;

        }

        if (!allowedTools.has(toolName)) {

            return false;

        }

        window.gtag("event", eventName, {

            send_to: GA_ID,

            tool_name: toolName,

            page_location: safePageLocation(),

            page_referrer: ""

        });

        return true;

    };


    // ======================================
    // CREATE BUTTON
    // ======================================

    function createButton(
        text,
        className,
        handler
    ) {

        const button = document.createElement("button");

        button.type = "button";

        button.className = className;

        button.textContent = text;

        button.addEventListener("click", handler);

        return button;

    }


    // ======================================
    // COOKIE BANNER
    // ======================================

    function showBanner() {

        if (banner) {

            banner.hidden = false;

            return;

        }

        banner = document.createElement("section");

        banner.id = "cookieBanner";

        banner.className = "cookie-banner";

        banner.setAttribute(

            "aria-label",

            "Cookie preferences"

        );

        const heading = document.createElement("h2");

        heading.textContent = "Your Privacy Matters";

        const description = document.createElement("p");

        description.textContent =

            "We use essential technologies to operate " +

            "our website. With your permission, we use " +

            "analytics cookies to understand website " +

            "usage and improve our tools.";

        const actions = document.createElement("div");

        actions.className = "cookie-actions";

        const accept = createButton(

            "Accept All",

            "btn btn-primary",

            function () {

                saveConsent(true);

                hideBanner();

            }

        );

        const reject = createButton(

            "Reject All",

            "btn btn-outline",

            function () {

                saveConsent(false);

                hideBanner();

            }

        );

        const settings = createButton(

            "Cookie Settings",

            "btn btn-secondary",

            openSettings

        );

        const privacy = document.createElement("a");

        privacy.href = "/privacy";

        privacy.textContent = "Privacy Policy";

        actions.append(

            accept,

            reject,

            settings

        );

        banner.append(

            heading,

            description,

            actions,

            privacy

        );

        document.body.appendChild(banner);

    }


    function hideBanner() {

        if (banner) {

            banner.hidden = true;

        }

    }


    // ======================================
    // COOKIE SETTINGS MODAL
    // ======================================

    function openSettings() {

        if (modal) {

            return;

        }

        previousFocus = document.activeElement;

        const current = readConsent();

        modal = document.createElement("div");

        modal.className = "cookie-overlay";

        const panel = document.createElement("section");

        panel.className = "cookie-modal";

        panel.setAttribute("role", "dialog");

        panel.setAttribute("aria-modal", "true");

        panel.setAttribute(

            "aria-labelledby",

            "cookieSettingsTitle"

        );

        const heading = document.createElement("h2");

        heading.id = "cookieSettingsTitle";

        heading.textContent = "Cookie Preferences";

        const description = document.createElement("p");

        description.textContent =

            "Choose which optional technologies " +

            "you allow on this website.";

        // Essential technologies

        const essential = document.createElement("div");

        essential.className = "cookie-category";

        const essentialTitle = document.createElement("h3");

        essentialTitle.textContent = "Essential Technologies";

        const essentialText = document.createElement("p");

        essentialText.textContent =

            "Required for website functionality " +

            "and remembering your privacy preferences.";

        const essentialStatus = document.createElement("strong");

        essentialStatus.textContent = "Always Active";

        essential.append(

            essentialTitle,

            essentialText,

            essentialStatus

        );

        // Analytics category

        const analytics = document.createElement("div");

        analytics.className = "cookie-category";

        const analyticsLabel = document.createElement("label");

        const analyticsCheckbox = document.createElement("input");

        analyticsCheckbox.type = "checkbox";

        analyticsCheckbox.id = "analyticsConsent";

        analyticsCheckbox.checked = Boolean(

            current && current.analytics

        );

        const analyticsTitle = document.createElement("strong");

        analyticsTitle.textContent = " Analytics Cookies";

        analyticsLabel.append(

            analyticsCheckbox,

            analyticsTitle

        );

        const analyticsText = document.createElement("p");

        analyticsText.textContent =

            "Help us understand website visits and " +

            "tool usage through Google Analytics.";

        analytics.append(

            analyticsLabel,

            analyticsText

        );

        // Advertising category

        const advertising = document.createElement("div");

        advertising.className = "cookie-category";

        const advertisingTitle = document.createElement("h3");

        advertisingTitle.textContent = "Advertising Cookies";

        const advertisingText = document.createElement("p");

        advertisingText.textContent =

            "Advertising cookies are not enabled " +

            "by this consent system.";

        advertising.append(

            advertisingTitle,

            advertisingText

        );

        // Modal actions

        const actions = document.createElement("div");

        actions.className = "cookie-actions";

        const save = createButton(

            "Save Preferences",

            "btn btn-primary",

            function () {

                saveConsent(

                    analyticsCheckbox.checked

                );

                hideBanner();

                closeSettings();

            }

        );

        const accept = createButton(

            "Accept All",

            "btn btn-secondary",

            function () {

                saveConsent(true);

                hideBanner();

                closeSettings();

            }

        );

        const reject = createButton(

            "Reject All",

            "btn btn-outline",

            function () {

                saveConsent(false);

                hideBanner();

                closeSettings();

            }

        );

        const close = createButton(

            "Close",

            "btn btn-outline",

            closeSettings

        );

        actions.append(

            save,

            accept,

            reject,

            close

        );

        panel.append(

            heading,

            description,

            essential,

            analytics,

            advertising,

            actions

        );

        modal.appendChild(panel);

        modal.addEventListener("click", function (event) {

            if (event.target === modal) {

                closeSettings();

            }

        });

        document.body.appendChild(modal);

        document.addEventListener(

            "keydown",

            handleModalKeyboard

        );

        analyticsCheckbox.focus();

    }


    // ======================================
    // ACCESSIBLE KEYBOARD CONTROLS
    // ======================================

    function handleModalKeyboard(event) {

        if (!modal) {

            return;

        }

        if (event.key === "Escape") {

            closeSettings();

            return;

        }

        if (event.key !== "Tab") {

            return;

        }

        const focusable = modal.querySelectorAll(

            "button:not([disabled]), " +

            "input:not([disabled]), a[href]"

        );

        const first = focusable[0];

        const last = focusable[focusable.length - 1];

        if (!first || !last) {

            return;

        }

        if (
            event.shiftKey &&
            document.activeElement === first
        ) {

            event.preventDefault();

            last.focus();

        } else if (
            !event.shiftKey &&
            document.activeElement === last
        ) {

            event.preventDefault();

            first.focus();

        }

    }


    function closeSettings() {

        if (!modal) {

            return;

        }

        modal.remove();

        modal = null;

        document.removeEventListener(

            "keydown",

            handleModalKeyboard

        );

        if (
            previousFocus &&
            previousFocus.isConnected &&
            previousFocus.getClientRects().length
        ) {

            previousFocus.focus();

        } else {

            const settingsLink = document.getElementById(
                "cookiePreferencesLink"
            );

            if (settingsLink) {

                settingsLink.focus();

            }

        }

    }


    // ======================================
    // PERMANENT COOKIE SETTINGS LINK
    // ======================================

    function addSettingsLink() {

        if (
            document.getElementById(
                "cookiePreferencesLink"
            )
        ) {

            return;

        }

        const button = createButton(

            "Cookie Preferences",

            "cookie-settings-link",

            openSettings

        );

        button.id = "cookiePreferencesLink";

        const footer =

            document.querySelector(".footer-bottom") ||

            document.querySelector(".site-footer") ||

            document.querySelector("footer");

        if (footer) {

            footer.appendChild(button);

        } else {

            document.body.appendChild(button);

        }

    }


    // ======================================
    // MULTI-TAB CONSENT SYNCHRONIZATION
    // ======================================

    window.addEventListener("storage", function (event) {

        if (
            event.key !== CONSENT_KEY &&
            event.key !== null
        ) {

            return;

        }

        memoryConsent = null;

        const consent = readConsent();

        applyConsent(consent);

        if (consent) {

            hideBanner();

        } else {

            showBanner();

        }

        if (modal) {

            closeSettings();

        }

    });


    // ======================================
    // RECHECK CONSENT
    // ======================================

    function recheckConsent() {

        const consent = readConsent();

        applyConsent(consent);

        if (!consent) {

            showBanner();

        }

    }


    document.addEventListener(

        "visibilitychange",

        function () {

            if (!document.hidden) {

                recheckConsent();

            }

        }

    );

    window.addEventListener(

        "pageshow",

        recheckConsent

    );


    // ======================================
    // INITIALIZE COOKIE SYSTEM
    // ======================================

    function initialize() {

        addSettingsLink();

        const consent = readConsent();

        applyConsent(consent);

        if (!consent) {

            showBanner();

        }

    }


    if (document.readyState === "loading") {

        document.addEventListener(

            "DOMContentLoaded",

            initialize,

            { once: true }

        );

    } else {

        initialize();

    }


    // ======================================
    // PUBLIC COOKIE SETTINGS FUNCTION
    // ======================================

    window.openCookieSettings = openSettings;


})();

# Third-party software

The image compiles [wacli](https://github.com/openclaw/wacli) at commit `7af3255508e80170921dbebceda6eb3b4d0197cc`. wacli is MIT-licensed, copyright2026 Peter Steinberger; its full notice is included in licenses/wacli-MIT.txt and the runtime image.

wacli uses Go dependencies listed in its pinned go.mod/go.sum. Runtime packages (Python, SQLite/libc, tini, certificates, timezone data and others pulled by Alpine) have their own licences. Inspect the image's package metadata/installed notices and upstream source before redistributing modified builds. Our MIT licence does not relicense dependencies. No WhatsApp account or message data is bundled.

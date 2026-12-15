"""Getting media from a link: direct file URLs (with SSRF protection) and YouTube / Instagram posts (via yt-dlp)."""
import glob
import http.client
import ipaddress
import mimetypes
import os
import re
import socket
import ssl
import urllib.parse

PLATFORMS = {"youtube.com": "YouTube", "youtu.be": "YouTube", "instagram.com": "Instagram", "tiktok.com": "TikTok", "x.com": "X",
             "twitter.com": "X", "facebook.com": "Facebook", "fb.watch": "Facebook", "vimeo.com": "Vimeo", "soundcloud.com": "SoundCloud"}
MAX_LINK_SECONDS = int(os.environ.get("MAX_LINK_SECONDS", 900))
CT_EXT = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp", "image/gif": "gif", "image/bmp": "bmp", "video/mp4": "mp4",
          "video/quicktime": "mov", "video/webm": "webm", "video/x-matroska": "mkv", "audio/mpeg": "mp3", "audio/wav": "wav", "audio/x-wav": "wav",
          "audio/mp4": "m4a", "audio/aac": "aac", "audio/ogg": "ogg", "audio/flac": "flac", "audio/x-m4a": "m4a"}


class LinkError(ValueError):
    """A problem the person can understand and act on."""


def platform_of(url):
    host = (urllib.parse.urlparse(url).hostname or "").lower()
    for dom, name in PLATFORMS.items():
        if host == dom or host.endswith("." + dom):
            return name
    return None


def ytdlp_available():
    try:
        import yt_dlp  # noqa: F401
        return True
    except ImportError:
        return False


def _resolve(host, port):
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror:
        raise LinkError("That web address could not be found.")
    ips = []
    for fam, _, _, _, sa in infos:
        ip = ipaddress.ip_address(sa[0])
        if not os.environ.get("ALLOW_PRIVATE_URLS") and (ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast or ip.is_unspecified):
            raise LinkError("That link points to a private or internal address, which is not allowed.")
        ips.append(sa[0])
    return ips[0]


class _Http(http.client.HTTPConnection):
    def __init__(self, host, port, ip, timeout):
        super().__init__(host, port, timeout=timeout)
        self._ip = ip

    def connect(self):
        self.sock = socket.create_connection((self._ip, self.port), self.timeout)


class _Https(http.client.HTTPSConnection):
    def __init__(self, host, port, ip, timeout):
        super().__init__(host, port, timeout=timeout)
        self._ip = ip

    def connect(self):
        raw = socket.create_connection((self._ip, self.port), self.timeout)
        self.sock = ssl.create_default_context().wrap_socket(raw, server_hostname=self.host)


def fetch_direct(url, dest_dir, max_bytes, progress=lambda *_: None):
    """Download a plain media URL. Every hop is checked so a redirect cannot reach internal addresses."""
    for _ in range(5):
        u = urllib.parse.urlparse(url)
        if u.scheme not in ("http", "https") or not u.hostname:
            raise LinkError("Please paste a full link starting with http:// or https://")
        port = u.port or (443 if u.scheme == "https" else 80)
        ip = _resolve(u.hostname, port)
        conn = (_Https if u.scheme == "https" else _Http)(u.hostname, port, ip, 25)
        path = (u.path or "/") + (("?" + u.query) if u.query else "")
        try:
            conn.request("GET", path, headers={"Host": u.netloc, "User-Agent": "Mozilla/5.0 VeriScope", "Accept": "*/*"})
            r = conn.getresponse()
        except (OSError, ssl.SSLError, http.client.HTTPException) as e:
            raise LinkError(f"Could not download the link: {e}")
        if r.status in (301, 302, 303, 307, 308) and r.getheader("Location"):
            url = urllib.parse.urljoin(url, r.getheader("Location"))
            conn.close()
            continue
        if r.status != 200:
            conn.close()
            raise LinkError(f"The server answered {r.status} {r.reason}. The file may be private or removed.")
        ctype = (r.getheader("Content-Type") or "").split(";")[0].strip().lower()
        if ctype in ("text/html", "application/xhtml+xml"):
            conn.close()
            raise LinkError("That link is a web page, not a media file. Paste a direct link to the image, video or audio file, or a YouTube / Instagram post link.")
        total = int(r.getheader("Content-Length") or 0)
        if total and total > max_bytes:
            conn.close()
            raise LinkError(f"The file is {total / 1e6:.0f} MB, above the {max_bytes / 1e6:.0f} MB limit.")
        name = os.path.basename(urllib.parse.unquote(u.path)) or "download"
        cd = r.getheader("Content-Disposition") or ""
        m = re.search(r'filename\*?=(?:UTF-8\'\')?"?([^";]+)', cd)
        if m:
            name = os.path.basename(urllib.parse.unquote(m.group(1)))
        name = re.sub(r"[^\w.\- ]", "_", name)[:80] or "download"
        if "." not in name or name.rsplit(".", 1)[-1].lower() not in set(CT_EXT.values()) | {"jpeg", "mov", "m4v", "avi", "mpg", "mpeg", "ogg", "oga", "opus", "wma", "aiff", "amr", "3gp"}:
            name += "." + (CT_EXT.get(ctype) or (mimetypes.guess_extension(ctype) or ".bin").lstrip("."))
        dest = os.path.join(dest_dir, name)
        got = 0
        with open(dest, "wb") as fh:
            while True:
                chunk = r.read(262144)
                if not chunk:
                    break
                got += len(chunk)
                if got > max_bytes:
                    fh.close()
                    os.remove(dest)
                    raise LinkError(f"The file is larger than the {max_bytes / 1e6:.0f} MB limit.")
                fh.write(chunk)
                if total:
                    progress(f"Downloading {got / 1e6:.1f} / {total / 1e6:.1f} MB", got / total)
        conn.close()
        return dest, name, {"url": url, "author": "", "date": "", "note": "Downloaded from a direct link."}
    raise LinkError("Too many redirects.")


def fetch_platform(url, dest_dir, max_bytes, progress=lambda *_: None):
    """YouTube / Instagram / etc. through yt-dlp. These platforms re-encode every upload, so the result is flagged as such."""
    try:
        import yt_dlp
    except ImportError:
        raise LinkError("Link downloads need the yt-dlp package. Run: pip install yt-dlp")
    plat = platform_of(url)

    def hook(d):
        if d.get("status") == "downloading":
            tot = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            if tot:
                progress(f"Downloading from {plat}: {d['downloaded_bytes'] / 1e6:.1f} / {tot / 1e6:.1f} MB", d["downloaded_bytes"] / tot)

    opts = {"outtmpl": os.path.join(dest_dir, "%(id)s.%(ext)s"), "noplaylist": True, "quiet": True, "no_warnings": True,
            "format": "bv*[height<=720]+ba/b[height<=720]/b", "merge_output_format": "mp4", "max_filesize": max_bytes,
            "socket_timeout": 25, "retries": 2, "progress_hooks": [hook]}
    if os.environ.get("YTDLP_COOKIES") and os.path.exists(os.environ["YTDLP_COOKIES"]):
        opts["cookiefile"] = os.environ["YTDLP_COOKIES"]
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            progress(f"Asking {plat} for the post", 0.02)
            info = ydl.extract_info(url, download=False)
            if info.get("entries"):
                info = next(e for e in info["entries"] if e)
            if (info.get("duration") or 0) > MAX_LINK_SECONDS:
                raise LinkError(f"This video is {info['duration'] / 60:.0f} minutes long. The limit for links is {MAX_LINK_SECONDS // 60} minutes.")
            ydl.process_ie_result(info, download=True)
    except LinkError:
        raise
    except Exception as e:  # yt_dlp.utils.DownloadError and friends
        msg = str(e)
        low = msg.lower()
        if "login" in low or "cookies" in low or "private" in low or "authentication" in low:
            raise LinkError(f"{plat} wants a signed-in account to show this post (private, age-limited or login-walled). Download the file yourself and upload it here.")
        if "confirm you" in low and "bot" in low:
            raise LinkError("YouTube refused this server's request (it blocks many cloud servers). Upload the downloaded file instead, or ask the admin to set YTDLP_COOKIES.")
        if "unsupported url" in low:
            raise LinkError("That link is not a post that can be downloaded.")
        raise LinkError(f"Could not download from {plat}: {msg.splitlines()[-1][:200]}")
    files = [f for f in glob.glob(os.path.join(dest_dir, f"{info.get('id', '*')}.*")) if not f.endswith((".part", ".json"))]
    if not files:
        raise LinkError(f"{plat} did not give a downloadable file for this link.")
    path = max(files, key=os.path.getsize)
    date = info.get("upload_date") or ""
    src = {"url": url, "author": str(info.get("uploader") or info.get("channel") or "")[:200],
           "date": f"{date[:4]}-{date[4:6]}-{date[6:8]}" if len(date) == 8 else "",
           "note": f"Fetched from {plat}: {str(info.get('title') or '')[:200]}"}
    return path, os.path.basename(path), src


def fetch(url, dest_dir, max_bytes, progress=lambda *_: None):
    """Returns (path, filename, source_dict, platform_name_or_None)."""
    url = url.strip()
    plat = platform_of(url)
    if plat:
        host = urllib.parse.urlparse(url).hostname
        if urllib.parse.urlparse(url).scheme not in ("http", "https") or not host:
            raise LinkError("Please paste a full link starting with https://")
        path, name, src = fetch_platform(url, dest_dir, max_bytes, progress)
        return path, name, src, plat
    path, name, src = fetch_direct(url, dest_dir, max_bytes, progress)
    return path, name, src, None

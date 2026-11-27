"""Email via local Linux sendmail, and Microsoft Teams incoming webhooks."""
from __future__ import annotations

import json
import shutil
import subprocess
import urllib.error
import urllib.request
from dataclasses import dataclass
from email.message import EmailMessage
from typing import Sequence


@dataclass
class EmailChannelSettings:
    enabled: bool = False
    from_address: str = "lego@example.com"
    sendmail_path: str = "/usr/sbin/sendmail"


@dataclass
class TeamsChannelSettings:
    enabled: bool = False
    webhook_url: str = ""


def send_email(
    cfg: EmailChannelSettings,
    *,
    to: Sequence[str],
    subject: str,
    body: str,
    html: str | None = None,
    inline_images: dict[str, tuple[bytes, str]] | None = None,
) -> None:
    """Hand the message to the local MTA (sendmail-compatible binary).

    Uses ``sendmail -t -oi`` so From/To/Subject come from the message headers.
    Typical on Linux with Postfix / Exim / sendmail already configured.

    When ``html`` is set, sends multipart/alternative (plain + HTML). Optional
    ``inline_images`` maps Content-ID (without angle brackets) → (bytes, mime),
    attached for ``cid:`` references in the HTML part.
    """
    if not to:
        return
    binary = (cfg.sendmail_path or "").strip() or "/usr/sbin/sendmail"
    if not shutil.which(binary) and not _is_executable(binary):
        raise RuntimeError("sendmail not found at %s (install postfix/sendmail or set the path)" % binary)

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = cfg.from_address
    msg["To"] = ", ".join(to)
    msg.set_content(body)
    if html:
        msg.add_alternative(html, subtype="html")
        if inline_images:
            html_part = msg.get_payload()[-1]
            for cid, (data, mime) in inline_images.items():
                maintype, _, subtype = mime.partition("/")
                html_part.add_related(data, maintype=maintype or "image", subtype=subtype or "png", cid=cid)

    try:
        proc = subprocess.run(
            [binary, "-t", "-oi"],
            input=msg.as_bytes(),
            capture_output=True,
            timeout=60,
            check=False,
        )
    except FileNotFoundError as exc:
        raise RuntimeError("sendmail not found at %s" % binary) from exc
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("sendmail timed out") from exc
    if proc.returncode != 0:
        err = (proc.stderr or b"").decode("utf-8", errors="replace").strip()
        raise RuntimeError("sendmail exited %s: %s" % (proc.returncode, err or "no stderr"))


def _is_executable(path: str) -> bool:
    import os
    return os.path.isfile(path) and os.access(path, os.X_OK)


def send_teams(cfg: TeamsChannelSettings, *, title: str, text: str, facts: list[dict] | None = None,
               link: str | None = None) -> None:
    if not cfg.webhook_url:
        raise RuntimeError("Teams webhook URL is not configured")
    card = {
        "@type": "MessageCard",
        "@context": "https://schema.org/extensions",
        "themeColor": "E60000",
        "summary": title,
        "sections": [{
            "activityTitle": title,
            "text": text,
            "facts": [{"name": f["name"], "value": f["value"]} for f in (facts or [])],
        }],
    }
    if link:
        card["potentialAction"] = [{
            "@type": "OpenUri",
            "name": "Open in Lego",
            "targets": [{"os": "default", "uri": link}],
        }]
    data = json.dumps(card).encode("utf-8")
    req = urllib.request.Request(
        cfg.webhook_url, data=data,
        headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            if resp.status >= 300:
                raise RuntimeError("Teams webhook returned HTTP %s" % resp.status)
    except urllib.error.HTTPError as exc:
        raise RuntimeError("Teams webhook HTTP %s: %s" % (exc.code, exc.read()[:200])) from exc

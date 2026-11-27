"""Local sendmail delivery (no SMTP)."""
from __future__ import annotations

from app.services.notify_channels import EmailChannelSettings, send_email


def test_sendmail_invokes_binary(monkeypatch, tmp_path):
    calls = {}
    script = tmp_path / "sendmail"
    script.write_text("#!/bin/sh\ncat > /dev/null\n", encoding="utf-8")
    script.chmod(0o755)

    def fake_run(args, input=None, capture_output=False, timeout=None, check=False):
        calls["args"] = args
        calls["input"] = input
        class R:
            returncode = 0
            stderr = b""
        return R()

    monkeypatch.setattr("app.services.notify_channels.subprocess.run", fake_run)
    monkeypatch.setattr("app.services.notify_channels.shutil.which", lambda p: str(script))

    send_email(
        EmailChannelSettings(enabled=True, from_address="lego@example.com", sendmail_path=str(script)),
        to=["a@example.com"], subject="Hello", body="Body line",
    )
    assert calls["args"][:3] == [str(script), "-t", "-oi"]
    assert b"To: a@example.com" in calls["input"]
    assert b"From: lego@example.com" in calls["input"]
    assert b"Hello" in calls["input"]


def test_sendmail_html_with_inline_logo(monkeypatch, tmp_path):
    from app.services.email_brand import LOGO_CID, lego_mark_png

    calls = {}
    script = tmp_path / "sendmail"
    script.write_text("#!/bin/sh\ncat > /dev/null\n", encoding="utf-8")
    script.chmod(0o755)

    def fake_run(args, input=None, capture_output=False, timeout=None, check=False):
        calls["input"] = input
        class R:
            returncode = 0
            stderr = b""
        return R()

    monkeypatch.setattr("app.services.notify_channels.subprocess.run", fake_run)
    monkeypatch.setattr("app.services.notify_channels.shutil.which", lambda p: str(script))

    send_email(
        EmailChannelSettings(enabled=True, from_address="lego@example.com", sendmail_path=str(script)),
        to=["a@example.com"], subject="Report", body="plain",
        html='<html><body><img src="cid:lego-mark" alt="Lego"/></body></html>',
        inline_images={LOGO_CID: (lego_mark_png(), "image/png")},
    )
    raw = calls["input"]
    assert b"text/html" in raw
    assert b"cid:lego-mark" in raw or b"Content-ID: <lego-mark>" in raw
    # Logo is attached as base64 (PNG magic ends up as iVBOR…)
    assert b"iVBOR" in raw or b"image/png" in raw

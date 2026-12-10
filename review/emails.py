"""Review panel emails: invite, password reset, rule change proposed, decision on a proposal,
a document flagged as not belonging (``designs/GapsFlagEmail.dc.html``) and the decision on it.

Sent through ``subscriptions.mail.send_email`` (Gmail API service account, same settings as
the subscription emails). Styled like ``subscriptions/email_brand.py``; the UIC logo is
about 104px wide here (the digests use 53px). The rule-change email follows
``designs/FinalRuleChangeEmail.dc.html``; the decision email follows its style.
"""

from __future__ import annotations

import html
import logging
from typing import Any

from review import config
from subscriptions import email_brand as brand

logger = logging.getLogger(__name__)

LOGO_WIDTH_PX = 104
YELLOW = "#f8cf4d"
MINT = "#7bedd8"
SITE = "MMIP Policy Tracker"


def _e(s: Any) -> str:
    return html.escape(str(s or ""), quote=True)


def _logo_src() -> str:
    from subscriptions import mail

    if mail._mail_provider() == "gmail" and not _local_only():  # noqa: SLF001 - same switch the digests use
        return brand.LOGO_CID_SRC
    return f"{mail._email_asset_origin()}{brand.LOGO_PATH}"  # noqa: SLF001


def _label(text: str, color: str = brand.MUTED, top: int = 32) -> str:
    return (
        f'<p style="margin:{top}px 0 0;font-size:12px;font-weight:700;letter-spacing:3px;'
        f'text-transform:uppercase;color:{color};">{_e(text)}</p>'
    )


def _button(href: str, text: str) -> str:
    return (
        '<table role="presentation" cellpadding="0" cellspacing="0" border="0" style="margin-top:40px;"><tr>'
        f'<td style="border-radius:999px;background:{brand.ACCENT};">'
        f'<a href="{_e(href)}" style="display:inline-block;padding:18px 44px;font-family:{brand.FONT_STACK};'
        'font-size:12px;font-weight:700;letter-spacing:3px;color:#ffffff;text-decoration:none;'
        f'text-transform:uppercase;">{_e(text)}</a></td></tr></table>'
    )


def _frame(body: str, footer: str) -> str:
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<meta name="color-scheme" content="dark"><title>{_e(SITE)}</title></head>
<body style="margin:0;padding:0;background:{brand.BACKGROUND};">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="background:{brand.BACKGROUND};">
<tr><td align="center" style="padding:60px 24px 40px;">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="max-width:544px;font-family:{brand.FONT_STACK};color:{brand.FOREGROUND};">
<tr><td align="center"><img src="{_logo_src()}" width="{LOGO_WIDTH_PX}" alt="{_e(brand.LOGO_ALT)}" style="display:block;width:{LOGO_WIDTH_PX}px;height:auto;border:0;"></td></tr>
<tr><td style="padding-top:32px;"><div style="height:3px;background:{brand.ACCENT};line-height:3px;font-size:0;">&nbsp;</div></td></tr>
<tr><td style="padding-top:40px;">{body}</td></tr>
<tr><td align="center" style="padding-top:56px;font-size:12px;line-height:20px;color:{brand.MUTED};">{footer}<br>{_e(brand.ORG_NAME)}</td></tr>
</table></td></tr></table></body></html>"""


def _local_only() -> bool:
    from subscriptions import mail

    override = config.mail_override()
    if override:
        return override in ("log", "none", "stdout")
    return mail._mail_provider() in ("", "log", "none", "stdout")  # noqa: SLF001


def _deliver(to: str, subject: str, page: str, kind: str, *, local: bool = False) -> None:
    from subscriptions import mail

    if local or _local_only():
        outbox = config.dev_outbox_dir()
        if outbox:
            outbox.mkdir(parents=True, exist_ok=True)
            safe = "".join(ch if ch.isalnum() else "_" for ch in to)[:60]
            from review.db import utc_now

            path = outbox / f"{utc_now().strftime('%Y%m%d-%H%M%S')}-{kind}-{safe}.html"
            path.write_text(page, encoding="utf-8")
            try:
                path.chmod(0o600)
            except OSError:
                pass
        logger.info("review mail kept local (%s): %s to %s", kind, subject, to)
        return
    mail.send_email(to=to, subject=subject, html=page)


# --- renderers (pure: subject, html) --------------------------------------------------


def render_invite(*, link: str, inviter: str, name: str, access_ends: str | None) -> tuple[str, str]:
    hello = f"Welcome, {_e(name.split(' ')[0])}" if name else "You’re invited"
    ends = f" Your access ends {_e(access_ends)}." if access_ends else ""
    body = (
        _label("MMIP Policy Tracker · Review", brand.ACCENT, 0)
        + f'<h1 style="margin:16px 0 0;font-size:24px;line-height:34px;font-weight:600;">{hello}</h1>'
        + f'<p style="margin:14px 0 0;font-size:16px;line-height:28px;font-weight:300;">{_e(inviter)} invited you to review flagged answers on the MMIP Policy Tracker. Set a password to finish.{ends}</p>'
        + _button(link, "Set your password")
        + f'<p style="margin:20px 0 0;font-size:13px;line-height:22px;color:{brand.MUTED};">The link works once, for 7 days. If this address is a Google account, you can sign in with Google instead.</p>'
    )
    return "You’re invited to review for the MMIP Policy Tracker", _frame(body, "You got this because a UIC admin invited you.")


def render_reset(*, link: str) -> tuple[str, str]:
    body = (
        _label("Reset your password", brand.ACCENT, 0)
        + '<h1 style="margin:16px 0 0;font-size:24px;line-height:34px;font-weight:600;">Set a new password</h1>'
        + '<p style="margin:14px 0 0;font-size:16px;line-height:28px;font-weight:300;">Someone asked to reset the password for this address on the MMIP Policy Tracker review panel.</p>'
        + _button(link, "Set a new password")
        + f'<p style="margin:20px 0 0;font-size:13px;line-height:22px;color:{brand.MUTED};">The link works once, for one hour. If you didn’t ask for this, you can ignore this email; your password stays the same.</p>'
    )
    return "Reset your MMIP Policy Tracker review password", _frame(body, "You got this because a password reset was requested for your address.")


def _line_with_change(before: str, added: str) -> str:
    before_html = f"{_e(before)} " if before else ""
    return (
        f'<p style="margin:14px 0 0;font-size:16px;line-height:28px;color:rgba(255,255,255,0.9);">{before_html}'
        f'<span style="color:{MINT};border-bottom:1px solid {MINT};">{_e(added)}</span></p>'
    )


def render_rule_change_proposed(p: dict[str, Any], *, link: str) -> tuple[str, str]:
    line = "a new line" if p["line"] == "New" else f"the {p['line']} line"
    src = p.get("source") or {}
    state = (src.get("place") or "").split(" · ")[0].title()
    origin = f" · from {_e(src.get('billId'))}" + (f" ({_e(state)})" if state else "") if src.get("billId") else ""
    warn_bits = []
    if p.get("conflict"):
        warn_bits.append(p["conflict"].rstrip(".") + ".")
    n = len(p.get("affected") or [])
    if n:
        warn_bits.append(f"{n} recorded answer{'s' if n != 1 else ''} could change.")
    warn = (
        f'<p style="margin:28px 0 0;padding:16px 20px;border:1px solid rgba(248,207,77,0.6);border-radius:16px;font-size:14px;line-height:24px;">{_e(" ".join(warn_bits))}</p>'
        if warn_bits
        else ""
    )
    body = (
        _label("Proposed rule change", YELLOW, 0)
        + f'<h1 style="margin:16px 0 0;font-size:24px;line-height:34px;font-weight:600;">{_e(p["by"])} wants to change {_e(line)}</h1>'
        + f'<p style="margin:10px 0 0;font-size:15px;line-height:24px;color:{brand.MUTED};">{_e(p["waveTitle"])}{origin}</p>'
        + _label("The line, with the change", top=36)
        + _line_with_change(p.get("before") or "", p.get("added") or "")
        + (_label("Why") + f'<p style="margin:14px 0 0;font-size:16px;line-height:28px;font-weight:300;">“{_e(p["why"])}”</p>' if p.get("why") else "")
        + warn
        + _button(link, "Review the proposal")
        + f'<p style="margin:20px 0 0;font-size:13px;line-height:22px;color:{brand.MUTED};">Approve it, edit the wording, or reject it. Until it’s decided, reviewers keep using the rule as written.</p>'
    )
    subject = f"Rule change proposed: {p['waveTitle']}, {'new line' if p['line'] == 'New' else p['line'] + ' line'}"
    return subject, _frame(body, "You get these because you’re a rule manager for the MMIP Policy Tracker.")


def render_rule_change_decided(p: dict[str, Any], *, decided_by: str, link: str) -> tuple[str, str]:
    approved = p["status"] == "approved"
    line = "new line" if p["line"] == "New" else f"{p['line']} line"
    if approved:
        head = f"Your change to the {line} was approved"
        detail = "Reviewers see the new line now. It reaches UIC’s AI model at the next release, after a run against the answer key."
        quoted = _label("The line now reads") + _line_with_change("", p.get("change") or p.get("added") or "")
    else:
        head = f"Your change to the {line} wasn’t approved"
        detail = "The rule stays as written."
        quoted = _label("What you proposed") + _line_with_change("", p.get("added") or "")
    note = (
        _label(f"Note from {decided_by}") + f'<p style="margin:14px 0 0;font-size:16px;line-height:28px;font-weight:300;">“{_e(p["note"])}”</p>'
        if p.get("note")
        else ""
    )
    body = (
        _label("Rule change " + ("approved" if approved else "rejected"), brand.ACCENT if approved else brand.FOREGROUND, 0)
        + f'<h1 style="margin:16px 0 0;font-size:24px;line-height:34px;font-weight:600;">{_e(head)}</h1>'
        + f'<p style="margin:10px 0 0;font-size:15px;line-height:24px;color:{brand.MUTED};">{_e(p["waveTitle"])}'
        + (f" · from {_e(p['billId'])}" if p.get("billId") else "")
        + f" · decided by {_e(decided_by)}</p>"
        + quoted
        + note
        + f'<p style="margin:28px 0 0;font-size:16px;line-height:28px;font-weight:300;">{_e(detail)}</p>'
        + _button(link, "Back to your waves")
    )
    subject = f"Rule change {'approved' if approved else 'not approved'}: {p['waveTitle']}, {line}"
    return subject, _frame(body, "You got this because you proposed a rule change on the MMIP Policy Tracker.")


def _flag_meta(f: dict[str, Any]) -> str:
    state = (f.get("place") or "").split(" · ")[0].title()
    waves = f.get("waves") or []
    where = f"set aside from the {waves[0]} wave" if len(waves) == 1 else ("set aside from " + ", ".join(waves) if waves else "")
    return " · ".join(x for x in (f.get("billId"), state, where) if x)


def render_flag_raised(f: dict[str, Any], *, link: str) -> tuple[str, str]:
    as_ = {"notmmip": "as not about MMIP", "dup": "as a duplicate", "notpolicy": "as not a policy document"}.get(f["reason"], "")
    doc = f.get("title") or f.get("billId") or "Untitled"
    body = (
        _label("Doesn’t belong", YELLOW, 0)
        + f'<h1 style="margin:16px 0 0;font-size:24px;line-height:34px;font-weight:600;">{_e(f["by"])} flagged a document {_e(as_)}</h1>'
        + f'<p style="margin:10px 0 0;font-size:15px;line-height:24px;color:{brand.MUTED};">{_e(_flag_meta(f))}</p>'
        + _label("The document", top=36)
        + f'<p style="margin:14px 0 0;font-size:16px;line-height:28px;font-weight:300;">{_e(doc)}'
        + (f'<br><span style="color:{brand.MUTED};">{_e(f["docMeta"])}</span>' if f.get("docMeta") else "")
        + "</p>"
        + (_label("Note") + f'<p style="margin:14px 0 0;font-size:16px;line-height:28px;font-weight:300;">“{_e(f["note"])}”</p>' if f.get("note") else "")
        + (f'<p style="margin:14px 0 0;font-size:16px;line-height:28px;font-weight:300;">Kept instead: {_e(f["keep"])}</p>' if f.get("keep") else "")
        + _label("Decide", top=36)
        + '<p style="margin:14px 0 0;font-size:16px;line-height:28px;font-weight:300;">Approve removes it from the tracker; decline puts it back in its wave. '
        "Until one of you decides, it stays out of every wave.</p>"
        + _button(link, "Decide")
    )
    subject = f"Flagged as not belonging: {f.get('billId') or ''}{', ' if f.get('billId') else ''}{doc}"
    return subject, _frame(body, "You get these because you’re a rule manager for the MMIP Policy Tracker.")


def render_flag_decided(f: dict[str, Any], *, decided_by: str, link: str) -> tuple[str, str]:
    removed = f["status"] == "approved"
    doc = f.get("title") or f.get("billId") or "the document"
    waves = ", ".join(f.get("waves") or []) or "its wave"
    if removed:
        head = "The document you flagged was removed"
        detail = "Its Pending row is set to Rejected. The next approval sync deletes it, and discovery won’t add the link again."
    else:
        head = "The document you flagged stays"
        detail = f"It’s back in {waves}, so it’ll come up for an answer again."
    body = (
        _label("Removed" if removed else "Kept", brand.ACCENT if removed else brand.FOREGROUND, 0)
        + f'<h1 style="margin:16px 0 0;font-size:24px;line-height:34px;font-weight:600;">{_e(head)}</h1>'
        + f'<p style="margin:10px 0 0;font-size:15px;line-height:24px;color:{brand.MUTED};">'
        + " · ".join(_e(x) for x in (f.get("billId"), f.get("reasonLabel"), f"decided by {decided_by}") if x)
        + "</p>"
        + _label("The document", top=36)
        + f'<p style="margin:14px 0 0;font-size:16px;line-height:28px;font-weight:300;">{_e(doc)}</p>'
        + f'<p style="margin:28px 0 0;font-size:16px;line-height:28px;font-weight:300;">{_e(detail)}</p>'
        + _button(link, "Back to your waves")
    )
    subject = f"{'Removed' if removed else 'Kept'}: {doc}"
    return subject, _frame(body, "You got this because you flagged a document on the MMIP Policy Tracker.")


# --- senders --------------------------------------------------------------------------


def send_invite(to: str, *, token: str, inviter: str, name: str, access_ends: str | None) -> None:
    link = f"{config.public_origin()}/review/set-password?token={token}"
    subject, page = render_invite(link=link, inviter=inviter, name=name, access_ends=_pretty_date(access_ends))
    _deliver(to, subject, page, "invite")


def send_reset(to: str, *, token: str) -> None:
    link = f"{config.public_origin()}/review/set-password?token={token}"
    subject, page = render_reset(link=link)
    _deliver(to, subject, page, "reset")


def send_rule_change_proposed(to: str, p: dict[str, Any]) -> None:
    link = f"{config.public_origin()}/review/rule-changes?id={p['id']}"
    subject, page = render_rule_change_proposed(p, link=link)
    _deliver(to, subject, page, "rule-change")


def send_rule_change_decided(to: str, p: dict[str, Any], *, decided_by: str) -> None:
    subject, page = render_rule_change_decided(p, decided_by=decided_by, link=f"{config.public_origin()}/review")
    _deliver(to, subject, page, "decision")


def send_flag_raised(to: str, f: dict[str, Any], *, local: bool = False) -> None:
    """``local``: test bills (fixture mode) never email real rule managers."""
    subject, page = render_flag_raised(f, link=f"{config.public_origin()}/review/rule-changes?flag={f['id']}")
    _deliver(to, subject, page, "flag", local=local)


def send_flag_decided(to: str, f: dict[str, Any], *, decided_by: str, local: bool = False) -> None:
    subject, page = render_flag_decided(f, decided_by=decided_by, link=f"{config.public_origin()}/review")
    _deliver(to, subject, page, "flag-decision", local=local)


def _pretty_date(raw: str | None) -> str | None:
    if not raw:
        return None
    from datetime import date

    try:
        d = date.fromisoformat(raw[:10])
    except ValueError:
        return raw
    return f"{d.strftime('%B')} {d.day}, {d.year}"

"""Customer dispatch notices using the store's authenticated SMTP connection."""
import base64
import hashlib
import html
import json
import os
import re
import smtplib
import ssl
import time
from email.message import EmailMessage
from email.utils import formataddr, parseaddr
from pathlib import Path
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen

from flask import current_app


class DispatchMailError(Exception):
    def __init__(self, message, uncertain=False):
        super().__init__(message)
        self.uncertain = uncertain


def validate_tracking_url(value):
    value = value.strip()
    try:
        parsed = urlsplit(value)
        valid = (parsed.scheme == 'https' and parsed.hostname and '.' in parsed.hostname
                 and not parsed.username and not parsed.password
                 and parsed.port in {None, 443} and len(value) <= 2048
                 and not any(c.isspace() or ord(c) < 32 for c in value))
    except ValueError:
        valid = False
    if not valid:
        raise ValueError('Enter a complete HTTPS tracking link, without spaces or login details.')
    return value


def tracking_fingerprint(order):
    return hashlib.sha256(json.dumps([order.shipping_carrier or '', order.tracking_url or ''],
                                    ensure_ascii=True).encode()).hexdigest()


def mail_readiness():
    c = current_app.config
    if not c.get('SMTP_HOST') or not c.get('SMTP_USER'):
        return False, 'Connect the store email account before sending dispatch notices.'
    oauth = bool(c.get('SMTP_OAUTH_CLIENT_ID') and c.get('SMTP_OAUTH_TOKEN_FILE')
                 and Path(c['SMTP_OAUTH_TOKEN_FILE']).is_file())
    outlook = c['SMTP_USER'].lower().rsplit('@', 1)[-1] in {
        'outlook.com', 'hotmail.com', 'live.com', 'msn.com'}
    if (outlook or c.get('SMTP_OAUTH_CLIENT_ID')) and not oauth:
        return False, 'The store Outlook mailbox needs its secure OAuth connection. Tracking can still be saved.'
    if not oauth and not c.get('SMTP_PASSWORD'):
        return False, 'The store email credentials are not configured. Tracking can still be saved.'
    return True, ''


def outlook_access_token():
    # Separate lock survives atomic token-file replacement across Gunicorn workers.
    import fcntl
    c = current_app.config
    path = Path(c['SMTP_OAUTH_TOKEN_FILE'])
    try:
        if path.stat().st_mode & 0o077:
            raise ValueError('Token file must have owner-only permissions.')
        lock_fd = os.open(str(path) + '.lock', os.O_CREAT | os.O_RDWR, 0o600)
        with os.fdopen(lock_fd, 'w') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            data = json.loads(path.read_text())
            if data.get('access_token') and data.get('expires_at', 0) > time.time() + 60:
                return data['access_token']
            tenant = c['SMTP_OAUTH_TENANT']
            if not re.fullmatch(r'[A-Za-z0-9-]+', tenant):
                raise ValueError('Invalid OAuth tenant.')
            params = dict(client_id=c['SMTP_OAUTH_CLIENT_ID'], grant_type='refresh_token',
                          refresh_token=data['refresh_token'],
                          scope='https://outlook.office.com/SMTP.Send offline_access')
            if c.get('SMTP_OAUTH_CLIENT_SECRET'):
                params['client_secret'] = c['SMTP_OAUTH_CLIENT_SECRET']
            request = Request(f'https://login.microsoftonline.com/{tenant}/oauth2/v2.0/token',
                              data=urlencode(params).encode())
            with urlopen(request, timeout=20) as response:
                fresh = json.load(response)
            data.update(access_token=fresh['access_token'],
                        refresh_token=fresh.get('refresh_token', data['refresh_token']),
                        expires_at=time.time() + int(fresh['expires_in']))
            import tempfile
            fd, temp = tempfile.mkstemp(prefix='.mail-token-', dir=path.parent)
            try:
                with os.fdopen(fd, 'w') as output:
                    json.dump(data, output)
                os.replace(temp, path)
            finally:
                if os.path.exists(temp):
                    os.unlink(temp)
            return data['access_token']
    except Exception:
        raise DispatchMailError('The Outlook connection needs attention. Reconnect the store mailbox.') from None


_CURRENCY_SYMBOLS = {'GBP': '£', 'EUR': '€', 'USD': '$', 'CHF': 'CHF '}


def _format_money(minor_units, currency):
    symbol = _CURRENCY_SYMBOLS.get((currency or 'GBP').upper(), f'{currency} ')
    return f'{symbol}{minor_units / 100:.2f}'


def _format_shipping_address(shipping_details):
    if not isinstance(shipping_details, dict):
        return []
    lines = []
    name = (shipping_details.get('name') or '').strip()
    if name:
        lines.append(name)
    address = shipping_details.get('address') or {}
    if isinstance(address, dict):
        for key in ('line1', 'line2'):
            val = (address.get(key) or '').strip()
            if val:
                lines.append(val)
        city_line = ' '.join(
            part for part in ((address.get('city') or '').strip(), (address.get('state') or '').strip(),
                              (address.get('postal_code') or '').strip()) if part
        )
        if city_line:
            lines.append(city_line)
        country = (address.get('country') or '').strip().upper()
        if country:
            lines.append('United Kingdom' if country == 'GB' else country)
    return lines


def _kitaly_email_html(*, eyebrow, title, body_html, cta_label=None, cta_url=None, footer_note='', store_url='https://kitaly-official.com', contact_email=''):
    e = html.escape
    cta_block = ''
    if cta_label and cta_url:
        cta_block = (
            f'<tr><td style="padding:24px 0 8px;">'
            f'<a href="{e(cta_url, quote=True)}" style="display:inline-block;padding:14px 24px;'
            f'background:#e6db4f;color:#171815;border:1px solid #171815;text-decoration:none;'
            f'font-family:\'Helvetica Neue\',Arial,sans-serif;font-size:13px;font-weight:700;'
            f'letter-spacing:1.2px;text-transform:uppercase;">{e(cta_label)}</a>'
            f'</td></tr>'
        )
    contact_line = ''
    if contact_email:
        contact_line = f' · <a href="mailto:{e(contact_email, quote=True)}" style="color:#454b40;text-decoration:underline;">{e(contact_email)}</a>'
    return (
        '<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"></head>'
        '<body style="margin:0;padding:0;background:#f7f3e9;color:#171815;font-family:\'Helvetica Neue\',Arial,sans-serif;-webkit-font-smoothing:antialiased;">'
        '<table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="background:#f7f3e9;padding:32px 16px;">'
        '<tr><td align="center">'
        '<table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="max-width:580px;background:#fffdf7;border:1px solid #171815;border-top:5px solid #171815;">'
        '<tr><td style="padding:24px 28px 18px;border-bottom:2px solid #171815;background:#f7f3e9;">'
        f'<a href="{e(store_url, quote=True)}" style="text-decoration:none;color:#171815;">'
        '<div style="font-size:22px;font-weight:800;letter-spacing:4px;text-transform:uppercase;line-height:1;">KITALY</div>'
        '<div style="margin-top:4px;font-size:10px;font-weight:600;letter-spacing:2px;text-transform:uppercase;color:#454b40;">The Collector&#39;s Choice</div>'
        '</a></td></tr>'
        '<tr><td style="padding:28px 28px 24px;">'
        '<table role="presentation" width="100%" cellspacing="0" cellpadding="0">'
        f'<tr><td style="font-size:11px;font-weight:700;letter-spacing:1.6px;text-transform:uppercase;color:#a53626;padding-bottom:8px;">{e(eyebrow)}</td></tr>'
        f'<tr><td style="font-size:26px;font-weight:700;line-height:1.15;letter-spacing:-0.3px;color:#171815;padding-bottom:18px;border-bottom:1px solid #d5cfc1;">{e(title)}</td></tr>'
        f'<tr><td style="padding-top:18px;font-size:14px;line-height:1.65;color:#171815;">{body_html}</td></tr>'
        f'{cta_block}'
        '</table></td></tr>'
        '<tr><td style="padding:18px 28px;background:#f7f3e9;border-top:1px solid #d5cfc1;font-size:12px;line-height:1.6;color:#454b40;">'
        f'{e(footer_note) + "<br>" if footer_note else ""}'
        f'<a href="{e(store_url, quote=True)}" style="color:#171815;font-weight:600;text-decoration:none;">kitaly-official.com</a>{contact_line}'
        '</td></tr></table></td></tr></table></body></html>'
    )


def _validated_addresses(order):
    c = current_app.config
    sender = c.get('SMTP_FROM') or c.get('SMTP_USER') or ''
    recipient = order.customer_email or ''
    for address in (sender, recipient):
        if '\r' in address or '\n' in address or parseaddr(address)[1] != address or '@' not in address:
            raise DispatchMailError('A valid sender and customer email address are required.')
    return sender, recipient


def order_confirmation_message(order):
    sender, recipient = _validated_addresses(order)
    italian = (order.checkout_params or {}).get('locale') == 'it'
    base_url = (current_app.config.get('PUBLIC_BASE_URL') or 'https://kitaly-official.com').rstrip('/')
    title = 'Ordine confermato — grazie!' if italian else 'Your Kitaly order is confirmed'
    eyebrow = 'Conferma ordine' if italian else 'Order confirmed'
    greeting = ('Ciao' if italian else 'Hello') + (' ' + order.customer_name if order.customer_name else '') + ','
    intro = (
        'Abbiamo ricevuto il tuo pagamento e riservato i tuoi articoli. Prepariamo gli ordini dal lunedì al venerdì (esclusi festivi UK) entro 24 ore con Royal Mail Tracked 48 (2–3 giorni lavorativi dalla spedizione).'
        if italian else
        'We have received your payment and secured your items. Orders are prepared Monday to Friday (excluding UK bank holidays) within 24 hours and dispatched via Royal Mail Tracked 48 (2–3 working days after dispatch).'
    )
    items = list(order.items) if order.items else []
    item_rows = [
        (item.product_code, item.product_name, item.amount) for item in items
    ] or [(order.product_code, order.product_name, order.amount_subtotal)]
    subtotal_str = _format_money(order.amount_subtotal, order.currency)
    shipping_str = (
        ('Gratis' if italian else 'Free') if order.shipping_amount == 0
        else _format_money(order.shipping_amount, order.currency)
    )
    total_minor = order.amount_total if order.amount_total is not None else (order.amount_subtotal + order.shipping_amount)
    total_str = _format_money(total_minor, order.currency)
    address_lines = _format_shipping_address(order.shipping_details)

    plain_parts = [
        greeting,
        intro,
        f"{'Riferimento ordine' if italian else 'Order reference'}: {order.id}",
        '\n'.join(f'- #{code} {name} — {_format_money(amt, order.currency)}' for code, name, amt in item_rows),
        f"{'Subtotale' if italian else 'Subtotal'}: {subtotal_str}\n"
        f"{'Spedizione (Regno Unito)' if italian else 'Delivery (UK)'}: {shipping_str}\n"
        f"{'Totale' if italian else 'Total'}: {total_str}",
    ]
    if address_lines:
        plain_parts.append(f"{'Indirizzo di consegna' if italian else 'Delivery address'}:\n" + '\n'.join(address_lines))
    plain_parts.append('Ti invieremo il link di tracciamento appena il pacco verrà spedito.' if italian
                       else 'We will email your tracking link as soon as your parcel is dispatched.')
    plain_parts.append('Grazie,\nKitaly' if italian else 'Thank you,\nKitaly')

    e = html.escape
    rows_html = ''.join(
        f'<tr>'
        f'<td style="padding:10px 0;border-bottom:1px solid #e4ddcc;font-size:14px;color:#171815;">'
        f'<span style="font-size:11px;font-weight:700;color:#454b40;letter-spacing:0.6px;">#{e(str(code))}</span><br>{e(name)}</td>'
        f'<td align="right" valign="top" style="padding:10px 0 10px 12px;border-bottom:1px solid #e4ddcc;font-size:14px;font-weight:600;white-space:nowrap;color:#171815;">{e(_format_money(amt, order.currency))}</td>'
        f'</tr>'
        for code, name, amt in item_rows
    )
    address_html = ''
    if address_lines:
        address_html = (
            f'<div style="margin-top:20px;padding:14px 16px;background:#f7f3e9;border:1px solid #d5cfc1;">'
            f'<div style="font-size:11px;font-weight:700;letter-spacing:1.2px;text-transform:uppercase;color:#a53626;margin-bottom:6px;">'
            f'{"Indirizzo di consegna" if italian else "Delivery address"}</div>'
            f'<div style="font-size:13px;line-height:1.55;color:#171815;">{"<br>".join(e(line) for line in address_lines)}</div>'
            f'</div>'
        )
    body_html = (
        f'<p style="margin:0 0 12px;">{e(greeting)}</p>'
        f'<p style="margin:0 0 16px;color:#454b40;">{e(intro)}</p>'
        f'<p style="margin:0 0 16px;font-size:12px;color:#454b40;letter-spacing:0.4px;">'
        f'<strong style="color:#171815;">{"Riferimento ordine" if italian else "Order reference"}:</strong> {e(order.id)}</p>'
        f'<table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="border-top:2px solid #171815;">'
        f'{rows_html}'
        f'<tr><td style="padding:10px 0 4px;font-size:13px;color:#454b40;">{"Subtotale" if italian else "Subtotal"}</td>'
        f'<td align="right" style="padding:10px 0 4px;font-size:13px;color:#171815;">{e(subtotal_str)}</td></tr>'
        f'<tr><td style="padding:4px 0 10px;font-size:13px;color:#454b40;">{"Spedizione (Regno Unito · Royal Mail Tracked 48)" if italian else "Delivery (UK · Royal Mail Tracked 48)"}</td>'
        f'<td align="right" style="padding:4px 0 10px;font-size:13px;color:#171815;">{e(shipping_str)}</td></tr>'
        f'<tr><td style="padding:12px 0 0;border-top:2px solid #171815;font-size:15px;font-weight:700;color:#171815;">{"Totale pagato" if italian else "Total paid"}</td>'
        f'<td align="right" style="padding:12px 0 0;border-top:2px solid #171815;font-size:15px;font-weight:700;color:#171815;">{e(total_str)}</td></tr>'
        f'</table>'
        f'{address_html}'
        f'<p style="margin:18px 0 0;font-size:13px;color:#454b40;">'
        f'{"Ti invieremo un&#39;altra email con il link di tracciamento appena il pacco verrà spedito." if italian else "We will send another email with your tracking link as soon as your parcel is dispatched."}</p>'
    )
    html_body = _kitaly_email_html(
        eyebrow=eyebrow,
        title=title,
        body_html=body_html,
        cta_label='Esplora The Stock →' if italian else 'Explore The Stock →',
        cta_url=base_url + '/catalogue',
        footer_note=('Hai domande sul tuo ordine? Rispondi a questa email indicando il riferimento ordine.'
                     if italian else 'Questions about your order? Reply to this email with your order reference.'),
        store_url=base_url,
        contact_email=sender,
    )
    message = EmailMessage()
    message['From'] = formataddr(('Kitaly', sender))
    message['To'] = recipient
    message['Subject'] = title
    message['Message-ID'] = f'<order-confirmation-{order.id}@{sender.rsplit("@", 1)[-1]}>'
    message.set_content('\n\n'.join(plain_parts))
    message.add_alternative(html_body, subtype='html')
    return message


def dispatch_message(order):
    sender, recipient = _validated_addresses(order)
    tracking = validate_tracking_url(order.tracking_url or '')
    italian = (order.checkout_params or {}).get('locale') == 'it'
    base_url = (current_app.config.get('PUBLIC_BASE_URL') or 'https://kitaly-official.com').rstrip('/')
    title = 'Il tuo ordine Kitaly è stato spedito' if italian else 'Your Kitaly order has been dispatched'
    eyebrow = 'Spedizione in corso' if italian else 'Order dispatched'
    label = 'Traccia la spedizione' if italian else 'Track your delivery'
    greeting = ('Ciao' if italian else 'Hello') + (' ' + order.customer_name if order.customer_name else '') + ','
    intro = 'Il tuo ordine è in viaggio.' if italian else 'Your order is on its way.'
    reference = ('Ordine' if italian else 'Order') + ' ' + order.id
    names = [item.product_name for item in order.items] or [order.product_name]
    body = '\n\n'.join([greeting, intro, reference, '\n'.join(names),
                         order.shipping_carrier or '', label + ': ' + tracking,
                         'Grazie,\nKitaly' if italian else 'Thank you,\nKitaly'])
    e = html.escape
    items_html = ''.join(
        f'<li style="padding:6px 0;border-bottom:1px solid #e4ddcc;font-size:14px;color:#171815;">{e(name)}</li>'
        for name in names
    )
    carrier_html = (
        f'<p style="margin:14px 0 0;font-size:13px;color:#454b40;"><strong style="color:#171815;">'
        f'{"Corriere" if italian else "Courier"}:</strong> {e(order.shipping_carrier)}</p>'
        if order.shipping_carrier else ''
    )
    body_html = (
        f'<p style="margin:0 0 10px;">{e(greeting)}</p>'
        f'<p style="margin:0 0 14px;color:#454b40;">{e(intro)}</p>'
        f'<p style="margin:0 0 14px;font-size:12px;color:#454b40;">{e(reference)}</p>'
        f'<ul style="list-style:none;margin:0;padding:0;border-top:2px solid #171815;">{items_html}</ul>'
        f'{carrier_html}'
        f'<p style="margin:16px 0 0;font-size:12px;line-height:1.6;color:#454b40;word-break:break-all;">{e(tracking)}</p>'
    )
    html_body = _kitaly_email_html(
        eyebrow=eyebrow,
        title=title,
        body_html=body_html,
        cta_label=label,
        cta_url=tracking,
        footer_note='Grazie per aver scelto Kitaly.' if italian else 'Thank you for choosing Kitaly.',
        store_url=base_url,
        contact_email=sender,
    )
    message = EmailMessage()
    message['From'] = formataddr(('Kitaly', sender))
    message['To'] = recipient
    message['Subject'] = title
    message['Message-ID'] = f'<dispatch-{order.id}-{tracking_fingerprint(order)[:20]}@{sender.rsplit("@", 1)[-1]}>'
    message.set_content(body)
    message.add_alternative(html_body, subtype='html')
    return message


def _send_smtp_message(message):
    c = current_app.config
    smtp = None
    try:
        port = int(c.get('SMTP_PORT') or 587)
        context = ssl.create_default_context()
        if port == 465:
            smtp = smtplib.SMTP_SSL(c['SMTP_HOST'], port, timeout=25, context=context)
        else:
            smtp = smtplib.SMTP(c['SMTP_HOST'], port, timeout=25)
            smtp.ehlo()
            smtp.starttls(context=context)
            smtp.ehlo()
        if c.get('SMTP_OAUTH_CLIENT_ID'):
            token = outlook_access_token()
            auth = base64.b64encode(f'user={c["SMTP_USER"]}\x01auth=Bearer {token}\x01\x01'.encode()).decode()
            code, _ = smtp.docmd('AUTH', 'XOAUTH2 ' + auth)
            if code != 235:
                raise DispatchMailError('The email provider rejected authentication. Reconnect the store mailbox.')
        else:
            smtp.login(c['SMTP_USER'], c['SMTP_PASSWORD'])
    except DispatchMailError:
        if smtp:
            smtp.close()
        raise
    except Exception:
        if smtp:
            smtp.close()
        raise DispatchMailError('Could not connect or authenticate with the email provider. No email was sent.') from None
    try:
        refused = smtp.send_message(message)
        if refused:
            raise DispatchMailError('The email provider rejected the customer address. No email was sent.')
    except (smtplib.SMTPRecipientsRefused, smtplib.SMTPDataError):
        raise DispatchMailError('The email provider rejected the message. No email was sent.') from None
    except DispatchMailError:
        raise
    except Exception:
        raise DispatchMailError('Delivery status is uncertain. Check the mailbox before retrying.', uncertain=True) from None
    finally:
        try:
            smtp.quit()
        except Exception:
            smtp.close()


def send_order_confirmation_email(order):
    ready, reason = mail_readiness()
    if not ready:
        raise DispatchMailError(reason)
    if not order.livemode and not current_app.testing:
        raise DispatchMailError('Sandbox orders cannot send customer emails.')
    _send_smtp_message(order_confirmation_message(order))


def send_dispatch_email(order):
    ready, reason = mail_readiness()
    if not ready:
        raise DispatchMailError(reason)
    if not order.livemode and not current_app.testing:
        raise DispatchMailError('Sandbox orders cannot send customer emails.')
    _send_smtp_message(dispatch_message(order))

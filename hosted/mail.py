"""Mail, sent by the worker only. One address each, and only encrypted unless the setting says otherwise."""
import email.utils, html, re, smtplib, ssl
from email.errors import MessageError
from email.headerregistry import Address
from email.message import EmailMessage
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit
from .config import Missing, origin, setting

TIMEOUT = 20                        # seconds for each answer of the mail server
# {name: (subject, text)}. Every {word} must be in the job's values, and {origin} is where Deepcut is.
# A template can also have a letter: letters/<name>.html, with the same words. It travels beside the text, for those who can't or won't see it.
TEMPLATES = {
    "code_first": ("Welcome to Deepcut. Here is your code", """Welcome to Deepcut. This code drops the needle:

    {code}

Type it on the page you left open. It works once, for 10 minutes, at {origin}. Nobody from Deepcut will ever ask you for it.

YouTube keeps playing you the hits. You came looking for the rest of the record, and we are so happy you did.

If you didn't ask for a code, you don't need to do anything.
"""),
    "code": ("Your code for Deepcut", """Your code to sign in to Deepcut is

    {code}

It works once, for 10 minutes, at {origin}. Nobody from Deepcut will ever ask you for it.

If you didn't try to sign in, you don't need to do anything.
"""),
    "welcome": ("You're in: your early access to Deepcut", """You asked for early access to Deepcut, and it's your turn.

Open {origin}/early#invited and type this email address. There is no password: you get a code by email. The topics you chose are waiting for you.

Your invitation works for 60 days.

If it wasn't you who asked, you don't need to do anything. We don't write again, and your address is deleted from the list after 6 months at most.
"""),
}

LETTERS = Path(__file__).parent / "letters"


def letter(template, values):
    """(html, {name: picture}), or None. The pictures go inside the mail. One from the web would tell us who opens it, and docs/privacy.md says we don't look."""
    page = LETTERS / f"{template}.html"
    if not page.exists(): return None
    pictures = {}
    def inside(found): pictures[found[1]] = (LETTERS / found[1]).read_bytes(); return f'src="cid:{found[1]}@deepcut"'
    text = re.sub(r"{(\w+)}", lambda word: html.escape(values[word[1]]), page.read_text("utf-8"))
    return re.sub(r'src="([\w.-]+)"', inside, text), pictures


class GiveUp(Exception):
    """Trying again can't help."""


def write(to, template, values, origin):
    """(subject, text). Raises ValueError for anything odd, so a mistake shows where the job is added and not hours later."""
    if not isinstance(to, str) or len(to) > 254 or not re.fullmatch(r"[^\s@,;:<>()\[\]\\\"]+@[^\s@,;:<>()\[\]\\\"]+", to): raise ValueError("not one address")
    if template not in TEMPLATES: raise ValueError("no such template")
    subject, text = TEMPLATES[template]
    if not isinstance(values, dict) or not all(isinstance(v, str) and len(v) <= 300 for v in values.values()): raise ValueError("values must be short texts")
    if set(re.findall(r"{(\w+)}", subject + text)) - {"origin"} != set(values): raise ValueError("the values don't fit the template")
    return subject, text.format(**values, origin=origin)


class Mailer:
    """SMTP_URL: smtp://user@host:587 (STARTTLS, or nothing is sent) or smtps://user@host:465. The password is SMTP_URL_PASSWORD.
    smtp://host?starttls=never is for a mail server on the same machine, and never with a password."""
    def __init__(self, url, password, sender, origin):
        parts = urlsplit(url)
        self.implicit, self.plain = parts.scheme == "smtps", parse_qs(parts.query).get("starttls") == ["never"]
        if parts.scheme not in ("smtp", "smtps") or not parts.hostname or parts.password: raise Missing("SMTP_URL must be smtp://host or smtps://host, without a password.")
        if self.plain and (password or self.implicit): raise Missing("SMTP_URL can't have starttls=never with a password or smtps.")
        if bool(parts.username) != bool(password): raise Missing("SMTP_URL needs both a user and SMTP_URL_PASSWORD, or neither.")
        self.host, self.port = parts.hostname, parts.port or (465 if self.implicit else 587)
        self.user, self.password, self.origin = unquote(parts.username or ""), password, origin
        name, address = email.utils.parseaddr(sender)
        if "@" not in address: raise Missing("MAIL_FROM must be an address, such as Deepcut <no-reply@deepcut.example>.")
        self.sender = Address(name, addr_spec=address)

    def connect(self):
        if self.implicit: return smtplib.SMTP_SSL(self.host, self.port, timeout=TIMEOUT, context=ssl.create_default_context())
        return smtplib.SMTP(self.host, self.port, timeout=TIMEOUT)

    def send(self, job_id, to, template, values):
        """job_id makes the Message-ID, so that a mail which goes out twice after a crash can be recognised as one."""
        if template not in TEMPLATES: raise LookupError("no such template")      # from a newer api, during an update: the new worker takes it at the next try
        try: (subject, text), to_header = write(to, template, values, self.origin), Address(addr_spec=to)
        except (ValueError, MessageError) as e:                       # such as a..b@example.com, which looks like an address and isn't one
            raise GiveUp from e
        m = EmailMessage()
        m["From"], m["To"], m["Subject"], m["Date"] = self.sender, to_header, subject, email.utils.formatdate()
        m["Message-ID"], m["Auto-Submitted"] = f"<{job_id}@{self.sender.domain}>", "auto-generated"
        m.set_content(text)
        if found := letter(template, {**values, "origin": self.origin}):
            m.add_alternative(found[0], subtype="html")
            for name, picture in found[1].items():
                m.get_payload()[1].add_related(picture, "image", name.rpartition(".")[2], cid=f"<{name}@deepcut>", filename=name, disposition="inline")
        try:
            with self.connect() as server:
                if not self.implicit and not self.plain: server.starttls(context=ssl.create_default_context())
                if self.user: server.login(self.user, self.password)
                server.send_message(m, self.sender.addr_spec, [to])
        except smtplib.SMTPAuthenticationError: raise                 # our mistake and not the address's, so it may be right a little later
        except smtplib.SMTPRecipientsRefused as e:
            if all(code >= 500 for code, _ in e.recipients.values()): raise GiveUp from e
            raise
        except smtplib.SMTPResponseException as e:
            if isinstance(e, (smtplib.SMTPSenderRefused, smtplib.SMTPDataError)) and e.smtp_code >= 500: raise GiveUp from e
            raise


def from_settings(): return Mailer(setting("SMTP_URL"), setting("SMTP_URL_PASSWORD", ""), setting("MAIL_FROM"), origin())

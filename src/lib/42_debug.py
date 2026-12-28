# =========================================================================================
# --- 🐞 DEBUG MODE & REPORT: what was done, as one text file — with everything personal taken out ---
# =========================================================================================
DEBUG_LOG = CONFIG_DIR / "debug.log"
DEBUG_FLAG = CONFIG_DIR / "debug.on"


def debug_on() -> bool:
    return DEBUG_FLAG.exists()


_DEBUG_SEEN: dict[str, list] = {}       # command → [last written, repeats since]
_DEBUG_REDACT = None


def debug_note(cmd, rc: int, out: str = "") -> None:
    """Debug mode: one line per command the app runs (rotated at 2 MB). Personal details are taken out as it's
    written (the file is safe to send as it is), and the same successful command — the status polls every few
    seconds — is written once per 10 minutes with how often it ran. Failures are always written. Never raises."""
    global _DEBUG_REDACT
    try:
        if not DEBUG_FLAG.exists():
            return
        if isinstance(cmd, (list, tuple)):
            # each argument on its own: name=value with a secret name loses its whole value (spaces, quotes and
            # all — once joined, "password=correct horse battery" can't be told apart any more)
            c = " ".join(re.sub(r"^(-{0,2}[A-Za-z][\w-]{0,60}=).*$",
                                lambda m: m.group(1) + "<hidden>" if Redactor.secret_name(
                                    m.group(1).lstrip("-").rstrip("=")) else m.group(0), str(x), flags=re.S)
                         for x in cmd)
        else:
            c = str(cmd)
        now = time.time()
        seen = _DEBUG_SEEN.get(c)
        if rc == 0 and seen and now - seen[0] < 600:
            seen[1] += 1
            return
        rep = f" (and {seen[1]}× more since {time.strftime('%H:%M', time.localtime(seen[0]))})" if seen and seen[1] else ""
        _DEBUG_SEEN[c] = [now, 0]
        if len(_DEBUG_SEEN) > 2000:
            _DEBUG_SEEN.clear()
        if DEBUG_LOG.exists() and DEBUG_LOG.stat().st_size > 2_000_000:
            DEBUG_LOG.replace(DEBUG_LOG.with_suffix(".log.1"))
        tail = " | ".join((out or "").strip().splitlines()[-3:])
        if _DEBUG_REDACT is None:
            _DEBUG_REDACT = Redactor([])
        # hidden first, then shortened (a secret cut in half — its closing quote gone — must still be found); a
        # very long tail is cut to its end, the part kept is well inside what was hidden
        c, tail = _DEBUG_REDACT(c[:4000])[:600], _DEBUG_REDACT(tail[-6000:])[-300:]
        line = f"rc={rc} {c}" + (f"  → {tail}" if tail else "") + rep
        with open(DEBUG_LOG, "a") as fh:
            fh.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {line}\n")
    except Exception:  # noqa: BLE001
        pass


def debug_swallowed(where: str) -> None:
    """For a failure kept quiet on purpose (it mustn't stop what called it): in debug mode, the error goes into
    the debug log, so a missing check, alert or copy can be traced. Call it inside the except block. Never raises."""
    try:
        if DEBUG_FLAG.exists():
            e = sys.exc_info()[1]
            debug_note(f"(error kept quiet in {where})", 1, f"{type(e).__name__}: {e}" if e else "")
    except Exception:  # noqa: BLE001
        pass


class Redactor:
    """Takes everything personal out of text, replacing it with consistent placeholders (the same bucket is
    'bucket-1' everywhere), so the report still shows what's the same and what's different."""
    OWN_WORDS = {"hidden", "secret", "login", "ip", "email", "domain", "bucket", "remote", "name", "user",
                 "ssh-public-key", "discord-webhook"}
    KEEP_DOMAINS = {"github.com", "githubusercontent.com", "rclone.org", "restic.net", "backblazeb2.com",
                    "amazonaws.com", "localhost", "example.com", "hc-ping.com", "ntfy.sh", "debian.org", "ubuntu.com"}

    def __init__(self, extra: list[str] | None = None):
        self.map: dict[str, str] = {}
        self.n: dict[str, int] = {}
        user = getpass_user()
        self.fixed = [(str(Path.home()), "~"), (f"/home/{user}", "/home/<user>"), (f"/Users/{user}", "/Users/<user>")]
        self.words = [w for w in ([socket.gethostname(), socket.gethostname().split(".")[0], user] + (extra or []))
                      if w and len(w) >= 2]
        self.remotes: set[str] = set()
        try:
            self.remotes = {r["name"].rstrip(":") for r in get_rclone_remotes_detailed()}   # (listed as "nas:")
        except Exception:  # noqa: BLE001
            pass

    def _ipv6(self, m: re.Match) -> str:
        """An IPv6 address (a real one: times like 12:34:56 and MAC addresses aren't valid IPv6)."""
        s = m.group(0)
        try:
            a = ipaddress.IPv6Address(s.strip(":") if s.count("::") == 0 and (s.startswith(":") or s.endswith(":"))
                                      else s)
        except ValueError:
            return s
        return s if a.is_loopback or a.is_unspecified else self.ph("ip", s)

    COMMANDS = {"pg_dump", "pg_dumpall", "pg_restore", "psql", "mysql", "mysqldump", "mariadb", "mariadb-dump",
                "mongodump", "mongorestore", "redis-cli", "restic", "borg", "kopia", "rclone", "rsync", "curl",
                "wget", "docker", "podman", "python3"}   # (NAME=value COMMAND …: the command stays)
    SECRET_PARTS = {"password", "passwd", "pass", "passphrase", "pw", "pwd", "secret", "token", "apikey", "key",
                    "credential", "credentials", "auth", "authorization", "salt", "sas", "sig", "signature",
                    "passcommand"}
    SAFE_LAST = {"file", "files", "path", "dir", "folder", "name", "type", "mode", "method",
                 "length", "len", "size", "count", "algorithms", "checking", "authentication", "environment", "ref",
                 "list", "ttl", "expiry", "expires", "url_file"}
    # name = value (also --name=value, "name": "value"); the name may start after - or -- but not inside a word
    # (a quoted value: escaped quotes inside count, and one cut off before its closing quote — a line shortened
    # for the log — is hidden up to the end of the line)
    KV_RE = re.compile(r"(?<![A-Za-z0-9_])([A-Za-z][\w-]{0,60})(['\"]?\s*[=:]\s*)"
                       # (unquoted: runs through , and ; unless they start the next name=value)
                       r"(\"(?:[^\"\\\n]|\\.){2,500}\"?|'[^'\n]{2,500}'?|(?:[^\s'\",;&]|[,;&](?![A-Za-z][\w-]{0,60}=)){2,})")

    # (what comes before it, kept) and a secret known by where it stands: ping / push / webhook addresses
    # (hc-ping, ntfy topics, n8n, Gotify, Telegram's bots…). Shared the same way
    SECRET_PLACES = [re.compile(rx) for rx in (
        r"(?i)(https?://(?:[\w-]+\.)*(?:hc-ping\.com|ntfy\.sh|hooks\.slack\.com|hooks\.zapier\.com)/)(?!\$)[^\s\"'<>]+",
        r"(?i)(https?://(?:[\w-]+\.)*ntfy[\w-]*(?:\.[\w-]+)+(?::\d+)?/)(?!\$)[^\s\"'<>]+",
        r"(?i)(https?://api\.telegram\.org/bot)(?!\$)[^\s\"'<>]+",
        r"(?i)(/api/webhooks/)(?!\$)[^\s\"'<>]+",
        r"(?i)(https?://[^/\s\"'<>]+/(?:[^\s/\"'<>]+/){0,8}?(?:webhook(?:s|b2)?|hooks?|api/push|ping|with/key)/)"
        r"(?=[^\s/\"'<>?]{10,}(?:[/?\s\"'<>]|$))(?=[^\s/\"'<>?]*\d|(?-i:[^\s/\"'<>?]*[A-Z][^\s/\"'<>?]*[a-z])|"
        r"[^\s/\"'<>?]{20,})(?!\$)[^\s\"'<>]+",
        r"(?i)(?<![\w+.-])((?:tgram|discord|slack|pover|gotifys?|ntfys?|mailtos?|pbul|matrixs?|msteams|signals?|pushed|ifttt|rockets?|mmosts?)://)"
        r"(?!\$)[^\s\"'<>]+")]

    # a password given as a command's argument: (what comes before it)(it), and the word put in its place. One list for this
    # report and for config backups made without passwords (_no_password_login)
    # (a quoted word with a quote in it goes whole: 'it'"'"'s', 'it'\''s', "a\"b")
    _ARG = r"(\"(?:[^\"\\\n]|\\.)*\"|" + SHELL_QUOTED + r"|\S+)"
    ARG_SECRETS = [(re.compile(rx), hidden) for rx, hidden in (
        (r"(\b(?:curl|wget)\b[^\n|;]{0,300}?\s(?:-u|--user|--http-user)(?:[\s=]+|(?=[^\s-])))"
         r"(\"(?:[^\"\\\n]|\\.)*\"|" + SHELL_QUOTED + r"|[^\s\"':]+:(?:\"[^\"\n]*\"|'[^'\n]*'|\S+))", "<login>"),
        (r"(\bsshpass\s+-p\s*)" + _ARG, "<hidden>"),
        (r"(?m)((?:^|(?<=[\s|;&\"']))(?:\S*/)?(?:mysql|mysqldump|mariadb|mariadb-dump|mysqladmin)"
         r"(?:\s+(?!-p)[^\s|;&]+){0,20}\s-p)(" + SHELL_QUOTED + r"|\"(?:[^\"\\\n]|\\.)*\"|[^\s\"']+)", "<hidden>"),
        (r"(\b(?:redis-cli|valkey-cli)\b[^\n|;]{0,200}?\s-a\s+)" + _ARG, "<hidden>"),
        (r"(\bmongo(?:dump|restore|export|sh)?\b[^\n|;]{0,300}?\s-p[\s=]*)(?!-)" + _ARG, "<hidden>"),
        (r"(\b(?:7z|7za|7zr|7zz)\s(?:[^\n|;]{0,300}?\s)?-p)(?=\S)" + _ARG, "<hidden>"),
        (r"(\bzip\s(?:[^\n|;]{0,300}?\s)?-P\s*)" + _ARG, "<hidden>"),
        (r"(\b(?:smbclient|rpcclient|net)\s(?:[^\n|;]{0,300}?\s)?(?:-U|--user)[\s=]*[^\s%\"']+%)([^\s\"']+)", "<hidden>"),
        (r"(\s--oauth2-bearer[\s=]+)" + _ARG, "<hidden>"),
        (r"(\bdocker\s+login\b[^\n|;]{0,200}?\s(?:-p|--password)[\s=]+)" + _ARG, "<hidden>"),
        (r"(?im)^((?:(?!\b(?:mysql|mysqldump|mariadb|mariadb-dump|mysqladmin)\b)[^\n]){0,400}?"
         r"\s--?(?:pass|password|passwd|passphrase|token|api[-_]?key)\s+)(?!-)" + _ARG, "<hidden>"),
        (r"(\brclone\s+obscure\s+)(?!-)" + _ARG, "<hidden>"),
        (r"(\brclone\s+config\s+(?:create|update)\b[^\n]{0,300}?\s(?:pass|password2?|client_secret|token|key)\s+)" + _ARG, "<hidden>"))]

    @classmethod
    def secret_name(cls, name: str) -> bool:
        """Does a setting's name say its value is secret? Split at _ and -; a part counts when it is (or ends in) a
        secret word: password2, PGPASSWORD, ADMINPASS, API_KEYS, TOKENS… — but key_file / password_file (paths)
        and StrictHostKeyChecking don't."""
        if name.upper() in ("PWD", "OLDPWD"):   # the working folder (sudo's journal lines), not a password
            return False
        parts = [re.sub(r"\d+$", "", p) for p in re.split(r"[_-]+", name.lower()) if p]
        if not parts or parts[-1] in cls.SAFE_LAST:
            return False
        for p in parts:
            p = p[:-1] if p.endswith("s") and p[:-1] in cls.SECRET_PARTS else p
            if p in cls.SECRET_PARTS or (len(p) > 4 and p not in ("bypass", "compass", "surpass", "trespass") and
                                         p.endswith(("password", "passwd", "pass", "token", "secret"))):
                return True
        return False

    def _kv(self, m: re.Match, depth: int = 0) -> str:
        if not self.secret_name(m.group(1)):
            # not a secret itself — but its value may hold one (url=https://x/?token=…, Environment=X_PASS=…);
            # a few levels deep is plenty (a=b=c=… on a strange line mustn't recurse forever)
            if depth >= 4:
                return m.group(0)
            return m.group(1) + m.group(2) + self.KV_RE.sub(lambda mm: self._kv(mm, depth + 1), m.group(3))
        v = m.group(3)
        q = v[0] if v[0] in "\"'" else ""
        return f"{m.group(1)}{m.group(2)}{q}<hidden>{q}"

    @staticmethod
    def _token(m: re.Match) -> str:
        """A long run without spaces: a key / token when it looks random (a long piece, or upper + lower case + digits
        mixed in one piece) — not a path or a unit name made of words (backupmanager-replicate-photos.sh)."""
        pieces = [p for p in re.split(r"[/._=+-]+", m.group(0)) if p]
        run = m.group(0)
        b64 = re.fullmatch(r"[A-Za-z0-9+/]+={0,2}", run) and ("+" in run or run.endswith("=")) and \
            len(re.findall(r"[A-Z]", run)) >= 3 and len(re.findall(r"\d", run)) >= 2
        after_path = m.start() > 0 and m.string[m.start() - 1] in "/~"
        if not b64 and ("/" in run or after_path):
            # a path (Documents/Taxes2023/Receipts…, ~/Thesis2024-Final…, a Docker volume id): only a long
            # random-looking piece goes, the folder names around it stay
            return re.sub(r"[A-Za-z0-9]{21,}", lambda q: "<secret>" if re.search(r"\d", q.group(0)) and
                          re.search(r"[A-Za-z]", q.group(0)) else q.group(0), run)
        if b64:
            return "<secret>"
        random = any(len(p) > 20 for p in pieces) or any(
            re.search(r"[A-Z]", p) and re.search(r"[a-z]", p) and re.search(r"\d", p) for p in pieces)
        return "<secret>" if random else m.group(0)

    @staticmethod
    def _private_keys(t: str) -> str:
        """Whole private-key blocks: BEGIN … END (or, cut off, BEGIN and the key lines that follow it)."""
        out, i = [], 0
        while True:
            m = re.compile(r"-----BEGIN [A-Z0-9 ]{0,40}PRIVATE KEY(?: BLOCK)?-----").search(t, i)
            if not m:
                out.append(t[i:])
                return "".join(out)
            out.append(t[i:m.start()] + "<private-key>")
            end_at = t.find("-----END", m.end(), m.end() + 20000)
            close = t.find("-----", end_at + 8, end_at + 80) if end_at >= 0 else -1
            if end_at >= 0 and close >= 0:
                i = close + 5
            else:   # no end line: the header and key lines right after it
                k = re.compile(r"(?:\r?\n(?:[A-Za-z0-9+/=]{16,200}|[A-Za-z][\w-]{1,30}: [^\r\n]{0,200}|)\r?(?=\n|$)){0,400}")
                i = k.match(t, m.end()).end()

    def ph(self, kind: str, value: str) -> str:
        key = f"{kind}:{value}"
        if key not in self.map:
            self.n[kind] = self.n.get(kind, 0) + 1
            self.map[key] = f"<{kind}-{self.n[kind]}>"
        return self.map[key]

    def __call__(self, text: str) -> str:
        if not text:
            return text
        t = text
        for a, b in self.fixed:
            t = t.replace(a, b)
        # secrets first
        t = re.sub(r"https://(?:\w+\.)?discord(?:app)?\.com/api/webhooks/\S+", "<discord-webhook>", t)
        # (any webhook path, whatever the host or quoting around it — an error message may quote only part of it)
        t = re.sub(r"(?i)(/api/webhooks/)[^\s\"'<>]+", r"\1<secret>", t)
        # private keys: the whole block
        t = self._private_keys(t)
        # an address whose path IS the secret
        for rx in self.SECRET_PLACES:
            t = rx.sub(r"\1<secret>", t)
        # well-known token shapes (GitLab, GitHub, Slack, OpenAI-style keys)
        t = re.sub(r"\b(?:glpat-|ghp_|gho_|ghs_|github_pat_|xox[abposr]-|sk-(?:proj-)?)[A-Za-z0-9_-]{16,}", "<token>", t)
        # notification-service addresses (Apprise: tgram://, pover://, gotify://, mailtos:// …): everything after
        # the scheme is tokens and logins — only well-known transfer schemes keep their address
        t = re.sub(r"(?i)(?<![\w+.-])((?!(?:https?|ftps?|sftp|ssh|smb|cifs|nfs|rest|s3|b2|gs|azure|swift|file|rclone|"
                   r"webdavs?|davs?|rsync|git|ws|wss|postgres(?:ql)?|mysql|mariadb|mongodb(?:\+srv)?|redis|ldaps?|"
                   r"http\+unix|unix|tcp|udp|docker|oci|docker-daemon|containers-storage|mqtts?|amqps?|ircs?|ldapi|"
                   r"nats|kafka|grpcs?|ipfs|qemu(?:\+\w+)?|git(?:\+ssh)?|svn(?:\+ssh)?|xen|lxc|vnc|spice)://)[a-z][a-z0-9+.-]{1,15})://[^\s\"'<>]+", r"\1://<hidden>", t)
        # passwords given as command arguments
        for rx, hidden in self.ARG_SECRETS:
            t = rx.sub(rf"\1{hidden}", t)
        t = re.sub(r"(?im)(\b(?:machine|login)\s+\S+[^\n]{0,200}?\bpassword\s+)(\S+)", r"\1<hidden>", t)
        t = re.sub(r"(?im)^([ \t]*password[ \t]+)(?![:=<])(\S+)[ \t]*$", r"\1<hidden>", t)
        # user:password@ in any address (https, rest, postgres, mailtos, smb…)
        t = re.sub(r"(?i)\b([a-z][a-z0-9+.-]{0,20}://)([^/\s:@]{1,64}):([^/\s]{1,200}|(?!\d{1,5}(?:[\s\x22\x27,;]|$))[^/@\n\x22]{1,200})@", r"\1<login>@", t)   # (spaces too)
        # a user name alone in an address (sftp://bob@nas, rest:https://bob@host:8000/)
        t = re.sub(r"(?i)\b([a-z][a-z0-9+.-]{0,20}://)([^/\s:@<]{1,64})@", r"\1<login>@", t)
        # "NAME=value with spaces" in quotes (systemd Environment=, docker -e): the value up to the closing quote
        t = re.sub(r"([\"'])([A-Za-z][\w-]{0,60})=([^\"'\n]*)\1",
                   lambda m: f"{m.group(1)}{m.group(2)}=<hidden>{m.group(1)}" if self.secret_name(m.group(2))
                   else m.group(0), t)
        # key=value, key: value and JSON-style "key": "value"
        t = re.sub(r"(?i)\b(bearer|basic|token|digest)\s+[A-Za-z0-9._~+/=-]{8,}", r"\1 <hidden>", t)
        # YAML / prose "password: correct horse battery staple": the whole rest of the line
        # (also "password = correct horse battery staple" — a name that says secret, not password_file =)
        t = re.sub(r"(?im)^([ \t-]*(?:[\w-]{1,30}[ \t]){0,2}[\w-]{0,40}(?:password|passphrase|passwd|secret|token|passcommand)[\w-]{0,20}[ \t]*:[ \t]+)"
                   r"(?![\"'<])([^\n]+)$", r"\1<hidden>", t)
        def _line(m: re.Match) -> str:
            if not self.secret_name(m.group(2)):
                return m.group(0)
            if m.group(3).strip() == "=" and m.group(3) == "=":   # NAME=first rest…: a command after it?
                words = m.group(4).split()
                nxt, after = (words[1:2] or [""])[0], (words[2:3] or [""])[0]
                if os.path.basename(nxt) in self.COMMANDS and (not after or after.startswith(("-", "/"))):
                    return m.group(0)   # (the value is hidden by the name=value rule below; the command stays)
            return m.group(1) + m.group(2) + m.group(3) + "<hidden>"
        t = re.sub(r"(?m)^([ \t]*(?:export[ \t]+)?)([A-Za-z][\w-]{0,60})([ \t]*=[ \t]*)(?![\"'<])([^\n]*[ \t][^\n]*)$",
                   _line, t)
        # mount options: username=alex,password=hun ter,uid=1000 — a value runs to the next comma
        t = re.sub(r"(?<=,)([A-Za-z][\w-]{0,40})=((?:(?![ \t]+/)[^,\n])*)",
                   lambda m: m.group(1) + "=<hidden>" if self.secret_name(m.group(1)) else m.group(0), t)
        # key=value, key: value and JSON-style "key": "value" — the name is split at _ and -, and a value is hidden
        # when one of its parts says secret (password2=, secret_access_key =, RCLONE_CONFIG_NAS_PASS=,
        # client_secret: …) — but not where the name says it's a file / setting about keys (key_file=,
        # password_file=, StrictHostKeyChecking=). Bounded pieces: no runaway backtracking on long lines.
        t = self.KV_RE.sub(self._kv, t)
        t = re.sub(r"(--password-command|--passcommand)(\s+)(?:'[^'\n]*'|\"[^\"\n]*\"|\S+)", r"\1\2<hidden>", t)
        t = re.sub(r"(?i)\b(AWS_SECRET_ACCESS_KEY|AWS_ACCESS_KEY_ID|B2_ACCOUNT_KEY|B2_ACCOUNT_ID|RESTIC_PASSWORD|"
                   r"BORG_PASSPHRASE|KOPIA_PASSWORD|RCLONE_CONFIG_PASS|AZURE_ACCOUNT_KEY)(\s*[=:]\s*)"
                   r"(?:'[^']*'|\"[^\"]*\"|[^\s'\"]+)", r"\1\2<hidden>", t)
        t = re.sub(r"\b[A-Za-z0-9+/_-]{32,}={0,2}(?![\w=])", self._token, t)
        t = re.sub(r"\bssh-(?:ed25519|rsa|ecdsa)[^\n]*", "<ssh-public-key>", t)
        units = r"(?:service|timer|socket|mount|automount|path|target|slice|scope|swap|device)"
        t = re.sub(r"(?<![\w.+-])[\w.+-]{1,64}@[\w-]{1,63}(?:\.[\w-]{1,63}){0,8}\.[a-z]{2,}\b",
                   lambda m: m.group(0) if re.search(rf"\.{units}$", m.group(0)) else self.ph("email", m.group(0)), t)
        t = re.sub(rf"(?<![<\w/])([A-Za-z_][\w.-]{{0,31}})@(?=[\w<\[])(?![^\s@:/]*\.{units}\b)", "<login>@", t)   # (not pool/dataset@snap)   # user@host in addresses
        # where things are: addresses, names, buckets
        # bounded groups (no runaway backtracking on long hex:colon runs); an IPv4 tail (::ffff:10.1.2.3) included
        t = re.sub(r"(?<![\w:.])(?:[0-9A-Fa-f]{0,4}:){2,7}(?:\d{1,3}(?:\.\d{1,3}){3}|[0-9A-Fa-f]{0,4})(?![\w:])",
                   self._ipv6, t)
        t = re.sub(r"(?i)(?<!version )(?<!version: )(?<!v)\b(?:\d{1,3}\.){3}\d{1,3}\b",
                   lambda m: m.group(0) if m.group(0).startswith(("127.", "0.")) else self.ph("ip", m.group(0)), t)
        t = re.sub(r"(?i)(?<![a-z0-9.-])([a-z0-9][a-z0-9-]{0,62}(?:\.[a-z0-9-]{1,63}){0,10}\.(?:com|net|org|io|de|uk|us|ca|eu|cloud|dev|app|me|"
                   r"info|biz|lan|local|home|internal|tech|xyz|online|site|nl|fr|au|ch|se|no|fi|it|es|pl|be|arpa|co|"
                   r"at|dk|cz|ru|jp|br|in|nz|ie|pt|gr|hu|ro|sk|lt|lv|ee|is|tv|cc|ws|one|link|host|space|club|world|"
                   r"network|email|services|systems|fr|gay|lol|zone))\b",
                   lambda m: m.group(0) if any(m.group(0).lower() == d or m.group(0).lower().endswith("." + d)
                                               for d in self.KEEP_DOMAINS) else self.ph("domain", m.group(0)), t)
        # buckets: b2:name, s3:name — but s3:https://host:9000/bucket and s3:s3.amazonaws.com/bucket name an
        # endpoint first (kept, or hidden as an address above), then the bucket
        t = re.sub(r"\b(b2|s3|gs|azure|swift):(?!https?://)(?![A-Za-z0-9.-]+\.[A-Za-z]{2,}(?::\d+)?/)([A-Za-z0-9._-]+)",
                   lambda m: f"{m.group(1)}:{self.ph('bucket', m.group(2))}", t)
        t = re.sub(r"\b(s3:(?:https?://)?(?:<(?:domain|ip)-\d+>|[A-Za-z0-9.-]+\.[A-Za-z]{2,})(?::\d+)?)/([A-Za-z0-9._-]+)",
                   lambda m: f"{m.group(1)}/{self.ph('bucket', m.group(2))}", t)
        for r in sorted(self.remotes, key=len, reverse=True):
            if len(r) >= 2:
                t = re.sub(rf"(?<![\w/-]){re.escape(r)}(?=:)", self.ph("remote", r), t)
        for w in sorted(self.words, key=len, reverse=True):
            if w.lower() in self.OWN_WORDS:   # would break this report's own <placeholders>
                continue
            # whole words only: an alias "backup" mustn't turn backupmanager into <name-1>manager
            # (a "-" or "_" still counts as a break: host names inside unit names stay hidden)
            t = re.sub(rf"(?<![A-Za-z0-9]){re.escape(w)}(?![A-Za-z0-9])", self.ph("name", w) if w not in (getpass_user(),)
                       else "<user>", t, flags=re.IGNORECASE)
        return t


def _script_settings(text: str) -> str:
    """The parts of a generated script that say what it does: its comments, its settings arrays, and (Backrest
    plans) each destination's settings — not the long boilerplate."""
    keep, in_case = [], False
    for ln in text.splitlines():
        s = ln.strip()
        if s.startswith("use_dest() {"):
            in_case = True
        if in_case:
            keep.append(ln)
            if s == "}":
                in_case = False
            continue
        if s.startswith("#") or re.match(r"^[A-Z][A-Z0-9_]*=", s) or s.startswith(("export RESTIC_REPOSITORY",
                                                                                      "OnCalendar=", "ExecStart=")):
            keep.append(ln)
    return "\n".join(keep[:160])


_PROGRESS_LINE = re.compile(r"^\[\d+:\d+(?::\d+)?\]\s+[\d.]+%|^\s*\[[\d:]+\]\s+\d+ files|ETA\s+\d")
_KEY_LINE = re.compile(r"^(===|---|!!!)|destination \d|switched off|snapshot [0-9a-f]{6,} saved|Fatal|error|Error|"
                       r"failed|FAILED|denied|unable|didn't find section|no such|Files:|Added to the repository|"
                       r"processed \d+ files|SKIPPED|WARNING|Retention|keep \d+ snapshots|remove \d+ snapshots")


def log_digest(txt: str, key_max: int = 90, tail: int = 25) -> str:
    """A run's log, made short enough to read: every line that tells what happened (destinations, saved
    snapshots, errors, retention) from the whole log, then its last lines — progress-bar lines left out."""
    lines = [x for x in txt.splitlines() if not _PROGRESS_LINE.search(x)]
    key = [x for x in lines if _KEY_LINE.search(x)]
    if len(key) > key_max:
        key = key[:key_max // 2] + [f"… ({len(key) - key_max} more) …"] + key[-key_max // 2:]
    return ("  key lines of the whole run:\n" + "\n".join("    " + x for x in key) +
            f"\n  last {tail} lines (progress lines left out):\n" + "\n".join("    " + x for x in lines[-tail:]))


_SYNC_TAGGED = re.compile(r"^(.*?): \[([^\]]+)\] (.*)$")
_SYNC_DONE = re.compile(r"^(Finished|ERROR|SKIPPED)")


def sync_log_summary(job_id: str, days: int = 14) -> dict:
    """A sync's recent runs from the shared daily sync logs (every line it writes is tagged [its id]; rclone's /
    rsync's own output is added just before the run's 'Finished' or 'ERROR' line). Returns the newest result
    line, the newest 'Finished' line, the newest 'ERROR'/'SKIPPED' line with the tool's error lines from that
    run, and how many runs failed vs finished."""
    out = {"last": "", "last_ok": "", "last_bad": "", "bad_detail": [], "ok_runs": 0, "bad_runs": 0, "files": 0}
    try:
        files = []
        for d in (SYNC_LOGS_DIR, ROOT_SYNC_LOGS_DIR / str(os.getuid()), ROOT_SYNC_LOGS_DIR):   # your syncs, and root-cron ones (yours: readable by you)
            files += sorted(d.glob("sync-*.log"))[-days:] if d.is_dir() else []
        files.sort(key=lambda f: f.name)
    except OSError:
        files = []
    for f in files:                       # oldest first, so later lines win
        try:
            lines = f.read_text(errors="replace").splitlines()
        except OSError:
            continue
        out["files"] += 1
        untagged: list[str] = []
        for ln in lines:
            m = _SYNC_TAGGED.match(ln)
            if not m:
                untagged.append(ln)
                continue
            block, untagged = untagged, []
            if m.group(2) != job_id or not _SYNC_DONE.match(m.group(3)):
                continue
            out["last"] = ln
            if m.group(3).startswith("Finished"):
                out["last_ok"] = ln
                out["ok_runs"] += 1
            else:
                out["last_bad"] = ln
                out["bad_runs"] += 1
                errs = [x for x in block if re.search(r"ERROR|Failed|failed|error|denied|No such", x)]
                out["bad_detail"] = (errs or block)[-8:]
    return out


def state_private_words(state: dict) -> list[str]:
    """Host names and targets from the settings that a pattern can't recognise (single words like 'nas')."""
    out = []
    for h in state.get("ssh_hosts", []) or []:
        out += [h.get("host", ""), h.get("alias", "")]
    for j in state.get("replications", []) or []:
        out.append(j.get("host", ""))
    for m in state.get("monitors", []) or []:
        tg = str(m.get("target", ""))
        if m.get("type") in ("ping", "tcp", "ssh") and tg:
            out.append(tg.split(":")[0])
    for j in state.get("pbs_jobs", []) or []:
        rp = str(j.get("repository", ""))
        if "@" in rp:
            out.append(rp.split("@", 1)[1].split(":")[0])
    return [w for w in dict.fromkeys(x.strip() for x in out) if len(w) >= 3 and w not in ("localhost",)]


def debug_report(state: dict, extra_words: list[str] | None = None, root_ok: bool = False) -> str:
    red = Redactor(list(extra_words or []) + state_private_words(state))
    L: list[str] = []

    def sec(title: str) -> None:
        L.extend(["", "=" * 78, f"== {title}", "=" * 78])

    def add(text: str, cut: int = 0) -> None:
        # hidden first, then shortened: a secret cut in half (its closing quote gone) must still be found
        L.append(red(text)[:cut] if cut else red(text))

    def root_read(p: Path) -> str:
        try:
            return p.read_text(errors="replace")
        except OSError:
            if not root_ok:
                return "(root only — not read: no sudo)"
            rc, out = _run_quiet(["sudo", "-n", "cat", str(p)], timeout=15)
            return out if rc == 0 else "(couldn't read)"
    sec("backupmanager debug report")
    osr = ""
    try:
        osr = next((ln.split("=", 1)[1].strip('"') for ln in Path("/etc/os-release").read_text().splitlines()
                    if ln.startswith("PRETTY_NAME=")), "")
    except OSError:
        pass
    add(f"made: {time.strftime('%Y-%m-%d %H:%M %Z')}   version: {APP_VERSION}   debug mode: {'on' if debug_on() else 'off'}")
    add(f"system: {osr} · kernel {os.uname().release} · python {sys.version.split()[0]}")
    for tool in ("restic", "rclone", "borg", "kopia", "zfs", "docker", "podman", "systemctl"):
        if shutil.which(tool):
            rc, out = _run_quiet([tool, "version"] if tool in ("zfs", "restic") else [tool, "--version"], timeout=10)
            add(f"  {tool}: {(out.strip().splitlines() or ['?'])[0][:90]}")
    sec("jobs")
    for kind, j in all_jobs(state):
        if kind in ("restic", "borg", "kopia", "tar"):
            add(f"[{kind}] {j['name']}  schedule={j.get('schedule')}  timer_enabled={j.get('timer_enabled', True)}"
                f"  tag={j.get('tag', '')}")
            add(f"    folders: {', '.join(job_sources(j))}")
            for i, r in enumerate(restic_repos(j), 1):
                add(f"    dest {i}: {r['repo']}" + "".join(f"  {k}={r[k]}" for k in
                    ("mode", "disabled", "append_only", "import_existing", "merged_from", "tag") if r.get(k)) +
                    ("  login-file" if r.get("env_file") else ""))
        elif kind == "backrest":
            add(f"[backrest] {j.get('plan_id')} (file name {j['name']})  schedule={j.get('schedule')}  "
                f"timer_enabled={j.get('timer_enabled', True)}  real_paths={bool(j.get('real_paths'))}")
            for i, d in enumerate(br_dests(j), 1):
                add(f"    dest {i}: {d['uri']}  plan={d.get('plan_id')}  tags={d.get('tags')}  paths={d.get('paths')}"
                    f"  disabled={bool(d.get('disabled'))}  rclone_conf={'yes' if d.get('rclone_conf') else 'no'}"
                    f"  env_keys={sorted((d.get('env') or {}).keys())}")
            add(f"    maps: {[(m['host'], m['snap']) for m in j.get('maps') or []]}")
        elif kind in ("sync", "mount"):
            add(f"[{kind}] {j.get('name') or j.get('id')}: {j.get('source', j.get('remote', ''))} → "
                f"{j.get('dest', j.get('mount_point', ''))}  mode={j.get('mode', '')}")
    for k in ("pbs_jobs", "replications", "snapshot_jobs", "monitors", "rest_servers"):
        for j in state.get(k, []):
            add(f"[{k}] " + ", ".join(f"{a}={b}" for a, b in j.items() if a not in ("password", "env") and
                                      not isinstance(b, (dict, list))))
    sec("timers")
    for scope in ("user", "system"):
        rc, out = _run_quiet(["systemctl"] + (["--user"] if scope == "user" else []) +
                             ["list-timers", "--all", "--no-pager"], timeout=20)
        for ln in out.splitlines():
            if any(x in ln for x in ("backupmanager", "restic-backup", "borg-backup", "kopia-backup", "tar-backup",
                                     "rclone-")) or ln.startswith("NEXT"):
                add(f"  [{scope}] {ln.rstrip()}")
    sec("what the job scripts are set to (settings part)")
    for kind, j in all_jobs(state):
        if kind == "restic":
            p = SCRIPTS_DIR / f"restic-backup-{j['name']}.sh"
        elif kind in ("borg", "kopia", "tar"):
            p = backup_script_path(kind, j["name"])
        elif kind == "backrest":
            p = ROOT_LIB_DIR / f"{br_unit_base(j)}.sh"
        else:
            continue
        add(f"--- {p}")
        txt = root_read(p) if kind == "backrest" else (p.read_text(errors="replace") if p.exists() else "(missing)")
        add(_script_settings(txt))
    sec("backup runs: result of each job's recent runs, the newest log, and the newest failed one")
    word = {True: "OK", False: "FAILED", None: "unclear (still running, stopped, or no end line)"}
    for kind, j in all_jobs(state):
        if kind not in ("restic", "borg", "kopia", "tar", "backrest"):
            continue
        log_dir, slug = _job_logs(kind, j)
        logs: list[Path] = []
        if kind == "backrest" and root_ok:
            rc, out = _run_quiet(["sudo", "-n", "sh", "-c", f"ls -1t {shlex.quote(str(log_dir))}/{slug}-*.log "
                                  "2>/dev/null | head -40"], timeout=10)
            logs = [Path(x) for x in out.split() if job_log_name_ok(slug, Path(x).name)]
        else:
            logs = job_log_files(kind, j)
        add(f"--- {j.get('plan_id') or j['name']} ({kind}): {len(logs)} recent log(s)" +
            ("" if logs else " — never ran, or its logs were cleaned up"))
        if not logs:
            continue
        texts: dict[Path, str] = {}

        def read(p: Path) -> str:
            if p not in texts:
                try:
                    texts[p] = root_read(p) if kind == "backrest" else p.read_text(errors="replace")
                except OSError:
                    texts[p] = ""
            return texts[p]
        verdicts = [backup_log_verdict(read(p)[-6000:]) for p in logs]
        ok_at = next((i for i, v in enumerate(verdicts) if v is True), None)
        bad_at = next((i for i, v in enumerate(verdicts) if v is False), None)
        add(f"  newest run: {word[verdicts[0]]}  ({logs[0].name})")
        add("  newest success: " + (f"{logs[ok_at].name}" + (f" — {ok_at} newer run(s) didn't succeed" if ok_at else "")
                                    if ok_at is not None else f"none in the last {len(logs)} run(s)"))
        add(f"  of the last {len(logs)} run(s): {verdicts.count(True)} OK, {verdicts.count(False)} failed, "
            f"{verdicts.count(None)} unclear")
        add(f"  newest log ({logs[0]}):")
        add(log_digest(read(logs[0])))
        if bad_at:   # the newest failure is an older run: show why that one failed too
            add(f"  newest FAILED run ({logs[bad_at]}):")
            add(log_digest(read(logs[bad_at]), key_max=40, tail=15))
    sec("sync runs (from the shared daily sync logs, last 14 days)")
    syncs = state.get("syncs", [])
    if not syncs:
        add("  (no sync jobs)")
    for s in syncs:
        r = sync_log_summary(s["id"])
        add(f"--- {sync_name(s)} [{s['id']}] ({s.get('mode', 'oneway')}, {s.get('tool') or 'rclone'}, "
            f"{s.get('trigger') or 'schedule'}): {r['ok_runs']} finished, {r['bad_runs']} failed/skipped")
        if not r["last"]:
            add("  no finished or failed run in the logs" +
                ("" if r["files"] else " (no sync logs at all)"))
            continue
        add(f"  newest result: {r['last']}")
        if r["last_ok"] and r["last_ok"] != r["last"]:
            add(f"  newest success: {r['last_ok']}")
        elif not r["last_ok"]:
            add("  newest success: none in these logs")
        if r["last_bad"]:
            add(f"  newest failure: {r['last_bad']}")
            for x in r["bad_detail"]:
                add(f"      {x[:2000]}", cut=306)
    failed_units = []
    try:
        doctor = doctor_checks(state)
    except Exception as e:  # noqa: BLE001
        doctor, doctor_err = [], str(e)
    else:
        doctor_err = ""
    for d in doctor:
        a = d.get("action") or ""
        if a.startswith("log:") and a.count(":") >= 2:
            _x, scope, unit = a.split(":", 2)
            failed_units.append((scope, unit))
    if failed_units:
        sec("failed services: end of their journal")
        for scope, unit in failed_units:
            cmd = ["journalctl"] + (["--user"] if scope == "user" else []) + ["-u", unit, "-n", "30", "--no-pager",
                                                                              "-o", "short-iso"]
            rc, out = _run_quiet(cmd, timeout=20)
            if (rc != 0 or not out.strip() or "No entries" in out) and scope != "user" and root_ok:
                rc, out = _run_quiet(["sudo", "-n"] + cmd, timeout=20)
            add(f"--- [{scope}] {unit}")
            for ln in (out.strip().splitlines() or ["(nothing in the journal)"])[-30:]:
                add("    " + ln[:2000], cut=404)
    sec("setup doctor")
    for d in doctor:
        add(f"  {d.get('sev', '')} {d.get('job', '')}: {d.get('what', d.get('problem', ''))}")
    if doctor_err:
        add(f"  (couldn't run: {doctor_err})")
    try:
        for b in merge_blockers(state):
            add("  merge: " + b)
    except Exception:  # noqa: BLE001
        debug_swallowed("debug_report: merge blockers")
    sec("activity (last 40)")
    try:
        for ln in ACTIVITY_LOG.read_text(errors="replace").splitlines()[-40:]:
            add("  " + ln[:2000], cut=402)
    except OSError:
        add("  (none)")
    sec("debug log (last 200 commands)" if debug_on() or DEBUG_LOG.exists() else "debug log: debug mode is off")
    try:
        for ln in DEBUG_LOG.read_text(errors="replace").splitlines()[-200:]:
            add("  " + ln)
    except OSError:
        pass
    L += ["", f"(personal details replaced: {len(red.map)} placeholder(s) like <ip-1>, <bucket-1>, <name-1>; "
          "password and key files were never read)"]
    return "\n".join(L) + "\n"



_DEBUG_HOOK = debug_note


def merge_blockers(state: dict) -> list[str]:
    """Jobs that back up the same folders but can't be merged — and why."""
    items = [("restic", j, sorted(_norm_sources(j))) for j in state.get("restic_jobs", [])] + \
        [(j.get("engine"), j, sorted(_norm_sources(j))) for j in state.get("backup_jobs", [])
         if j.get("engine") in ("borg", "tar")] + \
        [("backrest", j, sorted(br_live_paths(j))) for j in state.get("backrest_jobs", [])]
    cand = {(id(c["a"]), id(c["b"])) for c in merge_candidates(state)}
    out = []
    for i, (ka, a, sa) in enumerate(items):
        for kb, b, sb in items[i + 1:]:
            if sa != sb or (id(a), id(b)) in cand or (id(b), id(a)) in cand:
                continue
            na, nb = a.get("plan_id") or a["name"], b.get("plan_id") or b["name"]
            if ka != kb:
                why = ("a migrated Backrest plan runs as root and a restic job as you, so they can't share one "
                       "script — they keep running side by side" if "backrest" in (ka, kb) else
                       f"different tools ({ka} and {kb})")
            elif {repo_key(u) for u in job_dest_uris(ka, a)} & {repo_key(u) for u in job_dest_uris(kb, b)}:
                why = "they back up to the same repository — that's the same backup twice; remove one of them"
            elif ka == "tar":
                why = "one is encrypted and the other isn't (or they use different passphrases)"
            else:
                why = "not sure — please report it"
            out.append(f"• '{na}' ({ka}) and '{nb}' ({kb}): {why}.")
    return out


def job_dest_uris(kind: str, job: dict) -> list[str]:
    return [d["uri"] for d in br_dests(job)] if kind == "backrest" else [r["repo"] for r in restic_repos(job)]


def br_unschedule(job: dict) -> None:
    """Take a plan's own timer, service and script away — but keep its password and settings files (a merged
    plan still uses them, and splitting it off again needs them)."""
    base = br_unit_base(job)
    root_systemctl("disable", "--now", f"{base}.timer")
    subprocess.run(["sudo", "-n", "rm", "-f", f"/etc/systemd/system/{base}.timer", f"/etc/systemd/system/{base}.service",
                    str(ROOT_LIB_DIR / f"{base}.sh")], capture_output=True)
    subprocess.run(["sudo", "-n", "systemctl", "daemon-reload"], capture_output=True)


def split_restic_dest(job: dict, idx: int, state: dict) -> dict:
    """Take destination idx (1-based, >1) out of a restic job as its own job again. Returns the new job. (OSError, and nothing
    changed: its notes about backups that are kept couldn't go along.)"""
    r = job["extra_repos"].pop(idx - 2)      # (first: the name it had before the merge is free then)
    names = taken_job_names(state)
    name = r.get("merged_from") or f"{job['name']}-{idx}"
    base, n = name, 2
    while name in names:
        name, n = f"{base}-{n}", n + 1
    try:
        held_hand_over("restic", job, {**job, "name": name}, [r["repo"]])
    except OSError:
        job["extra_repos"].insert(idx - 2, r)
        raise
    new = {k: v for k, v in json.loads(json.dumps(job)).items()
           if k not in ("extra_repos", "check", "drill", "restore_pref", "pre_steps")}
    new.update({"name": name, "repo": r["repo"], "password_file": r.get("password_file") or job.get("password_file", ""),
                "import_existing": True, "extra_repos": []})
    # the first destination's login file and append-only flag belong to that repository, not to this one
    new.pop("env_file", None)
    new.pop("append_only", None)
    for k in ("keep_daily", "keep_weekly", "keep_monthly", "keep_yearly", "keep_last", "append_only", "env_file"):
        if k in r:
            new[k] = r[k]
    # (a converted plan's destination has its own computer name and hourly rule: with the job's instead, its hourly copies were
    # thinned away, or its old ones never. A copy holds the first destination's snapshots: under that one's name)
    for k in ("host", "keep_hourly"):
        if k in r:
            new[k] = r[k]
        elif r.get("mode") != "copy" and k == "host":
            new.pop(k, None)
    # its own history: the tag its snapshots carry (not the job it was in), and what retention also covered
    # copies of the first destination's snapshots carry that one's tag; its own backups its own (or the job's name)
    new["tag"] = job_tag(job) if r.get("mode") == "copy" else (r.get("tag") or job["name"])
    pt = [x for x in (r.get("prune_tags") or []) if x != new["tag"]]
    if pt:
        new["prune_tags"] = pt
    else:
        new.pop("prune_tags", None)
    new.pop("disabled", None)
    if job.get("extra_repos") is not None and all(r.get("disabled") for r in restic_repos(job)):
        job["disabled"] = False   # the job it came out of must keep a destination that's on
    if r.get("disabled"):      # (it was switched off: it doesn't start by itself because it became a job)
        new["timer_enabled"] = False
    state.setdefault("restic_jobs", []).append(new)
    return new


def split_notes(job: dict, repos: list[dict]) -> str:
    """What doesn't come along when these destinations are split off a restic job ("" when there's nothing to say)."""
    out = []
    if job.get("pre_steps"):
        out.append(f"The pre-backup steps stay on '{job['name']}' — if a split-off job needs them too (a database dump, pausing an "
                   "app), add them to it.")
    extra = [w for k, w in (("check", "repository check"), ("drill", "restore drill")) if (job.get(k) or {}).get("enabled")]
    if extra:
        out.append(f"The scheduled {' and '.join(extra)} stay on '{job['name']}' only: set them up again for the others.")
    off = [r["repo"] for r in repos if r.get("disabled")]
    if off:
        out.append(f"Switched off now, and it stays off (its timer isn't turned on): {', '.join(off)}.")
    going = {r["repo"] for r in repos}
    stay = [r for r in restic_repos(job) if r["repo"] not in going]
    if job.get("disabled") and stay and all(r.get("disabled") for r in stay):
        # (split_restic_dest does it: a job whose every destination is off would still run its timer for nothing)
        out.append(f"⚠️ Every destination left on '{job['name']}' is switched off, so its first one ({stay[0]['repo']}) is "
                   "switched on again and backed up to from its next run. Switch it off on the job afterwards if you don't "
                   "want that.")
    return "\n\n".join(out)


def _keeps_text(kind: str, j: dict) -> str:
    if kind == "tar":
        return f"keeps the last {j.get('keep_last', 5)} archives"
    return f"keeps {j.get('keep_daily', 7)}d / {j.get('keep_weekly', 4)}w / {j.get('keep_monthly', 6)}m" + (
        f" / {j['keep_yearly']}y" if j.get("keep_yearly") else "")


def env_login_clash(a: dict, b: dict) -> list[str]:
    """Login settings of the same kind in both jobs' login files (AWS_*, B2_*…): a copy between their repositories
    can't work — restic reads both repositories' logins from the same settings — so copy mode isn't offered."""
    def names(f: str) -> set[str]:
        f = os.path.expanduser(str(f or ""))
        try:
            text = Path(f).read_text(errors="replace") if f else ""
        except OSError:
            return set()
        return {m.group(2) for m in re.finditer(r"^[ \t]*(export[ \t]+)?([A-Za-z_][A-Za-z0-9_]*)=", text, re.M)} - \
            {"RESTIC_REPOSITORY", "RESTIC_PASSWORD_FILE", "PATH", "HOME"}
    # (as the script checks it: the FIRST destination's login against every destination the other job brings in)
    first = (restic_repos(a) or [{}])[0].get("env_file") or a.get("env_file")
    theirs = set().union(*[names(r.get("env_file") or "") for r in restic_repos(b)] or [set()])
    return sorted(names(first) & theirs)


def merge_plan_text(a: dict, b: dict, schedule: str, excl_mode: str, mode: str, kind: str = "restic") -> str:
    lines = [f"'{a['name']}' keeps running and also takes over '{b['name']}'s destination(s):", ""]
    for r in restic_repos(a):
        lines.append(f"  • {r['repo']}  (as now, {_keeps_text(kind, a)})")
    for r in restic_repos(b):
        how = {"restic": ("a copy of the snapshots made in the first repository (files read once)" if mode == "copy"
                          else "backed up from the folders"),
               "borg": "backed up from the folders, its archives keep their old names",
               "tar": "a copy of the archive made for the first destination (packed once), old file names kept"}[kind]
        lines.append(f"  • {r['repo']}  ({how}; its own history and retention: {_keeps_text(kind, b)})")
    ex = sorted(set(_excl(a)) | set(_excl(b))) if excl_mode == "union" else _excl(a)
    lines += ["", f"Schedule: {schedule}",
              f"Exclude rules: {', '.join(ex) or 'none'}" + ("  (both jobs' rules combined)" if excl_mode == "union"
                                                              else f"  ('{a['name']}'s rules)"),
              "Pre-backup steps: both jobs' steps, each database dumped once per run.",
              "Notifications and limits: '" + a["name"] + "'s settings."]
    both = dict(a)
    for k in careful_merge(both, b, kind):
        q, _why, opts = ADV_CHOICES[k]
        lines.append(f"{q.replace(' (restic)', '')}: " + next(l.split(" — ")[0] for l, v in opts if v == both[k])
                     + " (the more careful choice of the two, for every destination).")
    if (a.get("limits") or {}).get("auto_unlock") or (b.get("limits") or {}).get("auto_unlock"):
        lines.append("Always unlock: on — stale locks are removed on every destination before it's backed up"
                     + ("" if (a.get("limits") or {}).get("auto_unlock") else f" ('{b['name']}' had it on)") + ".")
    lost = [w for k, w in (("check", "scheduled repository check"), ("drill", "monthly restore drill"))
            if (b.get(k) or {}).get("enabled") and not (a.get(k) or {}).get("enabled")]
    if lost:   # (they're 'b's own: they go with it — a safety net that stopped without a word)
        lines.append(f"⚠️ '{b['name']}'s {' and '.join(lost)} stop{'s' if len(lost) == 1 else ''} with it — '{a['name']}' has "
                     f"{'none' if len(lost) == 1 else 'neither'}. Turn {'it' if len(lost) == 1 else 'them'} on for '{a['name']}' "
                     "afterwards to keep checking these destinations.")
    if kind == "tar" and (a.get("compression") != b.get("compression")):
        lines.append(f"Compression: '{a['name']}'s ({a.get('compression', 'zstd')}) from now on — old archives keep "
                     "theirs and still restore.")
    lines += ["", f"'{b['name']}' itself is removed — its timer is turned off and a copy goes to Removed Jobs "
              + ("(✂️ Split on '" + a["name"] + "' makes it a job of its own again)" if kind in ("restic", "backrest") else
                 f"(to have it back: take its destination out of '{a['name']}' under 🗂️ Destinations, then ↩ Bring Back a Removed Job)")
              + ". No backup in any destination is touched."]
    return "\n".join(lines)


def merge_jobs(a: dict, b: dict, schedule: str, excl_mode: str, mode: str, kind: str = "restic") -> None:
    """Fold job b into a (settings only — the caller rewrites a's files and removes b's)."""
    careful_merge(a, b, kind)
    for r in restic_repos(b):
        e = {"repo": r["repo"], "import_existing": True, "tag": r.get("tag") or b["name"], "merged_from": b["name"],
             "password_file": r.get("password_file") or (str(RESTIC_SECRETS_DIR / f"{b['name']}.pass")
                                                         if kind != "tar" else "")}
        if kind == "tar":
            e["keep_last"] = int(r.get("keep_last", b.get("keep_last", 5)))
        else:
            for k, d in (("keep_daily", 7), ("keep_weekly", 4), ("keep_monthly", 6), ("keep_yearly", 0)):
                e[k] = int(r.get(k, b.get(k, d)) or 0)
        if kind == "restic":
            for k in ("host", "keep_hourly", "keep_last"):   # (a converted plan's: its snapshots' host, its own rules —
                if r.get(k):                                  # "keep all" (-1) was lost here, leaving 0/0/0/0)
                    e[k] = r[k]
            e["mode"] = mode
            e["prune_tags"] = sorted(set(r.get("prune_tags") or []) | {e["tag"]})
        for k in ("env_file", "append_only", "disabled"):   # its login file, append-only server, switched off
            if r.get(k):
                e[k] = r[k]
        a.setdefault("extra_repos", []).append(e)
    a["schedule"] = schedule
    if excl_mode == "union":
        a["excludes"] = excl_text(sorted(set(_excl(a)) | set(_excl(b))))
    elif excl_mode == "common":
        a["excludes"] = excl_text(sorted(set(_excl(a)) & set(_excl(b))))
    have = {_step_key(x) for x in a.get("pre_steps") or []}
    for st in b.get("pre_steps") or []:
        if _step_key(st) not in have:
            a.setdefault("pre_steps", []).append(st)
            have.add(_step_key(st))
    if b.get("pre_steps") and b.get("pre_strict"):   # "don't back up if a step fails" stays when either had it
        a["pre_strict"] = True
    merge_auto_unlock(a, b)


def merge_auto_unlock(a: dict, b: dict) -> bool:
    """'Always unlock' was on for the job folded in: keep it on for the merged job (now for every destination).
    True when that turned it on."""
    if (b.get("limits") or {}).get("auto_unlock") and not (a.get("limits") or {}).get("auto_unlock"):
        a.setdefault("limits", {})["auto_unlock"] = True
        return True
    return False


def sync_merge_candidates(state: dict) -> list[dict]:
    """One-way / copy sync jobs copying the same source to different places with the same tool and mode."""
    out = []
    syncs = state.get("syncs", [])
    for i, a in enumerate(syncs):
        for b in syncs[i + 1:]:
            if a.get("mode", "oneway") not in ("oneway", "copy") or a.get("mode", "oneway") != b.get("mode", "oneway"):
                continue
            if (a.get("tool") or "rclone") != (b.get("tool") or "rclone"):
                continue
            if _norm_loc(a.get("source", "")) != _norm_loc(b.get("source", "")):
                continue
            if {_norm_loc(d) for d in sync_dests(a)} & {_norm_loc(d) for d in sync_dests(b)}:
                continue
            if (a.get("trigger") == "cron-root") != (b.get("trigger") == "cron-root"):
                continue        # (one runs as root, the other as you: they can't read and write the same)
            if a.get("paused") or b.get("paused"):
                continue        # (a paused one's destination would start running — or the other's would stop)
            if sorted(skip_patterns(a)) != sorted(skip_patterns(b)):
                continue        # they leave out different things: one job would change what the other copies
            out.append({"a": a, "b": b, "same_trigger": (a.get("trigger"), a.get("schedule")) ==
                        (b.get("trigger"), b.get("schedule"))})
    return out


def sync_name(j: dict) -> str:
    return j.get("label") or j["id"]


def sync_merge_notes(a: dict, b: dict) -> list[str]:
    """What merging b into a does with the settings in which they differ (said before it's done)."""
    out = []
    if sync_keep_days(a) != sync_keep_days(b):
        out.append(f"Deleted and replaced files are kept {max(sync_keep_days(a), sync_keep_days(b))} days at every destination (the longer of the two).")
    la, lb = (SYNC_MAX_DELETE_DEFAULT if x.get("max_delete") in (None, "") else int(x["max_delete"]) for x in (a, b))
    if la != lb:
        out.append(f"It stops before deleting more than {min(x for x in (la, lb) if x)} files (the stricter of the two).")
    if a.get("change_hold_pct") != b.get("change_hold_pct"):
        out.append("It holds back when many files changed as the stricter of the two did.")
    if (a.get("bwlimit") or 0) != (b.get("bwlimit") or 0):
        out.append(f"The speed limit of '{sync_name(a)}' counts for both ({a.get('bwlimit') or 'none'}).")
    for k in ADV_SYNC:
        if adv_value(a, k) != adv_value(b, k):
            out.append(f"{ADV_CHOICES[k][0]}: the more careful choice of the two.")
    for k, what in (("alert", "Its alerts go where"), ("snap_view", "It reads from a snapshot or not as")):
        if a.get(k) != b.get(k):
            out.append(f"{what} '{sync_name(a)}' says.")
    if bool(a.get("keep_extra")) != bool(b.get("keep_extra")):
        keeps = a if a.get("keep_extra") else b
        out.append(f"⚠️ '{sync_name(keeps)}' keeps permissions lists (ACLs), extended attributes and hard links; the "
                   "merged sync won't (the other's destination may not be able to hold them). Turn it back on in the "
                   "merged sync's Advanced settings if every destination can.")
    return out


def merge_syncs(a: dict, b: dict, trigger_from: dict) -> None:
    # (the careful settings of both: the other's kept files went after the shorter time — or at once, with keeping off)
    days = max(sync_keep_days(a), sync_keep_days(b))
    if days != sync_keep_days(a):
        a["keep_deleted_days"] = days
    la, lb = (SYNC_MAX_DELETE_DEFAULT if x.get("max_delete") in (None, "") else int(x["max_delete"]) for x in (a, b))
    if la != lb:
        a["max_delete"] = min(x for x in (la, lb) if x)      # (0 = no limit)
    ha, hb = a.get("change_hold_pct"), b.get("change_hold_pct")
    if ha != hb:
        both = [int(x) for x in (ha, hb) if x not in (None, "") and int(x)]
        if both and not (len(both) == 1 and None in (ha, hb)):
            a["change_hold_pct"] = min(both)
        elif ha not in (None, "") and not int(ha):      # (off here, the app's default there)
            a.pop("change_hold_pct", None)
    careful = {"max_delete_pct": [25, 50, 0], "change_mode": ["hold", "warn", "off"], "remind_days": [1, 7, 0], "keep_low": ["never", "room", "clear"],
               "slow_minutes": [180, 60, 30, 10]}
    for k, order in careful.items():
        x, y = adv_value(a, k), adv_value(b, k)
        if x != y:
            a[k] = min((x, y), key=order.index)
    a["keep_extra"] = bool(a.get("keep_extra")) and bool(b.get("keep_extra"))     # (the other place may not be able to hold them)
    set_sync_dests(a, sync_dests(a) + [d for d in sync_dests(b) if d not in sync_dests(a)])
    if trigger_from is b:
        for k in ("trigger", "schedule", "settle_seconds", "max_wait_seconds", "scheduler"):
            if k in b:
                a[k] = b[k]
    have = {_step_key(x) for x in a.get("pre_steps") or []}
    for st in b.get("pre_steps") or []:
        if _step_key(st) not in have:
            a.setdefault("pre_steps", []).append(st)
            have.add(_step_key(st))
    if b.get("pre_steps") and b.get("pre_strict"):
        a["pre_strict"] = True


def _sched_runs_per_week(schedule: str) -> float:
    """Roughly how often a systemd calendar schedule runs (for picking 'the most frequent')."""
    sc = (schedule or "daily").strip()
    if sc.lower() == "manual":      # (it never runs by itself: counted as once a week, it won over monthly, and nothing ran any more)
        return 0.0
    if shutil.which("systemd-analyze"):
        rc, out = _run_quiet(["systemd-analyze", "calendar", "--iterations=400", sc], timeout=15)
        if rc == 0:
            times = re.findall(r"(?:Next elapse|Iter(?:ation|\.) #\d+):\s+\w+ (\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)", out)
            if len(times) >= 2:
                try:
                    ts = [time.mktime(time.strptime(t, "%Y-%m-%d %H:%M:%S")) for t in times]
                    span = ts[-1] - ts[0]
                    if span > 0:
                        return (len(ts) - 1) / span * 7 * 86400
                except ValueError:
                    pass
    return _calendar_runs_per_week(sc)


def _calendar_runs_per_week(sc: str) -> float:
    """Estimate without systemd-analyze: hourly / daily / weekly words, or 'DOW *-*-* HH:MM:SS' fields."""
    words = {"minutely": 7 * 1440, "hourly": 168, "daily": 7, "weekly": 1, "monthly": 12 / 52,
             "quarterly": 4 / 52, "yearly": 1 / 52, "annually": 1 / 52}
    if sc.lower() in words:
        return float(words[sc.lower()])

    def count(f: str, n: int) -> float:
        tot = 0.0
        for part in f.split(","):
            if part in ("*", ""):
                tot += n
            elif "/" in part:
                st = part.split("/")[1]
                tot += n / max(1, int(st)) if st.isdecimal() else 1
            elif ".." in part:
                lo, hi = part.split("..")[:2]
                tot += (int(hi) - int(lo) + 1) if lo.isdecimal() and hi.isdecimal() else 1
            else:
                tot += 1
        return tot
    toks = sc.split()
    t = next((x for x in reversed(toks) if ":" in x), "00:00:00").split(":")
    per_day = count(t[0], 24) * (count(t[1], 60) if len(t) > 1 else 1)
    dow = next((x for x in toks if re.match(r"^[A-Za-z]{3}", x)), "")
    days = count(dow.replace("-", ".."), 7) if dow and not re.match(r"^(Mon|Tue|Wed|Thu|Fri|Sat|Sun)\.\.", dow) \
        else 7.0
    if dow and ".." in dow.replace("-", ".."):
        days = 5.0 if dow.lower().startswith("mon") and dow.lower().endswith("fri") else days
    date = next((x for x in toks if re.match(r"^[\d*]+-[\d*]+-[\d*]+$", x)), "*-*-*")
    if not date.endswith("*"):          # a day of the month: about once a month
        days = 12 / 52 * count(date.split("-")[-1], 1)
    return per_day * days


def merge_groups(state: dict) -> list[dict]:
    """Every set of jobs (same tool) backing up the same folders to different places, as one group each:
    {kind, jobs: [...]} for restic / borg / tar, {kind: 'sync', jobs} for syncs. Built from the pairs."""
    out = []
    for kind, pairs in (("job", merge_candidates(state)), ("sync", [{**c, "kind": "sync"} for c in
                                                                   sync_merge_candidates(state)])):
        parent: dict[int, int] = {}
        objs: dict[int, tuple[str, dict]] = {}

        def find(x: int) -> int:
            while parent.setdefault(x, x) != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x
        for c in pairs:
            ia, ib = id(c["a"]), id(c["b"])
            objs[ia], objs[ib] = (c["kind"], c["a"]), (c["kind"], c["b"])
            parent[find(ia)] = find(ib)
        groups: dict[int, list] = {}
        for i in objs:
            groups.setdefault(find(i), []).append(objs[i])
        for g in groups.values():
            if len(g) >= 2:
                out.append({"kind": g[0][0], "jobs": [j for _k, j in g]})
    # keep the order the jobs appear in (the first one stays)
    order = {id(j): n for n, (_k, j) in enumerate(all_jobs(state))}
    for g in out:
        g["jobs"].sort(key=lambda j: order.get(id(j), 0))
    return out


def sync_most_often(jobs: list[dict]) -> dict:
    """The sync that runs by itself most: real-time, then the shortest wait between its runs, then by hand."""
    def rank(j: dict) -> tuple:
        tr = str(j.get("trigger") or "manual")
        if tr == "realtime":
            return 2, 0.0
        if tr.startswith("cron"):
            sc = j.get("schedule") or "0 * * * *"      # (daily and every 15 minutes have the same longest gap in days)
            return 1, len(_cron_runs(sc)), -(cron_max_gap_days(sc) or 9999)
        return 0, 0.0
    return max(jobs, key=rank)


def merge_group_plan(g: dict, sched_rule: str, excl_mode: str) -> tuple[dict, list[dict], str, list[str]]:
    """(the job that stays, the ones folded into it, the schedule, notes) for one group."""
    jobs = g["jobs"]
    keep = max(jobs, key=lambda j: len(sync_dests(j) if g["kind"] == "sync" else job_dest_uris(g["kind"], j)))
    others = [j for j in jobs if j is not keep]
    notes: list[str] = []
    if g["kind"] == "sync":
        best = sync_most_often(jobs)
        notes.append(f"runs: {SYNC_TRIGGER_SHORT.get(best.get('trigger', 'manual'), best.get('trigger') or 'by hand')}"
                     + (f" {best.get('schedule')}" if str(best.get("trigger", "")).startswith("cron") else "")
                     + f" (as '{sync_name(best)}' did, for every destination)")
        for o in others:
            notes += sync_merge_notes(keep, o)
        return keep, others, "", list(dict.fromkeys(notes))
    if g["kind"] == "backrest" and not any(j.get("schedule") for j in jobs):
        sched = ""     # all of them only ran when started by hand
    elif sched_rule == "frequent":
        sched = max((j.get("schedule") or "daily" for j in jobs if j.get("schedule") or g["kind"] != "backrest"),
                    key=_sched_runs_per_week)
    else:
        sched = keep.get("schedule") or "daily"
    if g["kind"] == "backrest":
        notes.append("each destination keeps its own repository, password, tags, excludes and retention")
        # (a destination that now runs more often: its "keep the last N" covers less time than before — said; keeping
        # more is always safe, so raise it on the merged plan if that history matters)
        if sched:
            new = _sched_runs_per_week(sched)
            for j in jobs:
                n = (j.get("retention") or {}).get("keep-last")
                if not n or not j.get("schedule"):       # (started by hand only: nothing to compare)
                    continue
                was = _sched_runs_per_week(j["schedule"])
                if was and new > was * 1.2:
                    r = new / was
                    share = f"about 1/{r:.0f}" if r >= 2 else f"about {100 / r:.0f}%"
                    notes.append(f"⚠️ '{j.get('plan_id') or j['name']}' runs about {r:.1f}× as often now — its 'keep "
                                 f"the last {n}' covers {share} of the time it did. Raise it on the merged plan (to "
                                 f"about {round(n * r)}) to keep the same history.")
    elif excl_mode == "common" and len({tuple(sorted(_excl(j))) for j in jobs}) > 1:
        notes.append("exclude rules: only those every job had (so nothing is skipped that one of them backed up)")
    if any((j.get("limits") or {}).get("auto_unlock") for j in jobs):
        notes.append("always unlock: on — stale locks removed on every destination before it's backed up")
    return keep, others, sched, notes



def _backup_jobs_of(state: dict) -> list[tuple[str, dict]]:
    return [("restic", j) for j in state.get("restic_jobs", [])] + \
        [(j.get("engine", "borg"), j) for j in state.get("backup_jobs", [])]


def _inside_pairs(mine: tuple, theirs: tuple) -> list[str]:
    """The folders two jobs both cover: for each pair where one holds the other, the inner one."""
    out = []
    for a in mine:
        for b in theirs:
            if a == b or b.startswith(a.rstrip("/") + "/"):
                out.append(b)
            elif a.startswith(b.rstrip("/") + "/"):
                out.append(a)
    return sorted(set(out))


def _live_repos(job: dict) -> set[str]:
    """The destinations a job really writes to (switched-off ones don't count)."""
    return {repo_key(r["repo"]) for r in restic_repos(job) if not r.get("disabled")}


def backup_overlaps(state: dict, kind: str, job: dict) -> list[str]:
    """For a job just saved: other backup jobs that cover some of the same folders, said plainly — nothing is left
    out or changed (your existing backups stay exactly as they are). Same repository: stored once (restic, Borg and
    Kopia keep identical data only once); a different place: an extra copy (the 3-2-1 rule); tar into the same place:
    a full second copy."""
    mine, my_repos = _norm_sources(job), _live_repos(job)
    out = []
    for k, other in _backup_jobs_of(state):
        if other is job or (k == kind and other.get("name") == job.get("name")):
            continue
        both = _inside_pairs(mine, _norm_sources(other))
        if not both or (k == kind and _norm_sources(other) == mine and not my_repos & _live_repos(other)):
            continue         # (the same folders somewhere else: the merge offer covers that)
        what = ", ".join(both[:3]) + (f" and {len(both) - 3} more" if len(both) > 3 else "")
        same = k == kind and bool(my_repos & _live_repos(other))
        if same and kind == "tar":
            out.append(f"⚠️ {what} is also in tar job '{other['name']}', in the same place — tar keeps no single "
                       "copies, so it's stored twice there. Fine if that's on purpose; otherwise leave it out of one.")
        elif same:
            out.append(f"ℹ️ {what} is also backed up by {k} job '{other['name']}' into the same repository — stored "
                       f"only once, so it costs almost no extra space.")
        else:
            out.append(f"ℹ️ {what} is also backed up by {k} job '{other['name']}', somewhere else — an extra copy in "
                       "another place is good (the 3-2-1 rule).")
    return out


def overlap_notes(state: dict) -> list[tuple[str, dict, str]]:
    """Heads-ups (never merged): (kind, job, note)."""
    out = []
    jobs = [("restic", j) for j in state.get("restic_jobs", [])] + \
        [(j.get("engine", "borg"), j) for j in state.get("backup_jobs", [])]
    by_src: dict[tuple, list] = {}
    for k, j in jobs:
        by_src.setdefault(_norm_sources(j), []).append((k, j))
    for grp in by_src.values():
        kinds = {k for k, _j in grp}
        if len(kinds) > 1:
            k, j = grp[0]
            others = ", ".join(f"{k2} job '{j2['name']}'" for k2, j2 in grp[1:] if k2 != k)
            out.append((k, j, f"the same folders are also backed up by {others} — fine if it's on purpose (two "
                              "different tools protect against one tool's bug)"))
    # Borg locks its repository: two jobs writing into the same one at the same time — one of them fails every run
    borgs = [j for k, j in jobs if k == "borg"]
    for i, a in enumerate(borgs):
        for b in borgs[i + 1:]:
            timed = lambda j: (j.get("schedule") or "manual") != "manual" and j.get("timer_enabled", True)
            if timed(a) and timed(b) and a.get("schedule") == b.get("schedule") and \
                    _live_repos(a) & _live_repos(b):
                out.append(("borg", b, f"backs up into the same Borg repository as '{a['name']}' on the same schedule "
                                       "— Borg lets only one job in at a time, so one of them fails. Give one of "
                                       "them another time"))
    # tar into the same place: overlapping folders are stored twice
    tars = [j for k, j in jobs if k == "tar"]
    for i, a in enumerate(tars):
        for b in tars[i + 1:]:
            both = _inside_pairs(_norm_sources(a), _norm_sources(b))
            if both and _live_repos(a) & _live_repos(b):
                out.append(("tar", b, f"{both[0]} is in this job and in '{a['name']}', in the same place — tar stores "
                                      "it twice there"))
    remote = lambda loc: (loc.split(":", 1)[0] if re.match(r"^[A-Za-z0-9_.@ -]+:", loc or "") and not  # noqa: E731
                          (loc or "").startswith(("/", "~")) else "")
    for s in state.get("syncs", []):
        if s.get("mode", "oneway") == "bisync":
            continue
        for k, j in jobs:
            if _norm_loc(s.get("source", "")) in _norm_sources(j):
                rs = {remote(d) for d in sync_dests(s)} - {""}
                rb = {remote(r["repo"]) for r in restic_repos(j)} - {""}
                both = rs & rb
                if both:
                    out.append(("sync", s, f"{s.get('source')} is mirrored to '{sorted(both)[0]}:' and also backed up "
                                           f"there by {k} job '{j['name']}' — that provider stores it twice"))
    seen: dict[str, dict] = {}
    for m in state.get("mounts", []):
        key = _norm_loc(m.get("remote", ""))
        if key and key in seen:
            out.append(("mount", m, f"mounts the same remote ({m.get('remote')}) as '{seen[key].get('name')}' — "
                                    "probably a leftover; remove one if you don't need both"))
        seen.setdefault(key, m)
    return out


def failed_dests_in_log(text: str) -> list[str]:
    """Which destinations failed in a job's LAST run, from its log — [] when that can't be told (the run stopped
    before any destination, or the log doesn't say): Backrest plans ("--- destination 2/4: <plan> → <where>" then
    "!!! backup failed", within the last "=== … ===" run), restic / Borg / Kopia / tar (the "✗ <where> - why" lines of
    the last "finished with errors" summary)."""
    if "--- destination" in text:
        last = text.split("=== ")[-1]
        out, cur = [], None
        for ln in last.splitlines():
            m = re.search(r"--- destination \d+/\d+: (.+)$", ln)
            if m:
                cur = m.group(1).strip()
            elif "!!! backup failed" in ln and cur and cur not in out:
                out.append(cur)
        return out
    i = text.rfind("finished with errors")
    if i < 0 or re.search(r"Completed \S+ backup '", text[i:]):
        return []                  # (no failed run — or a later run went through)
    out = []
    rest = text[i:].splitlines()[1:]
    for n, ln in enumerate(rest):
        m = re.search(r"✗ (.+?)(?: - | \(|$)", ln)
        if m:
            out.append(m.group(1).strip())
        elif not re.search(r"✓ |⚠️ ", ln):
            # anything after the summary is a newer run (stopped before its own summary — a missing source, a
            # marker abort…): what that one did isn't known, so no "the next run should pass"
            if any(re.match(r"^\w{3} .*\d{2}:\d{2}:\d{2}.*?: ", x) for x in rest[n:]):
                return []
            break
    return out


def _dest_off_now(kind: str, job: dict, where: str) -> bool:
    """Is the destination named in a log line switched off in the job's settings now? (exact names only)"""
    if kind == "backrest":
        plan = where.split(" → ", 1)[0].strip()
        return any((d.get("plan_id") or d.get("name")) == plan and d.get("disabled") for d in br_dests(job))
    return any(r["repo"] == where and r.get("disabled") for r in restic_repos(job))


def _any_dest_on(kind: str, job: dict) -> bool:
    return any(not d.get("disabled") for d in (br_dests(job) if kind == "backrest" else restic_repos(job)))


def doctor_br_secret_copy_rows(state: dict) -> list[dict]:
    """A scheduled config backup with 🔒 passwords, and imported plans whose password files only root can read: without a
    current copy of your own (BR_SECRET_COPY), each night's backup leaves them out."""
    plans = state.get("backrest_jobs") or []
    nightly = [j for j in state.get("cfgbak_jobs") or [] if "secrets" in set(j.get("cats") or [])]
    if not plans or not nightly or br_secret_copy_fresh():
        return []
    return [{"sev": "⚠️", "job": "Config backup", "kind": "all", "ref": {}, "action": "brsecretcopy",
             "problem": f"the scheduled config backup can't hold the passwords of your {len(plans)} imported plan(s): only root can "
                        "read them, and your own copy of them is missing or older than root's",
             "fix": "Copy them now (asks for your password once; kept current while the app has it)"}]


def doctor_rclone_rows(state: dict) -> list[dict]:
    """rclone settings known to break scheduled jobs or cost money later (read from your rclone.conf; nothing secret
    is shown)."""
    import configparser
    rows: list[dict] = []
    b2 = sorted({r["repo"] for k in ("restic_jobs", "backup_jobs") for j in state.get(k, []) for r in restic_repos(j)
                 if str(r["repo"]).startswith("b2:")})
    if b2:      # (restic's own B2 connection: the same bucket rule applies)
        rows.append({"sev": "ℹ️", "job": b2[0], "kind": "all", "ref": {}, "action": "",
                     "problem": "Backblaze B2 keeps every deleted file as an old version, and bills it, unless the bucket "
                                "says otherwise — removing old backups then frees nothing",
                     "fix": "In Backblaze's bucket settings set Lifecycle to 'Keep only the last version' (unless you "
                            "keep old versions on purpose, for ransomware protection)"})
    try:
        text = Path(rclone_config_path()).read_text(errors="replace")
    except OSError:
        return rows
    def rname(loc: str) -> str:   # the remote a place is on ("" = a folder here)
        loc = str(loc or "").strip()
        if loc.startswith("rclone:"):
            loc = loc[7:]
        return loc.split(":", 1)[0] if ":" in loc and not loc.startswith("/") else ""
    repos = [r["repo"] for k in ("restic_jobs", "backup_jobs") for j in state.get(k, []) for r in restic_repos(j)]
    # (what runs without you there: syncs on a schedule or real-time, backups to an rclone remote, config backups)
    unattended = [j for j in state.get("syncs", []) if j.get("trigger", "manual") != "manual" and
                  any(rname(x) for x in [j.get("source", "")] + sync_dests(j))] + \
                 [r for r in repos if str(r).startswith("rclone:")] + \
                 [j for j in state.get("cfgbak_jobs", []) if any(rname(d.get("source", "")) for d in j.get("dests", []))]
    if text.lstrip().startswith("# Encrypted rclone configuration"):
        stored = ""
        with contextlib.suppress(OSError):
            stored = RCLONE_PASS_FILE.read_text()
        if unattended and not stored:
            rows.append({"sev": "⚠️", "job": "rclone settings", "kind": "all", "ref": {}, "action": "rclonepass",
                         "problem": "your rclone settings are encrypted — a job that runs on its own can't type the "
                                    "password, so every job that uses a cloud remote fails then",
                         "fix": "Store the password for jobs that run without you"})
        elif unattended and shutil.which("rclone") and not rclone_pass_check(stored):
            rows.append({"sev": "❌", "job": "rclone settings", "kind": "all", "ref": {}, "action": "rclonepass",
                         "problem": "the password stored for jobs that run on their own no longer opens your rclone "
                                    "settings (changed since?) — those jobs fail",
                         "fix": "Store the new password"})
        return rows
    cp = configparser.RawConfigParser(strict=False)
    try:
        cp.read_string(text)
    except configparser.Error:
        return rows
    used = {rname(x) for j in state.get("syncs", []) for x in [j.get("source", "")] + sync_dests(j)} | \
        {rname(r) for r in repos}
    used.discard("")
    for _ in range(4):   # (an encrypted / alias / union remote: the remote it stores into is used too)
        more = {rname(cp.get(n, "remote", fallback="")) for n in used if cp.has_section(n)} | \
               {rname(u) for n in used if cp.has_section(n) for u in cp.get(n, "upstreams", fallback="").split()}
        more.discard("")
        if more <= used:
            break
        used |= more
    for name in cp.sections():
        typ = cp.get(name, "type", fallback="")
        if name not in used:
            continue
        if typ == "drive" and not cp.get(name, "client_id", fallback="").strip():
            rows.append({"sev": "ℹ️", "job": f"remote {name}:", "kind": "all", "ref": {}, "action": "",
                         "problem": "uses rclone's shared Google app, which Google limits and rclone is retiring — "
                                    "jobs may slow down or stop logging in",
                         "fix": "Make your own Google client ID (rclone.org/drive › Making your own client_id), then "
                                "rclone config update " + name + " client_id … client_secret …, and publish the app "
                                "(an app left in 'testing' logs out every 7 days)"})
        if typ == "b2":
            rows.append({"sev": "ℹ️", "job": f"remote {name}:", "kind": "all", "ref": {}, "action": "",
                         "problem": "Backblaze B2 keeps every deleted or replaced file as an old version, and bills it, "
                                    "unless the bucket says otherwise — removing old backups then frees nothing",
                         "fix": "In Backblaze's bucket settings set Lifecycle to 'Keep only the last version' (unless "
                                "you keep old versions on purpose, for ransomware protection)"})
    return rows


def desktop_alerts_unseen(state: dict) -> str:
    """Desktop notifications are the ONLY way alerts go out, and nothing here can show them: a computer with no desktop, or without
    notify-send. Picking 🖥 counted as "alerts are set up", and nobody heard about a failure. "" when that isn't so."""
    sec = notify_secrets()
    nc = notify_cfg(state)
    others = discord_channels(state) or nc.get("ntfy_url") or nc.get("gotify_url") or nc.get("email_to") or \
        sec.get("webhook_url") or sec.get("apprise_urls")
    if not nc.get("desktop") or others:
        return ""
    if not shutil.which("notify-send"):
        return ("alerts go to this computer's desktop only, and notify-send isn't installed: nothing shows - a failed job "
                "tells nobody (install libnotify-bin on Debian/Ubuntu, libnotify elsewhere)")
    sessions = [p for d in ("/usr/share/xsessions", "/usr/share/wayland-sessions") for p in Path(d).glob("*.desktop")]
    if not sessions:
        return "alerts go to this computer's desktop only, and it has no desktop: nothing shows - a failed job tells nobody"
    return ""


def job_script_says(kind: str, job: dict, db_hashes: dict) -> list[str]:
    """What a backup's own script finds wrong, asked with --check (it only looks). Only a script that has it and is as written here: an older one
    would take the word for "make a backup", and one edited by hand may do anything. A file that's gone is the Doctor's own line."""
    script = backup_script_path(kind, job["name"])
    try:
        text = script.read_text(errors="replace")
    except OSError:
        return []
    if CHECK_MODE_MARK not in text or _hand_edited(str(script), db_hashes) or any(
            not h.is_file() for h in (restic_helper_paths(job["name"]) if kind == "restic" else backup_helper_paths(kind, job["name"]))):
        return []
    rc, out = _run_quiet(["bash", str(script), "--check"], timeout=20, env={"BM_CHECK_FILES": "1"})
    if rc == 0:
        return []
    if rc == 127 and "timed out after" in out:     # (a slow or busy disk, not a script that doesn't start: its own runs say)
        debug_swallowed(f"job_script_says: {script.name} --check took over 20 s")
        return []
    lines = [ln[8:].strip() for ln in out.splitlines() if ln.startswith("MISSING ")]
    if rc == 3:       # (the password's file, the lists: said already, each with its own way to put it right)
        return [f"it can't run: {ln}" for ln in lines if ln.startswith("the program ")]
    return [f"its script doesn't start: {(out.strip().splitlines() or ['it said nothing'])[-1][:200]}"]


def doctor_checks(state: dict) -> list[dict]:
    """Is everything still consistent? One item per problem: {sev, job, problem, fix, kind, job_ref, action}."""
    out: list[dict] = []
    for f in sorted(CONFIG_DIR.glob("state.corrupt-*.json"), reverse=True)[:1] if CONFIG_DIR.is_dir() else []:
        out.append({"sev": "❌", "job": "Settings", "kind": "all", "ref": {}, "action": "",
                    "problem": f"the settings file was damaged on {time.strftime('%Y-%m-%d %H:%M', time.localtime(f.stat().st_mtime))} and put "
                               f"aside as {f.name}: jobs missing here still run from their own scripts, but alerts may be off",
                    "fix": "Restore your newest config backup (🛟 Backups › Config Backup › ♻️ Restore). When all is back, delete "
                           f"{f} — this line goes with it"})
    left = [n for n in kit_restore_left() if not n["running"]]
    if left:
        out.append({"sev": "❌", "job": "Restore script", "kind": "all", "ref": {}, "action": "",
                    "problem": f"a restore begun {time.strftime('%Y-%m-%d %H:%M', time.localtime(min(n['when'] for n in left)))} never finished "
                               f"({', '.join(dict.fromkeys(n['key'] for n in left if n['key'])) or 'its note is damaged'}): files may be there only half",
                    "fix": KIT_LEFT_TEXT.split("\n\n")[1]})
    try:
        remotes = {r["name"].rstrip(":") for r in get_rclone_remotes_detailed()} if shutil.which("rclone") else set()
    except Exception:  # noqa: BLE001
        remotes = set()
    db = _gen_db().get("hashes", {})
    user_on: dict[str, tuple[str, str]] = {}

    def unit_state(u: str, scope: str) -> tuple[str, str]:
        key = scope + u
        if key not in user_on:
            pre = ["systemctl", "--user"] if scope == "user" else ["systemctl"]
            en = _run_quiet(pre + ["is-enabled", u], timeout=10)[1].strip().splitlines()
            ac = _run_quiet(pre + ["is-active", u], timeout=10)[1].strip().splitlines()
            user_on[key] = (en[-1] if en else "", ac[-1] if ac else "")
        return user_on[key]

    def add(sev, kind, job, problem, fix, action=""):
        out.append({"sev": sev, "job": job_title(kind, job), "problem": problem, "fix": fix, "kind": kind,
                    "ref": job, "action": action})
    unchecked = []
    emptied, said = emptied_files(state), set()      # (⚡ what a power cut left empty)
    user_timed: list[tuple[str, dict]] = []
    for x in [r_ for r_ in state.get("replications", []) if r_.get("fs") == "zfs" and shutil.which("zfs")]:
        left = zfs_children_left_out(state, x.get("source") or "")
        if left:
            add("⚠️", "replication", x, f"datasets inside {x.get('source')} aren't copied: {', '.join(left[:6])}"
                + (f" and {len(left) - 6} more" if len(left) > 6 else ""), "Only the picked dataset goes across: add a "
                "replication for each one you want on the other machine", "")
    for x in state.get("set_aside", []):
        add("❌", x.get("list", "job"), x.get("job") or {}, f"its settings are damaged ({x.get('why')}), so it was set aside: "
            "it isn't shown on its page. Its script and timer, if they're there, still run", "Make the job again (an "
            "existing repository keeps its backups), or restore your settings: 🛡 Config Backup", "")
    for kind, job in all_jobs(state):
        if kind in ("restic", "borg", "kopia", "tar"):
            for r_ in restic_repos(job):
                if dest_path_problem(r_["repo"]):
                    add("❌", kind, job, f"its destination '{r_['repo']}' isn't a full path: the timer and the app may use "
                        "different folders, each with part of the backups", "Find both (look in your home folder first), "
                        "then set the full path with ✏️ Edit", "")
        a = job_artifacts(state, kind, job)
        if any(x.get("scope") == "user" and str(x.get("unit", "")).endswith(".timer") and x["exists"] is not False for x in a["files"]):
            user_timed.append((kind, job))
        for x in a["files"]:
            if x["exists"] is None:          # only root may look, and sudo needs your password: not "missing"
                unchecked.append((kind, job))
                continue
            if "pre-backup" in x["what"] and not x["exists"]:
                if job.get("pre_steps"):     # (a run says nothing: it just goes without them)
                    add("❌", kind, job, f"its {len(job['pre_steps'])} step(s) before each run (a database dump, pausing an app…) don't run: "
                        f"{x['path']} is missing", "Write the job's files again", "regen")
                continue
            if not x["exists"] and x["secret"] and str(x["path"]).endswith((".pass", "password")):
                add("❌", kind, job, f"its password file {x['path']} is missing: the job can't open its repository",
                    "Put the password back (it's on your recovery sheet / in your password manager, or in a config backup)")
                continue
            # (which timer it is: the job's own, or the one of its repository check / restore drill, with a switch of their own)
            part = next((k for k, w in (("check", "repository check"), ("drill", "restore drill")) if x["what"].startswith(w)), "")
            sched = str((job.get(part) or {}).get("schedule") or CHECK_DEFAULT_SCHEDULE if part else job.get("schedule") or "").strip()
            off_on_purpose = not (job.get(part) or {}).get("enabled") if part else (
                job.get("timer_disabled") or job.get("timer_enabled") is False or not job.get("enabled", True))
            if not x["exists"] and x["unit"].endswith(".timer") and kind in ("restic", "borg", "kopia", "tar", "backrest") and \
                    (off_on_purpose or sched.lower() in ("", "manual")):      # (no timer file: the app takes it away for these)
                if sched.lower() not in ("", "manual"):
                    add("ℹ️", kind, job, f"its timer is switched off — it runs only when started by hand (schedule: {sched})",
                        "Turn it on: ✏️ Edit › 'Run on this schedule', or here", "timeron")
                continue
            if not x["exists"]:
                add("❌", kind, job, f"{os.path.basename(x['path'])} is missing", "Rewrite the job's files", "regen")
                continue
            if not x.get("empty_ok") and (file_is_blank(x["path"]) or (x["root"] and not os.access(x["path"], os.R_OK) and
                                                                    root_file_is_blank(x["path"]))):
                bad = next((r_ for r_ in emptied if r_["path"] == os.path.realpath(x["path"]) or r_["path"] == x["path"]), None) or \
                    {"path": x["path"], "secret": x["secret"], "gone": False, "main": x["main"]}
                said.add(bad["path"])
                add("❌", kind, job, emptied_text(bad), "Put the password back (it's on your recovery sheet / in your password manager)" if x["secret"]
                    else "Write the job's files again", "" if x["secret"] else "regen")
                continue
            if x["secret"] and not x["root"]:
                try:
                    st = os.stat(x["path"])
                    if st.st_mode & 0o077:
                        add("⚠️", kind, job, f"password file {x['path']} can be read by others "
                            f"({oct(st.st_mode & 0o777)[2:]})", "chmod 600", f"chmod:{x['path']}")
                except OSError:
                    pass
            if _hand_edited(x["path"], db):
                add("✋", kind, job, f"{os.path.basename(x['path'])} was edited by hand",
                    "Fine — it's kept; saving the job asks what to do", "")
            if x["unit"].endswith(".timer") and kind not in ("mount",):
                en, ac = unit_state(x["unit"], x["scope"])
                if en == "masked":      # (by a person: a link to /dev/null. An empty file was said above)
                    sc = "sudo systemctl" if x["scope"] == "system" else "systemctl --user"
                    add("ℹ️" if off_on_purpose else "⚠️", kind, job, f"its timer {x['unit']} was masked by hand (systemctl mask): nothing can start it",
                        f"If that isn't wanted any more: {sc} unmask {x['unit']} in a terminal, then save the job again", "")
                elif part and en not in ("enabled", "static"):
                    if not off_on_purpose:
                        add("⚠️", kind, job, f"its {'repository check' if part == 'check' else 'restore drill'} is scheduled ({sched}), but its "
                            f"timer {x['unit']} is {en or 'not installed'} — so it won't run then", "Turn that timer on",
                            f"enable:{x['scope']}:{x['unit']}")
                elif en not in ("enabled", "static") and off_on_purpose:
                    add("ℹ️", kind, job, f"its timer is switched off — it runs only when started by hand "
                        f"(schedule: {job.get('schedule') or 'none'})", "Turn it on: ✏️ Edit › 'Run on this "
                        "schedule', or here", f"enable:{x['scope']}:{x['unit']}")
                elif en not in ("enabled", "static"):
                    add("⚠️", kind, job, f"it's scheduled ({job.get('schedule') or '?'}), but its timer "
                        f"{x['unit']} is {en or 'not installed'} — so it won't actually run then", "Turn the timer on",
                        f"enable:{x['scope']}:{x['unit']}")
                elif ac == "failed":
                    add("❌", kind, job, f"{x['unit']} failed", "Restart it", f"enable:{x['scope']}:{x['unit']}")
            if x["unit"].endswith(".service"):
                en, ac = unit_state(x["unit"], x["scope"])
                if ac == "failed":
                    failed = []
                    if kind in ("restic", "borg", "kopia", "tar", "backrest"):
                        pre = ["journalctl"] + (["--user"] if x["scope"] == "user" else [])
                        failed = failed_dests_in_log(_quiet_out(pre + ["-u", x["unit"], "-n", "2000", "-o", "cat",
                                                                       "--no-pager"], timeout=20))
                    if failed and all(_dest_off_now(kind, job, w) for w in failed) and _any_dest_on(kind, job):
                        add("ℹ️", kind, job, f"its last run failed only at {', '.join(failed)} — switched off "
                            "since, so the next run should pass", "Run it now to check (or wait for the next run)",
                            f"log:{x['scope']}:{x['unit']}")
                    else:
                        add("❌", kind, job, f"its last run failed ({x['unit']})" + (
                            f" at {', '.join(failed)}" if failed else ""), "Show the log",
                            f"log:{x['scope']}:{x['unit']}")
                if kind == "mount" and ac != "active" and job.get("enabled", True):
                    add("⚠️", kind, job, f"the mount isn't running ({ac or 'stopped'})", "Start it",
                        f"start:{x['scope']}:{x['unit']}")
        if kind in ("restic", "borg", "kopia", "tar") and not DEMO:
            for why in job_script_says(kind, job, db):
                add("❌", kind, job, why, "Write the job's files again; a program that's missing: 🧰 Programs", "regen")
        # remotes the job uses
        locs = []
        if kind in ("restic", "borg", "kopia", "tar"):
            locs = [r["repo"] for r in restic_repos(job)]
        elif kind == "sync":
            locs = [job.get("source", "")] + list(sync_dests(job))
        elif kind == "mount":
            locs = [job.get("remote", "")]
        for loc in locs:
            # (Borg never uses rclone remotes and Kopia's are written rclone:… — their ssh://… and user@host:path
            # addresses aren't remotes)
            if kind in ("borg", "kopia") and not str(loc or "").startswith("rclone:"):
                continue
            if str(loc or "").startswith(("ssh://", "sftp://")):
                continue
            m = re.match(r"^(?:rclone:)?([A-Za-z0-9_.@ -]+):", loc or "")
            if m and not loc.startswith(("/", "~", "sftp:", "s3:", "b2:", "rest:", "azure:", "gs:", "swift:")) \
                    and remotes and m.group(1) not in remotes:
                add("❌", kind, job, f"uses the rclone remote '{m.group(1)}:', which doesn't exist any more",
                    "Recreate the remote, or edit the job")
        if kind == "mount":
            mp = os.path.expanduser(job.get("mount_point", ""))
            if mp and not os.path.isdir(mp):
                add("⚠️", kind, job, f"its mount point {mp} doesn't exist", "Create the folder", f"mkdir:{mp}")
        if kind == "sync" and sync_on_cron(job) and not a["cron"] and not job.get("paused"):
            if not a["cron_unread"]:
                add("⚠️", kind, job, "it's meant to run from cron, but its crontab line is missing",
                    "Rewrite the job's files", "regen")
            elif job.get("trigger") == "cron-root":      # (looking needs sudo: not knowing isn't "missing")
                unchecked.append((kind, job))
            else:
                add("⚠️", kind, job, "it runs from your crontab, and that couldn't be read: whether its line is there isn't known",
                    "See what this says in a terminal: crontab -l", "")
        if kind == "sync" and sync_on_cron(job) and not job.get("paused") and sync_timer_calendar(job):
            # (saved before 2026.12.10.229: moved only when you choose it — docs/DECISIONS.md)
            add("ℹ️", kind, job, "runs from cron: a run due while the computer is off is skipped, and a run can start "
                "while the last one is still going", "Move it to a systemd timer (catches up after a power cut; "
                "same schedule" + ("; as you, it then runs only while you're logged in unless lingering is on)"
                                   if job.get("trigger") == "cron-user" else ")"), "totimer")
    for r_ in emptied:
        if r_["path"] in said or r_["secret"] or r_["gone"]:      # (said above, with the job's other files)
            continue
        if r_["kind"] in ("restic", "borg", "kopia", "tar", "backrest", "sync", "snapshot", "cfgbak"):
            add("❌", r_["kind"], r_["job"], emptied_text(r_), "Write the job's files again", "regen")
        else:
            out.append({"sev": "❌", "job": r_["title"], "problem": emptied_text(r_), "fix": "Rewrite All Job Files (writes this one too)",
                        "kind": "all", "ref": {}, "action": "rewrite-all"})
    for kind, job in all_jobs(state):      # (kept in the settings, but not where the job reads them: a job split off or converted by an older version)
        lim = job.get("limits") or {}
        if kind in ("restic", "borg", "kopia", "tar") and any(lim.get(k) for k in ("up_kib", "down_kib", "window", "battery", "metered", "auto_unlock")) \
                and not limits_path(kind, job).exists():
            add("⚠️", kind, job, f"its limits don't apply: {limits_path(kind, job)} is missing", "Write the job's files again", "regen")
    for c in merge_candidates(state):
        add("🔀", c["kind"], c["a"], f"backs up the same folders as '{c['b']['name']}' (to a different place)"
            + (f" — the same database is dumped {c['double_dumps'] + 1}× per round" if c["double_dumps"] else ""),
            "Merge into one job with both destinations", f"merge:{c['kind']}:{c['b']['name']}")
    for c in sync_merge_candidates(state):
        add("🔀", "sync", c["a"], f"copies the same folder as sync '{sync_name(c['b'])}' (to a different place)",
            "Merge into one sync with both destinations", f"msync:{c['b']['id']}")
    for k, j, note in overlap_notes(state):
        if "only one job in at a time" in note:     # a real failure, not a heads-up
            add("⚠️", k, j, note, "Give one of the two jobs another time (Borg page › Enter on the job › ✏️ Edit)", "")
        else:
            add("ℹ️", k, j, note, "Just so you know", "")
    for f in sorted(RESTIC_SECRETS_DIR.glob("new-password-*.pass")) if RESTIC_SECRETS_DIR.is_dir() else []:
        # (a password change cut off half-way: the repository may already take only this one)
        with contextlib.suppress(OSError):
            if time.time() - f.stat().st_mtime > 1800:
                add("❌", "password", {"name": f.name}, f"a password change didn't finish ({time.strftime('%Y-%m-%d %H:%M', time.localtime(f.stat().st_mtime))}): "
                    f"the NEW password is only in {f}", ("It's a Kopia repository, and the change may have stopped half-way: then no password opens it. Change its password "
                     "once more (Kopia page › Enter on the job › 🔑 Password & keys…): that puts right what was half done. If the backups work, "
                     "delete this file and the two beside it (same name, then .kopia.…)" if os.path.exists(f"{f}.kopia.repository.f.key") else
                     "If that job's backups say \"wrong password\", type this password in its "
                     "⚙️ Edit window (a file other backups need too is left alone). If they work, delete this file"), "")
    for j in state.get("backrest_jobs", []):
        if j.get("converting") and j.get("timer_enabled") is False:
            add("❌", "backrest", j, "its conversion to a normal job was cut off half-way: the plan is switched off, so nothing backs "
                "these folders up", "Backrest page › Enter on it › ⏯ switch its timer back on, then convert it again", "")
    try:
        for x in [] if DEMO else left_stopped():
            out.append({"sev": "❌" if x["asked"] else "⚠️", "job": x["job"], "kind": "all", "ref": {}, "action": "",
                        "problem": f"it stopped the container {x['name']} for a backup and couldn't start it again" +
                                   ("" if x["asked"] else " (whether it runs by now couldn't be asked)"),
                        "fix": f"Start it: {x['cmd']} (the job's next run tries again too)"})
    except Exception:  # noqa: BLE001
        debug_swallowed("doctor_checks: containers left stopped")
    try:
        for sev, kind, job, problem, fix in marker_doctor_rows(state):
            add(sev, kind, job, problem, fix, "markers")
    except Exception:  # noqa: BLE001 — a slow or odd location must not stop the other checks
        debug_swallowed("doctor_checks: markers")
    for c in crumb_problems(state):
        add("🧭", c["kind"], c["job"], f"its {c['role']} {c['path']}: {c['why']}",
            "Plug in the right one, or 🧭 scan and say it's a new one on purpose" if c["why"] == CRUMB_OTHER else
            "Find where it went, or say that the right one is there (🧭 scan)", "crumbfind")
    for kind, job in all_jobs(state):
        if kind in ("restic", "borg", "kopia", "tar"):
            sp = SCRIPTS_DIR / f"restic-backup-{job['name']}.sh" if kind == "restic" else backup_script_path(kind, job["name"])
            try:
                if sp.exists() and "crumb_guard" not in sp.read_text(errors="replace"):
                    add("🧭", kind, job, "no breadcrumbs yet (written by this version when the job's files are "
                        "rewritten)", "Rewrite the job's files", "regen")
            except OSError:
                pass
    def _used(k: str, j: dict) -> list[str]:
        ps = list(job_sources(j)) + list(j.get("paths") or [])
        if k in ("restic", "borg", "kopia", "tar"):
            ps += [r.get("repo", "") for r in restic_repos(j)]
        if k == "sync":
            ps += [j.get("source", ""), *sync_dests(j)]
        if k == "mount":
            ps += [j.get("mount_point", "")]
        return [p for p in ps if isinstance(p, str) and p.startswith(("/", "~"))]
    used = [os.path.realpath(os.path.expanduser(p)) for _k, j in all_jobs(state) if isinstance(j, dict)
            for p in _used(_k, j)]
    snapds = {j.get("target", "") for j in state.get("snapshot_jobs", [])}
    for r, mps in zfs_locked_info().items():   # encrypted ZFS data still locked (after a restart)
        hit = any(m == u or u.startswith(m.rstrip("/") + "/") for m in mps for u in used) or \
            any(d == r or d.startswith(r + "/") for d in snapds if d)
        out.append({"sev": "❌" if hit else "ℹ️", "job": f"ZFS {r}",
                    "problem": ("encrypted and locked — jobs that use it fail until it's unlocked" if hit else
                                "encrypted and locked (fine if it's a backup copy kept locked on purpose)"),
                    "fix": "ZFS page › 🔓 Unlock Encrypted…", "kind": "zfs", "ref": {}, "action": "zfsunlock"})
    for j in state.get("backrest_jobs", []):    # root scripts: only when sudo needs no password right now
        rc, t = _run_quiet(["sudo", "-n", "cat", str(ROOT_LIB_DIR / f"{br_unit_base(j)}.sh")], timeout=10)
        if rc == 0 and t.strip() and t.strip() != br_script(j).strip():
            add("⚠️", "backrest", j, "its script was written by an older version (newer ones fix things, e.g. "
                "excludes on destinations that read the real folders)", "Rewrite it with this version", "regen")
    for j in state.get("backrest_jobs", []):    # 💡 from a snapshot: offered where it would work (ZFS), never nagged
        if j.get("snap_view") and not j.get("disabled"):
            tip = snapview_pause_tip(j, list(dict.fromkeys(p for d in br_dests(j) for p in br_live_paths(d))))
            if tip:
                add("ℹ️", "backrest", j, "💡 " + tip.split(". Add a")[0] + ".",
                    "Enter on the plan › ✏️ Edit › 🗄 Pre-backup Steps › ⏸ Pause containers while it runs › ⏸ Pause them",
                    "")
        if j.get("snap_view") or j.get("disabled"):
            continue
        live = list(dict.fromkeys(p for d in br_dests(j) for p in br_live_paths(d)))
        if live and not snapview_problem(live, [d.get("uri", "") for d in br_dests(j)]):
            zfs, rest = snapview_split(live)
            add("ℹ️", "backrest", j, "💡 " + ("its folders are on ZFS" if not rest else
                                             f"{len(zfs)} of its {len(live)} folders " + ("is" if len(zfs) == 1 else "are") + f" on ZFS ({', '.join(zfs)})") +
                ": it could back up from a snapshot — every file from one moment (a database and the files it points "
                "to always match), apps keep running" + (f"; the others ({', '.join(rest)}) would be read live, as "
                                                         "now" if rest else ""),
                "Enter on the plan › ✏️ Edit › tick 📸 Back up from a snapshot", "")
    if has_job_files(state) and int(state.get("settings_format") or 0) < SETTINGS_FORMAT:
        out.append({"sev": "⚠️", "job": "Everything", "problem": "job files written by an older backupmanager — fixes "
                    "since then don't reach them", "fix": "Rewrite All Job Files (your jobs and backups stay as they "
                    "are)", "kind": "all", "ref": {}, "action": "rewrite-all"})
    for j in state.get("backup_jobs", []):
        marks = j.get("key_exported") if isinstance(j.get("key_exported"), dict) else {}
        missing = [r["repo"] for i, r in enumerate(restic_repos(j), 1) if not r.get("disabled") and
                   (marks.get(str(i)) or {}).get("repo") != r["repo"]] if j.get("engine") == "borg" else []
        if missing and (last_backup_results("borg", j) or {}).get("last_success"):
            add("ℹ️", "borg", j, f"the key of {', '.join(missing)} has no copy outside the repository — if that part "
                "of the repository is damaged, the backups can't be opened even with the right password",
                "Enter on the job › ⚙ Settings › 🔑 Password & keys › 📤 Export the repository key", "")
    try:   # (root's notes for you readable by a group others share: no ACL could be set)
        if outbox_dir().is_dir() and outbox_dir().stat().st_gid == os.getgid() and not outbox_group_private():
            out.append({"sev": "⚠️", "job": "Alerts", "kind": "all", "ref": {}, "action": "",
                        "problem": "your main group is shared with other accounts, and root's notes for you (job "
                                   "failures) can be read by it — no ACL could be set here",
                        "fix": "install the 'acl' package (on a ZFS /var: zfs set acltype=posix), then save any root "
                               "job again"})
    except OSError:
        pass
    try:   # (alerts that couldn't be sent in the last week: said, with the newest reason)
        recent = [ln.split("\t", 1) for ln in ALERT_ERRORS_FILE.read_text(errors="replace").splitlines()
                  if "\t" in ln and ln.split("\t", 1)[0].isdecimal() and time.time() - int(ln.split("\t", 1)[0]) < 7 * 86400]
    except OSError:
        recent = []
    if recent:
        out.append({"sev": "⚠️", "job": "Alerts", "kind": "all", "ref": {}, "action": "",
                    "problem": f"{len(recent)} alert(s) couldn't be sent this week — the newest: {recent[-1][1][:160]}",
                    "fix": "🔔 Notifications: check that service's settings, then 🧪 send a test"})
    nc = notify_cfg(state)
    row = desktop_alerts_unseen(state)
    if row:
        out.append({"sev": "⚠️", "job": "Alerts", "kind": "all", "ref": {}, "action": "", "problem": row,
                    "fix": "🔔 Notifications: add ntfy, email or Discord - they reach you anywhere"})
    if nc.get("email_to") and nc.get("smtp_user") and nc.get("smtp_security") not in ("ssl", "starttls") and \
            nc.get("smtp_host") and not smtp_host_is_local(nc["smtp_host"]):
        out.append({"sev": "❌", "job": "Email alerts", "kind": "all", "ref": {}, "action": "",
                    "problem": "email alerts aren't sent: with Security 'None' your mail login would cross the network "
                               "unencrypted (refused since 2026.12.10.190)",
                    "fix": "🔔 Notifications › Email: choose STARTTLS or SSL"})
    # (Back Up Someone Else Here is retired: a guest that can still push here is said until it's revoked)
    for g in hfo_leftover_guests(state):
        out.append({"sev": "⚠️", "job": f"guest {g['name']}", "kind": "all", "ref": {}, "action": f"guest:{g['name']}",
                    "problem": "may still be able to push backups to this computer (or was revoked by an older "
                               "version, which can't be told from here) — hosting other people's backups is retired",
                    "fix": "Enter on this row › 🚫 Revoke it (needs sudo; revoking again does no harm)"})
    names = {j.get("name") for j in state.get("restic_jobs", []) + state.get("backup_jobs", [])}
    for name in [x for x in state.get("pw_unsaved") or [] if x in names]:   # (the guide's password: only here)
        out.append({"sev": "⚠️", "job": name, "kind": "all", "ref": {}, "action": f"pwsaved:{name}",
                    "problem": "its password (made by the guide) is kept only on this computer — if this computer "
                               "dies, the backup can't be opened",
                    "fix": "Enter on this row › 🔑 Show its password — save it in a password manager or on paper "
                           "(the Disaster-Recovery Sheet never holds passwords)"})
    pi = platform_issue()
    if pi:
        out.append({"sev": "⚠️" if pi[0] == "immutable" else "❌", "job": "This system", "kind": "all", "ref": {},
                    "action": "", "problem": pi[1], "fix": "See the README › Requirements › Compatibility"})
    for w in dict.fromkeys(check_runtime_environment(None)):      # (they were on the packages page, where nobody looked for them)
        # (no systemd: said above, whole; lingering: said below, where a job of yours needs it)
        if not (pi and pi[0] == "nosystemd") and "lingering is off" not in w:
            out.append({"sev": "⚠️", "job": "This system", "kind": "all", "ref": {}, "action": "", "problem": w, "fix": ""})
    out.extend(doctor_rclone_rows(state))
    out.extend(doctor_br_secret_copy_rows(state))
    if any(m.get("enabled", True) for m in state.get("monitors", [])) or (state.get("status_web") or {}).get("enabled"):
        _ok, _why = uptime_timer_file_ok()
        if not _ok:   # (the every-minute run can't load the add-on: nothing is watched — it alerts once a day too)
            out.append({"sev": "❌", "job": "Uptime monitor", "kind": "all", "ref": {}, "action": "",
                        "problem": "the checks aren't running: " + _why,
                        "fix": "🧩 Plugins › Uptime monitor › ✅ Install / Turn On (fetches the checked file)"})
    if state.get("lab") or (LAB_DIR_DEFAULT / "lab-up.sh").exists():   # (the retired practice lab: what it left)
        with contextlib.suppress(Exception):
            lo = lab_leftovers(state)
            if lo["vms"] or lo["net"] or lo["dir"]:
                out.append({"sev": "⚠️", "job": "practice lab (retired)", "kind": "all", "ref": {}, "action": "labdown",
                            "problem": "the retired practice lab left " + ", ".join(x for x in (
                                f"{len(lo['vms'])} VM(s)" if lo["vms"] else "", "its network" if lo["net"] else "",
                                "its folder" if lo["dir"] else "") if x) + " on this computer",
                            "fix": "Remove them (the lab's own remove script; your folder is only listed)"})
    if shutil.which("syncthing") and ((HOME / ".local" / "state" / "syncthing").exists() or
                                      (HOME / ".config" / "syncthing").exists()):   # (only where it's set up)
        with contextlib.suppress(Exception):
            st = syncthing_status()
            for fid, pr in (st.get("problems") or {}).items():
                label = next((f.get("label") or fid for f in st.get("folders") or [] if f.get("id") == fid), fid)
                out.append({"sev": "⚠️", "job": f"Syncthing folder {label}", "kind": "all", "ref": {}, "action": "",
                            "problem": (f"{max(pr['pull_errors'], len(pr['errors']))} file(s) don't sync "
                                        f"({(pr['errors'] or [('', pr['state'])])[0][1][:120]})" if pr['pull_errors'] or
                                        pr['errors'] else "the whole folder has stopped (Syncthing reports an error: a "
                                        "missing folder or its .stfolder marker?) — see Syncthing's own page"),
                            "fix": "🔄 Syncthing page › Enter on the folder › What didn't sync, and why"})
    for mod in list(LOCAL_PLUGINS.values()):   # (your plugins' own checks — their mistakes never stop the Doctor)
        out.extend(plugin_doctor_rows(mod, state))
    # the 📮 outbox carries every alert from a job root runs: when its watcher isn't running they never reach you (a
    # job saved while it couldn't be set up said so once; this says it until it's fixed)
    if state_has_root_jobs(state) and not DEMO:
        ob = f"{OUTBOX_UNIT}-{os.getuid()}.path"
        if not any(f"/{OUTBOX_UNIT}-" in r_["path"] for r_ in emptied) and _run_quiet(["systemctl", "is-active", ob], timeout=10)[1].strip() != "active":
            out.append({"sev": "⚠️", "job": "Everything", "problem": f"alerts from the jobs root runs can't reach you — "
                        f"the 📮 outbox ({ob}) isn't running", "fix": "Rewrite All Job Files (sets it up again; needs "
                        "sudo)", "kind": "all", "ref": {}, "action": "rewrite-all"})
    # backupmanager is made for one person per computer: root's job files are named after the job, not the user —
    # another account here with root jobs of its own (its outbox folder) could replace one of yours of the same name
    try:
        others = [d.name for d in OUTBOX_BASE.iterdir() if d.name.isdecimal() and int(d.name) != os.getuid()]
    except OSError:
        others = []
    if others and state_has_root_jobs(state):
        out.append({"sev": "⚠️", "job": "Everything", "problem": f"another account on this computer (uid "
                    f"{', '.join(sorted(others))}) has jobs root runs too — backupmanager is made for one person per "
                    "computer: a job of the same name there replaces yours", "fix": "Give your root-run jobs names "
                    "nobody else here uses (or run them from one account only)", "kind": "all", "ref": {},
                    "action": ""})
    try:   # encrypted disks whose header has no copy (a damaged header: the disk can't be opened at all)
        saved = {p.name.rsplit("-", 3)[0] for p in LUKS_HEADER_DIR.glob("*.img")} if LUKS_HEADER_DIR.is_dir() else set()
        for d in (list_block_devices()[0] if shutil.which("lsblk") else []):
            if d.get("fstype") == "crypto_LUKS" and (d.get("uuid") or Path(d["path"]).name) not in saved:
                out.append({"sev": "ℹ️", "job": f"encrypted disk {d['path']}", "kind": "disk", "ref": {}, "action": "",
                            "problem": "its encryption header has no copy — if the start of the disk is damaged, the "
                                       "data can't be opened even with the right password",
                            "fix": "Disks page → Enter on it → 💾 Back up its encryption header"})
    except Exception:  # noqa: BLE001
        debug_swallowed("doctor_checks: encryption headers")
    if user_timed and shutil.which("loginctl") and not linger_enabled():
        # (a schedule that runs as you lives in your login: logged out of every session, it doesn't run — and a run
        # that's going is stopped)
        add("⚠️", user_timed[0][0], user_timed[0][1],
            f"{len(user_timed)} scheduled job(s) run as you: while nobody is logged in to this computer they don't "
            "run, and logging out stops one that's running (fine if you stay logged in, e.g. a desktop you never "
            "log out of)", "Let them run without a login: sudo loginctl enable-linger $USER", "")
    seen = set()
    for kind, job in unchecked:
        if id(job) not in seen:
            seen.add(id(job))
            add("🔒", kind, job, "not a problem: its root-only files weren't checked (looking needs sudo). They're kept "
                "where only root may open them (password, script) — that's what keeps them safe", "Check now (sudo)",
                "sudocheck")
    # (plans moved here from Backrest while Backrest itself still runs: both back up, both thin the same snapshots —
    # "keep the last 30" then covers half the time, and Backrest's repository rule thins this app's snapshots too)
    # (from here it can't be seen which plans Backrest still has: asked, and the answer kept for exactly these plans)
    said = set(state.get("br_moved_ok") or [])
    br_jobs = [j for j in state.get("backrest_jobs") or [] if j.get("timer_enabled", True) and br_plan_key(j) not in said]
    if br_jobs and backrest_running():
        add("ℹ️", "backrest", br_jobs[0],
            f"Backrest is still running on this computer. Does it still run the {len(br_jobs)} plan(s) you moved here? Then both back up, "
            "and both remove old snapshots: you'd keep about half the history you asked for.",
            "Look in Backrest: if those plans are gone or switched off there, all is well. Say so with Enter on this line, and it isn't "
            "asked again. If they still run there, switch them off there.", "brmoved")
    return out




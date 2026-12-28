"""Мобильная программа: вход по паролю с запоминанием и лёгкие копии кадров."""
import hashlib
import hmac
import os
import secrets
import time
import uuid
from pathlib import Path

COOKIE = "studio_session"
LIFETIME = 90 * 86400
WIDTH = 800


class Sessions:
    """Сессия — подписанный срок действия. Смена имени или пароля отключает все телефоны."""

    def __init__(self, root: Path, user: str, password: str):
        self.root, self.user, self.password = root, user, password

    def _key(self) -> bytes:
        f = self.root / ".mobile_secret"
        if not f.exists():
            tmp = f.with_name(f"{f.name}.{uuid.uuid4().hex}")
            tmp.write_text(secrets.token_hex(32), "utf-8")
            tmp.chmod(0o600)
            try:
                os.link(tmp, f)     # второй одновременный вход не заменит уже созданный ключ
            except FileExistsError:
                pass
            except OSError:         # на диске нет жёстких ссылок
                os.replace(tmp, f)
            tmp.unlink(missing_ok=True)
        return f"{f.read_text('utf-8')}\0{self.user}\0{self.password}".encode()

    def _sign(self, until: str) -> str:
        return hmac.new(self._key(), until.encode(), hashlib.sha256).hexdigest()

    def check(self, user: str, password: str) -> bool:
        a = hmac.compare_digest(user.encode(), self.user.encode())
        return hmac.compare_digest(password.encode(), self.password.encode()) and a

    def issue(self) -> str:
        until = str(int(time.time()) + LIFETIME)
        return f"{until}.{self._sign(until)}"

    def mark(self) -> str:
        """Метка нынешнего имени и пароля: по ней отключаются уведомления на старых телефонах."""
        return self._sign("push")

    def valid(self, token: str | None) -> bool:
        until, _, sign = (token or "").partition(".")
        if not (until.isascii() and until.isdigit() and sign.isascii()) or len(until) > 12 or int(until) < time.time():
            return False
        return hmac.compare_digest(sign, self._sign(until))


def preview(src: Path, folder: Path) -> Path:
    out = folder / f"{src.stem}.jpg"
    made = src.stat().st_mtime_ns
    if out.exists() and out.stat().st_mtime_ns == made:
        return out
    from PIL import Image
    folder.mkdir(exist_ok=True)
    tmp = folder / f"{uuid.uuid4().hex}.part"
    with Image.open(src) as im:
        im = im.convert("RGB")
        im.thumbnail((WIDTH, WIDTH))
        im.save(tmp, "JPEG", quality=80)
    os.utime(tmp, ns=(made, made))
    os.replace(tmp, out)
    return out

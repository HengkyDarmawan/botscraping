"""
mapping/teks.py — normalisasi teks untuk membaca template.

Teks asli di Excel tidak pernah diubah; fungsi di sini hanya menghasilkan
bentuk pembanding.
"""
import re

from scrapers.mp_api import username_dari_url

_SPASI = re.compile(r"\s+")
_RUPIAH_TEKS = re.compile(r"^\s*(?:rp\.?\s*)?(\d{1,3}(?:\.\d{3})+|\d+)\s*$", re.I)
_KAPASITAS = re.compile(r"(\d+(?:[.,]\d+)?)\s*(tb|gb)\b", re.I)


def kosong(v):
    """None, '' dan teks berisi spasi saja dianggap kosong."""
    return v is None or (isinstance(v, str) and not v.strip())


def norm_header(v):
    """'HARGA JUAL' / 'HARGAJUAL' / 'Harga  Jual ' → 'HARGAJUAL'."""
    return _SPASI.sub("", str(v or "")).upper()


def norm_nama(v):
    """Nama toko pembanding: 'Jaya PC' / 'JAYAPC' / 'JAYA  PC' → 'JAYAPC'."""
    return re.sub(r"[^0-9A-Z]", "", str(v or "").upper())


def rapikan(v):
    """Spasi ganda/akhir dirapikan, untuk pencarian. Teks asli tetap disimpan."""
    return _SPASI.sub(" ", str(v or "")).strip()


def kunci_produk(v):
    """
    Pembeda produk yang hanya mengabaikan spasi, huruf besar, dan penulisan
    kapasitas ("1 TB" = "1tb"). Perbedaan lain tetap dianggap barang berbeda.
    """
    t = rapikan(v).lower()
    t = _KAPASITAS.sub(lambda m: m.group(1).replace(",", ".") + m.group(2).lower(), t)
    return _SPASI.sub("", t)


def adalah_url(v):
    return isinstance(v, str) and v.strip().lower().startswith(("http://", "https://"))


def bersihkan_url(url):
    """Buang query string, #fragment, garis miring akhir, dan akhiran /product."""
    u = str(url or "").strip()
    if not u:
        return ""
    u = u.split("#")[0].split("?")[0].rstrip("/")
    if u.lower().endswith("/product"):
        u = u[: -len("/product")]
    return u.rstrip("/")


def platform_dari_url(url):
    u = str(url or "").lower()
    if "tokopedia.com" in u:
        return "tokopedia"
    if "shopee." in u:
        return "shopee"
    return ""


def username(platform, url):
    return username_dari_url(platform, bersihkan_url(url)).lower()


def angka_rupiah(v):
    """
    Nilai sel → (angka, jenis).
    jenis: 'angka' (sel angka), 'angka_teks' (angka tersimpan sebagai teks
    "1.488.026"), atau None bila bukan angka.
    """
    if isinstance(v, bool):
        return None, None
    if isinstance(v, (int, float)):
        return (int(v) if float(v).is_integer() else float(v)), "angka"
    if isinstance(v, str):
        m = _RUPIAH_TEKS.match(v)
        if m:
            return int(m.group(1).replace(".", "")), "angka_teks"
    return None, None


def teks_sel(v):
    """Nilai sel → teks untuk disimpan (angka bulat tanpa '.0')."""
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v)

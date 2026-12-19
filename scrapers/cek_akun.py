"""
scrapers/cek_akun.py — Cek apakah website & akun publik sebuah usaha masih aktif.

Dipakai validasi AI ruang komponen (scrapers/validasi_ai.py). Tiap pemeriksa
mengembalikan dict bukti dengan `status`:

  aktif          ada tanda kegiatan baru (posting ≤ 180 hari, website hidup)
  tidak_aktif    akun ada tapi diam (posting terakhir > 180 hari / 0 posting)
  ada            akun/halaman ada, tapi tanggal kegiatan tidak terbaca
  tidak_ada      halaman tidak ditemukan / website mati
  tidak_terbaca  diblokir (tembok login, captcha, timeout) — TIDAK DIKETAHUI

Aturan proyek: "tidak terbaca" ≠ "gagal". AI diberi tahu bahwa status itu
berarti tidak diketahui, bukan bukti usaha mati.

Instagram tanpa login masih menampilkan og:description ("31K Pengikut,
0 Mengikuti, 118 Postingan") dan tautan beberapa postingan. Tanggal posting
TIDAK perlu dibuka satu per satu: kode pendek postingan (shortcode) adalah
media-ID berbasis-64 yang 41 bit atasnya = milidetik sejak epoch Instagram
(1314220021721). Diverifikasi 2026-12-18 terhadap tanggal asli di og:description
halaman postingan — cocok sampai hitungan menit.

Tokopedia/Shopee memblokir browser otomatis tanpa login (Akamai/captcha,
diuji 2026-12-18) — dicoba sekali dengan timeout pendek, lalu pemutus sirkuit
melewatinya sebagai `tidak_terbaca` agar batch tidak tersendat.
"""
import asyncio
import random
import re
import sys
import urllib.parse
from datetime import datetime, timedelta, timezone

from scrapers import enrich
from scrapers.threads import angka_singkat

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")

HARI_AKTIF = 180          # posting dalam 6 bulan terakhir = aktif
TIMEOUT_HALAMAN = 25_000
# Gagal (tembok login/captcha/timeout) berturut-turut sebelum platform itu
# dilewati untuk sisa batch.
BATAS_GAGAL = {"instagram": 4, "facebook": 4, "tokopedia": 2, "shopee": 2}
# Jeda antar halaman per platform (detik) — IG paling cepat memblokir.
JEDA = {"instagram": (2.5, 5.0), "facebook": (2.0, 4.0),
        "tokopedia": (1.0, 2.0), "shopee": (1.0, 2.0)}

_ALFABET_IG = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"
_EPOCH_IG_MS = 1314220021721
_BUKAN_USER_IG = {"p", "reel", "reels", "explore", "stories", "tv", "accounts", "direct"}

_JS_META = """() => {
  const m = n => (document.querySelector(`meta[property="${n}"]`) || {}).content || '';
  return {judul: document.title || '', og_judul: m('og:title'), og_desk: m('og:description'),
          url: location.href, teks: (document.body ? document.body.innerText : '').slice(0, 1500)};
}"""
_JS_TAUTAN_IG = """() => [...new Set([...document.querySelectorAll(
  'a[href*="/p/"], a[href*="/reel/"]')].map(a => a.getAttribute('href')))].slice(0, 24)"""


# ─── Parsing (tanpa browser — bisa diuji langsung) ───────────────────────────

def tanggal_shortcode(kode):
    """Shortcode postingan IG ('DhE4FnpKw3N') → datetime UTC, atau None."""
    kode = str(kode or "")[:11]
    if len(kode) < 10 or any(c not in _ALFABET_IG for c in kode):
        return None
    n = 0
    for c in kode:
        n = n * 64 + _ALFABET_IG.index(c)
    ms = (n >> 23) + _EPOCH_IG_MS
    try:
        dt = datetime.fromtimestamp(ms / 1000, timezone.utc)
    except (OverflowError, OSError, ValueError):
        return None
    # Pengaman: hasil di luar rentang masuk akal = bukan shortcode media.
    if dt.year < 2011 or dt > datetime.now(timezone.utc) + timedelta(days=1):
        return None
    return dt


def username_ig(url):
    """'https://www.instagram.com/akun/?hl=id' → 'akun' (None bila bukan profil)."""
    t = str(url or "").strip()
    if not t:
        return None
    if not t.startswith("http"):
        t = "https://www.instagram.com/" + t.lstrip("@")
    try:
        bagian = [b for b in urllib.parse.urlparse(t).path.split("/") if b]
    except ValueError:
        return None
    if not bagian or bagian[0].lower() in _BUKAN_USER_IG:
        return None
    nama = bagian[0].lstrip("@")
    return nama if re.fullmatch(r"[A-Za-z0-9._]{1,30}", nama) else None


def _angka_sebelum(teks, kata):
    """Angka yang tepat mendahului salah satu `kata` ('31K Pengikut' → 31000)."""
    pola = r"([\d][\d.,]*\s*(?:k|m|rb|ribu|jt|juta)?)\s*(?:%s)\b" % "|".join(kata)
    m = re.search(pola, str(teks or ""), re.I)
    return angka_singkat(m.group(1)) if m else None


def baca_profil_ig(meta, tautan, sekarang=None):
    """og:description + tautan postingan halaman profil IG → dict bukti."""
    sekarang = sekarang or datetime.now(timezone.utc)
    desk = meta.get("og_desk") or ""
    teks = meta.get("teks") or ""
    url = meta.get("url") or ""
    rendah = (teks + " " + meta.get("judul", "")).lower()
    if "/accounts/login" in url or "/challenge" in url:
        return {"status": "tidak_terbaca", "catatan": "tembok login Instagram"}
    if any(k in rendah for k in ("halaman ini tidak tersedia", "page isn't available",
                                 "page not found", "halaman tidak ditemukan")):
        return {"status": "tidak_ada", "catatan": "profil tidak ditemukan / dihapus"}
    pengikut = _angka_sebelum(desk, ["pengikut", "followers"])
    posting = _angka_sebelum(desk, ["postingan", "posts"])
    if pengikut is None and posting is None:
        # Halaman terbuka tapi bukan profil yang bisa dibaca (dialog login penuh).
        return {"status": "tidak_terbaca", "catatan": "data profil tidak tampil"}
    tanggal = [d for d in (tanggal_shortcode(re.sub(r".*/(?:p|reel)/", "", h).strip("/"))
                           for h in tautan or []) if d]
    hasil = {"pengikut": pengikut, "posting": posting,
             "privat": "akun ini privat" in rendah or "account is private" in rendah}
    if tanggal:
        terakhir = max(tanggal)
        hasil["posting_terakhir"] = terakhir.strftime("%Y-%m-%d")
        hasil["hari_sejak_posting"] = (sekarang - terakhir).days
    if posting == 0:
        hasil["status"] = "tidak_aktif"
    elif "hari_sejak_posting" in hasil:
        hasil["status"] = ("aktif" if hasil["hari_sejak_posting"] <= HARI_AKTIF
                           else "tidak_aktif")
    else:
        hasil["status"] = "ada"
    return hasil


def baca_facebook(meta):
    desk = meta.get("og_desk") or ""
    teks = meta.get("teks") or ""
    url = meta.get("url") or ""
    rendah = (teks + " " + meta.get("judul", "")).lower()
    if "/login" in url or "checkpoint" in url:
        return {"status": "tidak_terbaca", "catatan": "tembok login Facebook"}
    if any(k in rendah for k in ("konten ini tidak tersedia", "content isn't available",
                                 "halaman tidak ditemukan", "page not found")):
        return {"status": "tidak_ada", "catatan": "halaman tidak tersedia"}
    pengikut = _angka_sebelum(desk + " " + teks, ["pengikut", "followers"])
    suka = _angka_sebelum(desk + " " + teks, ["suka", "likes", "orang menyukai"])
    if pengikut is None and suka is None and not meta.get("og_judul"):
        return {"status": "tidak_terbaca", "catatan": "data halaman tidak tampil"}
    # Kategori halaman ("Halaman · Toko Komputer") membantu AI menilai relevansi.
    kategori = ""
    m = re.search(r"Halaman\s*·\s*([^\n]{3,60})|Page\s*·\s*([^\n]{3,60})", teks)
    if m:
        kategori = (m.group(1) or m.group(2) or "").strip()
    return {"status": "ada", "pengikut": pengikut, "suka": suka,
            "nama": meta.get("og_judul") or "", "kategori": kategori}


def baca_marketplace(meta):
    teks = meta.get("teks") or ""
    rendah = (teks + " " + meta.get("judul", "")).lower()
    if any(k in rendah for k in ("captcha", "verifikasi bahwa anda", "akses ditolak",
                                 "access denied", "please verify", "masuk untuk")):
        return {"status": "tidak_terbaca", "catatan": "captcha / wajib login"}
    if any(k in rendah for k in ("toko tidak ditemukan", "halaman tidak ditemukan",
                                 "tidak dapat ditemukan", "page not found")):
        return {"status": "tidak_ada", "catatan": "toko tidak ditemukan"}
    if not teks.strip():
        return {"status": "tidak_terbaca", "catatan": "halaman kosong"}
    hasil = {"status": "ada", "nama": meta.get("og_judul") or meta.get("judul") or ""}
    m = re.search(r"(?:online|aktif)\s+([^\n]{2,30}?(?:lalu|ago))", teks, re.I)
    if m:
        hasil["terakhir_online"] = m.group(1).strip()
    if "toko tutup" in rendah or "sedang tutup" in rendah or "libur" in rendah:
        hasil["catatan"] = "toko sedang tutup/libur"
    return hasil


def _status_website(h):
    st = h.get("web_status")
    if st == "aktif":
        return "aktif"
    if st == "mati":
        return "tidak_ada"
    if st == "tidak_ada":
        return None
    return "tidak_terbaca"


# ─── Browser ─────────────────────────────────────────────────────────────────

class PemeriksaAkun:
    """
    Satu browser headless untuk satu batch validasi.

        async with PemeriksaAkun(cb) as pa:
            bukti_ig = await pa.instagram(url)

    Per platform ada kunci (satu halaman sekaligus + jeda acak) dan pemutus
    sirkuit: setelah BATAS_GAGAL kali tidak terbaca berturut-turut, sisa akun
    platform itu langsung `tidak_terbaca` tanpa membuka halaman.
    """

    def __init__(self, cb=None):
        self.cb = cb
        self._pw = self._browser = self._ctx = None
        self._kunci = {p: asyncio.Lock() for p in BATAS_GAGAL}
        self._gagal = {p: 0 for p in BATAS_GAGAL}
        self._putus = set()

    async def __aenter__(self):
        from playwright.async_api import async_playwright
        self._pw = await async_playwright().start()
        self._browser = await self._pw.chromium.launch(
            headless=True, args=["--disable-blink-features=AutomationControlled",
                                 "--disable-http2", "--lang=id-ID,id"])
        self._ctx = await self._browser.new_context(
            user_agent=UA, locale="id-ID", viewport={"width": 1280, "height": 900})

        async def blokir(route):
            if route.request.resource_type in ("image", "media", "font"):
                await route.abort()
            else:
                await route.continue_()
        await self._ctx.route("**/*", blokir)
        return self

    async def __aexit__(self, *exc):
        for tutup in (self._ctx, self._browser):
            try:
                if tutup:
                    await tutup.close()
            except Exception:
                pass
        try:
            if self._pw:
                await self._pw.stop()
        except Exception:
            pass

    def _lapor(self, pesan):
        if self.cb:
            self.cb(None, pesan, None)

    async def _buka(self, platform, url, js_tambahan=None, tunggu_ms=3000):
        """(meta, tambahan) atau (None, catatan) bila gagal dibuka."""
        page = await self._ctx.new_page()
        try:
            await page.goto(url, wait_until="domcontentloaded", timeout=TIMEOUT_HALAMAN)
            await page.wait_for_timeout(tunggu_ms)
            meta = await page.evaluate(_JS_META)
            tambahan = await page.evaluate(js_tambahan) if js_tambahan else None
            return meta, tambahan
        except Exception as e:
            return None, f"gagal dibuka ({type(e).__name__})"
        finally:
            try:
                await page.close()
            except Exception:
                pass

    async def _periksa(self, platform, url, pembaca, js_tambahan=None):
        if platform in self._putus:
            return {"status": "tidak_terbaca", "url": url,
                    "catatan": f"{platform} memblokir — dilewati untuk batch ini"}
        async with self._kunci[platform]:
            if platform in self._putus:
                return {"status": "tidak_terbaca", "url": url,
                        "catatan": f"{platform} memblokir — dilewati untuk batch ini"}
            meta, tambahan = await self._buka(platform, url, js_tambahan)
            if meta is None:
                hasil = {"status": "tidak_terbaca", "catatan": tambahan}
            else:
                hasil = pembaca(meta, tambahan) if js_tambahan else pembaca(meta)
            if hasil["status"] == "tidak_terbaca":
                self._gagal[platform] += 1
                if self._gagal[platform] >= BATAS_GAGAL[platform]:
                    self._putus.add(platform)
                    self._lapor(f"⚠ {platform} memblokir {self._gagal[platform]}x berturut-turut "
                                f"— sisa akun {platform} ditandai 'tidak terbaca'.")
            else:
                self._gagal[platform] = 0
            await asyncio.sleep(random.uniform(*JEDA[platform]))
        hasil["url"] = url
        return hasil

    async def instagram(self, url):
        user = username_ig(url)
        if not user:
            return {"status": "tidak_terbaca", "url": url, "catatan": "bukan URL profil"}
        return await self._periksa("instagram", f"https://www.instagram.com/{user}/",
                                   baca_profil_ig, _JS_TAUTAN_IG)

    async def facebook(self, url):
        return await self._periksa("facebook", url, baca_facebook)

    async def marketplace(self, platform, url):
        return await self._periksa(platform, url, baca_marketplace)

    @staticmethod
    async def website(url):
        """Website lewat enrich.periksa_website (requests, tanpa browser)."""
        if enrich.url_sosmed(url) or enrich.url_pinjaman(url):
            return None
        h = await asyncio.to_thread(enrich.periksa_website, url)
        status = _status_website(h)
        if status is None:
            return None
        teks = re.sub(r"\s+", " ", str(h.get("_web_teks") or "")).strip()
        return {"status": status, "url": url, "web_status": h.get("web_status"),
                "tahun_update": h.get("web_tahun_update"),
                "platform": h.get("web_platform") or "", "ada_toko": h.get("web_ada_toko"),
                "teks": teks[:2500]}


def _loop_windows():
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())

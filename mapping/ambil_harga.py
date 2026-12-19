"""
mapping/ambil_harga.py — mengambil listing & harga dari toko (Tokopedia).

Memakai ulang scraper Price Comparison TANPA menulis ke tabel mp_*:
  • browser      : scrapers.pricing._browser_session (Camoufox; Tokopedia tanpa login)
  • shop_id      : mp_api.resolve_shop
  • cari di toko : mp_api.produk_toko (GraphQL ShopProducts) → cadangan DOM
                   mp_api._panen_halaman di halaman pencarian toko
  • etalase      : mp_api.tokopedia_etalase + _panen_halaman (BUKAN mp_cari.cari_di_toko,
                   yang menyimpan hasilnya ke mp_products milik Price Comparison)
  • varian       : pola cache Apollo mp_varian._dari_html / _dari_pdp_json

DEFINISI HARGA (spesifikasi <definisi_harga>) — dibuktikan 19 Des 2026:
  • Harga hasil ShopProducts = harga SEBELUM kupon. Delapan listing Optimus
    DBKLIK sama persis dengan "Harga di Excel tim" di BUKTI CEK HARGA; Abditama
    S27FG502 6.458.900 = harga tim (tampil 6.433.900 + kupon 25.000).
  • Harga di halaman produk (price.value, juga harga per varian) SUDAH dipotong
    kupon: 850X 1TB tampil 4.990.000, slashPriceFmt 5.015.000, discPercentage "".
  • slashPriceFmt dengan discPercentage KOSONG = harga sebelum kupon;
    discPercentage TERISI = harga coret diskon produk (bukan pembanding).
  Maka: harga_dasar = harga ShopProducts; halaman produk dipakai untuk harga
  tampil, nilai kupon, stok, flash sale, dan varian. Bila harga sebelum kupon
  tidak bisa dipastikan → REVIEW (nilai kupon tidak pernah di-hardcode).
"""
import asyncio
import contextlib
import json
import re

from scrapers import mp_api, mp_session as S, mp_endpoints as EP, mp_varian
from scrapers import mp_common as C

from . import teks as T


class Diblokir(Exception):
    """Toko menampilkan verifikasi/blokir → hentikan toko ini untuk sesi ini."""


@contextlib.asynccontextmanager
async def sesi_browser(cb, headless=True):
    """Browser yang sama dengan Price Comparison (Camoufox → cadangan Playwright)."""
    from scrapers import pricing
    async with pricing._browser_session(headless, None, cb, "camoufox") as page:
        yield page


# ─── Toko & pencarian ─────────────────────────────────────────────────────────

class Toko:
    def __init__(self, master):
        self.master = master
        self.id = master["id"]
        self.nama = master["nama"]
        self.platform = master["platform"]
        self.url = master["url"]
        self.username = master.get("username") or T.username(self.platform, self.url)
        self.shop_id = ""

    def store(self):
        return {"platform": self.platform, "url": self.url, "username": self.username,
                "nama": self.nama, "shop_id": self.shop_id}


async def _buka(page, url, pacer=None):
    if pacer:
        alasan = pacer.harus_berhenti()
        if alasan:
            raise Diblokir(alasan)
        await pacer.tunggu()
    try:
        await page.goto(url, wait_until="domcontentloaded", timeout=60_000)
    except Exception as e:
        if pacer:
            pacer.gagal(type(e).__name__)
        raise RuntimeError(f"gagal membuka {url}: {type(e).__name__}") from e
    await S.jeda(1.5, 2.5)
    kena, alasan = await S.kena_challenge(page)
    if kena:
        if pacer:
            pacer.gagal(alasan)
        raise Diblokir(f"verifikasi/blokir: {alasan}")
    if pacer:
        pacer.sukses()


async def siapkan_toko(page, toko, pacer=None, cb=None):
    """Buka halaman toko & baca shop_id. Diblokir → exception."""
    if toko.platform != "tokopedia":
        raise RuntimeError(f"platform {toko.platform} belum didukung (Shopee menyusul di Fase 7)")
    await _buka(page, EP.url("tokopedia", "shop_product_page", username=toko.username), pacer)
    info, galat = await mp_api.resolve_shop(page, "tokopedia", toko.username, cb)
    if info:
        toko.shop_id = info.get("shop_id") or ""
    return galat


def _dari_api(r, sumber):
    return {"listing_id": str(r.get("item_id") or ""), "judul": r.get("nama_produk") or "",
            "url": (r.get("url") or "").split("?")[0], "harga_cari": int(r.get("harga") or 0),
            "harga_coret_cari": int(r.get("harga_coret") or 0), "sumber": sumber}


def _id_dari_url(url):
    """ID listing DOM: angka panjang di akhir slug Tokopedia, selain itu URL bersih."""
    u = (url or "").split("?")[0].rstrip("/")
    m = re.search(r"-(\d{12,})$", u)
    return m.group(1) if m else u


async def cari(page, toko, kata, pacer=None, cb=None):
    """
    Cari `kata` di dalam toko. Return (listing[], sumber, galat).
    Galat kosong + listing kosong = pencarian BERHASIL tapi tidak ada hasil
    ("Toko ini belum memiliki produk" = kata kunci tidak cocok, bukan toko kosong).
    """
    if toko.shop_id:
        if pacer:
            if pacer.harus_berhenti():
                raise Diblokir(pacer.harus_berhenti())
            await pacer.tunggu()
        rows, galat = await mp_api.produk_toko(page, "tokopedia", toko.shop_id, keyword=kata,
                                               maks=80, pacer=None)
        if not galat:
            if pacer:
                pacer.sukses()
            return [_dari_api(r, "api") for r in rows], "api", ""
        if cb:
            cb(None, f"  ↳ API pencarian gagal ({galat}) — pakai halaman pencarian toko", 0)
    url = EP.url("tokopedia", "shop_search", username=toko.username,
                 keyword=re.sub(r"\s+", "+", kata.strip()))
    await _buka(page, url, pacer)
    rows, galat = await mp_api._panen_halaman(page, "tokopedia", toko.store(), 80, cb,
                                              maks_halaman=3)
    if galat and not rows:
        teks = ""
        with contextlib.suppress(Exception):
            teks = await page.evaluate("document.body ? document.body.innerText.slice(0, 4000) : ''")
        if "belum memiliki produk" in teks.lower() or "tidak ditemukan" in teks.lower():
            return [], "dom", ""
        return [], "dom", galat
    return [dict(_dari_api(r, "dom"), listing_id=_id_dari_url(r.get("url"))) for r in rows], "dom", ""


async def cari_etalase(page, toko, kata_etalase, pacer=None, cb=None):
    """
    Etalase merek di toko (tangga terakhir). Return (listing[], nama_etalase, galat).
    Harga kartu DOM bisa sudah dipotong kupon → harga diambil ulang dari
    halaman produk (lihat tentukan_harga).
    """
    daftar, galat = await mp_api.tokopedia_etalase(page, toko.username, cb)
    if not daftar:
        return [], "", galat or "tidak ada etalase"
    kunci = [T.norm_nama(k) for k in kata_etalase if T.norm_nama(k)]
    pilih = [e for e in daftar if any(k in T.norm_nama(e["nama"]) for k in kunci)]
    if not pilih:
        return [], "", f"tidak ada etalase bernama {'/'.join(kata_etalase)}"
    e = pilih[0]
    url = e["url"] + ("&" if "?" in e["url"] else "?") + "perpage=80"
    await _buka(page, url, pacer)
    rows, galat = await mp_api._panen_halaman(page, "tokopedia", toko.store(), 200, cb,
                                              maks_halaman=5)
    return [dict(_dari_api(r, "etalase"), listing_id=_id_dari_url(r.get("url"))) for r in rows], \
        e["nama"], ("" if rows else galat)


# ─── Halaman detail ───────────────────────────────────────────────────────────

_P_HARGA = re.compile(r'components\.(\d+)\.data\.0\.price":(\{[^{}]*\})')
_P_STOK = re.compile(r'components\.(\d+)\.data\.0\.stock":(\{[^{}]*\})')
_P_KAMPANYE = re.compile(r'components\.(\d+)\.data\.0\.campaign":(\{[^{}]*\})')
_P_NAMA = re.compile(r'components\.(\d+)\.data\.0":\{"name":"((?:[^"\\]|\\.)*)"')


def _json_aman(s):
    try:
        return json.loads(s)
    except (TypeError, ValueError):
        return {}


def _urai_html(html, url):
    harga = _P_HARGA.search(html or "")
    if not harga:
        return None
    p = _json_aman(harga.group(2))
    stok = _P_STOK.search(html)
    kamp = _P_KAMPANYE.search(html)
    nama = _P_NAMA.search(html)
    judul = ""
    if nama:
        with contextlib.suppress(Exception):
            judul = json.loads(f'"{nama.group(2)}"')
    return _bentuk(p, _json_aman(stok.group(2)) if stok else {},
                   _json_aman(kamp.group(2)) if kamp else {}, judul,
                   mp_varian._dari_html(html, {"product_key": "x", "nama_produk": judul,
                                               "url": url, "sumber": "pdp"}))


def _urai_gql(data, url):
    root = data[0] if isinstance(data, list) and data else data
    try:
        komponen = next(iter((root.get("data") or {}).values())).get("components") or []
    except Exception:
        return None
    for k in komponen:
        d = ((k.get("data") or [{}])[0]) or {}
        if isinstance(d.get("price"), dict):
            anak = mp_varian._dari_pdp_json(data, {"product_key": "x", "nama_produk": d.get("name"),
                                                    "url": url, "sumber": "pdp"})
            return _bentuk(d["price"], d.get("stock") or {}, d.get("campaign") or {},
                           d.get("name") or "", anak)
    return None


def _bentuk(price, stock, kampanye, judul, anak):
    try:
        stok = int(str((stock or {}).get("value") or "0").replace(".", ""))
    except ValueError:
        stok = 0
    varian = [{"varian_id": a["item_id"], "nama": a.get("varian_toko") or "",
               "harga": int(a.get("harga") or 0), "harga_slash": int(a.get("harga_coret") or 0),
               "stok": int(a.get("stok") or 0), "url": a.get("url") or ""} for a in anak or []]
    nama_kamp = str(kampanye.get("campaignTypeName") or "")
    return {
        "judul": judul,
        "harga_tampil": int(price.get("value") or 0),
        "harga_slash": C.parse_harga(price.get("slashPriceFmt") or ""),
        "diskon_persen": str(price.get("discPercentage") or "").strip(),
        "kampanye": {"aktif": bool(kampanye.get("isActive")), "nama": nama_kamp,
                     "asli": int(kampanye.get("originalPrice") or 0),
                     "harga": int(kampanye.get("discountedPrice") or 0)},
        "flash_sale": bool(kampanye.get("isActive")) and "flash" in nama_kamp.lower(),
        "stok": stok,
        "varian": varian if len(varian) >= 2 else [],
    }


async def detail(page, url, pacer=None):
    """Buka halaman produk sekali. Return dict detail (lihat _bentuk). Diblokir → exception."""
    tangkap = []

    def dengar(resp):
        if "gql.tokopedia.com" in resp.url and "PDPMainInfo" in resp.url:
            tangkap.append(resp)

    page.on("response", dengar)
    try:
        await _buka(page, url, pacer)
        hasil = None
        with contextlib.suppress(Exception):
            hasil = _urai_html(await page.content(), url)
        if hasil is None:
            for _ in range(12):
                if tangkap:
                    break
                await asyncio.sleep(0.5)
            for resp in tangkap:
                with contextlib.suppress(Exception):
                    hasil = _urai_gql(await resp.json(), url)
                if hasil:
                    break
    finally:
        with contextlib.suppress(Exception):
            page.remove_listener("response", dengar)
    if hasil is None:
        raise RuntimeError("data harga di halaman produk tidak terbaca")
    hasil["url"] = url
    return hasil


# ─── Harga dasar ──────────────────────────────────────────────────────────────

def tentukan_harga(kand, det, varian=None):
    """
    Harga satu kandidat. Return dict {harga_dasar, harga_tampil, harga_coret,
    nilai_kupon, stok, flash_sale, sumber_harga, ragu}. `ragu` terisi = harga
    sebelum kupon tidak bisa dipastikan → REVIEW.
    """
    cari_ = kand.get("harga_cari") or 0
    api = kand.get("sumber") == "api" and cari_ > 0
    hasil = {"harga_dasar": None, "harga_tampil": None, "harga_coret": None, "nilai_kupon": 0,
             "stok": det.get("stok") or 0, "flash_sale": det.get("flash_sale"),
             "sumber_harga": "", "ragu": ""}
    diskon = bool(det.get("diskon_persen"))
    slash = det.get("harga_slash") or 0
    if diskon:
        hasil["harga_coret"] = slash or None
    elif kand.get("harga_coret_cari"):
        hasil["harga_coret"] = kand["harga_coret_cari"]

    if varian is None:
        tampil = det.get("harga_tampil") or 0
        hasil["harga_tampil"] = tampil or None
        if api:
            hasil["harga_dasar"] = cari_
            hasil["sumber_harga"] = "pencarian toko (sebelum kupon)"
            if tampil and tampil < cari_:
                hasil["nilai_kupon"] = cari_ - tampil
            elif tampil and tampil > cari_:
                hasil["ragu"] = (f"harga halaman Rp{tampil:,} > harga pencarian Rp{cari_:,}"
                                 .replace(",", "."))
            return hasil
        # Tanpa harga API (listing dari DOM/etalase): baca dari halaman produk.
        if not tampil:
            hasil["ragu"] = "harga di halaman produk kosong"
        elif not slash:
            hasil.update(harga_dasar=tampil, sumber_harga="halaman produk (tanpa kupon/diskon)")
        elif not diskon:
            hasil.update(harga_dasar=slash, nilai_kupon=slash - tampil,
                         sumber_harga="halaman produk (harga sebelum kupon)")
        else:
            hasil["ragu"] = "diskon produk + kemungkinan kupon; harga sebelum kupon tidak terbaca"
        return hasil

    # Listing bervarian: harga per varian di halaman produk SUDAH dipotong kupon.
    hasil["stok"] = varian.get("stok") or 0
    hasil["harga_tampil"] = varian.get("harga") or None
    tampil_induk = det.get("harga_tampil") or 0
    kupon = (cari_ - tampil_induk) if (api and tampil_induk and cari_ > tampil_induk) else 0
    if api and tampil_induk and cari_ == tampil_induk:
        hasil.update(harga_dasar=varian.get("harga") or None,
                     sumber_harga="varian halaman produk (listing tanpa kupon)")
    elif kupon:
        # Harga varian sudah dipotong kupon. Bila harga coret varian − harga varian = kupon
        # listing (kupon toko berlaku sama), harga coret itulah harga sebelum kupon.
        # Selisih lain berarti ada diskon toko juga → tidak pasti, REVIEW.
        h_var = varian.get("harga") or 0
        s_var = varian.get("harga_slash") or 0
        hasil["nilai_kupon"] = kupon
        if h_var and s_var and abs((s_var - h_var) - kupon) <= 1:
            hasil.update(harga_dasar=s_var,
                         sumber_harga="varian: harga coret = sebelum kupon (selisih = kupon toko)")
        elif h_var and s_var:
            hasil["ragu"] = (f"listing bervarian berkupon: selisih coret varian Rp{s_var - h_var:,} ≠ "
                             f"kupon Rp{kupon:,} (ada diskon toko); harga sebelum kupon tidak pasti"
                             .replace(",", "."))
        else:
            hasil["ragu"] = (f"listing bervarian dengan kupon Rp{kupon:,}".replace(",", ".") +
                             "; harga coret varian tidak ada; harga sebelum kupon tidak bisa dipastikan")
    elif not (varian.get("harga_slash") or 0):
        hasil.update(harga_dasar=varian.get("harga") or None,
                     sumber_harga="varian halaman produk (tanpa kupon/diskon)")
    else:
        hasil["ragu"] = "harga varian bercoret; harga sebelum kupon tidak bisa dipastikan"
    if not hasil["harga_dasar"] and not hasil["ragu"]:
        hasil["ragu"] = "harga varian kosong"
    return hasil

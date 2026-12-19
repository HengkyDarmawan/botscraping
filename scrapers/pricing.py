"""
scrapers/pricing.py — Price comparison scraper Shopee & Tokopedia
=================================================================
Dua mode:
  • "produk" : cari berdasarkan keyword di hasil pencarian marketplace
  • "toko"   : ambil produk dari satu/lebih toko (database data/stores.json)

Engine anti-deteksi: Camoufox (Firefox binary-patched, humanize) dengan
fallback otomatis ke Playwright + stealth bila Camoufox tidak tersedia.
Mendukung proxy residential opsional & toggle headless.

Catatan jujur: Tokopedia (Cloudflare) relatif lolos dengan Camoufox.
Shopee memakai DataDome — tanpa residential proxy sering kena captcha/blok.
Fallback paling stabil tetap Gemini AI (mode produk).
"""
import asyncio
import contextlib
import json
import re
import sys
import random
import urllib.parse
from datetime import datetime
from pathlib import Path

import pandas as pd
from playwright.async_api import async_playwright
from playwright_stealth import Stealth

import config
import db
from . import mp_api
from . import mp_common
from . import mp_harga
from . import mp_lexicon
from . import mp_match
from . import mp_session
from . import mp_varian

OUTPUT_DIR = Path("output")
DATA_DIR = Path("data")
STORES_FILE = DATA_DIR / "stores.json"

_STEALTH = Stealth()

DESKTOP_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/125.0.0.0 Safari/537.36"
)

# Penanda halaman challenge / blokir (Cloudflare, DataDome, captcha)
_CHALLENGE_MARKERS = [
    "just a moment", "checking your browser", "enable javascript",
    "verify you are human", "verifying you are human", "captcha",
    "akses ditolak", "access denied", "unusual traffic",
    "please wait while we", "ddos protection", "are you a robot",
]


# ─── Util umum ────────────────────────────────────────────────────────────────

async def _random_delay(mn=1.5, mx=3.0):
    await asyncio.sleep(random.uniform(mn, mx))


# Parsing rupiah tinggal di scrapers/mp_common.py supaya modul marketplace lain
# memakai aturan yang sama persis. Alias di bawah menjaga pemanggil lama tetap jalan.
_parse_price = mp_common.parse_harga
_format_price = mp_common.format_harga


# ─── Database toko ────────────────────────────────────────────────────────────

def _baca_stores_json() -> list:
    try:
        return json.loads(STORES_FILE.read_text(encoding="utf-8"))
    except Exception:
        return []


# Toko sendiri milik user. Dipakai sekali saat migrasi supaya `is_own` tidak
# perlu dicentang manual untuk toko yang sudah lama ada di stores.json.
_TOKO_SENDIRI = {"jayapc", "jaya_pc"}

_sudah_migrasi = False


def _migrasi_stores():
    """Pindahkan data/stores.json ke tabel mp_stores, sekali saja.

    stores.json dipertahankan sebagai cadangan yang bisa dibaca manusia, tapi
    sejak sekarang mp_stores yang jadi sumber kebenaran — statistik harga perlu
    JOIN ke produk, dan itu tidak bisa dilakukan terhadap file JSON.
    """
    global _sudah_migrasi
    if _sudah_migrasi:
        return
    _sudah_migrasi = True
    try:
        if db.mp_stores(hanya_aktif=False):
            return
        for s in _baca_stores_json():
            if not s.get("id"):
                continue
            s = dict(s)
            s["is_own"] = int((s.get("username") or "").lower() in _TOKO_SENDIRI)
            db.mp_store_upsert(s)
    except Exception:
        # Migrasi gagal tidak boleh menjatuhkan halaman /pricing.
        pass


_sudah_rapikan = False


def _rapikan_dobel_sekali():
    """Gabungkan produk yang tersimpan dobel (sekali per proses).

    Sebelum 3 November, produk yang dipanen lewat DOM lalu lewat API tersimpan
    dua kali dengan kunci berbeda, dan Cek Harga menampilkannya dua kali.
    """
    global _sudah_rapikan
    if _sudah_rapikan:
        return
    _sudah_rapikan = True
    try:
        hasil = db.mp_rapikan_dobel()
        if hasil.get("dihapus"):
            print(f"[pricing] {hasil['dihapus']} produk dobel digabung "
                  f"({hasil['grup']} grup)", flush=True)
    except Exception as e:
        print(f"[pricing] gagal merapikan produk dobel: {type(e).__name__}: {e}",
              flush=True)


def load_stores() -> list:
    """Daftar toko dari mp_stores (migrasi otomatis dari stores.json)."""
    _migrasi_stores()
    _rapikan_dobel_sekali()
    try:
        return db.mp_stores(hanya_aktif=False)
    except Exception:
        return _baca_stores_json()


def save_stores(stores: list):
    """Tulis daftar toko ke mp_stores + salinan stores.json."""
    for s in stores:
        try:
            db.mp_store_upsert(s)
        except Exception:
            pass
    DATA_DIR.mkdir(exist_ok=True)
    ringkas = [{k: s.get(k) for k in
                ("id", "platform", "nama", "url", "username", "shop_id", "is_own")}
               for s in stores]
    STORES_FILE.write_text(json.dumps(ringkas, indent=2, ensure_ascii=False),
                           encoding="utf-8")


def _slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", str(text).lower()).strip("-") or "toko"


def _username_from_url(platform: str, url: str) -> str:
    """Ambil username toko dari URL marketplace."""
    try:
        path = urllib.parse.urlparse(url).path.strip("/")
    except Exception:
        return ""
    if not path:
        return ""
    return path.split("/")[0]


def add_store(platform: str, nama: str, url: str, is_own=False) -> dict:
    """Tambah toko ke database. Mengembalikan entri yang ditambahkan."""
    platform = (platform or "").strip().lower()
    nama = (nama or "").strip()
    url = (url or "").strip()
    if platform not in ("tokopedia", "shopee"):
        raise ValueError("Platform harus 'tokopedia' atau 'shopee'")
    if not url.startswith("http"):
        # Anggap user hanya mengetik username/nama toko
        username = _slugify(url) if url else _slugify(nama)
        base = "https://www.tokopedia.com" if platform == "tokopedia" else "https://shopee.co.id"
        url = f"{base}/{username}"
    username = _username_from_url(platform, url)
    if not nama:
        nama = username
    stores = load_stores()
    # Toko yang sama dua kali = suaranya dihitung ganda di median pasar
    # ('toko-expert-komputer' sempat terdaftar sebagai 558 dan 581).
    kembar = next((s for s in stores if s.get("platform") == platform
                   and (s.get("username") or "").lower() == username.lower()), None)
    if kembar:
        raise ValueError(f"Toko sudah terdaftar sebagai '{kembar.get('nama') or username}'")
    new_id = f"{platform[:3]}-{_slugify(nama)}-{random.randint(100, 999)}"
    entry = {"id": new_id, "platform": platform, "nama": nama, "url": url,
             "username": username, "is_own": int(bool(is_own))}
    stores.append(entry)
    save_stores(stores)
    return entry


def set_store_own(store_id: str, is_own) -> bool:
    """Tandai toko sebagai milik sendiri / kompetitor.

    Penandaan ini yang menentukan baris mana dikeluarkan dari statistik pasar,
    jadi ia harus bisa diubah kapan saja — bukan hanya saat toko dibuat.
    """
    stores = load_stores()
    if not any(s.get("id") == store_id for s in stores):
        return False
    db.mp_store_set_own(store_id, is_own)
    save_stores(load_stores())
    return True


def update_store(store_id: str, platform=None, nama=None, url=None, is_own=None) -> dict:
    """Ubah data toko yang sudah ada. Return entri setelah diubah.

    Ganti URL/username = toko lain secara efektif, jadi shop_id, galat terakhir,
    dan cache etalase toko lama dibuang supaya di-resolve ulang saat panen
    berikutnya. Produk & riwayat harga yang sudah tersimpan dipertahankan.
    """
    stores = load_stores()
    lama = next((s for s in stores if s.get("id") == store_id), None)
    if not lama:
        raise ValueError("Toko tidak ditemukan")

    platform = (platform or lama.get("platform") or "").strip().lower()
    if platform not in ("tokopedia", "shopee"):
        raise ValueError("Platform harus 'tokopedia' atau 'shopee'")
    url = (url if url is not None else lama.get("url") or "").strip()
    if not url:
        raise ValueError("URL / username wajib diisi")
    if not url.startswith("http"):
        base = "https://www.tokopedia.com" if platform == "tokopedia" else "https://shopee.co.id"
        url = f"{base}/{_slugify(url)}"
    username = _username_from_url(platform, url)
    nama = (nama if nama is not None else lama.get("nama") or "").strip() or username

    ganti_toko = (platform != lama.get("platform")
                  or username != (lama.get("username") or ""))
    entry = {"id": store_id, "platform": platform, "nama": nama, "url": url,
             "username": username}
    db.mp_store_upsert(entry)
    if ganti_toko:
        db.mp_store_reset_resolve(store_id)
    if is_own is not None and int(bool(is_own)) != int(bool(lama.get("is_own"))):
        db.mp_store_set_own(store_id, is_own)
    save_stores(load_stores())
    return next(s for s in load_stores() if s.get("id") == store_id)


def delete_store(store_id: str) -> bool:
    stores = load_stores()
    if not any(s.get("id") == store_id for s in stores):
        return False
    # Produk & riwayat toko ini ikut dihapus; membiarkannya menggantung berarti
    # statistik pasar terus memakai harga dari toko yang sudah tidak dipantau.
    db.mp_hapus("store", store_id)
    save_stores([s for s in load_stores() if s.get("id") != store_id])
    return True


# ─── Selector berlapis per platform ───────────────────────────────────────────

_SEL = {
    "tokopedia": {
        "card": [
            '[data-testid="master-product-card"]',
            '[data-testid="divProductWrapper"]',
            'div[class*="prd_container-card"]',
            'a[href*="/product"][data-testid]',
            'div.css-5wh65g',
        ],
        "nama": [
            '[data-testid="spnSRPProdName"]',
            '[class*="prd_link-product-name"]',
            'span.css-20kt3o',
        ],
        "harga": [
            '[data-testid="spnSRPProdPrice"]',
            '[data-testid="linkProductPrice"]',
            '[class*="prd_link-product-price"]',
            'span.css-o5uqvq',
        ],
        "toko": [
            '[data-testid="spnSRPProdTabShopName"]',
            '[class*="prd_link-product-shop-name"]',
            'span.css-1rn0irl',
        ],
        "rating": [
            '[data-testid="spnSRPProdRating"]',
            '[class*="prd_rating-average-text"]',
            'span.css-t70v7i',
        ],
        "terjual": [
            '[data-testid="lblItemSoldCountReview"]',
            '[class*="prd_label-integrity"]',
        ],
    },
    "shopee": {
        "card": [
            '.shopee-search-item-result__item',
            '[data-sqe="item"]',
            'li.col-xs-2-4',
            '.col-xs-2-4',
            '.shop-search-result-view__item',
        ],
        "nama": [
            'div[data-sqe="name"]',
            '.line-clamp-2',
            '._10Wbs-',
        ],
        "harga": [
            'span[class*="font-medium"]',
            '._1xk7ak',
            '.shopee-product-rating__price',
        ],
        "toko": [],
        "rating": [
            '.shopee-rating-stars',
            '._1Wr91I',
        ],
        "terjual": [
            '._18SLan',
            'div[class*="text-shopee-black"]',
        ],
    },
}


async def _first_text(item, selectors) -> str:
    for sel in selectors:
        try:
            el = await item.query_selector(sel)
            if el:
                txt = (await el.inner_text()).strip()
                if txt:
                    return txt
        except Exception:
            continue
    return ""


# ─── Browser session (Camoufox → fallback Playwright) ─────────────────────────

def _cdp_url():
    try:
        import config
        return getattr(config, "CHROME_CDP_URL", "http://localhost:9222")
    except Exception:
        return "http://localhost:9222"


@contextlib.asynccontextmanager
async def _connect_my_chrome(cb):
    """Yield `page` dari Chrome user yang sudah login (via CDP). Tidak menutup browser user."""
    cdp = _cdp_url()
    cb(None, f"🔗 Engine: Chrome Anda (sesi login) — menyambung {cdp}...", 0)
    async with async_playwright() as p:
        try:
            browser = await p.chromium.connect_over_cdp(cdp)
        except Exception as e:
            cb(None, f"❌ Tidak bisa menyambung ke Chrome ({type(e).__name__}). "
                     f"Klik 'Buka Chrome Scraping' lalu login dulu, baru jalankan lagi.", 0)
            raise RuntimeError("Chrome CDP tidak terhubung") from e
        context = browser.contexts[0] if browser.contexts else await browser.new_context(
            locale="id-ID", timezone_id="Asia/Jakarta")
        page = await context.new_page()
        cb(None, "✓ Terhubung ke Chrome Anda (sesi login dipakai)", 0)
        try:
            yield page
        finally:
            with contextlib.suppress(Exception):
                await page.close()  # tutup hanya tab kita; biarkan browser user tetap terbuka


@contextlib.asynccontextmanager
async def _browser_session(headless: bool, proxy, cb, engine="camoufox"):
    """Yield satu `page` siap pakai.

    engine='my_chrome' → sambung ke Chrome user (login). Selain itu: Camoufox → fallback Playwright.
    """
    if engine == "my_chrome":
        async with _connect_my_chrome(cb) as page:
            yield page
        return

    AsyncCamoufox = None
    try:
        from camoufox.async_api import AsyncCamoufox as _AC
        AsyncCamoufox = _AC
    except ImportError:
        cb(None, "⚠ Camoufox tidak terpasang — fallback Playwright + stealth", 0)

    if AsyncCamoufox is not None:
        kwargs = {"headless": headless, "humanize": True, "locale": "id-ID"}
        if proxy:
            kwargs["proxy"] = proxy
            kwargs["geoip"] = True
        mgr = None
        try:
            mgr = AsyncCamoufox(**kwargs)
            browser = await mgr.__aenter__()
            page = await browser.new_page()
        except Exception as e:
            cb(None, f"⚠ Camoufox gagal start ({type(e).__name__}: {e}); fallback Playwright. "
                     f"Jalankan: python -m camoufox fetch", 0)
            if mgr is not None:
                with contextlib.suppress(Exception):
                    await mgr.__aexit__(None, None, None)
        else:
            cb(None, "🦊 Engine: Camoufox (anti-deteksi aktif)", 0)
            try:
                yield page
            finally:
                with contextlib.suppress(Exception):
                    await mgr.__aexit__(None, None, None)
            return

    # ── Fallback: Playwright + stealth ──
    launch_kwargs = {
        "headless": headless,
        "args": [
            "--no-sandbox",
            "--disable-dev-shm-usage",
            "--disable-blink-features=AutomationControlled",
            "--disable-http2",
        ],
    }
    if proxy:
        launch_kwargs["proxy"] = proxy
    async with async_playwright() as p:
        browser = await p.chromium.launch(**launch_kwargs)
        context = await browser.new_context(
            locale="id-ID",
            timezone_id="Asia/Jakarta",
            viewport={"width": 1366, "height": 768},
            user_agent=DESKTOP_UA,
        )
        page = await context.new_page()
        await _STEALTH.apply_stealth_async(page)
        cb(None, "🎭 Engine: Playwright + stealth", 0)
        try:
            yield page
        finally:
            with contextlib.suppress(Exception):
                await browser.close()


async def _pass_challenge(page, cb, label="", max_wait=24, manual=False) -> bool:
    """True bila halaman lolos challenge/blokir. Tunggu bertahap bila perlu.

    manual=True (engine Chrome login): tunggu lebih lama & minta user selesaikan
    captcha 'tekan & tahan' (DataDome/Cloudflare) secara manual di jendela Chrome.
    """
    if manual:
        max_wait = max(max_wait, 90)
    rounds = max(max_wait // 4, 1)
    warned = False
    for attempt in range(rounds):
        try:
            txt = await page.evaluate("document.body ? document.body.innerText.slice(0, 3000) : ''")
            title = await page.title()
        except Exception:
            txt, title = "", ""
        blob = f"{title}\n{txt}".lower()
        if not any(m in blob for m in _CHALLENGE_MARKERS):
            if warned:
                cb(None, f"✓ {label}: verifikasi lolos, melanjutkan...", 0)
            return True
        if manual:
            if not warned:
                cb(None, f"🖐 {label}: ada VERIFIKASI/captcha — selesaikan manual di jendela Chrome "
                         f"(tekan & tahan tombol). Scraper menunggu hingga {max_wait} detik...", 0)
                warned = True
            else:
                cb(None, f"⏳ {label}: menunggu verifikasi diselesaikan ({(attempt + 1) * 4}/{max_wait} dtk)...", 0)
        else:
            cb(None, f"⚠ {label}: terdeteksi proteksi bot — menunggu ({attempt + 1}/{rounds})...", 0)
        await asyncio.sleep(4)
    if manual:
        cb(None, f"❌ {label}: verifikasi belum selesai. Coba ulang & selesaikan captcha lebih cepat, "
                 f"atau pakai residential proxy.", 0)
    else:
        cb(None, f"❌ {label}: masih terblokir proteksi bot. Saran: pakai engine 'Chrome saya' (login) "
                 f"+ selesaikan captcha manual, aktifkan residential proxy, atau fallback Gemini AI.", 0)
    return False


async def _human_scroll(page, times=5):
    for _ in range(times):
        try:
            await page.mouse.wheel(0, random.randint(500, 1100))
        except Exception:
            await page.evaluate("window.scrollBy(0, 800)")
        await _random_delay(1.0, 2.2)


# ─── Ekstraksi produk dari halaman (search atau toko) ─────────────────────────

def _keyword_match(nama: str, keyword_filter: str) -> bool:
    """True bila nama produk memuat minimal satu token keyword (case-insensitive)."""
    if not keyword_filter:
        return True
    name_low = (nama or "").lower()
    tokens = [t for t in re.split(r"\s+", keyword_filter.lower()) if len(t) >= 2]
    if not tokens:
        return True
    return any(t in name_low for t in tokens)


async def _extract_products(page, platform, max_results, toko_name, cb,
                            base_pct=20, span=15, keyword_filter=None):
    sel = _SEL[platform]
    items = []
    for c in sel["card"]:
        items = await page.query_selector_all(c)
        if items:
            break

    label = platform.title()
    cb(None, f"{label}: {len(items)} kartu produk ditemukan"
             + (f" — filter keyword '{keyword_filter}'" if keyword_filter else ""), 0)
    results = []
    # Bila ada filter keyword, telusuri lebih banyak kartu untuk mengumpulkan match.
    scan_limit = len(items) if keyword_filter else max_results
    seen = 0

    for item in items[:scan_limit]:
        if len(results) >= max_results:
            break
        seen += 1
        try:
            card_text = (await item.inner_text()).strip()
            nama = await _first_text(item, sel["nama"])
            harga_int = _parse_price(await _first_text(item, sel["harga"]))
            if not harga_int:  # fallback: regex dari seluruh teks kartu
                harga_int = _parse_price(card_text)
            if not nama:
                nama = card_text.split("\n")[0][:100] if card_text else "-"

            if not harga_int and (not nama or nama == "-"):
                continue
            if not _keyword_match(nama, keyword_filter):
                continue

            toko = toko_name or (await _first_text(item, sel["toko"])) or "-"
            rating = await _first_text(item, sel["rating"]) or "-"
            terjual = await _first_text(item, sel["terjual"]) or "-"

            results.append({
                "platform": label,
                "nama_produk": nama,
                "harga": harga_int,
                "harga_tampil": _format_price(harga_int),
                "toko": toko,
                "rating": rating.replace("\n", " ")[:12],
                "terjual": terjual.replace("\n", " ")[:20],
            })
            pct = base_pct + int(len(results) / max(max_results, 1) * span)
            cb(pct, f"{label} [{len(results)}]: {nama[:38]} | {_format_price(harga_int)}", 0)
        except Exception:
            continue

    if keyword_filter and not results:
        cb(None, f"⚠ {label}: tidak ada produk cocok keyword '{keyword_filter}' di toko ini "
                 f"(dari {seen} kartu diperiksa).", 0)
    return results


# ─── Mode PRODUK (search) ─────────────────────────────────────────────────────

def _search_url(platform, keyword):
    q = urllib.parse.quote_plus(keyword)
    if platform == "tokopedia":
        return f"https://www.tokopedia.com/search?st=product&q={q}"
    return f"https://shopee.co.id/search?keyword={q}"


async def _scrape_search(page, platform, keyword, max_results, cb, base_pct, manual=False):
    url = _search_url(platform, keyword)
    cb(base_pct, f"{platform.title()}: membuka pencarian '{keyword}'...", 0)
    try:
        await page.goto(url, wait_until="domcontentloaded", timeout=60_000)
        await _random_delay(3.0, 5.0)
        if not await _pass_challenge(page, cb, label=platform.title(), manual=manual):
            return []
        await _human_scroll(page, times=5)
        return await _extract_products(page, platform, max_results, None, cb, base_pct + 5, 18)
    except Exception as e:
        cb(None, f"{platform.title()} error: {type(e).__name__}: {e}", 0)
        return []


# ─── Mode TOKO ────────────────────────────────────────────────────────────────

# Pembentukan URL toko pindah ke mp_api._url_toko — satu tempat saja, karena
# lapis API dan lapis DOM harus membuka halaman yang sama persis.


def _ke_baris(rec, store):
    """Record panen → baris hasil yang dipakai Excel & analisis.

    Kolom lama dipertahankan supaya `_build_comparison` dan `_write_excel` tidak
    perlu diubah, sambil membawa serta field baru (url, harga coret, sumber)
    yang selama ini hilang.
    """
    return {
        "platform": (rec.get("platform") or "").title(),
        "nama_produk": rec.get("nama_produk") or "-",
        "harga": int(rec.get("harga") or 0),
        "harga_tampil": _format_price(rec.get("harga")),
        "toko": store.get("nama") or store.get("username") or "-",
        "rating": rec.get("rating") or "-",
        "terjual": rec.get("terjual") or 0,
        "harga_coret": int(rec.get("harga_coret") or 0),
        "url": rec.get("url") or "",
        "sumber": rec.get("sumber") or "",
        "product_key": rec.get("product_key") or "",
        "varian_toko": rec.get("varian_toko") or "",
        "parent_key": rec.get("parent_key") or "",
        "stok": rec.get("stok") or 0,
        # Wajib ikut: statistik pasar mengeluarkan baris toko sendiri, dan tanpa
        # penanda ini harga kita ikut menaikkan rata-rata pembandingnya sendiri.
        "is_own": int(bool(store.get("is_own"))),
        "store_id": store.get("id") or "",
        "kata_kunci": rec.get("kata_kunci") or "",
    }


def _simpan_shop_id(store):
    """Tulis balik shop_id hasil resolve ke stores.json.

    `panen_toko` menyetelnya di dict yang ada di memori lalu run selesai dan
    hasilnya hilang, jadi setiap run mengulang resolve dari nol — satu navigasi
    ekstra ke halaman toko, dan satu kesempatan ekstra kena captcha.
    """
    shop_id = store.get("shop_id")
    if not shop_id or not store.get("id"):
        return
    stores = load_stores()
    berubah = False
    for s in stores:
        if s.get("id") == store["id"] and s.get("shop_id") != shop_id:
            s["shop_id"] = str(shop_id)
            berubah = True
    if berubah:
        save_stores(stores)


def _kunci_sudah(r, store):
    """Identitas produk untuk dedup antar kata kunci: toko + URL kanonik
    (aturan yang sama dengan `mp_api.buang_dobel`)."""
    return (store.get("id") or r.get("store_id") or "",
            db.mp_url_kunci(r.get("url")) or r.get("product_key") or "")


async def _scrape_store(page, store, max_results, cb, base_pct,
                        manual=False, keyword="", berhenti=None, pacer=None,
                        run_id=None, lex=None, baca_varian=False, semua=False,
                        sudah=None):
    """Panen satu toko lewat mp_api.panen_toko (api → cari → etalase → anchor).

    Menggantikan dua fungsi lama yang langsung menembak `_extract_products`
    dengan selector halaman pencarian — penyebab tiga run 0-hasil pada 14 Agustus.

    `sudah` = dict {(store_id, url_kunci): kata_kunci} milik SATU run. Produk
    yang sudah didapat oleh kata kunci sebelumnya ('rtx') dibuang sebelum baca
    varian dan sebelum disimpan saat ditemukan lagi oleh kata kunci berikutnya
    ('5090') — tidak dibaca, disimpan, atau masuk file dua kali.
    """
    nama = store.get("nama") or store.get("username") or "?"
    label = f"Toko '{nama}'"
    if keyword:
        label += f" (keyword '{keyword}')"
    cb(base_pct, f"{label}: memanen...", 0)
    try:
        rows, sumber, sebab = await mp_api.panen_toko(
            store, page, maks=max_results, keyword=keyword,
            sel=_SEL.get(store["platform"]), cb=cb, berhenti=berhenti,
            pacer=pacer, lex=lex, run_id=run_id, semua=semua)
    except Exception as e:
        return [], f"{type(e).__name__}: {e}"

    _simpan_shop_id(store)

    if not rows:
        cb(None, f"⚠ {label}: 0 produk — {sebab}", 0)
        db.mp_store_status(store.get("id"), ok=False, error=sebab)
        return [], sebab or "tidak ada produk"

    if sudah is not None:
        lewat = {}
        sisa = []
        for r in rows:
            k = _kunci_sudah(r, store)
            if k in sudah:
                lewat[sudah[k]] = lewat.get(sudah[k], 0) + 1
            else:
                sisa.append(r)
        for kw_lama, n in lewat.items():
            cb(None, f"  ↳ {n} produk sudah didapat dari kata kunci '{kw_lama}' "
                     f"— dilewati", 0)
        if not sisa:
            db.mp_store_status(store.get("id"), ok=True)
            cb(None, f"✓ {label}: tidak ada produk baru (semua {len(rows)} sudah "
                     f"didapat kata kunci sebelumnya)", 0)
            return [], ""
        rows = sisa
        # Dicatat SEBELUM baca varian: kunci yang dibandingkan adalah URL
        # listing, bentuk yang sama yang dikembalikan panen kata kunci berikutnya.
        for r in rows:
            sudah.setdefault(_kunci_sudah(r, store), keyword or "(semua produk)")

    if keyword:
        for r in rows:
            r.setdefault("kata_kunci", keyword)

    if baca_varian and not (berhenti and berhenti()):
        cb(None, f"{label}: membaca varian {min(len(rows), mp_varian.MAKS_PRODUK)} "
                 f"produk...", 0)
        try:
            rows, n_var = await mp_varian.perluas_varian(
                page, rows, keyword=keyword, lex=lex, pacer=pacer, cb=cb,
                berhenti=berhenti)
            if n_var:
                sumber += "+varian"
        except Exception as e:
            cb(None, f"⚠ {label}: gagal membaca varian ({type(e).__name__}) — "
                     f"dipakai harga listing saja", 0)

    # Simpan record MENTAH (17 field), bukan baris Excel yang sudah dipangkas —
    # `image_url`, `stok`, `lokasi`, dan `jumlah_ulasan` hilang di `_ke_baris`,
    # dan tanpa itu analisis berikutnya tidak punya bahan.
    for r in rows:
        r.setdefault("store_id", store.get("id"))
    sebelum = len(rows)
    rows = mp_api.buang_dobel(rows)
    if len(rows) < sebelum:
        cb(None, f"  ↳ {sebelum - len(rows)} produk dobel dibuang", 0)

    baru = diperbarui = 0
    for r in rows:
        try:
            # `mp_upsert_product` bisa mengganti r["product_key"] ke kunci
            # kanonik (produk yang sama dari jalur panen lain) — snapshot di
            # bawah sengaja membaca kuncinya SETELAH upsert.
            aksi = db.mp_upsert_product(r, store_id=store.get("id"),
                                        is_own=store.get("is_own"))
            baru += (aksi == "insert")
            diperbarui += (aksi == "update")
            if aksi == "lewat":
                continue
            db.mp_snapshot_price(r.get("product_key"), r.get("harga"),
                                 r.get("terjual"), r.get("stok"), run_id=run_id,
                                 jalur=db.jalur_dari_sumber(r.get("sumber")))
        except Exception as e:
            cb(None, f"⚠ gagal menyimpan '{(r.get('nama_produk') or '')[:40]}': {e}", 0)
    db.mp_store_status(store.get("id"), ok=True)

    cb(None, f"✓ {label}: {len(rows)} produk (sumber: {sumber}) "
             f"— {baru} baru, {diperbarui} diperbarui", 0)
    return [_ke_baris(r, store) for r in rows], ""


# ─── Custom URL (Camoufox sendiri) ────────────────────────────────────────────

_AUTO_PRICE_SELECTORS = [
    '[class*="harga"]', '[class*="price"]', '[class*="rupiah"]',
    '.price-tag', '.product-price', '.item-price', '.harga', '.price',
    'span:has-text("Rp")', 'div:has-text("Rp")',
]
_AUTO_NAME_SELECTORS = [
    '[class*="product-name"]', '[class*="product-title"]',
    '[class*="item-name"]', '[class*="nama"]', 'h2', 'h3',
]


async def _scrape_custom_url(url, selector_harga, selector_nama, headless, proxy, cb, engine="camoufox"):
    results = []
    cb(75, f"Custom URL: membuka {url[:60]}...", 0)
    try:
        async with _browser_session(headless, proxy, cb, engine) as page:
            await page.goto(url, wait_until="load", timeout=60_000)
            await _random_delay(3.0, 5.0)
            if not await _pass_challenge(page, cb, label="Custom URL"):
                return results
            await _human_scroll(page, times=3)

            if selector_harga:
                price_els = await page.query_selector_all(selector_harga)
            else:
                price_els = []
                for s in _AUTO_PRICE_SELECTORS:
                    try:
                        found = await page.query_selector_all(s)
                        valid = []
                        for el in found:
                            val = _parse_price((await el.inner_text()).strip())
                            if 1_000 <= val <= 500_000_000:
                                valid.append(el)
                        if valid:
                            price_els = valid
                            cb(80, f"Custom URL: auto-detect '{s}' → {len(price_els)} harga", 0)
                            break
                    except Exception:
                        continue

            if not price_els:
                cb(90, "⚠ Custom URL: 0 harga ditemukan — isi CSS Selector Harga manual.", 0)
                return results

            if selector_nama:
                nama_els = await page.query_selector_all(selector_nama)
            else:
                nama_els = []
                for s in _AUTO_NAME_SELECTORS:
                    try:
                        found = await page.query_selector_all(s)
                        if found:
                            nama_els = found
                            break
                    except Exception:
                        continue

            for i, el in enumerate(price_els[:30]):
                try:
                    harga_int = _parse_price((await el.inner_text()).strip())
                    if not (1_000 <= harga_int <= 500_000_000):
                        continue
                    nama = (await nama_els[i].inner_text()).strip()[:100] if i < len(nama_els) else f"Produk {i + 1}"
                    results.append({
                        "platform": "Custom",
                        "nama_produk": nama,
                        "harga": harga_int,
                        "harga_tampil": _format_price(harga_int),
                        "toko": url,
                        "rating": "-",
                        "terjual": "-",
                    })
                except Exception:
                    continue
            cb(90, f"Custom URL: {len(results)} harga ditemukan ✓", len(results))
    except Exception as e:
        cb(90, f"Custom URL error: {type(e).__name__}: {e}", 0)
    return results


# ─── Analisis & rekomendasi ───────────────────────────────────────────────────

def isi_perubahan(rows, sebelum_run_id=None, sebelum_waktu=None):
    """Isi harga_sebelumnya / perubahan / perubahan_persen dari riwayat harga.

    Pembanding diambil dari JALUR baca yang sama (API vs kartu halaman toko):
    dua jalur itu sempat selisih Rp25.000 dan, selama tidak dibedakan, setiap
    pergantian jalur muncul sebagai "harga naik/turun Rp25.000".
    `sebelum_waktu` dipakai saat file hasil lama diunduh ulang.
    """
    per_jalur = {}
    for r in rows:
        per_jalur.setdefault(db.jalur_dari_sumber(r.get("sumber")), []).append(r)
    for jalur, anggota in per_jalur.items():
        try:
            lalu = db.mp_harga_sebelumnya([r.get("product_key") for r in anggota],
                                          sebelum_run_id=sebelum_run_id, jalur=jalur,
                                          sebelum_waktu=sebelum_waktu)
        except Exception:
            lalu = {}
        for r in anggota:
            sebelum = lalu.get(r.get("product_key") or "")
            r["harga_sebelumnya"] = sebelum["harga"] if sebelum else None
            r["tgl_harga_sebelumnya"] = (sebelum or {}).get("captured_at") or ""
            if sebelum and r.get("harga") and sebelum["harga"] != r["harga"]:
                r["perubahan"] = r["harga"] - sebelum["harga"]
                r["perubahan_persen"] = round(r["perubahan"] / sebelum["harga"] * 100, 1) \
                    if sebelum["harga"] else None
            else:
                r["perubahan"] = 0 if sebelum else None
                r["perubahan_persen"] = 0.0 if sebelum else None
    return rows


def _build_comparison(all_results: list, metode=mp_harga.METODE_DEFAULT,
                      run_id=None) -> list:
    """Statistik pasar PER PRODUK, dan median-nya ANTAR TOKO.

    Versi lama merata-ratakan setiap baris hasil scrape apa pun produknya, lalu
    menyarankan `rata2 × 0.95` yang sama untuk semuanya — harga RAM dan GPU masuk
    ke satu rata-rata. Sekarang produk dikelompokkan dulu lewat `mp_match`, tiap
    kelompok punya statistiknya sendiri, dan tiap TOKO diwakili satu harga
    (`metode`: termurah per toko / median per toko) sebelum mediannya dihitung —
    toko dengan sepuluh listing serupa tidak lagi bersuara sepuluh kali.

    Tiga hal yang dikeluarkan dari statistik pasar:
      • baris toko sendiri (`is_own`) — kalau tidak, harga kita ikut menaikkan
        rata-rata yang sedang kita bandingkan dengan diri sendiri
      • baris tebakan Gemini (`sumber == 'ai'`)
      • pencilan harga (aksesori, bundling, cicilan)

    Setiap baris juga dibekali `harga_sebelumnya` dari riwayat harga, supaya
    perubahan harga kompetitor sejak panen terakhir terlihat.
    """
    if not all_results:
        return []

    try:
        lex = mp_lexicon.bangun(_judul_per_toko(all_results))
        # Bekali tiap baris dengan token & kode model supaya `kelompokkan` bisa
        # memisahkan varian — bentuk yang sama seperti keluaran `mp_match.cari`.
        siap = []
        for r in all_results:
            tok = mp_lexicon.normalisasi(r.get("nama_produk") or "")
            r["_token"] = tok
            r["_model"] = sorted({t for t in tok if lex.kelas(t) == "model"})
            r["_skor"] = 1.0
            r.setdefault("store_id", r.get("toko"))
            siap.append(r)
        grup_list = mp_match.kelompokkan(siap, lex)
    except Exception:
        grup_list = []

    # Peta baris → hasil analisis kelompoknya. `id()` aman di sini karena
    # `kelompokkan` mengembalikan objek dict yang sama, bukan salinannya.
    per_baris = {}
    for g in grup_list:
        hasil = mp_harga.analisa(g, modal=None, metode=metode)
        stat = hasil.get("statistik") or {}
        seimbang = next((b for b in hasil.get("band", [])
                         if b["nama"] in ("Seimbang", "Harga Impas Minimum")), None)
        for b in g["baris"]:
            per_baris[id(b)] = (g, stat, seimbang)

    isi_perubahan(all_results, sebelum_run_id=run_id)

    for r in all_results:
        for k in ("_token", "_model", "_skor"):
            r.pop(k, None)
        cocok = per_baris.get(id(r))
        if not cocok:
            r.setdefault("varian", r.get("nama_produk") or "-")
            r.setdefault("kelompok", f"solo:{r.get('product_key') or id(r)}")
            r.setdefault("median_pasar", None)
            r.setdefault("rekomendasi_harga", None)
            r.setdefault("vs_median", None)
            r.setdefault("n_toko", 0)
            r.setdefault("n_pembanding", 0)
            continue
        g, stat, seimbang = cocok
        r["varian"] = g["label"]
        r["kelompok"] = g["kunci"]
        r["metode_median"] = mp_harga.METODE_MEDIAN.get(stat.get("metode"), "")
        r["n_toko"] = stat.get("n", 0)
        r["n_pembanding"] = stat.get("n_listing", 0)
        r["median_pasar"] = stat.get("median")
        r["rekomendasi_harga"] = seimbang["harga"] if seimbang else None
        if r.get("harga") and stat.get("median"):
            r["vs_median"] = r["harga"] - stat["median"]
            r["vs_median_persen"] = round(r["vs_median"] / stat["median"] * 100, 1)
        else:
            r["vs_median"] = None

    all_results.sort(key=lambda x: (x.get("varian") or "",
                                    x.get("harga") or 999_999_999))
    return all_results


def _matriks(rows, metode=mp_harga.METODE_DEFAULT):
    """Satu baris per kelompok produk, satu kolom per toko.

    Ini bentuk yang sebenarnya dibaca orang saat membandingkan harga: "produk X
    di toko A sekian, di toko B sekian, median antar toko sekian". Harga per toko
    memakai metode yang sama dengan median, supaya angkanya konsisten.
    Return (daftar_toko, baris_matriks).
    """
    nama_toko, own_toko = {}, set()
    for r in rows:
        sid = r.get("store_id") or r.get("toko") or "?"
        nama_toko.setdefault(sid, r.get("toko") or sid)
        if r.get("is_own"):
            own_toko.add(sid)
    toko_urut = sorted(nama_toko, key=lambda s: (s not in own_toko,
                                                 str(nama_toko[s]).lower()))

    per_kelompok = {}
    for r in rows:
        per_kelompok.setdefault(r.get("kelompok") or r.get("product_key"), []).append(r)

    hasil = []
    for kunci, baris in per_kelompok.items():
        wakil = mp_harga.harga_per_toko(baris, metode)
        rival = [b for b in baris if not b.get("is_own")]
        stat = mp_harga.statistik_pasar(rival, metode)
        kita = [h for s, h in wakil.items() if s in own_toko]
        harga_kita = min(kita) if kita else None
        termurah = None
        if stat.get("n"):
            per_rival = {s: h for s, h in wakil.items() if s not in own_toko}
            sid_min = min(per_rival, key=per_rival.get) if per_rival else None
            termurah = nama_toko.get(sid_min) if sid_min else None
        hasil.append({
            "produk": baris[0].get("varian") or baris[0].get("nama_produk") or "-",
            "n_toko": len(wakil),
            "toko": {nama_toko[s]: wakil.get(s) for s in toko_urut if s in wakil},
            "termurah": stat.get("min"),
            "median": stat.get("median"),
            "termahal": stat.get("maks"),
            "toko_termurah": termurah or "",
            "harga_kita": harga_kita,
            "selisih_kita": (harga_kita - stat["median"])
                            if harga_kita and stat.get("median") else None,
        })
    hasil.sort(key=lambda m: (-m["n_toko"], m["produk"].lower()))
    return [nama_toko[s] for s in toko_urut], hasil


def _perubahan(rows):
    """Baris yang harganya berubah sejak snapshot sebelumnya, terbesar dulu."""
    keluar = [r for r in rows if r.get("perubahan")]
    keluar.sort(key=lambda r: -abs(r.get("perubahan_persen") or 0))
    return keluar


def _judul_per_toko(baris):
    peta = {}
    for r in baris:
        peta.setdefault(r.get("toko") or "?", []).append(r.get("nama_produk") or "")
    return peta


# ─── Gemini AI tambahan (mode produk) ─────────────────────────────────────────

async def _gemini_pricing(keyword, sources, max_results, api_key, cb):
    results = []
    plat_map = {"tokopedia": "Tokopedia", "shopee": "Shopee", "custom": "Online Store"}
    platforms_str = " dan ".join(plat_map.get(s, s.title()) for s in sources if s != "custom") or "Tokopedia dan Shopee"
    cb(None, f"Gemini AI: mencari harga '{keyword}' di {platforms_str}...", 0)
    try:
        from google import genai
        from google.genai import types
        client = genai.Client(api_key=api_key)
        prompt = (
            f'Cari harga produk "{keyword}" di marketplace Indonesia ({platforms_str}).\n'
            f'Kembalikan JSON array maksimal {max_results} item:\n'
            '[\n'
            '  {"platform": "nama marketplace", "nama_produk": "nama produk", '
            '"harga": 1500000, "toko": "nama toko", "rating": "4.5", "terjual": "100 terjual"}\n'
            ']\n'
            'PENTING: harga harus integer angka saja (tanpa Rp/titik/koma).\n'
            'Kembalikan HANYA JSON array valid.'
        )
        response = client.models.generate_content(
            model=config.GEMINI_MODEL,
            contents=prompt,
            config=types.GenerateContentConfig(
                tools=[types.Tool(google_search=types.GoogleSearch())]
            ),
        )
        raw_text = (response.text or "").strip()
        raw_text = re.sub(r'^```(?:json)?\s*', '', raw_text, flags=re.MULTILINE)
        raw_text = re.sub(r'```\s*$', '', raw_text, flags=re.MULTILINE).strip()
        json_match = re.search(r'\[[\s\S]*\]', raw_text)
        if not json_match:
            cb(None, "⚠ Gemini Pricing: tidak ada JSON dalam respons", 0)
            return results
        json_str = re.sub(r',\s*([}\]])', r'\1', json_match.group())
        items = json.loads(json_str)
        for item in items[:max_results]:
            if not isinstance(item, dict):
                continue
            harga_raw = item.get("harga", 0)
            if isinstance(harga_raw, str):
                harga_int = _parse_price(harga_raw)
            else:
                try:
                    harga_int = int(harga_raw)
                except Exception:
                    harga_int = 0
            plat_name = str(item.get("platform") or "Marketplace").strip()
            hasil = {
                "platform": f"{plat_name} (via Gemini)",
                "nama_produk": str(item.get("nama_produk") or "-").strip(),
                "harga": harga_int,
                "harga_tampil": _format_price(harga_int),
                "toko": str(item.get("toko") or "-").strip(),
                "rating": str(item.get("rating") or "-").strip(),
                "terjual": str(item.get("terjual") or "-").strip(),
                # Ditandai supaya statistik pasar bisa mengeluarkannya. Tanpa
                # penanda ini tebakan model ikut menentukan median dan
                # rekomendasi harga — dan itu bug, bukan sekadar kelemahan.
                "sumber": "ai",
            }
            results.append(hasil)
            cb(None, f"✓ Gemini: {hasil['nama_produk'][:40]} | {hasil['harga_tampil']}", len(results))
    except ImportError:
        cb(None, "❌ google-genai belum terinstall. Jalankan: pip install google-genai", 0)
    except Exception as e:
        cb(None, f"❌ Gemini Pricing error: {type(e).__name__}: {e}", len(results))
    return results


# ─── Excel writer & export pilih kolom ────────────────────────────────────────

# (kunci, label, grup, tipe). `tipe` menentukan format sel: harga ditulis
# sebagai ANGKA berformat rupiah, bukan teks "Rp 1.000" — supaya tim bisa
# langsung men-sortir dan menjumlah di Excel.
KOLOM_EKSPOR = [
    ("varian", "Kelompok Produk", "Produk", "teks"),
    ("nama_produk", "Nama Produk", "Produk", "teks"),
    ("varian_toko", "Varian", "Produk", "teks"),
    ("kata_kunci", "Kata Kunci", "Produk", "teks"),
    ("platform", "Platform", "Produk", "teks"),
    ("url", "Link Produk", "Produk", "teks"),
    ("toko", "Toko", "Toko", "teks"),
    ("is_own", "Toko Sendiri", "Toko", "ya_tidak"),
    ("harga", "Harga", "Harga", "uang"),
    ("harga_coret", "Harga Coret", "Harga", "uang"),
    ("harga_sebelumnya", "Harga Sebelumnya", "Riwayat", "uang"),
    ("perubahan", "Perubahan (Rp)", "Riwayat", "uang"),
    ("perubahan_persen", "Perubahan (%)", "Riwayat", "persen"),
    ("tgl_harga_sebelumnya", "Tanggal Harga Sebelumnya", "Riwayat", "teks"),
    ("n_toko", "Jumlah Toko Pembanding", "Pasar", "angka"),
    ("median_pasar", "Median Antar Toko", "Pasar", "uang"),
    ("vs_median", "Selisih vs Median", "Pasar", "uang"),
    ("vs_median_persen", "Selisih vs Median (%)", "Pasar", "persen"),
    ("rekomendasi_harga", "Rekomendasi Harga", "Pasar", "uang"),
    ("metode_median", "Metode Median", "Pasar", "teks"),
    ("n_pembanding", "Jumlah Listing Pembanding", "Pasar", "angka"),
    ("rating", "Rating", "Lainnya", "teks"),
    ("terjual", "Terjual", "Lainnya", "angka"),
    ("stok", "Stok", "Lainnya", "angka"),
    ("sumber", "Sumber Data", "Lainnya", "teks"),
]
_LABEL = {k: l for k, l, _, _ in KOLOM_EKSPOR}
_TIPE = {k: t for k, _, _, t in KOLOM_EKSPOR}

# Pilihan cepat. Urutan di sini = urutan kartu di popup; `rekomendasi` diberi
# bintang dan dipakai saat user belum pernah memilih apa pun.
PRESET_INFO = {
    "ringkas": {
        "label": "Perbandingan Ringkas", "ikon": "bi-star-fill", "rekomendasi": True,
        "desc": "Paling enak dibaca tim: sheet Matriks (harga tiap toko berdampingan "
                "per produk) + daftar harga dengan selisih terhadap median.",
        "kolom": ["varian", "nama_produk", "varian_toko", "toko", "harga",
                  "median_pasar", "vs_median_persen", "perubahan", "url"],
        "sheet": ["matriks", "harga"], "baris": "semua", "urut": "kelompok",
    },
    "toko_harga": {
        "label": "Toko + Harga", "ikon": "bi-shop",
        "desc": "Hanya dua kolom: nama toko dan harganya. Untuk dicek cepat atau "
                "ditempel ke chat.",
        "kolom": ["toko", "harga"],
        "sheet": ["harga"], "baris": "semua", "urut": "termurah",
    },
    "produk_toko_harga": {
        "label": "Produk + Toko + Harga", "ikon": "bi-list-ul",
        "desc": "Nama produk, varian, toko, dan harga — daftar harga polos tanpa "
                "analisis.",
        "kolom": ["nama_produk", "varian_toko", "toko", "harga"],
        "sheet": ["harga"], "baris": "semua", "urut": "kelompok",
    },
    "posisi_kita": {
        "label": "Posisi Harga Toko Kita", "ikon": "bi-bullseye",
        "desc": "Apakah harga kita lebih murah/mahal dari median pesaing, plus "
                "rekomendasi harga. Hanya produk yang dijual di ≥2 toko.",
        "kolom": ["varian", "nama_produk", "toko", "is_own", "harga",
                  "median_pasar", "vs_median", "vs_median_persen",
                  "rekomendasi_harga"],
        "sheet": ["matriks", "harga"], "baris": "multi_toko", "urut": "selisih",
    },
    "perubahan": {
        "label": "Pantau Perubahan Harga", "ikon": "bi-graph-up-arrow",
        "desc": "Hanya produk yang harganya naik/turun sejak panen sebelumnya, "
                "perubahan terbesar di atas.",
        "kolom": ["nama_produk", "varian_toko", "toko", "harga_sebelumnya", "harga",
                  "perubahan", "perubahan_persen", "tgl_harga_sebelumnya"],
        "sheet": ["perubahan", "harga"], "baris": "berubah", "urut": "perubahan",
    },
    "lengkap": {
        "label": "Semua Kolom", "ikon": "bi-grid-3x3-gap",
        "desc": "Semua kolom dan semua sheet — untuk analisis lanjutan di Excel.",
        "kolom": [k for k, _, _, _ in KOLOM_EKSPOR],
        "sheet": ["harga", "matriks", "perubahan"], "baris": "semua", "urut": "kelompok",
    },
}
PRESET_EKSPOR = {k: v["kolom"] for k, v in PRESET_INFO.items()}
PRESET_LABEL = {k: v["label"] for k, v in PRESET_INFO.items()}

OPSI_BARIS = [
    ("semua", "Semua baris"),
    ("multi_toko", "Hanya produk yang dijual di ≥2 toko (bisa dibandingkan)"),
    ("berubah", "Hanya yang harganya berubah sejak panen sebelumnya"),
    ("tanpa_sendiri", "Tanpa toko sendiri (pesaing saja)"),
]
OPSI_URUT = [
    ("kelompok", "Per kelompok produk"),
    ("termurah", "Harga termurah dulu"),
    ("selisih", "Selisih vs median terbesar"),
    ("perubahan", "Perubahan harga terbesar"),
    ("toko", "Nama toko A–Z"),
]

SHEET_EKSPOR = [
    ("harga", "Harga (detail per produk & toko)"),
    ("matriks", "Matriks Produk × Toko"),
    ("perubahan", "Perubahan Harga"),
]

# Kolom bawaan file hasil panen (sebelum user memilih apa pun).
_KOLOM_BAWAAN = ["varian", "nama_produk", "varian_toko", "kata_kunci",
                 "platform", "toko",
                 "harga", "harga_coret", "harga_sebelumnya", "perubahan",
                 "perubahan_persen", "n_toko", "median_pasar", "vs_median",
                 "rekomendasi_harga", "rating", "terjual", "sumber", "url"]


def katalog_ekspor() -> dict:
    """Data pemilih kolom untuk front-end (format sama dengan ekspor.katalog)."""
    return {
        "kolom": [{"k": k, "label": l, "grup": g} for k, l, g, _ in KOLOM_EKSPOR],
        "preset": PRESET_EKSPOR,
        "preset_label": PRESET_LABEL,
        "preset_info": PRESET_INFO,
        "urutan_preset": list(PRESET_INFO),
        "sheet": [{"k": k, "label": l} for k, l in SHEET_EKSPOR],
        "preset_awal": "ringkas",
        "opsi": [
            {"k": "baris", "label": "Baris yang ikut", "awal": "semua",
             "pilihan": [{"v": v, "label": l} for v, l in OPSI_BARIS]},
            {"k": "urut", "label": "Urutkan", "awal": "kelompok",
             "pilihan": [{"v": v, "label": l} for v, l in OPSI_URUT]},
        ],
        "pratinjau": True,
    }


def _saring_urut(rows, baris="semua", urut="kelompok"):
    """Filter & urutan baris yang dipilih di popup. Dipakai export DAN pratinjau,
    supaya yang terlihat di pratinjau persis isi file-nya."""
    rows = list(rows or [])
    if baris == "multi_toko":
        toko_per = {}
        for r in rows:
            k = r.get("kelompok") or r.get("varian") or r.get("product_key")
            toko_per.setdefault(k, set()).add(r.get("store_id") or r.get("toko"))
        rows = [r for r in rows
                if len(toko_per.get(r.get("kelompok") or r.get("varian")
                                    or r.get("product_key"), ())) >= 2]
    elif baris == "berubah":
        rows = [r for r in rows if r.get("perubahan")]
    elif baris == "tanpa_sendiri":
        rows = [r for r in rows if not r.get("is_own")]

    def angka(v, kosong):
        try:
            return float(v)
        except (TypeError, ValueError):
            return kosong

    if urut == "termurah":
        rows.sort(key=lambda r: angka(r.get("harga"), 9e18))
    elif urut == "selisih":
        rows.sort(key=lambda r: -abs(angka(r.get("vs_median_persen"), 0)))
    elif urut == "perubahan":
        rows.sort(key=lambda r: -abs(angka(r.get("perubahan_persen"), 0)))
    elif urut == "toko":
        rows.sort(key=lambda r: (str(r.get("toko") or "").lower(),
                                 angka(r.get("harga"), 9e18)))
    else:
        rows.sort(key=lambda r: (str(r.get("varian") or "").lower(),
                                 angka(r.get("harga"), 9e18)))
    return rows


def _tampil(k, v):
    """Nilai sel untuk pratinjau, diformat seperti yang akan terlihat di Excel."""
    v = _nilai({k: v}, k)
    t = _TIPE.get(k)
    if v is None or v == "":
        return ""
    if t == "uang":
        return ("-" if v < 0 else "") + "Rp " + f"{abs(int(v)):,}".replace(",", ".")
    if t == "persen":
        return f"{v * 100:+.1f}%".replace(".", ",")
    return str(v)[:70]


def pratinjau(filename, kolom, sheets=None, baris="semua", urut="kelompok",
              metode=None, n=5):
    """Beberapa baris pertama yang akan diexport, untuk popup "seperti ini"."""
    data = baca_hasil(filename)
    rows = _saring_urut(data.get("rows") or [], baris, urut)
    metode = metode or data.get("metode") or mp_harga.METODE_DEFAULT
    kolom = [k for k in (kolom or []) if k in _LABEL] or list(_KOLOM_BAWAAN)
    info_sheet = {}
    sheets = [x for x in (sheets or []) if x in dict(SHEET_EKSPOR)] or ["harga"]
    if "matriks" in sheets:
        toko, mat = _matriks(rows, metode)
        info_sheet["matriks"] = f"{len(mat)} produk × {len(toko)} toko"
    if "perubahan" in sheets:
        info_sheet["perubahan"] = f"{len(_perubahan(rows))} harga berubah"
    if "harga" in sheets:
        info_sheet["harga"] = f"{len(rows)} baris"
    return {
        "ok": True,
        "kolom": [_LABEL[k] for k in kolom],
        "baris": [[_tampil(k, r.get(k)) for k in kolom] for r in rows[:n]],
        "total": len(rows),
        "sheet": [{"k": x, "label": dict(SHEET_EKSPOR)[x], "isi": info_sheet.get(x, "")}
                  for x in sheets],
    }


def _nilai(r, k):
    v = r.get(k)
    t = _TIPE.get(k)
    if t == "ya_tidak":
        return "Ya" if v else "Tidak"
    if t in ("uang", "angka"):
        if v in (None, "", "-"):
            return None
        if k == "harga_coret" and not v:
            return None         # 0 = tidak ada harga coret, bukan "Rp 0"
        try:
            return int(v)
        except (TypeError, ValueError):
            return mp_harga._int(v) or None
    if t == "persen":
        try:
            return None if v in (None, "", "-") else float(v) / 100
        except (TypeError, ValueError):
            return None
    return "" if v is None else v


def _df_harga(rows, kolom):
    kolom = [k for k in kolom if k in _LABEL] or list(_KOLOM_BAWAAN)
    data = [[_nilai(r, k) for k in kolom] for r in rows]
    return pd.DataFrame(data, columns=[_LABEL[k] for k in kolom]), kolom


def _df_matriks(rows, metode):
    toko, baris = _matriks(rows, metode)
    kolom = ["Produk", "Jumlah Toko"] + toko + [
        "Termurah", "Median Antar Toko", "Termahal", "Toko Termurah",
        "Harga Toko Kita", "Selisih Kita vs Median"]
    data = []
    for m in baris:
        data.append([m["produk"], m["n_toko"]]
                    + [m["toko"].get(t) for t in toko]
                    + [m["termurah"], m["median"], m["termahal"],
                       m["toko_termurah"], m["harga_kita"], m["selisih_kita"]])
    return pd.DataFrame(data, columns=kolom), toko


def _df_perubahan(rows):
    kolom = ["Produk", "Varian", "Toko", "Harga Sebelumnya", "Harga Sekarang",
             "Perubahan (Rp)", "Perubahan (%)", "Tanggal Sebelumnya", "Link"]
    data = [[r.get("nama_produk"), r.get("varian_toko") or "", r.get("toko"),
             r.get("harga_sebelumnya"), r.get("harga"), r.get("perubahan"),
             (r.get("perubahan_persen") or 0) / 100,
             r.get("tgl_harga_sebelumnya"), r.get("url")]
            for r in _perubahan(rows)]
    return pd.DataFrame(data, columns=kolom)


def _tulis_sheet(writer, nama, df, uang=(), persen=(), lebar_maks=45):
    df.to_excel(writer, index=False, sheet_name=nama)
    wb, ws = writer.book, writer.sheets[nama]
    hdr = wb.add_format({"bold": True, "bg_color": "#145A32", "font_color": "white",
                         "align": "center", "valign": "vcenter", "text_wrap": True})
    f_uang = wb.add_format({"num_format": "Rp #,##0"})
    f_persen = wb.add_format({"num_format": "+0.0%;-0.0%;0%"})
    for ci, col in enumerate(df.columns):
        ws.write(0, ci, col, hdr)
        try:
            w = min(max(df[col].astype(str).map(len).max(), len(str(col))) + 2,
                    lebar_maks)
        except Exception:
            w = 15
        fmt = f_uang if col in uang else f_persen if col in persen else None
        ws.set_column(ci, ci, max(w, 10), fmt)
    ws.freeze_panes(1, 1 if nama == "Matriks" else 0)
    if len(df):
        ws.autofilter(0, 0, len(df), max(len(df.columns) - 1, 0))
    return wb, ws


def tulis_xlsx(path, rows, kolom=None, sheets=("harga", "matriks", "perubahan"),
               metode=mp_harga.METODE_DEFAULT):
    """Tulis workbook hasil perbandingan. Return jumlah baris sheet pertama.

    Sheet ditulis sesuai URUTAN pilihan user — preset "Perbandingan Ringkas"
    membuka Matriks lebih dulu karena itu yang pertama dibaca orang.
    """
    sheets = [x for x in dict.fromkeys(sheets or []) if x in dict(SHEET_EKSPOR)] or ["harga"]
    writer = pd.ExcelWriter(str(path), engine="xlsxwriter")
    n = None
    for nama in sheets:
        if nama == "harga":
            df, kunci = _df_harga(rows, kolom or _KOLOM_BAWAAN)
            _tulis_sheet(writer, "Harga", df,
                         uang=[_LABEL[k] for k in kunci if _TIPE[k] == "uang"],
                         persen=[_LABEL[k] for k in kunci if _TIPE[k] == "persen"])
        elif nama == "matriks":
            df, toko = _df_matriks(rows, metode)
            uang = toko + ["Termurah", "Median Antar Toko", "Termahal",
                           "Harga Toko Kita", "Selisih Kita vs Median"]
            wb, ws = _tulis_sheet(writer, "Matriks", df, uang=uang, lebar_maks=30)
            # Tandai harga toko termurah di tiap baris — itu yang dicari mata.
            hijau = wb.add_format({"bg_color": "#D5F5E3", "bold": True,
                                   "num_format": "Rp #,##0"})
            for ri, nilai in enumerate(df[toko].itertuples(index=False) if toko else []):
                angka = [v for v in nilai if v is not None and not pd.isna(v)]
                if len(angka) < 2:
                    continue
                for ci, v in enumerate(nilai):
                    if v is not None and not pd.isna(v) and v == min(angka):
                        ws.write_number(ri + 1, 2 + ci, int(v), hijau)
        else:
            df = _df_perubahan(rows)
            if not len(df) and len(sheets) > 1:
                continue        # sheet kosong hanya membingungkan
            _tulis_sheet(writer, "Perubahan Harga", df,
                         uang=["Harga Sebelumnya", "Harga Sekarang", "Perubahan (Rp)"],
                         persen=["Perubahan (%)"])
        if n is None:
            n = len(df)
    writer.close()
    return n or 0


def _berkas_json(filename):
    return OUTPUT_DIR / (Path(filename).stem + ".json")


def _write_excel(all_results, cb, meta=None) -> str:
    OUTPUT_DIR.mkdir(exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    filename = f"pricing_{timestamp}.xlsx"
    meta = dict(meta or {})
    metode = meta.get("metode") or mp_harga.METODE_DEFAULT
    tulis_xlsx(OUTPUT_DIR / filename, all_results, metode=metode)

    # Salinan mentah untuk export pilih-kolom: membaca balik Excel yang sudah
    # diformat akan kehilangan tipe data (angka jadi teks, None jadi "").
    try:
        _berkas_json(filename).write_text(json.dumps(
            {**meta, "filename": filename, "rows": all_results},
            ensure_ascii=False, default=str), encoding="utf-8")
    except Exception as e:
        cb(None, f"⚠ gagal menyimpan salinan data ({type(e).__name__}) — "
                 f"export pilih kolom memakai isi Excel", 0)
    cb(98, f"File tersimpan: {filename}", len(all_results))
    return filename


def pulihkan_riwayat_dari_hasil():
    """Kembalikan titik harga yang hilang dari riwayat, memakai file hasil run.

    Sebelum riwayat dipisah per jalur, harga API yang SAMA dengan catatan
    etalase sebelumnya tidak dicatat. Setelah catatan etalase yang keliru
    dihapus (`db.mp_bersihkan_riwayat_jalur`), hari itu jadi tanpa titik —
    padahal file hasil run menyimpan harganya. Aman diulang.
    Return {"file": n, "disisipkan": n}.
    """
    selesai = {r.get("run_id"): r.get("finished_at") for r in db.mp_runs_list()}
    hasil = {"file": 0, "disisipkan": 0}
    for j in sorted(OUTPUT_DIR.glob("pricing_*.json")):
        try:
            data = json.loads(j.read_text(encoding="utf-8"))
        except Exception:
            continue
        run_id = data.get("run_id")
        waktu = selesai.get(run_id) or _waktu_run(run_id)
        if not waktu:
            continue
        hasil["file"] += 1
        for r in data.get("rows") or []:
            if not str(r.get("harga") or "").isdigit():
                continue
            if db.mp_sisip_snapshot(r.get("product_key"), int(r["harga"]),
                                    mp_harga._int(r.get("terjual")), run_id, waktu,
                                    jalur=db.jalur_dari_sumber(r.get("sumber"))):
                hasil["disisipkan"] += 1
    return hasil


def _waktu_run(run_id):
    """'20261104_155104' → '2026-11-04 15:51:04' (None bila bentuknya lain)."""
    try:
        return datetime.strptime(str(run_id), "%Y%m%d_%H%M%S").strftime("%Y-%m-%d %H:%M:%S")
    except (TypeError, ValueError):
        return None


def baca_hasil(filename) -> dict:
    """Data satu file hasil: dari salinan JSON, atau dibaca dari Excel lama."""
    j = _berkas_json(filename)
    if j.exists():
        data = json.loads(j.read_text(encoding="utf-8"))
        # File yang ditulis sebelum perbaikan paginasi bisa berisi baris dobel;
        # export ulangnya ikut bersih.
        data["rows"] = mp_api.buang_dobel(data.get("rows") or [])
        # Kolom perubahan dihitung ulang dari riwayat yang sudah dibersihkan:
        # file sebelum 4 Nov 2026 menyimpan "+Rp25.000" yang berasal dari
        # pergantian jalur baca, bukan perubahan harga sungguhan.
        mulai = _waktu_run(data.get("run_id"))
        if mulai:
            try:
                isi_perubahan(data["rows"], sebelum_run_id=data.get("run_id"),
                              sebelum_waktu=mulai)
            except Exception:
                pass
        return data
    xlsx = OUTPUT_DIR / Path(filename).name
    if not xlsx.exists():
        raise FileNotFoundError(filename)
    # File lama (sebelum ada salinan JSON) memakai kunci internal sebagai header.
    df = pd.read_excel(xlsx, sheet_name=0).fillna("")
    label_ke_kunci = {l: k for k, l in _LABEL.items()}
    df.columns = [label_ke_kunci.get(c, c) for c in df.columns]
    rows = df.to_dict(orient="records")
    for r in rows:
        r.setdefault("kelompok", r.get("varian") or r.get("nama_produk"))
        if "harga" not in r or not isinstance(r.get("harga"), (int, float)):
            r["harga"] = _parse_price(str(r.get("harga_tampil") or r.get("harga") or ""))
    return {"filename": Path(filename).name, "rows": mp_api.buang_dobel(rows)}


def ekspor(filename, kolom, fmt="xlsx", sheets=None, metode=None,
           baris="semua", urut="kelompok"):
    """Export ulang satu hasil dengan kolom, sheet, filter & urutan pilihan user.

    Return (nama_file, jumlah_baris). CSV hanya bisa satu tabel, jadi yang
    ditulis adalah sheet pertama yang dipilih.
    """
    data = baca_hasil(filename)
    rows = _saring_urut(data.get("rows") or [], baris, urut)
    if not rows:
        return None, 0
    metode = metode or data.get("metode") or mp_harga.METODE_DEFAULT
    sheets = [s for s in (sheets or ["harga"]) if s in dict(SHEET_EKSPOR)] or ["harga"]
    OUTPUT_DIR.mkdir(exist_ok=True)
    dasar = OUTPUT_DIR / f"pricing-export_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
    if fmt == "csv":
        if sheets[0] == "matriks":
            df, _ = _df_matriks(rows, metode)
        elif sheets[0] == "perubahan":
            df = _df_perubahan(rows)
        else:
            df, _ = _df_harga(rows, kolom)
        df.to_csv(f"{dasar}.csv", index=False, encoding="utf-8-sig")
        return f"{dasar.name}.csv", len(df)
    n = tulis_xlsx(f"{dasar}.xlsx", rows, kolom=kolom, sheets=sheets, metode=metode)
    return f"{dasar.name}.xlsx", n


def daftar_hasil() -> list:
    """Riwayat run price comparison untuk menu Hasil Price Comparison."""
    run_per_file = {}
    try:
        for r in db.mp_runs_list():
            if r.get("filename"):
                run_per_file[r["filename"]] = r
    except Exception:
        pass
    nama_toko = {s["id"]: s.get("nama") or s.get("username") for s in load_stores()}
    keluar = []
    for f in sorted(OUTPUT_DIR.glob("pricing_*.xlsx"),
                    key=lambda f: f.stat().st_mtime, reverse=True):
        run = run_per_file.get(f.name) or {}
        meta = {}
        j = _berkas_json(f.name)
        if j.exists():
            try:
                with j.open(encoding="utf-8") as fh:
                    awal = json.load(fh)
                meta = {k: awal.get(k) for k in ("mode", "keyword", "metode",
                                                 "store_ids", "baca_varian")}
                meta["n_baris"] = len(awal.get("rows") or [])
            except Exception:
                pass
        ids = [s for s in str(run.get("store_ids") or ",".join(meta.get("store_ids") or [])
                              ).split(",") if s]
        keluar.append({
            "name": f.name,
            "date": datetime.fromtimestamp(f.stat().st_mtime).strftime("%d %b %Y %H:%M"),
            "size": f"{max(f.stat().st_size // 1024, 1)} KB",
            "mode": run.get("mode") or meta.get("mode") or "",
            "keyword": run.get("kueri") or meta.get("keyword") or "",
            "toko": [nama_toko.get(i, i) for i in ids],
            "total": run.get("total") or meta.get("n_baris") or 0,
            "metode": mp_harga.METODE_MEDIAN.get(meta.get("metode") or "", ""),
            "varian": bool(meta.get("baca_varian")),
            "run_id": run.get("run_id") or "",
        })
    return keluar


def hapus_hasil(filename) -> bool:
    """Hapus file hasil + salinan JSON-nya. Data harga di DB tidak disentuh."""
    nama = Path(filename).name
    if not nama.startswith("pricing_") or not nama.endswith(".xlsx"):
        return False
    terhapus = False
    for f in (OUTPUT_DIR / nama, _berkas_json(nama)):
        if f.exists():
            f.unlink()
            terhapus = True
    return terhapus


# ─── Main async ───────────────────────────────────────────────────────────────

def _build_proxy(params):
    if not params.get("use_proxy"):
        return None
    server = str(params.get("proxy_server", "") or "").strip()
    if not server:
        return None
    proxy = {"server": server}
    if params.get("proxy_username"):
        proxy["username"] = str(params["proxy_username"]).strip()
    if params.get("proxy_password"):
        proxy["password"] = str(params["proxy_password"]).strip()
    return proxy


def _lapor_nol(sebab_per_toko, cb):
    """Jelaskan kenapa hasilnya nol, dan JANGAN tulis file.

    Sebelum ini, run 0-hasil tetap menghasilkan pricing_*.xlsx 4991 byte tanpa
    kolom — menumpuk di output/ tanpa memberi tahu apa pun. Yang dibutuhkan user
    bukan filenya, tapi sebabnya. Pola ini menyalin `_lapor_nol` di gmaps.py:1334.
    """
    cb(None, "⚠ 0 produk — tidak ada file dibuat.", 0)
    for nama, sebab in sebab_per_toko:
        cb(None, f"   • {nama}: {sebab}", 0)
    if sebab_per_toko:
        cb(None, "   → Buka folder output/diag_* untuk melihat page.html & "
                 "screenshot halaman saat panen gagal.", 0)
    cb(100, "Selesai tanpa hasil — tidak ada file yang ditulis.", 0)
    return None


# Mode "Semua produk" (max_results = 0): jaring pengaman per toko per kata
# kunci, bukan target. Paginasi berhenti sendiri saat produk toko habis.
MAKS_SEMUA = 2000


def pecah_kata_kunci(teks):
    """'rtx, 5090,  RTX' → ['rtx', '5090']. Urutan dipertahankan, tanpa dobel."""
    if isinstance(teks, (list, tuple)):
        bagian = list(teks)
    else:
        bagian = re.split(r"[,;\n]+", str(teks or ""))
    keluar, lihat = [], set()
    for k in bagian:
        k = re.sub(r"\s+", " ", str(k or "")).strip()
        if k and k.lower() not in lihat:
            lihat.add(k.lower())
            keluar.append(k)
    return keluar


async def _async_main(params, cb, should_stop=None):
    mode = params.get("mode", "produk")
    keyword = str(params.get("keyword", "") or "").strip()
    sources = params.get("sources", ["tokopedia", "shopee"])
    store_ids = params.get("store_ids", []) or []
    custom_url = str(params.get("custom_url", "") or "").strip()
    custom_sel_harga = params.get("custom_sel_harga", "")
    custom_sel_nama = params.get("custom_sel_nama", "")
    try:
        max_results = int(params.get("max_results", 20))
    except (TypeError, ValueError):
        max_results = 20
    # 0 = semua produk yang cocok, lintas halaman (hanya mode toko).
    semua = max_results <= 0 and mode in ("toko", "keyword_toko")
    if semua:
        max_results = MAKS_SEMUA
    elif max_results <= 0:
        max_results = 20
    daftar_kw = pecah_kata_kunci(keyword) if mode == "keyword_toko" else (
        [keyword] if keyword else [])
    if mode == "keyword_toko":
        keyword = ", ".join(daftar_kw)
    use_gemini = bool(params.get("use_gemini", False))
    gemini_api_key = str(params.get("gemini_api_key", "") or "").strip()
    headless = bool(params.get("headless", False))
    engine = params.get("engine", "camoufox")
    manual = (engine == "my_chrome")  # captcha bisa diselesaikan manual di jendela Chrome
    proxy = _build_proxy(params)
    metode = params.get("metode_median") or mp_harga.METODE_DEFAULT
    if metode not in mp_harga.METODE_MEDIAN:
        metode = mp_harga.METODE_DEFAULT
    # Varian hanya dibaca bila diminta: satu produk = satu halaman tambahan.
    baca_varian = bool(params.get("baca_varian", mode == "keyword_toko"))

    if engine == "my_chrome":
        cb(2, "🔗 Engine: Chrome Anda (sesi login)", 0)
    if proxy:
        cb(2, f"🛡 Proxy aktif: {proxy['server']}", 0)

    all_results = []
    sebab_per_toko = []

    run_id = datetime.now().strftime("%Y%m%d_%H%M%S")
    try:
        db.mp_run_start(run_id, mode=mode, kueri=keyword, engine=engine,
                        store_ids=",".join(store_ids))
    except Exception:
        pass

    # ── MODE TOKO / KEYWORD+TOKO ──
    if mode in ("toko", "keyword_toko"):
        is_kw = (mode == "keyword_toko")
        if is_kw and not keyword:
            cb(100, "❌ Keyword kosong untuk mode Keyword + Toko.", 0)
            return None
        stores = load_stores()
        selected = [s for s in stores if s.get("id") in store_ids]
        if not selected:
            cb(100, "❌ Tidak ada toko dipilih. Tambah/pilih toko dulu.", 0)
            return None
        kw_run = daftar_kw if is_kw else [""]
        cb(5, f"Mode {'KEYWORD+TOKO' if is_kw else 'TOKO'}: {len(selected)} toko dipilih"
              + (f", {len(kw_run)} kata kunci: {keyword}" if is_kw else ""), 0)
        if semua:
            cb(5, "Mode SEMUA PRODUK: semua halaman dibaca sampai habis "
                  f"(maks {MAKS_SEMUA} per toko per kata kunci) — bisa lama "
                  "untuk banyak toko", 0)

        # Satu Pacer dipakai bersama seluruh toko dalam run ini: rem-nya menghitung
        # request kumulatif, jadi memberi tiap toko Pacer sendiri justru menghapus
        # gunanya. Selama ini web app memanggil panen_toko tanpa pacer sama sekali.
        # Anggaran request ikut jumlah pasangan toko × kata kunci; jeda antar-
        # request dan rem gagal beruntun (yang melindungi akun) tidak berubah.
        n_pasang = len(selected) * len(kw_run)
        if semua:
            maks_req = 120 + 60 * n_pasang
        elif len(kw_run) > 1:
            maks_req = 120 + 15 * n_pasang
        else:
            maks_req = 120
        pacer = mp_session.Pacer(maks_req=maks_req)
        # Dedup antar kata kunci dalam run ini: {(store_id, url_kunci): kata kunci}.
        sudah = {}
        # Leksikon dibangun SEKALI per run — membacanya dari DB untuk tiap toko
        # hanya memperlambat tanpa mengubah hasil.
        lex = None
        if is_kw:
            try:
                lex = mp_lexicon.bangun_dari_db()
            except Exception:
                lex = mp_lexicon.Lexicon()
        if baca_varian:
            cb(6, f"Varian produk ikut dibaca (maks {mp_varian.MAKS_PRODUK} produk "
                  f"per toko) — lebih lambat, tapi 8GB/16GB terpisah harganya", 0)

        async with _browser_session(headless, proxy, cb, engine) as page:
            total = len(selected)
            langkah = 0
            berhenti_run = False
            for idx, store in enumerate(selected):
                n_toko_ini = 0
                for kw in kw_run:
                    if should_stop and should_stop():
                        cb(None, "⏹ Dihentikan user — hasil sementara tetap disimpan.", 0)
                        berhenti_run = True
                        break
                    rem = pacer.harus_berhenti()
                    if rem:
                        cb(None, f"⏹ Pacer: {rem}", 0)
                        sebab_per_toko.append(("(rem pacer)", rem))
                        berhenti_run = True
                        break
                    base = 8 + int(langkah / n_pasang * 80)
                    res, sebab = await _scrape_store(
                        page, store, max_results, cb, base, manual,
                        keyword=kw, berhenti=should_stop,
                        pacer=pacer, run_id=run_id, lex=lex, baca_varian=baca_varian,
                        semua=semua, sudah=sudah)
                    langkah += 1
                    all_results.extend(res)
                    n_toko_ini += len(res)
                    if sebab:
                        nama_s = store.get("nama") or store.get("id")
                        sebab_per_toko.append(
                            (f"{nama_s} '{kw}'" if len(kw_run) > 1 else nama_s, sebab))
                    if len(kw_run) > 1:
                        cb(8 + int(langkah / n_pasang * 80),
                           f"  [{store['nama']}] kata kunci '{kw}' selesai "
                           f"({len(res)} produk baru)", len(all_results))
                        await _random_delay(2.0, 4.0)
                if berhenti_run:
                    break
                cb(8 + int(langkah / n_pasang * 80),
                   f"[{idx + 1}/{total}] Toko '{store['nama']}' selesai ({n_toko_ini} produk)",
                   len(all_results))
                await _random_delay(3.0, 6.0)

    # ── MODE PRODUK ──
    else:
        if not keyword:
            cb(100, "❌ Keyword kosong.", 0)
            return None

        marketplaces = [s for s in sources if s in ("tokopedia", "shopee")]
        if marketplaces:
            async with _browser_session(headless, proxy, cb, engine) as page:
                step = 70 // max(len(marketplaces), 1)
                for i, plat in enumerate(marketplaces):
                    base = 5 + i * step
                    cb(base, f"Memulai {plat.title()}: '{keyword}'", len(all_results))
                    res = await _scrape_search(page, plat, keyword, max_results, cb, base, manual)
                    all_results.extend(res)
                    cb(base + step, f"{plat.title()} selesai: {len(res)} produk", len(all_results))
                    await _random_delay(2.0, 4.0)

        if "custom" in sources and custom_url:
            res = await _scrape_custom_url(custom_url, custom_sel_harga, custom_sel_nama,
                                           headless, proxy, cb, engine)
            all_results.extend(res)

        if use_gemini and gemini_api_key:
            cb(93, f"Gemini AI: mencari harga '{keyword}'...", len(all_results))
            g = await _gemini_pricing(keyword, sources, max_results, gemini_api_key, cb)
            all_results.extend(g)
        elif use_gemini and not gemini_api_key:
            cb(93, "⚠ Gemini dilewati — API key tidak diisi", len(all_results))

    if not all_results:
        try:
            db.mp_run_finish(run_id, total=0)
        except Exception:
            pass
        return _lapor_nol(sebab_per_toko, cb)

    cb(96, f"Total {len(all_results)} produk. Menyusun perbandingan harga "
           f"({mp_harga.METODE_MEDIAN[metode].lower()})...", len(all_results))
    all_results = mp_api.buang_dobel(all_results)
    all_results = _build_comparison(all_results, metode=metode, run_id=run_id)
    n_toko = len({r.get("store_id") or r.get("toko") for r in all_results})
    n_berubah = len(_perubahan(all_results))
    if n_berubah:
        cb(97, f"📈 {n_berubah} harga berubah sejak panen sebelumnya — lihat sheet "
               f"'Perubahan Harga'", len(all_results))
    berkas = _write_excel(all_results, cb, meta={
        "run_id": run_id, "mode": mode, "keyword": keyword, "metode": metode,
        "store_ids": store_ids, "baca_varian": baca_varian, "n_toko": n_toko,
        "kata_kunci": daftar_kw, "semua": semua})
    try:
        db.mp_run_finish(run_id, total=len(all_results), filename=berkas or "")
    except Exception:
        pass
    return berkas


def run_price_comparison(params: dict, callback, should_stop=None) -> str:
    """Tiga parameter disengaja: app.py:_terima_should_stop memeriksa signature,
    dan hanya dengan >=3 parameter tombol Stop di UI ikut hidup."""
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())
    return asyncio.run(_async_main(params, callback, should_stop))


# ─── Cek Harga: tanya DB, bukan buka browser ──────────────────────────────────

def cek_harga(kueri, store_ids=None, modal=None, kunci=None,
              fee_persen=None, biaya_tetap=None, margin_target=None,
              metode=None) -> dict:
    """Jawab "harga saya baiknya pasang berapa?" dari data yang SUDAH dipanen.

    Sengaja tidak menyentuh browser sama sekali. Mengubah modal atau persentase
    biaya seharusnya tidak pernah memicu scraping ulang — user akan mengutak-atik
    angka itu berkali-kali, dan menunggu Chrome tiap kali membuat fiturnya tidak
    terpakai. Panen dijalankan terpisah lewat tombol scraping yang sudah ada.
    """
    kueri = str(kueri or "").strip()
    if not kueri:
        return {"ok": False, "error": "Ketik dulu nama produknya."}

    produk = db.mp_products_semua(store_ids=store_ids or None)
    if not produk:
        return {"ok": False, "error":
                "Belum ada produk tersimpan. Jalankan scraping toko dulu "
                "(mode Toko), lalu kembali ke sini."}
    # Listing yang sudah dipecah per varian tidak boleh ikut lagi sebagai baris
    # induk — harganya cuma salinan salah satu varian.
    induk = {p.get("parent_key") for p in produk if p.get("parent_key")}
    if induk:
        produk = [p for p in produk if p.get("product_key") not in induk]
    produk = mp_api.buang_dobel(produk)
    metode = metode if metode in mp_harga.METODE_MEDIAN else mp_harga.METODE_DEFAULT

    lex = mp_lexicon.bangun_dari_db(store_ids=store_ids or None)
    grup = mp_match.cari_dan_kelompokkan(kueri, produk, lex)
    if not grup:
        return {"ok": False, "error":
                f"Tidak ada produk yang cocok dengan '{kueri}' di "
                f"{len(produk)} produk tersimpan.",
                "n_produk_dicek": len(produk)}

    # Varian yang dipilih user; kalau belum memilih, ambil yang pembandingnya
    # paling banyak — itu yang statistiknya paling bisa dipercaya.
    terpilih = next((g for g in grup if g["kunci"] == kunci), grup[0])

    platform = (terpilih["baris"][0].get("platform") or "tokopedia").lower()
    biaya = db.mp_biaya(platform)
    fee = biaya["fee_persen"] if fee_persen is None else float(fee_persen)
    tetap = biaya["biaya_tetap"] if biaya_tetap is None else int(biaya_tetap)
    margin = (mp_harga.MARGIN_MIN if margin_target is None
              else float(margin_target) / 100)

    # Modal: dari input, atau dari yang pernah disimpan untuk produk kita.
    if modal in (None, "", 0):
        modal = None
        for b in terpilih["baris"]:
            if b.get("is_own"):
                m = db.mp_get_modal(b.get("product_key"))
                if m and m.get("modal"):
                    modal = int(m["modal"])
                    break

    hasil = mp_harga.analisa(terpilih, modal=modal, fee_persen=fee,
                             biaya_tetap=tetap, margin_target=margin,
                             metode=metode)
    hasil["metode"] = metode
    hasil["metode_label"] = mp_harga.METODE_MEDIAN[metode]

    # Riwayat: harga snapshot sebelum yang terakhir, untuk badge naik/turun.
    try:
        kunci_baris = [b.get("product_key") for b in terpilih["baris"]]
        semua_riwayat = db.mp_riwayat_banyak(kunci_baris, per_produk=2)
    except Exception:
        semua_riwayat = {}
    for b in terpilih["baris"]:
        r = semua_riwayat.get(b.get("product_key")) or []
        if len(r) >= 2 and r[1]["harga"]:
            b["harga_sebelumnya"] = r[1]["harga"]
            b["perubahan"] = int(r[0]["harga"]) - int(r[1]["harga"])
            b["tgl_harga_sebelumnya"] = r[1]["captured_at"]
    hasil["ok"] = True
    hasil["kueri"] = kueri
    hasil["kunci"] = terpilih["kunci"]
    hasil["platform"] = platform

    # Status per toko. "Toko ini tidak menjualnya" adalah jawaban yang sah, tapi
    # hanya kalau dikatakan — kalau tokonya cuma hilang diam-diam dari tabel,
    # user tidak bisa membedakannya dari panen yang gagal.
    punya = {b.get("store_id") for b in terpilih["baris"]}
    hasil["toko_status"] = [
        {"store_id": s["id"], "nama": s.get("nama") or s.get("username"),
         "is_own": int(bool(s.get("is_own"))),
         "punya": s["id"] in punya,
         "n_produk_tersimpan": sum(
             1 for p in produk if p.get("store_id") == s["id"]),
         "last_error": s.get("last_error") or ""}
        for s in db.mp_stores(hanya_aktif=False)
        if s.get("platform") == platform
        and (not store_ids or s["id"] in store_ids)
    ]
    hasil["ringkasan"] = mp_harga.ringkas_kalimat(hasil)
    hasil["varian"] = [
        {"kunci": g["kunci"], "label": g["label"], "n_toko": g["n_toko"],
         "n_produk": g["n_produk"], "harga_min": g["harga_min"],
         "harga_maks": g["harga_maks"], "punya_sendiri": g["punya_sendiri"],
         "dipilih": g["kunci"] == terpilih["kunci"]}
        for g in grup
    ]
    return hasil


def gaya_toko(store_id) -> dict:
    """Ringkasan cara toko ini menulis judul produknya."""
    produk = db.mp_products_semua(store_ids=[store_id] if store_id else None)
    judul = [p.get("nama_produk") or "" for p in produk]
    terjual = [p.get("terjual") or 0 for p in produk]
    gaya = mp_lexicon.ringkas_gaya(judul, terjual)
    return {"ok": True, "store_id": store_id, "gaya": gaya,
            "kalimat": mp_lexicon.kalimat_gaya(gaya)}


# ─── Grup toko & saran kata kunci ─────────────────────────────────────────────

def grup_list() -> list:
    """Daftar grup, dengan id toko yang sudah tidak ada dibuang."""
    ada = {s.get("id") for s in load_stores()}
    keluar = []
    for g in db.mp_grup_list():
        g["store_ids"] = [i for i in g.get("store_ids") or [] if i in ada]
        keluar.append(g)
    return keluar


def grup_simpan(nama, store_ids=None, kata_kunci=None, grup_id=None) -> dict:
    ada = {s.get("id") for s in load_stores()}
    ids = [i for i in (store_ids or []) if i in ada]
    return db.mp_grup_simpan(nama, ids, pecah_kata_kunci(kata_kunci or []),
                             grup_id=grup_id)


# Token yang tidak pernah layak jadi kata kunci walau sering muncul di judul.
_SARAN_BUANG = {
    "up", "to", "with", "for", "and", "dan", "the", "new", "baru", "original",
    "ori", "resmi", "garansi", "official", "box", "tray", "fan", "pc", "gaming",
    "oc", "edition", "series", "seri", "version", "ver", "pro", "plus", "dual",
    "triple", "white", "black", "putih", "hitam", "x2", "x3", "x4", "3x", "2x",
    "barang", "ready", "stock", "stok", "promo", "murah", "cuci", "gudang",
    "ms", "nh", "be", "gt", "sp3", "am4", "am5", "ddr4", "ddr5", "gddr6",
    "gddr7", "gddr5", "gddr6x", "ii", "iii", "iv", "point", "gold", "spirit",
}
# Spesifikasi yang layak jadi kata kunci (RAM/SSD jarang punya kode model).
_SARAN_SPEK = re.compile(r"^(ddr\d|gen\d|pcie\d|\d+(gb|tb))$")
_SERI_ANGKA = re.compile(r"^(ryzen|core|i|ultra|athlon|xeon)(\d)$")


def _token_seri(tok):
    """'ryzen5' → 'ryzen', 'i5' tetap 'i5'. None bila bukan calon kata seri."""
    if not tok or tok in _SARAN_BUANG or tok in mp_api._KATA_KATEGORI:
        return None
    m = _SERI_ANGKA.match(tok)
    if m:
        return tok if m.group(1) == "i" else m.group(1)
    if not tok.isalpha() or len(tok) < 2 or len(tok) > 10:
        return None
    return tok


def _konsep(teks_atau_token):
    from . import mp_cari
    tok = (mp_lexicon.normalisasi(teks_atau_token)
           if isinstance(teks_atau_token, str) else teks_atau_token)
    return mp_cari._konsep_semua(tok), mp_cari._konsep_kepala(tok)


def saran_kata_kunci(nama="", store_ids=None, kata_kunci=None, batas=12) -> dict:
    """Saran kata kunci untuk sebuah grup, dari data yang SUDAH tersimpan.

    a. Judul produk toko grup yang cocok dengan nama grup (lewat konsep kategori:
       "VGA" → judul yang dipimpin geforce/rtx/radeon) atau kata kunci yang ada.
    b. Dari judul itu: kata SERI (token yang langsung diikuti kode model — rtx,
       rx, i5, ryzen) dan KELUARGA model teratas (5090, 5060). Diurutkan menurut
       jumlah toko, lalu jumlah produk.
    c. Belum ada data (toko baru) → kata dari nama etalase yang cocok dengan
       nama grup ("VGA NVIDIA GEFORCE" → nvidia, geforce).
    Tidak membuka browser.
    """
    from . import mp_cari
    nama = str(nama or "").strip()
    kk = pecah_kata_kunci(kata_kunci or [])
    # Kata yang sudah ada di kolom kata kunci atau di nama grup tidak disarankan.
    sudah_ada = {k.lower() for k in kk} | set(mp_lexicon.normalisasi(nama))
    ids = [i for i in (store_ids or []) if i] or None

    produk = db.mp_products_semua(store_ids=ids)
    # Listing yang sudah dipecah per varian cukup diwakili satu kali.
    induk = {p.get("parent_key") for p in produk if p.get("parent_key")}
    produk = [p for p in produk if p.get("product_key") not in induk
              and not p.get("parent_key")]

    konsep_grup, _ = _konsep(nama) if nama else (set(), None)
    relevan, lihat = [], set()
    if konsep_grup:
        for p in produk:
            _, kepala = _konsep(p.get("nama_produk") or "")
            if kepala in konsep_grup:
                relevan.append(p)
                lihat.add(p.get("product_key"))
    if kk or (nama and not konsep_grup):
        try:
            lex = mp_lexicon.bangun_dari_db(store_ids=ids)
        except Exception:
            lex = mp_lexicon.Lexicon()
        for q in (kk or [nama]):
            for p in mp_api.saring_keyword([dict(x) for x in produk], q, lex):
                if p.get("product_key") not in lihat:
                    lihat.add(p.get("product_key"))
                    relevan.append(p)
    if not relevan and not nama and not kk:
        relevan = produk

    # PC rakitan / paket menyebut prosesor DAN VGA sekaligus — kalau ikut
    # dihitung, grup "processor" disarankan 'rtx 5060'.
    def bundel(p):
        judul = (p.get("nama_produk") or "").lower()
        if mp_api._BUNDEL_RE.search(judul):
            return True
        tok = mp_lexicon.normalisasi(judul)
        kel = {mp_lexicon.keluarga(t) for t in tok if mp_lexicon.kelas(t) == "model"}
        return len(kel - {None}) > 1
    relevan = [p for p in relevan if not bundel(p)]

    seri_n, seri_toko = {}, {}
    model_n, model_toko = {}, {}
    spek_n, spek_toko = {}, {}
    for p in relevan:
        tok = mp_lexicon.normalisasi(p.get("nama_produk") or "")
        toko = p.get("store_id") or "?"
        dilihat_seri, dilihat_model = set(), set()
        for t in set(tok):
            if _SARAN_SPEK.match(t):
                spek_n[t] = spek_n.get(t, 0) + 1
                spek_toko.setdefault(t, set()).add(toko)
        for i in range(len(tok) - 1):
            if mp_lexicon.kelas(tok[i + 1]) != "model":
                continue
            seri = _token_seri(tok[i])
            if not seri or mp_lexicon.kelas(tok[i]) == "model":
                continue
            dilihat_seri.add(seri)
            m = re.search(r"\d{3,5}", tok[i + 1])
            # Keluarga hanya dari pasangan seri+model ("rtx 5090"), supaya
            # nomor acak di judul (kapasitas, kode toko) tidak ikut disarankan.
            if m and not mp_lexicon._RE_TAHUN.match(m.group(0)):
                dilihat_model.add(m.group(0))
        for t in dilihat_seri:
            seri_n[t] = seri_n.get(t, 0) + 1
            seri_toko.setdefault(t, set()).add(toko)
        for t in dilihat_model:
            model_n[t] = model_n.get(t, 0) + 1
            model_toko.setdefault(t, set()).add(toko)

    def rangking(n, toko, jenis, min_produk):
        keluar = []
        for t, jml in n.items():
            if jml < min_produk or t.lower() in sudah_ada:
                continue
            # Nomor 3 digit (rx 580, ultra 255) sah, tapi bisa juga ukuran
            # radiator 360/140 — butuh bukti lebih banyak.
            if jenis == "model" and len(t) == 3 and jml < 3:
                continue
            keluar.append({"kata": t, "jenis": jenis, "n_produk": jml,
                           "n_toko": len(toko[t])})
        keluar.sort(key=lambda x: (-x["n_toko"], -x["n_produk"], x["kata"]))
        return keluar[:batas]

    saran_seri = rangking(seri_n, seri_toko, "seri", 2)
    saran = saran_seri + rangking(model_n, model_toko, "model", 2)
    if len(saran_seri) < 3:
        saran += rangking(spek_n, spek_toko, "spek", 3)[:8]

    sumber = "produk"
    if not saran and nama:
        # c. Toko baru tanpa produk tersimpan: pakai nama etalasenya.
        sumber = "etalase"
        kata_n, kata_toko = {}, {}
        lex = mp_lexicon.Lexicon()
        for sid in (ids or [s.get("id") for s in load_stores()]):
            try:
                etalase = db.mp_etalase_list(sid)
            except Exception:
                etalase = []
            for e in mp_cari.pilih_etalase(nama, etalase, lex, maks=5):
                dilihat = set()
                for t in mp_lexicon.normalisasi(e.get("nama") or ""):
                    t2 = _token_seri(t)
                    if t2 and t2 not in konsep_grup and t2 != nama.lower() \
                            and not mp_cari._BUNDEL_RE.search(t2):
                        dilihat.add(t2)
                for t in dilihat:
                    kata_n[t] = kata_n.get(t, 0) + 1
                    kata_toko.setdefault(t, set()).add(sid)
        saran = rangking(kata_n, kata_toko, "etalase", 1)

    return {"ok": True, "nama": nama, "sumber": sumber, "saran": saran,
            "n_produk_dicek": len(relevan)}

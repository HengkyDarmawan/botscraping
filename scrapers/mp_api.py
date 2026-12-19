"""
scrapers/mp_api.py — Tier 0: panen produk lewat API internal marketplace
========================================================================
Dipanggil dari halaman marketplace yang SUDAH LOGIN (lihat mp_session), jadi
kebal terhadap perubahan nama class CSS — masalah yang selama ini membuat
selector Shopee di scrapers/pricing.py mati diam-diam.

Setiap fungsi mengembalikan `(rows, galat)`. `galat` kosong berarti sukses;
kalau terisi, pemanggil turun ke tier DOM. Tidak ada exception yang bocor.

Uji cepat tanpa menjalankan web app:
    python -m scrapers.mp_api --platform shopee --username jayapc
    python -m scrapers.mp_api --cek-login
"""
import asyncio
import contextlib
import json
import re
import sys
import urllib.parse

from . import mp_endpoints as EP
from . import mp_session as S


def _cetak(msg):
    """Cetak ke konsol tanpa peduli code page Windows.

    Konsol Windows default cp1252 dan melempar UnicodeEncodeError begitu bertemu
    emoji — yang dipakai di hampir semua pesan log kita. Diam-diam mengganti
    karakter jauh lebih baik daripada scraper mati di tengah jalan.
    """
    try:
        print(msg, flush=True)
    except UnicodeEncodeError:
        enc = getattr(sys.stdout, "encoding", None) or "ascii"
        print(str(msg).encode(enc, "replace").decode(enc), flush=True)


def _cb_konsol(pct, msg, found=0):
    _cetak(msg)


def _int(v, default=0):
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


def username_dari_url(platform, url):
    """Ambil slug toko dari URL. 'https://shopee.co.id/jayapc?x=1' → 'jayapc'."""
    teks = str(url or "").strip()
    if not teks:
        return ""
    if not teks.startswith("http"):
        return teks.strip("/").split("/")[0]
    try:
        jalur = urllib.parse.urlparse(teks).path.strip("/")
    except Exception:
        return ""
    if not jalur:
        return ""
    bagian = jalur.split("/")[0]
    # Tokopedia kadang dipakai dengan awalan yang bukan nama toko.
    if platform == "tokopedia" and bagian in ("shop", "p", "find"):
        return jalur.split("/")[1] if len(jalur.split("/")) > 1 else ""
    return bagian


# ─── SHOPEE ───────────────────────────────────────────────────────────────────

async def shopee_resolve_shop(page, username, cb=None):
    """username → {'shop_id','nama','jumlah_produk'}. Wajib sebelum ambil produk."""
    if not await S.pastikan_origin(page, "shopee", cb):
        return None, "tidak bisa membuka shopee.co.id"
    url = EP.url("shopee", "shop_base", username=username)
    data, galat = await S.fetch_json(page, url)
    if galat:
        return None, f"get_shop_base gagal: {galat}"
    if not isinstance(data, dict):
        return None, "get_shop_base: respons bukan objek"

    d = data.get("data") or {}
    shop_id = d.get("shopid") or d.get("shop_id")
    if not shop_id:
        kunci = ", ".join(list(data.keys())[:6]) or "(kosong)"
        pesan = data.get("error_msg") or data.get("error") or ""
        return None, (f"shopid tidak ada di respons (kunci: {kunci}"
                      + (f"; pesan: {pesan}" if pesan else "") + ")")
    return {
        "shop_id": str(shop_id),
        "nama": (d.get("name") or username or "").strip(),
        "jumlah_produk": _int(d.get("item_count")),
    }, ""


def _shopee_normalisasi(raw, shop_id, sumber="api"):
    """Satu item API Shopee → record produk kita.

    Menangani dua bentuk respons yang pernah dipakai Shopee sekaligus, karena
    keduanya masih bisa muncul tergantung endpoint mana yang menjawab.
    """
    if not isinstance(raw, dict):
        return None
    d = (raw.get("item_basic")
         or (raw.get("item_card") or {}).get("item_data")
         or raw)
    item_id = d.get("itemid") or d.get("item_id")
    if not item_id:
        return None

    skala = EP.skala_harga("shopee")
    harga = _int(d.get("price") or d.get("price_min")) // skala
    coret = _int(d.get("price_before_discount")) // skala
    shopid = str(d.get("shopid") or d.get("shop_id") or shop_id)

    gambar = d.get("image") or ((d.get("images") or [None]) or [None])[0]
    rating = ((d.get("item_rating") or {}).get("rating_star")
              if isinstance(d.get("item_rating"), dict) else d.get("rating"))

    return {
        "platform": "shopee",
        "item_id": str(item_id),
        "shop_id": shopid,
        "product_key": f"shp:{shopid}:{item_id}",
        "nama_produk": (d.get("name") or "").strip(),
        "url": f"https://shopee.co.id/product/{shopid}/{item_id}",
        "image_url": (f"https://down-id.img.susercontent.com/file/{gambar}"
                      if gambar else ""),
        "harga": harga,
        "harga_coret": coret if coret > harga else 0,
        "diskon_persen": _int(d.get("raw_discount")),
        "rating": round(float(rating or 0), 2),
        "jumlah_ulasan": _int(d.get("cmt_count")),
        "terjual": _int(d.get("historical_sold") or d.get("sold")),
        "stok": _int(d.get("stock")),
        "lokasi": d.get("shop_location") or "",
        "sumber": sumber,
    }


def _ambil_daftar_item(data):
    """Cari array item di respons, apa pun nama kuncinya."""
    if not isinstance(data, dict):
        return None
    for kunci in ("items", "item", "data"):
        nilai = data.get(kunci)
        if isinstance(nilai, list):
            return nilai
        if isinstance(nilai, dict):
            for k2 in ("items", "item"):
                if isinstance(nilai.get(k2), list):
                    return nilai[k2]
    return None


def periksa_skala(rows, cb=None):
    """Peringatkan bila harga hasil pembagian terlihat mustahil.

    Konvensi micro-rupiah Shopee sudah lama stabil, tapi kalau berubah, gejalanya
    adalah seluruh laporan harga salah tanpa satu pun error. Lebih baik berisik.
    """
    harga = sorted(r["harga"] for r in rows if r.get("harga"))
    if not harga:
        return
    median = harga[len(harga) // 2]
    if median < 100 or median > 5_000_000_000:
        angka = f"{median:,}".replace(",", ".")   # hanya angkanya, bukan kalimatnya
        pesan = (f"⚠ Skala harga tampak janggal (median Rp {angka}). "
                 f"Cek satu produk di browser; bila beda, ubah 'harga_skala' "
                 f"di data/mp_endpoints.json.")
        if cb:
            cb(None, pesan, 0)
        else:
            _cetak(pesan)


async def shopee_produk_toko(page, shop_id, *, maks=60, per_halaman=30,
                             pacer=None, cb=None, berhenti=None):
    """Paginasi produk satu toko Shopee lewat API."""
    rows, offset, terlihat = [], 0, set()
    while len(rows) < maks:
        if berhenti and berhenti():
            break
        if pacer:
            alasan = pacer.harus_berhenti()
            if alasan:
                return rows, alasan
            await pacer.tunggu()

        limit = min(per_halaman, maks - len(rows))
        url = EP.url("shopee", "shop_items", shopid=shop_id,
                     limit=limit, offset=offset)
        data, galat = await S.fetch_json(page, url)
        if galat:
            if pacer:
                pacer.gagal(galat)
            return rows, (f"shop_items gagal di offset {offset}: {galat}"
                          if not rows else "")

        items = _ambil_daftar_item(data)
        if items is None:
            kunci = ", ".join(list(data.keys())[:8]) if isinstance(data, dict) else "?"
            return rows, f"struktur respons Shopee berubah (kunci: {kunci})"
        if not items:
            break

        for it in items:
            rec = _shopee_normalisasi(it, shop_id)
            if rec and rec["nama_produk"] and rec["product_key"] not in terlihat:
                terlihat.add(rec["product_key"])
                rows.append(rec)
        if pacer:
            pacer.sukses()
        if cb:
            cb(None, f"Shopee: {len(rows)} produk terkumpul...", len(rows))
        if len(items) < limit:
            break
        offset += limit

    periksa_skala(rows, cb)
    return rows[:maks], ""


async def shopee_cari_di_toko(page, shop_id, keyword, *, maks=60,
                              pacer=None, cb=None, berhenti=None):
    """Cari keyword DI DALAM satu toko Shopee.

    Menggantikan perilaku lama yang cuma membuka halaman toko lalu menyaring
    kartu yang kebetulan ter-render — praktis acak untuk toko besar.
    """
    rows, offset, terlihat = [], 0, set()
    q = urllib.parse.quote_plus(keyword)
    while len(rows) < maks:
        if berhenti and berhenti():
            break
        if pacer:
            alasan = pacer.harus_berhenti()
            if alasan:
                return rows, alasan
            await pacer.tunggu()

        limit = min(30, maks - len(rows))
        url = EP.url("shopee", "shop_search", shopid=shop_id, keyword=q,
                     limit=limit, offset=offset)
        data, galat = await S.fetch_json(page, url)
        if galat:
            if pacer:
                pacer.gagal(galat)
            return rows, f"shop_search gagal: {galat}"
        items = _ambil_daftar_item(data)
        if not items:
            break
        for it in items:
            rec = _shopee_normalisasi(it, shop_id)
            if rec and rec["nama_produk"] and rec["product_key"] not in terlihat:
                terlihat.add(rec["product_key"])
                rows.append(rec)
        if pacer:
            pacer.sukses()
        if len(items) < limit:
            break
        offset += limit
    return rows[:maks], ""


# ─── TOKOPEDIA ────────────────────────────────────────────────────────────────

async def _tokped_gql(page, op, variables, cb=None):
    body = json.dumps([{
        "operationName": op,
        "variables": variables,
        "query": EP.GQL[op],
    }])
    url = EP.url("tokopedia", "gql", op=op)
    return await S.fetch_json(page, url, method="POST", body=body, headers={
        "content-type": "application/json",
        "x-tkpd-akamai": "gqlGetShopProduct",
        "x-source": "tokopedia-lite",
        "x-device": "desktop",
        "x-tkpd-lite-service": "zeus",
    })


async def tokopedia_resolve_shop(page, username, cb=None):
    """username → shop_id. Dua cara, dari yang paling murah.

    Tokopedia paling sering berubah di antara semua endpoint di sini, jadi jalur
    cadangan lewat state yang tertanam di HTML bukan kemewahan — pada 14 Agustus
    justru itu satu-satunya yang jalan.
    """
    if not await S.pastikan_origin(page, "tokopedia", cb):
        return None, "tidak bisa membuka tokopedia.com"

    # 1) GraphQL — `fields`/`source` ikut dikirim persis seperti yang dipakai
    #    halaman toko sendiri; skema Tokopedia menolak input yang tidak lengkap.
    data, galat = await _tokped_gql(page, "ShopInfoCore", {"input": {
        "domain": username,
        "shopIDs": [0],
        "fields": ["core", "location", "status", "is_open"],
        "source": "shoppage",
    }}, cb)
    if not galat and isinstance(data, list) and data:
        try:
            inti = (data[0]["data"]["shopInfoByID"]["result"][0]
                    ["shopCore"])
            if inti.get("shopID"):
                return {"shop_id": str(inti["shopID"]),
                        "nama": inti.get("name") or username}, ""
        except (KeyError, IndexError, TypeError):
            pass

    # 2) Baca state yang ditanam di HTML halaman toko.
    #
    # `__NEXT_DATA__` sudah TIDAK ADA lagi di halaman toko Tokopedia (dibuktikan
    # atas `output/diag_jayapc_20260814_104429/page.html`: 0 kemunculan), jadi
    # cabang `getElementById` yang dulu ada di sini selalu gagal dan dibuang.
    # Yang sekarang hidup adalah cache Apollo yang diserialisasi ke dalam HTML:
    #   ...shopCore":{"domain":"jayapc","shopID":"243690","name":"Jaya PC"...
    # Regex atas `innerHTML` menemukannya — sudah diuji atas berkas itu.
    #
    # Kalau bisa, baca dari halaman yang SEDANG terbuka dulu: halaman daftar
    # produk memuat state yang sama, jadi navigasi ke `/{username}` sering tidak
    # perlu — dan setiap navigasi ekstra adalah satu kesempatan kena captcha.
    # Backslash opsional di dua tempat: state itu kadang tertanam apa adanya
    # (`"shopID":"243690"`) dan kadang sebagai string JS yang di-escape
    # (`\"shopID\":\"243690\"`). Satu pola menangani keduanya.
    js_shop_id = """() => {
        const m = document.documentElement.innerHTML
                  .match(/shopI[dD]\\\\?"\\s*:\\s*\\\\?"?(\\d{3,})/);
        return m ? m[1] : null;
    }"""
    try:
        shop_id = await page.evaluate(js_shop_id)
        if shop_id:
            return {"shop_id": str(shop_id), "nama": username}, ""
    except Exception:
        pass

    try:
        await page.goto(EP.url("tokopedia", "shop_page", username=username),
                        wait_until="domcontentloaded", timeout=60_000)
        await S.jeda(2.0, 3.5)
        shop_id = await page.evaluate(js_shop_id)
        if shop_id:
            return {"shop_id": str(shop_id), "nama": username}, ""
    except Exception as e:
        return None, f"gagal membuka halaman toko: {type(e).__name__}: {e}"

    return None, "shop_id Tokopedia tidak ditemukan (GraphQL & halaman toko gagal)"


_JS_ETALASE = """
() => {
  const out = [];
  for (const a of document.querySelectorAll('a[href*="/etalase/"]')) {
    const nama = (a.innerText || a.textContent || '').replace(/\\s+/g, ' ').trim();
    let href = a.getAttribute('href') || '';
    if (!href) continue;
    const m = href.match(/\\/etalase\\/([^/?#]+)/);
    if (!m) continue;
    const slug = m[1];
    if (out.some(o => o.slug === slug)) continue;
    out.push({slug: slug, nama: nama || slug, href: href});
  }
  return out;
}
"""

# Etalase bawaan Tokopedia, bukan kategori buatan penjual. Tidak berguna untuk
# mencocokkan produk dan hanya menambah request kalau ikut dipilih.
_ETALASE_SEMU = {"sold", "preorder", "all-products", "all-etalase"}


async def tokopedia_etalase(page, username, cb=None):
    """Daftar etalase (kategori buatan penjual) satu toko.

    Dipanen dari tab PRODUK, bukan beranda toko — probe 14 Agustus menunjukkan
    beranda `/jayapc` mengembalikan 0 tautan etalase sedangkan `/jayapc/product`
    memuat keempat puluhnya.
    """
    url = EP.url("tokopedia", "shop_product_page", username=username)
    try:
        if _lepas_query(page.url) != _lepas_query(url):
            await page.goto(url, wait_until="domcontentloaded", timeout=60_000)
            await S.jeda(2.0, 3.5)
        daftar = await page.evaluate(_JS_ETALASE)
    except Exception as e:
        return [], f"gagal membaca etalase: {type(e).__name__}: {e}"

    bersih = []
    for e in daftar or []:
        slug = (e.get("slug") or "").strip()
        if not slug or slug in _ETALASE_SEMU:
            continue
        nama = re.sub(r"^[-\s]+", "", e.get("nama") or slug)  # "- - VGA AMD" → "VGA AMD"
        bersih.append({"slug": slug, "nama": nama or slug,
                       "url": EP.origin("tokopedia") + (e.get("href") or "")})
    if cb:
        cb(None, f"  ↳ {len(bersih)} etalase ditemukan di toko '{username}'", 0)
    return bersih, ("" if bersih else "tidak ada etalase di halaman toko")


def _tokped_normalisasi(d, shop_id, username=""):
    if not isinstance(d, dict):
        return None
    pid = d.get("product_id") or d.get("productID") or d.get("id")
    if not pid:
        return None
    harga_teks = ((d.get("price") or {}).get("text_idr")
                  if isinstance(d.get("price"), dict) else d.get("price"))
    harga = _int(re.sub(r"[^\d]", "", str(harga_teks or "")))
    gambar = ((d.get("primary_image") or {}).get("original")
              if isinstance(d.get("primary_image"), dict) else "")
    kampanye = d.get("campaign") if isinstance(d.get("campaign"), dict) else {}
    coret = _int(re.sub(r"[^\d]", "", str(kampanye.get("original_price_fmt") or "")))
    stats = d.get("stats") if isinstance(d.get("stats"), dict) else {}
    # "Terjual" tidak lagi punya field sendiri; ia ikut sebagai label kartu
    # ("100+ terjual") di label_groups. Parser DOM sudah menangani bentuk itu.
    terjual = _int(d.get("sold"))
    if not terjual:
        from .mp_dom import _baca_terjual
        for lab in d.get("label_groups") or []:
            judul = (lab or {}).get("title") or ""
            if "terjual" in judul.lower():
                terjual = _baca_terjual(judul)
                break
    try:
        rating = float(stats.get("averageRating") or stats.get("rating")
                       or d.get("rating") or 0)
    except (TypeError, ValueError):
        rating = 0.0
    return {
        "platform": "tokopedia",
        "item_id": str(pid),
        "shop_id": str(shop_id),
        "product_key": f"tkp:{shop_id}:{pid}",
        "nama_produk": (d.get("name") or "").strip(),
        "url": (d.get("product_url") or "").split("?")[0],
        "image_url": gambar or "",
        "harga": harga,
        "harga_coret": coret if coret > harga else 0,
        "diskon_persen": _int(kampanye.get("discounted_percentage")),
        "rating": round(rating, 2),
        "jumlah_ulasan": _int(stats.get("reviewCount") or stats.get("countReview")),
        "terjual": terjual,
        "stok": 0,
        "lokasi": "",
        "sumber": "api",
    }


async def tokopedia_produk_toko(page, shop_id, *, maks=60, per_halaman=40,
                                keyword="", pacer=None, cb=None, berhenti=None):
    """Paginasi produk satu toko Tokopedia lewat GraphQL.

    `perPage` HARUS sama di setiap halaman. Tokopedia menghitung offset sebagai
    (page-1) × perPage; versi lama mengecilkan perPage di halaman terakhir
    (min(40, sisa)), sehingga halaman 3 dengan perPage 20 mengulang produk
    ke-41..60 — 20 baris dobel di file 'rtx' 3 November.
    """
    rows, halaman, terlihat = [], 1, set()
    per_page = max(1, min(per_halaman, maks))
    while len(rows) < maks:
        if berhenti and berhenti():
            break
        if pacer:
            alasan = pacer.harus_berhenti()
            if alasan:
                return rows, alasan
            await pacer.tunggu()

        data, galat = await _tokped_gql(page, "ShopProducts", {
            "source": "shop", "sid": str(shop_id), "page": halaman,
            "perPage": per_page,
            "keyword": keyword, "etalaseId": "etalase", "sort": 1,
            "usecase": "ace_get_shop_product_v2",
        }, cb)
        if galat:
            if pacer:
                pacer.gagal(galat)
            return rows, f"ShopProducts gagal: {galat}"
        try:
            blok = data[0]["data"]["GetShopProduct"]
            items = blok.get("data") or []
        except (KeyError, IndexError, TypeError):
            # Sebutkan pesan server-nya: "struktur berubah" saja tidak bisa
            # dibedakan dari skema query yang ditolak.
            pesan = ""
            with contextlib.suppress(Exception):
                pesan = "; ".join(e.get("message", "") for e in data[0].get("errors") or [])
            return rows, "struktur GraphQL Tokopedia berubah" + (f" ({pesan})" if pesan else "")
        if not items:
            break
        baru = 0
        for it in items:
            rec = _tokped_normalisasi(it, shop_id)
            # Respons Tokopedia sendiri kadang memuat produk yang sama dua kali.
            if rec and rec["nama_produk"] and rec["product_key"] not in terlihat:
                terlihat.add(rec["product_key"])
                rows.append(rec)
                baru += 1
        if pacer:
            pacer.sukses()
        if cb:
            cb(None, f"Tokopedia: halaman {halaman} → {len(rows)} produk "
                     f"terkumpul...", len(rows))
        # Halaman yang tidak menambah apa pun = sudah habis (atau server
        # mengulang halaman terakhir); berhenti supaya tidak berputar terus.
        if baru == 0 or len(items) < per_page:
            break
        halaman += 1
    return rows[:maks], ""


# ─── Dispatcher ───────────────────────────────────────────────────────────────

async def resolve_shop(page, platform, username, cb=None):
    if platform == "shopee":
        return await shopee_resolve_shop(page, username, cb)
    if platform == "tokopedia":
        return await tokopedia_resolve_shop(page, username, cb)
    return None, f"platform tidak dikenal: {platform}"


def _url_toko(store):
    """URL daftar produk toko.

    Untuk Tokopedia harus '/product' — terbukti lewat percobaan: '/product'
    merender 80+ kartu katalog, sedangkan '?tab=product' hanya 14 (widget
    etalase) dan '/etalase/all-products' nol.
    """
    platform = store.get("platform")
    url = (store.get("url") or "").rstrip("/")
    if platform == "tokopedia" and not url.endswith("/product"):
        url += "/product"
    return url


def _lepas_query(url):
    """URL tanpa query string & fragment, untuk membandingkan 'halaman yang sama'.

    Marketplace rutin menempelkan `?source=`/`#` sendiri setelah navigasi, jadi
    perbandingan string mentah akan mengira halaman berpindah padahal tidak.
    """
    return (url or "").split("?")[0].split("#")[0].rstrip("/")


def saring_keyword(rows, keyword, lex=None):
    """Baris yang benar-benar cocok keyword, memakai mesin pencocokan produk.

    Pengganti filter lama `keyword in nama` yang menuntut FRASA PERSIS: "VGA RTX"
    tidak pernah cocok ke "Zotac GeForce RTX 5060" walau jelas yang dicari.
    `mp_match.cari` paham kode model, spesifikasi, dan merek — dan tetap menolak
    5060 Ti saat yang dicari 5060.

    Kata kategori ("vga", "processor") jarang ada di judul, jadi tidak dipakai
    untuk mencocokkan. Perannya diganti: ia menandakan user mencari KOMPONEN,
    sehingga PC rakitan / paket bundling yang kebetulan memuat "RTX 5060"
    dibuang — kecuali user sendiri mengetik "rakitan"/"paket".
    """
    if not keyword:
        return list(rows or [])
    from . import mp_lexicon as LX
    from . import mp_match
    lex = lex or LX.Lexicon()
    kata = re.sub(r"\s+", " ", keyword).strip().split(" ")
    inti = [k for k in kata if k.lower() not in _KATA_KATEGORI]
    ada_kategori = bool(inti) and len(inti) < len(kata)
    kueri = " ".join(inti) if ada_kategori else keyword
    buang_bundel = ada_kategori and not _BUNDEL_RE.search(keyword.lower())
    keluar = []
    for r in mp_match.cari(kueri, rows or [], lex, batas=max(len(rows or []), 1)):
        model = r.pop("_model", None) or []
        for k in ("_skor", "_token"):
            r.pop(k, None)
        if buang_bundel:
            if _BUNDEL_RE.search((r.get("nama_produk") or "").lower()):
                continue
            # Kode model dari beberapa keluarga dalam satu judul ("R7 5700X |
            # RTX 5060 Ti") = PC rakitan, walau kata "rakitan" tidak ditulis.
            # Aturan yang sama dipakai mp_match untuk label "(paket/bundling)".
            if len({LX.keluarga(t) for t in model} - {None}) > 1:
                continue
        keluar.append(r)
    return keluar


def buang_dobel(rows):
    """Satu baris per produk per toko. Urutan asli dipertahankan.

    Identitas = toko + URL kanonik, aturan yang sama dengan `db.mp_upsert_product`.
    product_key saja tidak cukup: produk yang sama dipanen lewat DOM bernama
    'tkp:<username>:<hash>' dan lewat API 'tkp:<shop_id>:<id>'.
      • grup berisi baris varian → semua varian dipertahankan, listing induknya
        dibuang (harganya cuma salinan salah satu varian)
      • selain itu satu baris saja, utamakan yang berasal dari API
    """
    import db
    grup, urutan = {}, []
    for i, r in enumerate(rows or []):
        kunci_url = db.mp_url_kunci(r.get("url"))
        toko = r.get("store_id") or r.get("toko") or ""
        k = (toko, kunci_url) if kunci_url else ("key", r.get("product_key") or i)
        if k not in grup:
            grup[k] = []
            urutan.append(k)
        grup[k].append(r)

    def nilai(r):
        return (0 if str(r.get("sumber") or "").startswith("api") else 1,
                0 if r.get("harga") else 1)

    keluar = []
    for k in urutan:
        anggota = grup[k]
        varian = [r for r in anggota if r.get("parent_key")]
        if varian:
            pilih = varian
        else:
            pilih = [min(anggota, key=nilai)]
        lihat = set()
        for r in pilih:
            pk = r.get("product_key") or id(r)
            if pk not in lihat:
                lihat.add(pk)
                keluar.append(r)
    return keluar


# Barang rakitan/paket, bukan komponen satuan (pola sama dengan mp_cari).
_BUNDEL_RE = re.compile(r"\b(rakitan|paket|bundling|bundle|komplit|komputer set|"
                        r"pc built|built up|pc gaming|gaming pc)\b")


# Kata kategori yang sering diketik user tapi jarang ditulis di judul produk:
# "VGA RTX" → judulnya "Zotac GeForce RTX 5060". Pencarian toko marketplace
# mewajibkan SEMUA kata ada, jadi kata-kata ini membuat hasilnya nyaris kosong.
_KATA_KATEGORI = {"vga", "gpu", "processor", "prosesor", "cpu", "memory", "memori",
                  "ram",
                  "storage", "penyimpanan", "motherboard", "mainboard", "mobo",
                  "kartu", "grafis", "graphic", "card"}


def istilah_cari(keyword, lex=None, maks=3):
    """Kata kunci pencarian dalam toko, dari yang paling persis.

    1. keyword apa adanya
    2. keyword tanpa kata kategori ("VGA RTX" → "RTX")
    3. kode model / token kuat ("rtx 5060" → "5060") dari `mp_cari`
    Hasil semua istilah tetap disaring dengan keyword ASLI, jadi istilah yang
    lebih longgar hanya menambah recall, tidak menurunkan ketepatan.
    """
    keyword = re.sub(r"\s+", " ", str(keyword or "")).strip()
    if not keyword:
        return []
    keluar = [keyword]
    kata = keyword.split(" ")
    sisa = [k for k in kata if k.lower() not in _KATA_KATEGORI]
    if sisa and len(sisa) < len(kata):
        keluar.append(" ".join(sisa))
    try:
        from .mp_cari import _istilah_cari
        keluar += _istilah_cari(keyword, lex)
    except Exception:
        pass
    unik, lihat = [], set()
    for k in keluar:
        if k and k.lower() not in lihat:
            lihat.add(k.lower())
            unik.append(k)
    return unik[:maks]


def _url_cari_toko(store, keyword):
    """URL pencarian DI DALAM toko. None bila platform/toko tidak mendukung."""
    platform = store.get("platform")
    q = urllib.parse.quote_plus(keyword)
    if platform == "tokopedia":
        username = store.get("username") or username_dari_url(platform, store.get("url"))
        return EP.url("tokopedia", "shop_search", username=username, keyword=q)
    if platform == "shopee" and store.get("shop_id"):
        return f"{EP.origin('shopee')}/search?keyword={q}&shop={store['shop_id']}"
    return None


async def _panen_halaman(page, platform, store, maks, cb, berhenti=None,
                         pacer=None, maks_halaman=10):
    """Panen kartu di halaman yang sedang terbuka + halaman-halaman berikutnya.

    Muat sampai habis → panen → klik "halaman berikutnya" bila masih kurang.
    Navigasi `?page=N` sengaja tidak dipakai: pada tab produk Tokopedia
    parameter itu diabaikan dan mengembalikan halaman yang sama persis.
    """
    from . import mp_dom
    kumpul, terlihat, galat = [], set(), ""
    for halaman in range(1, maks_halaman + 1):
        if berhenti and berhenti():
            break
        await mp_dom.muat_semua_kartu(page, target=maks - len(kumpul), cb=cb)
        rows, galat = await mp_dom.panen_anchor(page, platform, store,
                                                maks=maks, cb=cb)
        baru = 0
        for r in rows:
            if r["product_key"] in terlihat:
                continue
            terlihat.add(r["product_key"])
            kumpul.append(r)
            baru += 1
        if cb and halaman > 1:
            cb(None, f"  ↳ halaman {halaman}: +{baru} produk baru "
                     f"(total {len(kumpul)})", 0)
        if len(kumpul) >= maks or baru == 0:
            break
        if pacer:
            await pacer.tunggu()
        if not await mp_dom.halaman_berikutnya(page, cb):
            break
        await S.jeda(2.0, 3.5)
    return kumpul, galat


async def panen_toko(store, page, *, maks=60, keyword="", sel=None,
                     pacer=None, cb=None, berhenti=None, lex=None, run_id=None,
                     semua=False):
    """Panen produk satu toko dengan beberapa lapis berjenjang.

    Return `(rows, sumber, sebab)`. `sumber` menyebut lapis mana yang berhasil
    ('api' / 'dom_cari' / 'etalase' / 'dom_anchor' / 'dom_selector') supaya log
    jujur — selama ini tidak ada cara tahu jalur mana yang dipakai, dan itulah
    kenapa 0-hasil kemarin butuh tebak-tebakan.

    Dengan `keyword`, yang dipanen adalah HASIL PENCARIAN di dalam toko, bukan
    halaman depan katalog yang lalu disaring frasa persis. Cara lama itu hanya
    melihat 10-80 produk teratas toko, jadi barang yang jelas dijual sering
    dilaporkan "tidak ada" (run 3 November: 'VGA RTX' → 0 dari 10 produk).

    `semua=True` = kumpulkan SEMUA produk yang cocok, lintas halaman: semua
    istilah pencarian dijalankan (tidak berhenti saat `maks` tercapai), API
    tidak dipotong 120, DOM sampai 40 halaman, dan etalase ikut berpindah
    halaman. `maks` tetap berlaku sebagai jaring pengaman.
    """
    from . import mp_dom
    platform = store.get("platform")
    username = store.get("username") or username_dari_url(platform, store.get("url"))
    nama = store.get("nama") or username
    sebab = []
    if keyword and lex is None:
        from . import mp_lexicon as LX
        try:
            lex = LX.bangun_dari_db()
        except Exception:
            lex = LX.Lexicon()

    def lapor(msg):
        if cb:
            cb(None, msg, 0)

    # Log per halaman API hanya untuk mode semua (bisa puluhan halaman).
    # Angka ketiga di-nol-kan: penghitung "Ditemukan" di UI dihitung run.
    cb_hal = (lambda pct, msg, n=0: lapor(f"  ↳ api: {msg}")) if semua else None
    maks_hal_dom = 40 if semua else 10

    # Navigasi sekali ke halaman toko. Lapis API pun butuh origin yang benar.
    # Untuk keyword, langsung buka halaman pencarian toko — origin-nya sama, dan
    # lapis DOM di bawah tidak perlu bernavigasi lagi bila API gagal.
    url = (_url_cari_toko(store, keyword) if keyword else None) or _url_toko(store)
    lapor(f"Toko '{nama}': membuka {url}")
    try:
        await page.goto(url, wait_until="domcontentloaded", timeout=60_000)
        await S.jeda(2.0, 3.5)
    except Exception as e:
        return [], "", f"gagal membuka halaman toko: {type(e).__name__}: {e}"

    kena, alasan = await S.kena_challenge(page)
    if kena:
        return [], "", f"terhalang verifikasi ({alasan})"

    # ── Lapis 0: API resmi situs ──
    shop_id = store.get("shop_id") or ""
    if not shop_id:
        info, galat = await resolve_shop(page, platform, username, cb)
        if info:
            shop_id = info.get("shop_id") or ""
            store["shop_id"] = shop_id
        else:
            sebab.append(f"resolve shop_id gagal: {galat}")
    if shop_id and keyword:
        # Beberapa istilah, berhenti begitu produk cocok sudah cukup.
        rows, terlihat, galat, sebelum = [], set(), "", 0
        for istilah in istilah_cari(keyword, lex):
            if berhenti and berhenti():
                break
            # Ambil lebih banyak dari target: hasil pencarian toko sering
            # dipimpin PC rakitan yang ikut menyebut "RAM DDR5 16GB", dan semua
            # itu tersaring. Satu halaman API = 40 produk, jadi murah.
            hasil, galat = await produk_toko(page, platform, shop_id,
                                             keyword=istilah,
                                             maks=(maks if semua else
                                                   min(max(maks * 3, 40), 120)),
                                             pacer=pacer, cb=cb_hal,
                                             berhenti=berhenti)
            if galat and not hasil:
                break
            baru = [r for r in hasil if r["product_key"] not in terlihat]
            terlihat.update(r["product_key"] for r in baru)
            sebelum += len(baru)
            cocok = saring_keyword(baru, keyword, lex)
            rows += cocok
            lapor(f"  ↳ api: cari '{istilah}' → {len(hasil)} hasil, "
                  f"{len(cocok)} cocok '{keyword}' (total {len(rows)})")
            if len(rows) >= maks:
                break
            if pacer and pacer.harus_berhenti():
                break
        if rows:
            galat = ""
        else:
            if sebelum:
                # Pencarian toko sudah dijalankan oleh server marketplace sendiri;
                # kalau tak satu pun cocok, mengulanginya lewat DOM tidak akan
                # menemukan hal lain — tinggal tangga etalase di bawah.
                sebab.append(f"api: {sebelum} hasil pencarian, tidak ada yang "
                             f"cocok '{keyword}'")
        if rows:
            return rows[:maks], "api", ""
        if galat:
            sebab.append(f"api: {galat}")
    elif shop_id:
        rows, galat = await produk_toko(page, platform, shop_id, maks=maks,
                                        pacer=pacer, cb=(cb_hal or cb),
                                        berhenti=berhenti)
        if rows:
            lapor(f"  ↳ api: {len(rows)} produk")
            return rows[:maks], "api", ""
        sebab.append(f"api: {galat or 'tidak mengembalikan produk'}")

    if berhenti and berhenti():
        return [], "", "dibatalkan user"

    # URL pencarian Shopee butuh shop_id, yang mungkin baru saja di-resolve.
    if keyword:
        url = _url_cari_toko(store, keyword) or url

    # Lapis 0 boleh berpindah halaman: `tokopedia_resolve_shop` membuka `/{username}`
    # untuk membaca shop_id dari state yang ditanam di HTML. Kalau tidak dikembalikan,
    # lapis anchor di bawah memanen beranda toko — yang memang tidak memuat kartu
    # produk. Itu persis penyebab tiga run 0-hasil pada 14 Agustus: `ringkas.txt`
    # mencatat `url final: /jayapc` padahal panen dimulai dari `/jayapc/product`.
    if _lepas_query(page.url) != _lepas_query(url):
        lapor(f"  ↳ halaman bergeser ke {page.url} — kembali ke {url}")
        try:
            await page.goto(url, wait_until="domcontentloaded", timeout=60_000)
            await S.jeda(2.0, 3.5)
        except Exception as e:
            return [], "", f"gagal kembali ke daftar produk: {type(e).__name__}: {e}"

    # ── Lapis 1: panen anchor (tidak bergantung nama class) ──
    kumpul, galat_anchor = await _panen_halaman(page, platform, store, maks, cb,
                                                berhenti=berhenti, pacer=pacer,
                                                maks_halaman=maks_hal_dom)
    if galat_anchor and not kumpul:
        sebab.append(f"anchor: {galat_anchor}")

    if keyword:
        sebelum = len(kumpul)
        kumpul = saring_keyword(kumpul, keyword, lex)
        lapor(f"  ↳ cari dalam toko '{keyword}': {sebelum} hasil → "
              f"{len(kumpul)} cocok")
        terlihat = {r["product_key"] for r in kumpul}
        for istilah in istilah_cari(keyword, lex)[1:]:
            if len(kumpul) >= maks or (berhenti and berhenti()):
                break
            url_lain = _url_cari_toko(store, istilah)
            if not url_lain:
                break
            try:
                await page.goto(url_lain, wait_until="domcontentloaded", timeout=60_000)
                await S.jeda(2.0, 3.5)
            except Exception:
                break
            tambahan, _ = await _panen_halaman(page, platform, store, maks, cb,
                                               berhenti=berhenti, pacer=pacer,
                                               maks_halaman=(10 if semua else 3))
            sebelum += len(tambahan)
            cocok = [r for r in saring_keyword(tambahan, keyword, lex)
                     if r["product_key"] not in terlihat]
            terlihat.update(r["product_key"] for r in cocok)
            kumpul += cocok
            lapor(f"  ↳ cari dalam toko '{istilah}': {len(tambahan)} hasil → "
                  f"{len(cocok)} cocok baru")
        if kumpul:
            return kumpul[:maks], "dom_cari", ""
        if sebelum:
            sebab.append(f"cari dalam toko: {sebelum} hasil, tidak ada yang "
                         f"cocok '{keyword}'")

        # ── Lapis 2 (keyword): etalase + kode model ──
        # Judul tiap toko ditulis semaunya, tapi etalase ("VGA NVIDIA") jauh
        # lebih seragam. `mp_cari` menyimpan produk yang dipanennya sendiri.
        if platform == "tokopedia" and not (berhenti and berhenti()):
            from . import mp_cari
            try:
                lap = await mp_cari.cari_di_toko(page, store, keyword, lex, cb,
                                                 run_id=run_id, pacer=pacer,
                                                 maks=maks, semua=semua)
            except Exception as e:
                lap = {"produk": [], "galat": f"{type(e).__name__}: {e}"}
            produk = lap.get("produk") or []
            for r in produk:
                for k in ("_skor", "_token", "_model"):
                    r.pop(k, None)
            if produk:
                return produk[:maks], "etalase", ""
            sebab.append("etalase & kode model: "
                         + (lap.get("galat") or "tidak ditemukan"))

        # Halaman pencarian yang terbaca normal tapi tanpa produk cocok berarti
        # toko ini memang tidak menjualnya — jawaban sah, bukan panen yang
        # rusak, jadi tidak perlu menulis folder diagnostik.
        if sebelum or not galat_anchor:
            return [], "", "; ".join(sebab) or f"tidak menjual '{keyword}'"
    elif kumpul:
        return kumpul[:maks], "dom_anchor", ""
    else:
        # ── Lapis 2: selector warisan ──
        rows, galat = await mp_dom.panen_selector(page, platform, store, sel,
                                                  maks=maks, cb=cb)
        if rows:
            return rows[:maks], "dom_selector", ""
        sebab.append(f"selector: {galat}")

    # Semua lapis gagal — simpan bukti, jangan biarkan user menebak.
    folder = await mp_dom.simpan_diagnostik(page, nama, sel, cb)
    return [], "", "; ".join(sebab) + (f" | bukti: {folder}" if folder else "")


async def produk_toko(page, platform, shop_id, *, keyword="", maks=60,
                      pacer=None, cb=None, berhenti=None):
    if platform == "shopee":
        if keyword:
            return await shopee_cari_di_toko(page, shop_id, keyword, maks=maks,
                                             pacer=pacer, cb=cb, berhenti=berhenti)
        return await shopee_produk_toko(page, shop_id, maks=maks, pacer=pacer,
                                        cb=cb, berhenti=berhenti)
    if platform == "tokopedia":
        return await tokopedia_produk_toko(page, shop_id, maks=maks, keyword=keyword,
                                           pacer=pacer, cb=cb, berhenti=berhenti)
    return [], f"platform tidak dikenal: {platform}"


# ─── Spike CLI (Fase 0) ───────────────────────────────────────────────────────

async def _spike(platform, username, keyword, maks):
    _cetak(f"\n=== SPIKE {platform} / {username} ===")
    async with S.chrome_login(_cb_konsol) as (context, page):
        info_login = await S.cek_login(context, page, platform, _cb_konsol)
        _cetak(f"Login: {info_login['login']} — {info_login['detail']}"
               + (f" (akun: {info_login['akun']})" if info_login.get("akun") else ""))
        if not info_login["login"]:
            _cetak("→ Login dulu di jendela Chrome, lalu ulangi perintah ini.")

        toko, galat = await resolve_shop(page, platform, username, _cb_konsol)
        if galat:
            _cetak(f"[GAGAL] resolve_shop: {galat}")
            return 1
        _cetak(f"[OK] shop_id={toko['shop_id']}  nama={toko.get('nama')}"
               f"  produk={toko.get('jumlah_produk', '?')}")

        pacer = S.Pacer(_cb_konsol)
        rows, galat = await produk_toko(page, platform, toko["shop_id"],
                                        keyword=keyword, maks=maks,
                                        pacer=pacer, cb=_cb_konsol)
        if galat:
            _cetak(f"[GAGAL] produk_toko: {galat}")
        _cetak(f"\n[OK] {len(rows)} produk. Tiga pertama:")
        for r in rows[:3]:
            _cetak(json.dumps(r, indent=2, ensure_ascii=False))
        return 0 if rows else 1


async def _spike_login():
    hasil = await S.cek_semua_login(cb=_cb_konsol)
    for h in hasil:
        tanda = "[OK]" if h["login"] else "[--]"
        _cetak(f"{tanda} {h['platform']}: {h['detail']}"
               + (f" (akun: {h['akun']})" if h.get("akun") else ""))


def main(argv=None):
    import argparse
    p = argparse.ArgumentParser(description="Spike API marketplace (Fase 0)")
    p.add_argument("--platform", default="shopee", choices=["shopee", "tokopedia"])
    p.add_argument("--username", help="slug toko, mis. jayapc")
    p.add_argument("--url", help="URL toko lengkap (alternatif --username)")
    p.add_argument("--keyword", default="", help="cari keyword di dalam toko")
    p.add_argument("--maks", type=int, default=10)
    p.add_argument("--cek-login", action="store_true", help="hanya cek status login")
    a = p.parse_args(argv)

    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())
        # Konsol Windows default cp1252; pesan log kita penuh emoji.
        with contextlib.suppress(Exception):
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    if a.cek_login:
        return asyncio.run(_spike_login()) or 0

    username = a.username or username_dari_url(a.platform, a.url or "")
    if not username:
        p.error("butuh --username atau --url")
    return asyncio.run(_spike(a.platform, username, a.keyword, a.maks))


if __name__ == "__main__":
    sys.exit(main() or 0)

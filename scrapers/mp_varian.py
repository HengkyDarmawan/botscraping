"""
mp_varian.py — baca VARIAN produk (8GB/16GB, "PC"/"PC + Pack Kayu", warna)
==========================================================================
Kartu katalog dan hasil pencarian hanya menampilkan SATU harga per listing —
biasanya varian termurah. Satu listing "RAM DDR5 8GB/16GB/32GB" karenanya
tercatat sebagai satu produk seharga varian 8GB, dan varian 16GB-nya tidak
pernah ikut dibandingkan. Itu sebabnya varian "tidak kebaca".

Modul ini membuka halaman detail untuk produk yang SUDAH lolos pencocokan
keyword (jumlahnya kecil), lalu memecah listing ber-varian menjadi satu baris
per varian. Tiap baris varian:
  • product_key = <kunci induk>:v<id varian>   — riwayat harga per varian
  • parent_key  = kunci listing induk
  • varian_toko = nama varian dari penjual ("16GB", "PC + Pack Kayu")
  • nama_produk = "<judul> — <nama varian>", supaya `mp_match` bisa memisahkan
    8GB dan 16GB ke kelompok yang berbeda.

Sumber data (dibuktikan atas toko enterkomputer, 3 November):
  Tokopedia — respons GraphQL `PDPMainInfo` yang dimuat halaman produk sendiri,
              komponen `new_variant_options` → `children[]`. Bila halaman
              dirender di server (tanpa request itu), datanya ada di cache Apollo
              yang ditanam di HTML dengan field yang sama.
  Shopee    — API `item_detail` (`/api/v4/pdp/get_pc`) → `models[]`.
"""
import asyncio
import contextlib
import json
import re

from . import mp_common as C
from . import mp_endpoints as EP
from . import mp_session as S

# Batas default produk yang dibuka halamannya per toko. Satu produk = satu
# navigasi; tanpa batas, keyword yang luas ("ram") bisa membuka ratusan halaman.
MAKS_PRODUK = 15

# Objek `children` di cache Apollo HTML. Urutan field-nya stabil karena dibuat
# dari query yang sama dengan respons GraphQL.
_POLA_CHILD_SSR = re.compile(
    r'"productID":"(\d+)","price":(\d+),"priceFmt":"[^"]*",'
    r'"slashPriceFmt":"([^"]*)".{0,300}?'
    r'"optionName":\{"type":"json","json":(\[[^\]]*\])\}'
    r'.{0,600}?"productURL":"([^"]*)"', re.S)


def _int(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return 0


def label_varian(nilai_opsi, judul=""):
    """Nama varian yang bisa dibaca dari daftar nilai opsi.

    Penjual sering mengisi dimensi pertama dengan nama produknya sendiri
    ("EK Gaming X Okemudin - Spectra 506 D5"), yang tidak membedakan apa-apa.
    Nilai panjang yang sudah termuat di judul dibuang; nilai pendek seperti
    "PC" tetap dipertahankan walau kebetulan juga ada di judul.
    """
    judul_kecil = (judul or "").lower()
    sisa = []
    for v in nilai_opsi or []:
        v = re.sub(r"\s+", " ", str(v or "")).strip()
        if not v:
            continue
        if len(v) >= 15 and v.lower() in judul_kecil:
            continue
        if v not in sisa:
            sisa.append(v)
    return " / ".join(sisa) or " / ".join(str(v) for v in nilai_opsi or [] if v)


def _rakit(induk, vid, harga, coret, nama_opsi, url="", stok=0):
    label = label_varian(nama_opsi, induk.get("nama_produk"))
    harga = _int(harga)
    coret = _int(coret)
    return dict(
        induk,
        product_key=f"{induk['product_key']}:v{vid}",
        parent_key=induk["product_key"],
        item_id=str(vid),
        nama_produk=f"{induk.get('nama_produk') or ''} — {label}".strip(" —"),
        varian_toko=label,
        url=(url or induk.get("url") or "").split("?")[0],
        harga=harga,
        harga_coret=coret if coret > harga else 0,
        diskon_persen=int(round((coret - harga) / coret * 100)) if coret > harga else 0,
        stok=_int(stok),
        sumber=f"{induk.get('sumber') or 'api'}+varian",
    )


def _dari_pdp_json(data, induk):
    """Respons PDPMainInfo → baris varian. [] bila produk tidak ber-varian."""
    root = data[0] if isinstance(data, list) and data else data
    try:
        komponen = next(iter((root.get("data") or {}).values())).get("components") or []
    except Exception:
        return []
    for k in komponen:
        if k.get("name") != "new_variant_options":
            continue
        blok = (k.get("data") or [{}])[0] or {}
        anak = blok.get("children") or []
        keluar = []
        for c in anak:
            stok = c.get("stock")
            stok = (stok or {}).get("stock") if isinstance(stok, dict) else stok
            keluar.append(_rakit(
                induk, c.get("productID"), c.get("price"),
                C.parse_harga(c.get("slashPriceFmt") or ""),
                c.get("optionName") or [], c.get("productURL"), stok))
        return keluar
    return []


def _dari_html(html, induk):
    keluar = []
    for m in _POLA_CHILD_SSR.finditer(html or ""):
        try:
            opsi = json.loads(m.group(4))
        except ValueError:
            opsi = []
        keluar.append(_rakit(induk, m.group(1), m.group(2),
                             C.parse_harga(m.group(3)), opsi,
                             m.group(5).encode().decode("unicode_escape", "ignore")))
    # Cache Apollo bisa memuat objek yang sama dua kali; pertahankan satu.
    unik = {}
    for r in keluar:
        unik.setdefault(r["product_key"], r)
    return list(unik.values())


async def varian_tokopedia(page, induk):
    """(baris_varian, galat). Membuka halaman produk sekali."""
    url = induk.get("url")
    if not url:
        return [], "url produk kosong"
    tangkap = []

    def dengar(resp):
        if "gql.tokopedia.com" in resp.url and "PDPMainInfo" in resp.url:
            tangkap.append(resp)

    page.on("response", dengar)
    try:
        await page.goto(url, wait_until="domcontentloaded", timeout=60_000)
        # Halaman yang dirender server sudah memuat varian di HTML — tidak perlu
        # menunggu. Selain itu, respons PDPMainInfo datang setelah DOM siap.
        if not tangkap:
            with contextlib.suppress(Exception):
                rows = _dari_html(await page.content(), induk)
                if rows:
                    return rows, ""
        for _ in range(12):
            if tangkap:
                break
            await asyncio.sleep(0.5)
        await S.jeda(0.5, 1.0)
    except Exception as e:
        return [], f"gagal membuka halaman produk: {type(e).__name__}"
    finally:
        with contextlib.suppress(Exception):
            page.remove_listener("response", dengar)

    kena, alasan = await S.kena_challenge(page)
    if kena:
        return [], f"terhalang verifikasi ({alasan})"

    for resp in tangkap:
        try:
            rows = _dari_pdp_json(await resp.json(), induk)
        except Exception:
            rows = []
        if rows:
            return rows, ""
    try:
        return _dari_html(await page.content(), induk), ""
    except Exception as e:
        return [], f"gagal membaca halaman: {type(e).__name__}"


async def varian_shopee(page, induk):
    shop_id, item_id = induk.get("shop_id"), induk.get("item_id")
    if not (shop_id and item_id):
        return [], "item_id/shop_id kosong"
    if not await S.pastikan_origin(page, "shopee"):
        return [], "tidak bisa membuka shopee.co.id"
    data, galat = await S.fetch_json(
        page, EP.url("shopee", "item_detail", itemid=item_id, shopid=shop_id))
    if galat:
        return [], galat
    d = (data or {}).get("data") or {}
    item = d.get("item") or d
    skala = EP.skala_harga("shopee")
    keluar = []
    for m in item.get("models") or []:
        keluar.append(_rakit(
            induk, m.get("modelid") or m.get("model_id"),
            _int(m.get("price")) // skala,
            _int(m.get("price_before_discount")) // skala,
            [m.get("name") or ""],
            induk.get("url"), m.get("stock") or m.get("normal_stock")))
    return keluar, ""


async def perluas_varian(page, rows, *, keyword="", lex=None, maks_produk=MAKS_PRODUK,
                         pacer=None, cb=None, berhenti=None):
    """Ganti listing ber-varian dengan baris per varian. Return (rows, n_varian).

    Listing tanpa varian, atau yang halamannya gagal dibaca, dipertahankan apa
    adanya — membaca varian adalah tambahan, tidak boleh menghilangkan data.
    """
    from .mp_api import saring_keyword

    keluar, n_varian, n_dibuka, n_cache = [], 0, 0, 0
    for rec in rows or []:
        if rec.get("parent_key"):
            keluar.append(rec)
            continue
        # Listing yang variannya sudah dibaca hari ini: pakai baris varian dari
        # DB, tanpa membuka halaman produknya lagi (dan tanpa memakan jatah
        # `maks_produk`, karena tidak ada navigasi).
        tersimpan = _varian_hari_ini(rec)
        if len(tersimpan) >= 2:
            varian = tersimpan
            if keyword:
                varian = saring_keyword(varian, keyword, lex) or varian
            keluar.extend(varian)
            n_varian += len(varian)
            n_cache += 1
            continue
        if (berhenti and berhenti()) or n_dibuka >= maks_produk:
            keluar.append(rec)
            continue
        if pacer:
            alasan = pacer.harus_berhenti()
            if alasan:
                keluar.append(rec)
                continue
            await pacer.tunggu()
        n_dibuka += 1
        platform = (rec.get("platform") or "").lower()
        if platform == "shopee":
            varian, galat = await varian_shopee(page, rec)
        else:
            varian, galat = await varian_tokopedia(page, rec)
        if galat and pacer:
            pacer.gagal(galat)
        elif pacer:
            pacer.sukses()

        harga_beda = {v["harga"] for v in varian if v.get("harga")}
        if len(varian) < 2:
            keluar.append(rec)
            continue
        if keyword:
            # Varian 8GB tidak cocok untuk keyword "ddr5 16gb" walau listing
            # induknya cocok — saring ulang per varian.
            cocok = saring_keyword(varian, keyword, lex)
            varian = cocok or varian
        keluar.extend(varian)
        n_varian += len(varian)
        if cb:
            cb(None, f"  ↳ varian: '{(rec.get('nama_produk') or '')[:40]}' → "
                     f"{len(varian)} varian ({len(harga_beda)} harga berbeda)", 0)
    if cb and n_cache:
        cb(None, f"  ↳ varian {n_cache} produk diambil dari bacaan hari ini "
                 f"(halaman produk tidak dibuka lagi)", 0)
    return keluar, n_varian


def _varian_hari_ini(rec):
    """Baris varian tersimpan hari ini untuk listing `rec`, dibentuk ulang
    seperti keluaran `_rakit` supaya bisa langsung dipakai pemanggil."""
    try:
        import db
        tersimpan = db.mp_varian_hari_ini(rec.get("product_key"))
    except Exception:
        return []
    keluar = []
    for v in tersimpan:
        baris = dict(rec)
        for k in ("product_key", "parent_key", "item_id", "nama_produk",
                  "varian_toko", "url", "harga", "harga_coret", "diskon_persen",
                  "stok", "sumber"):
            if v.get(k) is not None:
                baris[k] = v[k]
        baris["sumber"] = v.get("sumber") or f"{rec.get('sumber') or 'api'}+varian"
        keluar.append(baris)
    return keluar

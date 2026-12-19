"""
mapping/cocok.py — aturan pencocokan barang ↔ listing tanpa AI, validasi
kode, dan penjaga harga (spesifikasi <alur> langkah 4–7, <keyword>).

Semua fungsi di sini murni (tanpa jaringan/DB) supaya bisa diuji offline.

Istilah:
  • target   = barang di template + keyword-nya (kata wajib/terlarang, kapasitas).
  • saudara  = barang lain di sheet yang sama; dipakai untuk menemukan kata
               pembeda ("7100" vs "7100M", heatsink vs tanpa heatsink).
  • kandidat = satu VARIAN satu listing: {id, judul, varian, ...}.

Putusan aturan (langkah b): SAMA / BEDA / RAGU. RAGU diteruskan ke AI.
Fuzzy hanya MENGURUTKAN kandidat — tidak pernah memutuskan SAMA.
"""
import difflib
import re
import statistics

from . import teks as T

# ─── Normalisasi ──────────────────────────────────────────────────────────────

_GANTI = [
    (re.compile(r"\b(?:tanpa|non|bukan|no|without|w/o)[\s-]*heat\s*sink\b", re.I), " TANPAHEATSINK "),
    (re.compile(r"\bheat\s*sink\b", re.I), " HEATSINK "),
    (re.compile(r"\b(?:type|tipe)[\s-]*c\b", re.I), " USBC "),
    (re.compile(r"\busb[\s-]*c\b", re.I), " USBC "),
    (re.compile(r"\bqd[\s-]*oled\b", re.I), " QDOLED OLED "),
    (re.compile(r"\b(i[3579]|r[3579]|ryzen\s*[3579])-(\d)", re.I), r"\1 \2"),
    (re.compile(r"(\d+(?:[.,]\d+)?)\s*(tb|gb)\b", re.I), lambda m: f" {m.group(1).replace(',', '.')}{m.group(2)} "),
]
# Pemisah daftar ("1TB/2TB", "S24F320 | S24HG310") dipecah; tanda hubung &
# plus TIDAK dipecah, karena akhiran model ("XG27ACMES-W") adalah pembeda.
_PEMISAH = re.compile(r"[|/,;()\[\]{}\"'!?:]+")
_TOKEN = re.compile(r"[A-Z0-9]+(?:[-+.][A-Z0-9]+)*\+?")
_KAPASITAS = re.compile(r"^(\d+(?:\.\d+)?)(TB|GB)$")

_KONDISI_BURUK = [
    r"\bBEKAS\b", r"\bSECOND\b", r"\bSEKEN\b", r"\bREFURB\w*\b", r"\bRECONDITION\w*\b",
    r"\bDUS RUSAK\b", r"\bBOX RUSAK\b", r"\bEX DISPLAY\b", r"\bEKS DISPLAY\b", r"\bEXDISPLAY\b",
    r"\bUSED\b", r"\bMINUS\b",
]
_AKSESORI = r"(ENCLOSURE|CASING|CASE|BRACKET|KABEL|CABLE|ADAPTER|ADAPTOR|CONVERTER|" \
            r"SLEEVE|POUCH|PELINDUNG|SKIN|STAND|JASA|INSTALASI|SERVICE)"
_PAKET = r"\b(PAKET|BUNDLING|BUNDLE|RAKITAN|KOMPLIT)\b"


# Token berangka yang BUKAN kode model: ukuran M.2 (2230/2242/2280/22110),
# kecepatan/satuan (7250MB, 180HZ, 1MS, 1440P, 650W), generasi (GEN4).
_BUKAN_KODE = re.compile(r"^(2230|2242|2260|2280|22110|\d+(MB|MBPS|GBPS|HZ|MS|P|W|MM|INCH|IN)|"
                         r"GEN\d+|PCIE\d.*|USB\d.*|DDR\d+|20[0-9]{2})$")
_POLA_KODE = re.compile(r"^[A-Z]{0,4}\d{3,5}[A-Z]{0,3}$")


def kode_listing(tok):
    """Token yang berbentuk kode model (850X, 8100, SN7100, S32FG502 tidak — terlalu panjang
    huruf depannya; kode panjang ditangani lewat kata wajib)."""
    return [t for t in dict.fromkeys(tok)
            if _POLA_KODE.match(t) and not _KAPASITAS.match(t) and not _BUKAN_KODE.match(t)]


def normalisasi(teks):
    t = str(teks or "")
    for pola, ganti in _GANTI:
        t = pola.sub(ganti, t)
    t = _PEMISAH.sub(" ", t.upper())
    return " ".join(t.split())


def token(teks):
    return _TOKEN.findall(normalisasi(teks))


def kapasitas_gb(tok_atau_teks):
    """Kapasitas dalam GB dari token/teks (1TB = 1000GB; 512 ≠ 500 ≠ 480)."""
    toks = tok_atau_teks if isinstance(tok_atau_teks, list) else token(tok_atau_teks)
    hasil = set()
    for t in toks:
        m = _KAPASITAS.match(t)
        if m:
            n = float(m.group(1))
            hasil.add(int(round(n * 1000)) if m.group(2) == "TB" else int(round(n)))
    return hasil


def _frasa(kata):
    """Kata wajib/terlarang → list token (frasa "MY PASSPORT" = 2 token berurutan)."""
    return token(kata)


def _ada_frasa(frasa, tok, merek=""):
    if not frasa:
        return True
    n = len(frasa)
    for i in range(len(tok) - n + 1):
        if all(_token_cocok(frasa[j], tok[i + j], merek) for j in range(n)):
            return True
    return False


def _token_cocok(kode, tok, merek=""):
    """Token utuh. Pengecualian Samsung: awalan "L" + akhiran regional ("LS27FG502SEXXD")."""
    if kode == tok:
        return True
    if "SAMSUNG" in (merek or "").upper() and re.search(r"\d", kode) and len(kode) >= 5:
        return bool(re.fullmatch(rf"L?{re.escape(kode)}(?:[A-Z]{{0,3}}XX[A-Z]{{0,2}})?", tok))
    return False


def _bukan_kapasitas(frasa_list):
    return [f for f in frasa_list if not (len(f) == 1 and _KAPASITAS.match(f[0]))]


# ─── Target ───────────────────────────────────────────────────────────────────

def target_dari_keyword(produk, kw, sheet=""):
    """
    Barang template + baris keyword → target untuk dicocokkan.
    Tanpa keyword: kata wajib = token nama (tanpa kata umum) — hanya untuk RAGU→AI.
    """
    nama = produk
    if kw:
        wajib = [_frasa(k) for k in kw.get("kata_wajib") or []]
        terlarang = [_frasa(k) for k in kw.get("kata_terlarang") or []]
        cap = kapasitas_gb(kw.get("kapasitas") or "") or kapasitas_gb(nama)
        lama = [t for t in token(kw.get("kw3") or "")
                if not _KAPASITAS.match(t)] if kw.get("kw3") else []
        kode_pabrik = [k.upper() for k in kw.get("kode_pabrik") or []]
        merek = kw.get("merek") or ""
    else:
        wajib = [[t] for t in token(nama) if re.search(r"\d", t) or len(t) > 3]
        terlarang, lama, kode_pabrik, merek = [], [], [], ""
        cap = kapasitas_gb(nama)
    wajib = [f for f in wajib if f]
    return {
        "nama": nama, "sheet": sheet, "merek": merek,
        "wajib": wajib, "wajib_inti": _bukan_kapasitas(wajib),
        "terlarang": [f for f in terlarang if f],
        "kapasitas": cap, "nama_lama": lama, "kode_pabrik": kode_pabrik,
        "kw": kw or {},
    }


# ─── Putusan aturan ───────────────────────────────────────────────────────────

def _kandidat_teks(k):
    return f"{k.get('judul') or ''} {k.get('varian') or ''}"


def kapasitas_kandidat(k):
    """
    Kapasitas kandidat: dari NAMA VARIAN bila ada (judul sering memuat semua
    kapasitas "1TB 2TB 4TB"), selain itu dari judul. Return (set, sumber).
    """
    cv = kapasitas_gb(k.get("varian") or "")
    if cv:
        return cv, "varian"
    return kapasitas_gb(k.get("judul") or ""), "judul"


def _cocok_semua(frasa_list, tok, merek):
    return all(_ada_frasa(f, tok, merek) for f in frasa_list)


def _ada_salah_satu(frasa_list, tok, merek=""):
    return [f for f in frasa_list if _ada_frasa(f, tok, merek)]


def kondisi_buruk(teks):
    t = normalisasi(teks)
    for p in _KONDISI_BURUK:
        if re.search(p, t):
            return re.search(p, t).group(0)
    return ""


def aksesori(teks, target):
    """Listing aksesori/paket: kata aksesori yang tidak diawali FREE/BONUS/+ dan
    bukan bagian dari kata wajib target."""
    t = normalisasi(teks)
    wajib = {x for f in target["wajib"] for x in f}
    for m in re.finditer(rf"(?<![A-Z0-9])(\+\s*)?(FREE |BONUS |GRATIS |INCLUDE |TERMASUK )?{_AKSESORI}(?![A-Z0-9])", t):
        if m.group(1) or m.group(2) or m.group(3) in wajib:
            continue
        return m.group(3)
    m = re.search(_PAKET, t)
    if m and m.group(1) not in wajib:
        return m.group(1)
    return ""


def varian_bertentangan(target, k):
    """
    Varian yang dipilih menyebut ALTERNATIF lain dari kata wajib: target "USB-C",
    judul "… USB-A USB-C", varian "USB-A / 1TB" → varian itu barang lain.
    Alternatif = awalan sama (≥2 huruf/angka), akhiran pendek (1–2) yang berbeda:
    USBA/USBC, GEN4/GEN5, S32FG502/S32FG512. Return token varian yang bertentangan.
    """
    tv = token(k.get("varian") or "")
    if not tv:
        return ""
    for f in target["wajib_inti"]:
        if len(f) != 1 or f[0] in tv or len(f[0]) < 3:
            continue
        w = f[0]
        for v in tv:
            n = 0
            while n < min(len(w), len(v)) and w[n] == v[n]:
                n += 1
            sw, sv = w[n:], v[n:]
            if n >= 2 and 1 <= len(sw) <= 2 and 1 <= len(sv) <= 2 and not _KAPASITAS.match(v):
                return f"{v} ≠ {w}"
    return ""


def putusan_aturan(target, k, saudara=(), nama_lama_dipisah=None):
    """
    (putusan, alasan) untuk satu kandidat.
      SAMA — semua kata wajib ada, tidak ada kata terlarang, kapasitas sama,
             dan tidak ada tanda barang saudara.
      BEDA — bertentangan pasti (kondisi bekas, aksesori, kata terlarang,
             kapasitas lain, cocok dengan saudara, nama lama yang dipisahkan).
      RAGU — sisanya → AI.
    `nama_lama_dipisah`: True = listing bernama lama dianggap barang lain (jawaban
    konfirmasi), False = boleh disamakan (AI memutuskan), None = belum dijawab.
    """
    teks = _kandidat_teks(k)
    tok = token(teks)
    merek = target["merek"]
    kb = kondisi_buruk(teks)
    if kb:
        return "BEDA", f"kondisi '{kb.lower()}'"
    ak = aksesori(teks, target)
    if ak:
        return "BEDA", f"aksesori/paket ('{ak.lower()}')"
    larang = _ada_salah_satu(target["terlarang"], tok)
    if larang:
        return "BEDA", f"kata terlarang '{' '.join(larang[0])}'"

    vb = varian_bertentangan(target, k)
    if vb:
        return "BEDA", f"varian memilih alternatif lain ({vb})"

    cap_k, sumber_cap = kapasitas_kandidat(k)
    if target["kapasitas"] and cap_k:
        if len(cap_k) == 1 and cap_k != target["kapasitas"]:
            return "BEDA", f"kapasitas {_gb(cap_k)} ≠ {_gb(target['kapasitas'])} (dari {sumber_cap})"

    inti_ada = _cocok_semua(target["wajib_inti"], tok, merek)

    # Cocok dengan saudara → barang saudara itu (bila tidak juga cocok target).
    for s in saudara:
        if s["nama"] == target["nama"] or not s["wajib_inti"]:
            continue
        if _ada_salah_satu(s["terlarang"], tok):
            continue
        if not _cocok_semua(s["wajib_inti"], tok, s["merek"]):
            continue
        beda = [f for f in s["wajib_inti"] if f not in target["wajib_inti"]]
        if not beda:
            continue                      # beda hanya di kapasitas
        if not inti_ada:
            return "BEDA", f"cocok dengan saudara '{s['nama']}'"
        # Target & saudara sama-sama cocok. Bila pembedanya KATA SIFAT
        # ("850X heatsink" saat target tidak menyebut heatsink) → spesifikasi:
        # atribut yang membedakan target dari saudaranya = BEDA. Bila pembedanya
        # KODE ("5100 / 7100") itu listing multi-tipe → RAGU di bawah (varian/AI).
        beda_sifat = [f for f in beda if not any(re.search(r"\d", x) for x in f)]
        if beda_sifat and len(beda_sifat) == len(beda):
            return "BEDA", f"memuat pembeda saudara '{s['nama']}' ({' '.join(beda_sifat[0])})"

    if not inti_ada:
        hilang = [" ".join(f) for f in target["wajib_inti"] if not _ada_frasa(f, tok, merek)]
        if target["nama_lama"] and _cocok_semua([target["nama_lama"]], tok, merek):
            if nama_lama_dipisah:
                return "BEDA", "nama lama (dipisahkan sesuai jawaban konfirmasi)"
            return "RAGU", "memakai nama lama"
        # Kode bertentangan (spesifikasi <alur> 5b): kode target tidak ada,
        # listing memuat kode model LAIN ("GX Pro 8100" untuk target 850X).
        kode_t = [f[0] for f in target["wajib_inti"]
                  if len(f) == 1 and re.search(r"\d", f[0]) and f[0] in hilang]
        if kode_t:
            kode_k = kode_listing(tok)
            if any(kt in kk for kt in kode_t for kk in kode_k):
                return "RAGU", f"kode ditulis lain ({', '.join(kode_k)})"
            if kode_k:
                return "BEDA", f"kode lain ({', '.join(kode_k)}), bukan {', '.join(kode_t)}"
        return "RAGU", f"kata wajib tidak ada: {', '.join(hilang)}"

    if target["kapasitas"]:
        if not cap_k:
            return "RAGU", "kapasitas tidak tertulis di judul/varian"
        if len(cap_k) > 1:
            return "RAGU", f"beberapa kapasitas di {sumber_cap} ({_gb(cap_k)})"
    # Kode saudara yang lain ikut tertulis (listing multi-tipe "7100 / 7100M").
    for s in saudara:
        if s["nama"] == target["nama"]:
            continue
        for f in s["wajib_inti"]:
            if f not in target["wajib_inti"] and any(re.search(r"\d", x) for x in f) \
                    and _ada_frasa(f, tok, s["merek"]):
                return "RAGU", f"listing juga menyebut '{' '.join(f)}' (multi-tipe?)"
    return "SAMA", "semua kata wajib ada, kapasitas sama"


def _gb(cap):
    return "/".join(f"{c // 1000}TB" if c >= 1000 and c % 1000 == 0 else f"{c}GB"
                    for c in sorted(cap))


# ─── Validasi kode (berlaku juga untuk putusan AI) ───────────────────────────

def validasi_sama(target, k, nama_lama_disamakan=False):
    """
    Spesifikasi <alur> 6. Return '' bila lolos, atau alasan pembatalan.
      • kode model cocok sebagai token utuh (XG27ACMES ≠ XG27ACMES-W);
      • kapasitas identik dan tertulis;
      • tidak ada kata terlarang, kondisi bekas, atau aksesori.
    """
    teks = _kandidat_teks(k)
    tok = token(teks)
    if kondisi_buruk(teks) or aksesori(teks, target):
        return "kondisi/aksesori"
    if _ada_salah_satu(target["terlarang"], tok):
        return "kata terlarang ada"
    vb = varian_bertentangan(target, k)
    if vb:
        return f"varian memilih alternatif lain ({vb})"
    inti = _cocok_semua(target["wajib_inti"], tok, target["merek"])
    if not inti:
        lama_ok = (nama_lama_disamakan and target["nama_lama"]
                   and _cocok_semua([target["nama_lama"]], tok, target["merek"]))
        if not lama_ok:
            hilang = [" ".join(f) for f in target["wajib_inti"]
                      if not _ada_frasa(f, tok, target["merek"])]
            return f"kode/kata wajib tidak ada sebagai token utuh: {', '.join(hilang)}"
    if target["kapasitas"]:
        cap_k, _ = kapasitas_kandidat(k)
        if cap_k != target["kapasitas"]:
            return (f"kapasitas {_gb(cap_k) if cap_k else 'tidak tertulis'} ≠ "
                    f"{_gb(target['kapasitas'])}")
    return ""


# ─── Saring & urutkan kandidat ────────────────────────────────────────────────

def relevan(target, k):
    """Kandidat layak dinilai: memuat minimal satu kata wajib inti / nama lama / kode pabrik."""
    tok = token(_kandidat_teks(k))
    if _ada_salah_satu(target["wajib_inti"], tok, target["merek"]):
        return True
    if target["nama_lama"] and any(t in tok for t in target["nama_lama"] if re.search(r"\d", t)):
        return True
    return any(kp in tok for kp in target["kode_pabrik"])


def skor_mirip(target, k):
    """0..1, HANYA untuk mengurutkan (fuzzy tidak boleh memutuskan SAMA)."""
    a = normalisasi(target["nama"])
    b = normalisasi(_kandidat_teks(k))
    return round(difflib.SequenceMatcher(None, a, b).ratio(), 3)


def pilih_kandidat(target, kandidat, saudara=(), nama_lama_dipisah=None, maks=8):
    """
    Nilai semua kandidat relevan dengan aturan. Return dict:
      sama   — kandidat SAMA menurut aturan
      ragu   — ≤ `maks` kandidat RAGU, urut kemiripan (untuk AI)
      beda   — kandidat BEDA (dengan alasan)
      n_relevan
    """
    sama, ragu, beda = [], [], []
    for k in kandidat:
        if not relevan(target, k):
            continue
        p, alasan = putusan_aturan(target, k, saudara, nama_lama_dipisah)
        item = dict(k, putusan_aturan=p, alasan_aturan=alasan, skor=skor_mirip(target, k))
        {"SAMA": sama, "RAGU": ragu, "BEDA": beda}[p].append(item)
    ragu.sort(key=lambda x: -x["skor"])
    return {"sama": sama, "ragu": ragu[:maks], "ragu_terpotong": max(0, len(ragu) - maks),
            "beda": beda, "n_relevan": len(sama) + len(ragu) + len(beda)}


# ─── Pilih harga & penjaga ────────────────────────────────────────────────────

def pilih_termurah(daftar):
    """Beberapa listing sah di satu toko → harga_dasar termurah yang BERSTOK.
    Semua habis → (None, 'STOK_HABIS') dengan kandidat termurah untuk dicatat."""
    berstok = [d for d in daftar if d.get("harga_dasar") and (d.get("stok") or 0) > 0]
    if berstok:
        return min(berstok, key=lambda d: d["harga_dasar"]), "SAH"
    ada_harga = [d for d in daftar if d.get("harga_dasar")]
    if ada_harga:
        return min(ada_harga, key=lambda d: d["harga_dasar"]), "STOK_HABIS"
    return None, "REVIEW"


def penjaga(harga, *, harga_jual=None, median_kompetitor=None, modal=None,
            harga_lalu=None, atur=None):
    """
    Alasan masuk REVIEW (list kosong = aman). Spesifikasi <alur> 7:
      • rasio terhadap HARGA JUAL (atau median kompetitor) di luar batas;
      • berubah > batas % dibanding harga SAH terakhir;
      • lebih rendah dari batas × MODAL.
    """
    atur = atur or {}
    rmin = float(atur.get("penjaga_rasio_min", 0.80))
    rmaks = float(atur.get("penjaga_rasio_maks", 1.35))
    ubah = float(atur.get("penjaga_ubah_maks", 0.15))
    mmin = float(atur.get("penjaga_modal_min", 0.70))
    alasan = []
    acuan, nama_acuan = (harga_jual, "HARGA JUAL") if harga_jual else \
        (median_kompetitor, "median kompetitor")
    if acuan:
        r = harga / acuan
        if r < rmin or r > rmaks:
            alasan.append(f"{r:.2f}× {nama_acuan} (batas {rmin:.2f}–{rmaks:.2f})")
    if harga_lalu and harga_lalu.get("harga_dasar"):
        u = abs(harga - harga_lalu["harga_dasar"]) / harga_lalu["harga_dasar"]
        if u > ubah:
            alasan.append(f"berubah {u:.0%} dari Rp{harga_lalu['harga_dasar']:,} "
                          f"({harga_lalu['tanggal']})".replace(",", "."))
    if modal and harga < mmin * modal:
        alasan.append(f"di bawah {mmin:.0%} MODAL")
    return alasan


def median(angka):
    angka = [a for a in angka if a]
    return int(statistics.median(angka)) if angka else None


def ringkas_teks(t, n=60):
    t = T.rapikan(t)
    return t if len(t) <= n else t[: n - 1] + "…"

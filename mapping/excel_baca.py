"""
mapping/excel_baca.py — membaca template MAPPING_PRICE_KOMPETITOR.xlsx dan
sheet MASTER TOKO dari KEYWORD_DAN_MASTER_TOKO.xlsx.

Tidak ada nomor baris/kolom yang di-hardcode. Blok dikenali dari sel berisi
"PRODUCT" (dibandingkan setelah semua spasi dibuang), sisi Tokopedia/Shopee
dari label tepat di atas header, toko acuan dari pasangan nama + URL di atas
blok. Lihat spesifikasi/PROMPT_AI_PRICE_COMPARISON.md <struktur_excel>.

Hasil `baca_template()` berupa dict murni (tanpa objek openpyxl) supaya bisa
langsung disimpan db_mapping.simpan_sumber() dan diuji tanpa database.
"""
from collections import Counter, defaultdict

import openpyxl
from openpyxl.utils import get_column_letter

from . import konfigurasi as K
from . import teks as T

LABEL_PLATFORM = {"TOKOPEDIA": "tokopedia", "SHOPEE": "shopee"}
SHEET_JADWAL = "JADWALMAPPING"
SHEET_MASTER = "MASTERTOKO"


class GalatBaca(Exception):
    """Berkas tidak bisa dibaca sama sekali (bukan xlsx, rusak, sheet kosong)."""


def _sel(r, c):
    return f"{get_column_letter(c)}{r}"


def _buka(path):
    try:
        # data_only: yang dibaca = nilai yang dilihat tim (cache rumus).
        return openpyxl.load_workbook(path, data_only=True)
    except Exception as e:  # zip rusak, bukan xlsx, dsb.
        raise GalatBaca(f"Berkas tidak bisa dibuka sebagai Excel (.xlsx): {type(e).__name__}: {e}")


# ─── MASTER TOKO ──────────────────────────────────────────────────────────────

_KOLOM_MASTER = {
    "NAMATOKORESMI": "nama", "PLATFORM": "platform", "URLBERSIH": "url",
    "ALIASDITEMPLATE": "alias", "DIPAKAIDISHEET": "dipakai_di", "PERAN": "peran",
    "STATUS": "status",
}


def baca_master_toko(path):
    """
    Sheet MASTER TOKO → list dict {nama, platform, url, username, alias[], peran,
    status, dipakai_di}. Alias di sel dipisah "|".
    """
    wb = _buka(path)
    ws = next((w for w in wb.worksheets if T.norm_header(w.title) == SHEET_MASTER), None)
    if ws is None:
        raise GalatBaca("Sheet MASTER TOKO tidak ditemukan di berkas ini.")
    baris = list(ws.iter_rows(values_only=True))
    for i, row in enumerate(baris):
        peta = {j: _KOLOM_MASTER[T.norm_header(v)] for j, v in enumerate(row)
                if T.norm_header(v) in _KOLOM_MASTER}
        if "nama" in peta.values() and "url" in peta.values():
            break
    else:
        raise GalatBaca("Judul kolom MASTER TOKO (Nama toko resmi, Platform, URL bersih) tidak terbaca.")
    hasil = []
    for row in baris[i + 1:]:
        d = {k: row[j] if j < len(row) else None for j, k in peta.items()}
        if T.kosong(d.get("nama")):
            continue
        url = T.bersihkan_url(d.get("url"))
        platform = (T.platform_dari_url(url)
                    or str(d.get("platform") or "").strip().lower())
        hasil.append({
            "nama": T.rapikan(d["nama"]),
            "platform": platform,
            "url": url,
            "username": T.username(platform, url) if url else "",
            "alias": [T.rapikan(a) for a in str(d.get("alias") or "").split("|") if a.strip()],
            "peran": "sendiri" if "SENDIRI" in str(d.get("peran") or "").upper() else "kompetitor",
            "status": T.rapikan(d.get("status")) or "Aktif",
            "dipakai_di": T.rapikan(d.get("dipakai_di")),
        })
    if not hasil:
        raise GalatBaca("Sheet MASTER TOKO tidak berisi toko.")
    return hasil


class IndeksToko:
    """Pencarian master toko per platform lewat nama, alias, atau username URL."""

    def __init__(self, master):
        self.master = list(master or [])
        self.nama = defaultdict(dict)
        self.user = defaultdict(dict)
        for i, m in enumerate(self.master):
            p = m.get("platform") or ""
            for n in [m.get("nama")] + list(m.get("alias") or []):
                if T.norm_nama(n):
                    self.nama[p].setdefault(T.norm_nama(n), i)
            if m.get("username"):
                self.user[p].setdefault(m["username"].lower(), i)

    def cari_nama(self, platform, nama):
        return self.nama[platform].get(T.norm_nama(nama))

    def cari_user(self, platform, uname):
        return self.user[platform].get((uname or "").lower())


# ─── Template mapping ─────────────────────────────────────────────────────────

class _Grid:
    def __init__(self, ws):
        self.ws = ws
        self.v = {}
        for r, row in enumerate(ws.iter_rows(values_only=True), start=1):
            for c, val in enumerate(row, start=1):
                if val is not None:
                    self.v[(r, c)] = val
        self.max_row = ws.max_row
        self.max_col = ws.max_column

    def __call__(self, r, c):
        return self.v.get((r, c))


def _baca_header(g, r, c):
    """
    Header blok berawal di sel PRODUCT (r, c) → peta kolom atau (None, alasan).
    Dibaca ke kanan sampai PRODUCT berikutnya / dua sel kosong berturut-turut.
    """
    peta = {"produk": c, "pasangan": []}
    kol, kosong_beruntun, akhir = c + 1, 0, c
    while kol <= g.max_col + 1 and kosong_beruntun < 2:
        h = T.norm_header(g(r, kol))
        if h == "PRODUCT":
            break
        if not h:
            kosong_beruntun += 1
            kol += 1
            continue
        kosong_beruntun = 0
        akhir = kol
        if h == "KOMPETITOR":
            if T.norm_header(g(r, kol + 1)) == "HARGAKOMPETITOR":
                peta["pasangan"].append((kol, kol + 1))
                akhir = kol + 1
                kol += 2
                continue
            return None, f"kolom KOMPETITOR di {_sel(r, kol)} tidak diikuti HARGA KOMPETITOR"
        nama = {"MODAL": "modal", "TOKO": "toko", "HARGAJUAL": "harga_jual",
                "MARGINIKUTTERMURAH": "margin", "PERUBAHAN": "perubahan"}.get(h)
        if nama:
            peta[nama] = kol
        kol += 1
    peta["akhir"] = akhir
    if not peta["pasangan"]:
        return None, f"header di {_sel(r, c)} tidak punya pasangan KOMPETITOR / HARGA KOMPETITOR"
    if "modal" in peta:
        hilang = [k for k in ("toko", "harga_jual") if k not in peta]
        if hilang:
            return None, f"header di {_sel(r, c)} tidak punya kolom {', '.join(hilang).upper()}"
        peta["jenis"] = "harga"
    else:
        peta["jenis"] = "perbandingan"
    return peta, ""


def _baris_toko(g, r, c1, c2):
    """True bila baris r (dalam rentang kolom blok) memuat URL → baris daftar toko."""
    return any(T.adalah_url(g(r, c)) for c in range(c1, c2 + 2))


def _label_platform(g, r, c1, c2):
    for c in range(c1, c2 + 1):
        p = LABEL_PLATFORM.get(T.norm_header(g(r, c)))
        if p:
            return p
    return ""


def _pasangan_toko(g, r, c1, c2):
    """Pasangan nama + URL (sel tepat di kanannya) pada satu baris toko."""
    hasil = []
    for c in range(c1, c2 + 1):
        nama, kanan = g(r, c), g(r, c + 1)
        if T.kosong(nama) or T.adalah_url(nama):
            continue
        if T.adalah_url(kanan) or (isinstance(kanan, str) and not kanan.strip()):
            hasil.append({"baris": r, "kol": c, "nama_asli": nama, "url_asli": kanan or ""})
    return hasil


def _klasifikasi_slot(v):
    """Isi sel HARGA KOMPETITOR → (jenis, angka)."""
    if T.kosong(v):
        return "kosong", None
    angka, jenis = T.angka_rupiah(v)
    if jenis:
        return "angka", angka
    t = T.norm_header(v)
    if t and set(t) <= set("-—–"):
        return "strip", None
    if t == "TIDAKUSAHCEK":
        return "tidak_usah_cek", None
    return "teks", None


def _klasifikasi_harga_jual(v):
    if T.kosong(v):
        return "kosong", None
    angka, jenis = T.angka_rupiah(v)
    if jenis:
        return "angka", angka
    t = T.norm_header(v)
    if t and set(t) <= set("-—–"):
        return "strip", None
    if t in ("KOSONG", "EOL"):
        return "kosong_eol", None
    return "catatan", None


def _klasifikasi_modal(v):
    if T.kosong(v):
        return "kosong", None
    angka, jenis = T.angka_rupiah(v)
    if jenis:
        return jenis, angka          # 'angka' / 'angka_teks'
    return "teks", None              # EOL, KOSONG, GK ADA, "-"


class _Masalah:
    def __init__(self):
        self.daftar = []

    def tambah(self, tingkat, jenis, sheet, pesan, platform="", sel="", blok=None):
        self.daftar.append({"tingkat": tingkat, "jenis": jenis, "sheet": sheet,
                            "platform": platform, "blok": blok, "sel": sel, "pesan": pesan})


def _baca_sheet(ws, idx, masalah):
    """Satu sheet → list blok. Sheet tanpa header PRODUCT → []."""
    g = _Grid(ws)
    nama_sheet = ws.title
    header = []
    for (r, c), v in sorted(g.v.items()):
        if T.norm_header(v) == "PRODUCT":
            peta, alasan = _baca_header(g, r, c)
            if peta is None:
                # Pengaman spesifikasi: judul kolom tak terbaca → hentikan tab ini.
                masalah.tambah("galat", "header", nama_sheet, alasan, sel=_sel(r, c))
                return None
            header.append((r, c, peta))
    if not header:
        return []

    # Kelompokkan per sisi (kolom PRODUCT yang sama), urut ke bawah.
    sisi = defaultdict(list)
    for r, c, peta in header:
        sisi[c].append((r, peta))

    blok_semua = []
    for c, daftar in sorted(sisi.items()):
        daftar.sort()
        c2 = max(p["akhir"] for _, p in daftar)
        toko_tertunda = []
        # Toko di atas blok pertama.
        for r in range(1, daftar[0][0]):
            if _baris_toko(g, r, c, c2):
                toko_tertunda += _pasangan_toko(g, r, c, c2)
        for k, (h, peta) in enumerate(daftar):
            batas = daftar[k + 1][0] - 1 if k + 1 < len(daftar) else g.max_row
            platform = _label_platform(g, h - 1, c, peta["akhir"])
            if not platform and peta["jenis"] == "perbandingan":
                platform = "tokopedia"   # spesifikasi: semua toko PERBANDINGAN di Tokopedia
            blok = {
                "sheet": nama_sheet, "jenis": peta["jenis"], "platform": platform,
                "baris_header": h, "kolom_awal": c, "kolom_akhir": peta["akhir"],
                "peta_kolom": {k2: v for k2, v in peta.items() if k2 not in ("jenis", "akhir")},
                "toko": toko_tertunda, "toko_warisan": 0, "baris": [],
            }
            toko_tertunda = []
            for r in range(h + 1, batas + 1):
                nilai = [g(r, x) for x in range(c, peta["akhir"] + 1)]
                if all(T.kosong(v) for v in nilai):
                    continue                     # baris kosong di tengah blok: lewati
                if _baris_toko(g, r, c, peta["akhir"]):
                    toko_tertunda += _pasangan_toko(g, r, c, peta["akhir"])
                    continue
                if _label_platform(g, r, c, peta["akhir"]) and \
                        sum(not T.kosong(v) for v in nilai) == 1:
                    continue                     # label TOKOPEDIA/SHOPEE blok berikutnya
                if T.kosong(g(r, c)):
                    masalah.tambah("peringatan", "tanpa_produk", nama_sheet,
                                   "Baris berisi data tetapi kolom PRODUCT kosong.",
                                   platform, _sel(r, c))
                    continue
                blok["baris"].append(_baca_baris(g, r, peta))
            if toko_tertunda and k + 1 == len(daftar):
                masalah.tambah("peringatan", "toko_tanpa_blok", nama_sheet,
                               f"Daftar toko di bawah blok terakhir tidak punya blok: "
                               f"{', '.join(T.teks_sel(t['nama_asli']) for t in toko_tertunda)}.",
                               platform)
            blok_semua.append(blok)
    # Nomor blok per sheet: urut posisi (baris, lalu kolom).
    blok_semua.sort(key=lambda b: (b["baris_header"], b["kolom_awal"]))
    for b in blok_semua:
        b["blok_ke"] = 1 + sum(1 for x in blok_semua
                               if x["kolom_awal"] == b["kolom_awal"]
                               and x["baris_header"] < b["baris_header"])
    if not all(b["platform"] for b in blok_semua):
        for b in blok_semua:
            if not b["platform"]:
                # Tebak dari URL toko blok bila label tidak ada.
                tebak = Counter(T.platform_dari_url(t["url_asli"]) for t in b["toko"]
                                if T.platform_dari_url(t["url_asli"]))
                if tebak:
                    b["platform"] = tebak.most_common(1)[0][0]
                    masalah.tambah("info", "platform", nama_sheet,
                                   f"Label TOKOPEDIA/SHOPEE tidak ada; platform ditebak dari URL toko.",
                                   b["platform"], _sel(b["baris_header"] - 1, b["kolom_awal"]),
                                   b["blok_ke"])
                else:
                    masalah.tambah("galat", "platform", nama_sheet,
                                   "Platform blok tidak terbaca (tidak ada label TOKOPEDIA/SHOPEE "
                                   "di atas header dan tidak ada URL toko).",
                                   "", _sel(b["baris_header"], b["kolom_awal"]), b["blok_ke"])
                    return None
    return blok_semua


def _baca_baris(g, r, peta):
    c = peta["produk"]
    produk = g(r, c)
    d = {"baris": r, "produk_asli": T.teks_sel(produk), "produk_rapi": T.rapikan(T.teks_sel(produk)),
         "kunci_produk": T.kunci_produk(T.teks_sel(produk)), "masalah": [], "slot": []}
    if "modal" in peta:
        v = g(r, peta["modal"])
        jenis, angka = _klasifikasi_modal(v)
        d.update(modal_asli=T.teks_sel(v), modal_angka=angka, modal_jenis=jenis)
    if "toko" in peta:
        d["toko_sendiri"] = T.rapikan(T.teks_sel(g(r, peta["toko"])))
    if "harga_jual" in peta:
        v = g(r, peta["harga_jual"])
        jenis, angka = _klasifikasi_harga_jual(v)
        d.update(harga_jual_asli=T.teks_sel(v), harga_jual_angka=angka, harga_jual_jenis=jenis,
                 sel_harga_jual=_sel(r, peta["harga_jual"]))
    if "perubahan" in peta:
        d["perubahan_asli"] = T.teks_sel(g(r, peta["perubahan"]))
    for i, (kk, kh) in enumerate(peta["pasangan"], start=1):
        nama, isi = g(r, kk), g(r, kh)
        if T.kosong(nama) and T.kosong(isi):
            continue
        jenis, angka = _klasifikasi_slot(isi)
        d["slot"].append({"urutan": i, "sel_kompetitor": _sel(r, kk),
                          "kompetitor_asli": T.rapikan(T.teks_sel(nama)),
                          "sel_harga": _sel(r, kh), "isi_asli": T.teks_sel(isi),
                          "isi_jenis": jenis, "harga_angka": angka})
    # Lengkap = ada data selain nama produk (MARGIN tidak dihitung: bukan input).
    kolom_data = [peta[k] for k in ("modal", "toko", "harga_jual") if k in peta]
    kolom_data += [x for p in peta["pasangan"] for x in p]
    d["lengkap"] = int(any(not T.kosong(g(r, x)) for x in kolom_data))
    if not d["lengkap"]:
        d["masalah"].append("baris tidak lengkap (hanya nama produk)")
    return d


def _selesaikan_toko(blok_semua, idx, masalah):
    """URL kosong, nama bukan teks, pewarisan daftar toko, dan pencocokan ke master."""
    # Pewarisan: blok tanpa daftar toko memakai daftar blok sebelumnya di sisi yang sama.
    terakhir = {}
    for b in sorted(blok_semua, key=lambda x: (x["sheet"], x["kolom_awal"], x["baris_header"])):
        kunci = (b["sheet"], b["kolom_awal"])
        if not b["toko"] and kunci in terakhir:
            asal = terakhir[kunci]
            b["toko"] = [dict(t, diwarisi_dari=asal["blok_ke"]) for t in asal["toko"]]
            b["toko_warisan"] = 1
            masalah.tambah("info", "toko_warisan", b["sheet"],
                           f"Blok {b['blok_ke']} tidak punya daftar toko; memakai daftar blok "
                           f"{asal['blok_ke']} di sisi yang sama.", b["platform"],
                           _sel(b["baris_header"], b["kolom_awal"]), b["blok_ke"])
        elif not b["toko"]:
            masalah.tambah("peringatan", "toko_kosong", b["sheet"],
                           "Blok pertama tanpa daftar toko acuan.", b["platform"],
                           _sel(b["baris_header"], b["kolom_awal"]), b["blok_ke"])
        if b["toko"] and not b["toko_warisan"]:
            terakhir[kunci] = b

    for b in blok_semua:
        p = b["platform"]
        for t in b["toko"]:
            if t.get("diwarisi_dari"):
                continue
            t["sel_nama"] = _sel(t["baris"], t["kol"])
            t["sel_url"] = _sel(t["baris"], t["kol"] + 1)
            t["url_bersih"] = T.bersihkan_url(t["url_asli"]) if T.adalah_url(t["url_asli"]) else ""
            t["username"] = T.username(p, t["url_bersih"]) if t["url_bersih"] else ""
            t["catatan"] = []
            mi = idx.cari_user(p, t["username"]) if t["username"] else None
            if mi is None and isinstance(t["nama_asli"], str):
                mi = idx.cari_nama(p, t["nama_asli"])
            t["master_i"] = mi
            if not isinstance(t["nama_asli"], str):
                # MONITOR ASUS A1 = 0: nama dikenali dari URL.
                if mi is not None:
                    t["nama_baku"] = idx.master[mi]["nama"]
                    t["catatan"].append(f"nama sel = {T.teks_sel(t['nama_asli'])!r} → "
                                        f"dikenali dari URL sebagai {t['nama_baku']}")
                    masalah.tambah("info", "nama_dari_url", b["sheet"], t["catatan"][-1],
                                   p, t["sel_nama"], b["blok_ke"])
                else:
                    t["nama_baku"] = ""
                    masalah.tambah("peringatan", "nama_toko", b["sheet"],
                                   f"Nama toko di {t['sel_nama']} bukan teks "
                                   f"({T.teks_sel(t['nama_asli'])!r}) dan URL-nya tidak dikenal "
                                   f"di MASTER TOKO.", p, t["sel_nama"], b["blok_ke"])
            else:
                t["nama_baku"] = idx.master[mi]["nama"] if mi is not None else T.rapikan(t["nama_asli"])

    # URL kosong: cari toko bernama sama di blok lain (sheet & platform sama), lalu master.
    for b in blok_semua:
        p = b["platform"]
        for t in b["toko"]:
            if t.get("diwarisi_dari") or t["url_bersih"]:
                continue
            n = T.norm_nama(t["nama_baku"] or t["nama_asli"])
            sumber = next((x for bb in blok_semua if bb["sheet"] == b["sheet"]
                           and bb["platform"] == p for x in bb["toko"]
                           if not x.get("diwarisi_dari") and x["url_bersih"]
                           and T.norm_nama(x["nama_baku"] or x["nama_asli"]) == n), None)
            if sumber:
                t["url_bersih"], t["username"] = sumber["url_bersih"], sumber["username"]
                t["catatan"].append(f"URL kosong → diambil dari blok lain ({sumber['sel_url']})")
            else:
                mi = idx.cari_nama(p, t["nama_baku"] or t["nama_asli"])
                if mi is not None and idx.master[mi]["url"]:
                    t["url_bersih"] = idx.master[mi]["url"]
                    t["username"] = idx.master[mi]["username"]
                    t["catatan"].append("URL kosong → diambil dari MASTER TOKO")
                else:
                    t["catatan"].append("URL kosong dan tidak ditemukan di blok lain / MASTER TOKO")
            if t["master_i"] is None and t["username"]:
                t["master_i"] = idx.cari_user(p, t["username"])
            masalah.tambah("info" if t["url_bersih"] else "peringatan", "url_kosong",
                           b["sheet"], f"{t['nama_baku']}: {t['catatan'][-1]}",
                           p, t["sel_url"], b["blok_ke"])
        for t in b["toko"]:
            if not t.get("diwarisi_dari") and t["master_i"] is None:
                masalah.tambah("peringatan", "toko_bukan_master", b["sheet"],
                               f"Toko acuan {t['nama_baku'] or t['sel_nama']} "
                               f"({t['url_bersih'] or 'tanpa URL'}) belum ada di MASTER TOKO.",
                               p, t["sel_nama"], b["blok_ke"])

    # Salinan toko warisan mengikuti hasil di atas.
    for b in blok_semua:
        if b["toko_warisan"]:
            asal = next(x for x in blok_semua if x["sheet"] == b["sheet"]
                        and x["kolom_awal"] == b["kolom_awal"]
                        and x["blok_ke"] == b["toko"][0]["diwarisi_dari"])
            b["toko"] = [dict(t, diwarisi_dari=asal["blok_ke"]) for t in asal["toko"]]


def _cocokkan_slot(blok_semua, idx, masalah):
    """Nama di sel KOMPETITOR tiap baris → toko acuan blok itu."""
    ringkas = defaultdict(lambda: {"baris": [], "status": "", "pesan": ""})
    for b in blok_semua:
        p = b["platform"]
        for br in b["baris"]:
            for s in br["slot"]:
                nama = s["kompetitor_asli"]
                s["toko_i"], s["status_toko"] = None, ""
                if not nama:
                    s["status_toko"] = "tanpa_nama"
                    br["masalah"].append(f"{s['sel_harga']}: harga tanpa nama kompetitor")
                    continue
                n = T.norm_nama(nama)
                mi = idx.cari_nama(p, nama)
                for i, t in enumerate(b["toko"]):
                    if (mi is not None and t["master_i"] == mi) or \
                            n in (T.norm_nama(t["nama_asli"]) if isinstance(t["nama_asli"], str) else "",
                                  T.norm_nama(t["nama_baku"])):
                        s["toko_i"] = i
                        break
                if s["toko_i"] is not None:
                    t = b["toko"][s["toko_i"]]
                    # Dibanding dengan tulisan di daftar blok (bukan nama baku master),
                    # supaya "LENOVO INDONESIA" vs "LENOVO OFFICIAL" tetap terlihat.
                    sama = n == (T.norm_nama(t["nama_asli"]) if isinstance(t["nama_asli"], str)
                                 else T.norm_nama(t["nama_baku"]))
                    s["status_toko"] = "ok" if sama else "alias"
                    s["master_i"] = t["master_i"] if t["master_i"] is not None else mi
                    if not sama:
                        k = (b["sheet"], p, b["blok_ke"], nama, "alias")
                        ringkas[k]["baris"].append(br["baris"])
                        ringkas[k]["pesan"] = (f"'{nama}' tidak sama dengan nama di daftar blok "
                                               f"('{T.teks_sel(t['nama_asli'])}'); disamakan lewat "
                                               f"MASTER TOKO ({idx.master[s['master_i']]['nama']}).")
                        ringkas[k]["status"] = "info"
                    continue
                s["master_i"] = mi
                if mi is not None:
                    s["status_toko"] = "luar_daftar"
                    k = (b["sheet"], p, b["blok_ke"], nama, "luar")
                    ringkas[k]["pesan"] = (f"'{nama}' ada di MASTER TOKO tetapi tidak ada di daftar "
                                           f"toko blok ini.")
                    ringkas[k]["status"] = "peringatan"
                else:
                    s["status_toko"] = "tak_dikenal"
                    k = (b["sheet"], p, b["blok_ke"], nama, "tak")
                    ringkas[k]["pesan"] = f"Toko '{nama}' belum dikenal (tidak ada di daftar blok maupun MASTER TOKO)."
                    ringkas[k]["status"] = "peringatan"
                ringkas[k]["baris"].append(br["baris"])
    for (sheet, p, blok_ke, _, jenis), v in ringkas.items():
        rentang = _ringkas_baris(v["baris"])
        masalah.tambah(v["status"], {"alias": "toko_alias", "luar": "toko_luar_daftar",
                                     "tak": "toko_tak_dikenal"}[jenis],
                       sheet, f"{v['pesan']} {len(v['baris'])} baris: {rentang}.", p, "", blok_ke)


def _ringkas_baris(baris):
    baris = sorted(set(baris))
    if len(baris) > 8:
        return ", ".join(map(str, baris[:8])) + f", … (+{len(baris) - 8})"
    return ", ".join(map(str, baris))


def _tandai(blok_semua, masalah):
    """Baris tidak lengkap, produk ganda, teks tak dikenal di slot harga."""
    grup = defaultdict(list)
    for b in blok_semua:
        for br in b["baris"]:
            if not br["lengkap"]:
                masalah.tambah("peringatan", "tidak_lengkap", b["sheet"],
                               f"Baris tidak lengkap: hanya nama produk '{br['produk_rapi']}'.",
                               b["platform"], _sel(br["baris"], b["kolom_awal"]), b["blok_ke"])
                continue
            grup[(b["sheet"], b["platform"], br["kunci_produk"])].append((b, br))
            for s in br["slot"]:
                if s["isi_jenis"] == "teks":
                    masalah.tambah("peringatan", "slot_teks", b["sheet"],
                                   f"Isi harga tidak dikenal: {s['isi_asli']!r}.",
                                   b["platform"], s["sel_harga"], b["blok_ke"])
            if b["jenis"] == "harga" and br.get("modal_jenis") == "angka_teks":
                masalah.tambah("info", "modal_teks", b["sheet"],
                               f"MODAL tersimpan sebagai teks ({br['modal_asli']!r}); dibaca sebagai angka.",
                               b["platform"], _sel(br["baris"], b["peta_kolom"]["modal"]), b["blok_ke"])
    for (sheet, platform, _), anggota in grup.items():
        if len(anggota) < 2:
            continue
        modal = [a[1].get("modal_asli", "") for a in anggota]
        baris = [a[1]["baris"] for a in anggota]
        for _, br in anggota:
            br["ganda"] = len(anggota)
            br["masalah"].append(f"produk ganda: baris {', '.join(map(str, baris))}")
        masalah.tambah("info", "produk_ganda", sheet,
                       f"'{anggota[0][1]['produk_rapi']}' muncul {len(anggota)}x (baris "
                       f"{', '.join(map(str, baris))}"
                       + (f", MODAL berbeda: {' / '.join(modal)}" if len(set(modal)) > 1 else "")
                       + "). Dicari sekali, ditulis ke semua barisnya.", platform)


def baca_jadwal(wb, alias=None):
    """
    Sheet JADWAL MAPPING → ({HARI: [nama sheet]}, masalah[]).
    Kolom hari dikenali dari sel bernama hari; sel hari yang di-merge berlaku
    untuk semua baris di dalamnya; kolom merek = kolom di kirinya.
    """
    alias = {k.upper(): v for k, v in (alias or K.ALIAS_JADWAL).items()}
    ws = next((w for w in wb.worksheets if T.norm_header(w.title) == SHEET_JADWAL), None)
    if ws is None:
        return {}, [("info", "Sheet JADWAL MAPPING tidak ada.")]
    g = _Grid(ws)
    sel_hari = [(r, c, T.norm_header(v)) for (r, c), v in g.v.items()
                if T.norm_header(v) in K.HARI]
    if not sel_hari:
        return {}, [("peringatan", "Nama hari tidak ditemukan di JADWAL MAPPING.")]
    kol_hari = Counter(c for _, c, _ in sel_hari).most_common(1)[0][0]
    hari_per_baris = {}
    for r, c, hari in sel_hari:
        if c != kol_hari:
            continue
        r2 = r
        for m in ws.merged_cells.ranges:
            if m.min_row == r and m.min_col == c:
                r2 = m.max_row
        for x in range(r, r2 + 1):
            hari_per_baris[x] = hari
    nama_sheet = {T.norm_header(w.title): w.title for w in wb.worksheets}
    jadwal, catatan = defaultdict(list), []
    for (r, c), v in sorted(g.v.items()):
        if c != kol_hari - 1 or T.kosong(v) or r not in hari_per_baris:
            continue
        merek = T.rapikan(T.teks_sel(v)).upper()
        sheet = alias.get(merek) or nama_sheet.get(T.norm_header(merek))
        if sheet and T.norm_header(sheet) in nama_sheet:
            sheet = nama_sheet[T.norm_header(sheet)]
            if sheet not in jadwal[hari_per_baris[r]]:
                jadwal[hari_per_baris[r]].append(sheet)
        else:
            catatan.append(("peringatan", f"'{merek}' di JADWAL MAPPING ({_sel(r, c)}) tidak punya "
                                          f"sheet yang cocok. Tambahkan alias di Pengaturan."))
    urut = {h: jadwal[h] for h in K.HARI if h in jadwal}
    return urut, catatan


def baca_template(path, master=None, alias_jadwal=None):
    """
    Template mapping → dict:
      blok       — list blok (lihat _baca_sheet), sudah lengkap dengan toko & slot
      jadwal     — {HARI: [sheet]}
      masalah    — list {tingkat, jenis, sheet, platform, blok, sel, pesan}
      ringkasan  — per sheet per platform
      sheet_gagal— {sheet: alasan}
      master     — list master toko yang dipakai (indeks master_i menunjuk ke sini)
    """
    wb = _buka(path)
    idx = IndeksToko(master)
    masalah = _Masalah()
    blok_semua, sheet_gagal, sheet_harga = [], {}, []
    for ws in wb.worksheets:
        if T.norm_header(ws.title) == SHEET_JADWAL:
            continue
        sebelum = len(masalah.daftar)
        hasil = _baca_sheet(ws, idx, masalah)
        if hasil is None:
            sheet_gagal[ws.title] = next(m["pesan"] for m in masalah.daftar[sebelum:]
                                         if m["tingkat"] == "galat")
            continue
        if hasil:
            sheet_harga.append(ws.title)
        blok_semua += hasil
    if not blok_semua and not sheet_gagal:
        raise GalatBaca("Tidak ada blok bertanda PRODUCT di berkas ini — bukan template mapping?")
    _selesaikan_toko(blok_semua, idx, masalah)
    _cocokkan_slot(blok_semua, idx, masalah)
    _tandai(blok_semua, masalah)
    jadwal, cat_jadwal = baca_jadwal(wb, alias_jadwal)
    for tingkat, pesan in cat_jadwal:
        masalah.tambah(tingkat, "jadwal", "JADWAL MAPPING", pesan)
    return {"blok": blok_semua, "jadwal": jadwal, "masalah": masalah.daftar,
            "ringkasan": ringkasan(blok_semua), "sheet_gagal": sheet_gagal,
            "sheets": sheet_harga, "master": idx.master}


def ringkasan(blok_semua):
    """Hitungan per sheet → per platform (dipakai UI & dibandingkan dengan angka acuan)."""
    hasil = {}
    for b in blok_semua:
        s = hasil.setdefault(b["sheet"], {"jenis": b["jenis"], "blok": 0, "platform": {}})
        s["blok"] += 1
        p = s["platform"].setdefault(b["platform"] or "?", {
            "blok": 0, "baris_lengkap": 0, "tidak_lengkap": 0, "baris_per_blok": [],
            "toko": 0, "slot": 0, "angka": 0, "tidak_usah_cek": 0, "kosong": 0, "strip": 0,
            "teks": 0})
        p["blok"] += 1
        p["toko"] += len(b["toko"])
        lengkap = [br for br in b["baris"] if br["lengkap"]]
        p["baris_lengkap"] += len(lengkap)
        p["tidak_lengkap"] += len(b["baris"]) - len(lengkap)
        p["baris_per_blok"].append(len(lengkap))
        for br in lengkap:
            for sl in br["slot"]:
                p["slot"] += 1
                p[sl["isi_jenis"]] += 1
    return hasil


def total(ringkas, jenis="harga"):
    """Jumlah seluruh sheet berjenis `jenis`."""
    t = Counter()
    for s in ringkas.values():
        if s["jenis"] != jenis:
            continue
        for p in s["platform"].values():
            for k in ("baris_lengkap", "tidak_lengkap", "slot", "angka", "tidak_usah_cek",
                      "kosong", "strip", "teks"):
                t[k] += p[k]
    return dict(t)

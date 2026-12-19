"""
mapping/keyword.py — membaca sheet KEYWORD dan KONFIRMASI dari
KEYWORD_DAN_MASTER_TOKO.xlsx (spesifikasi <keyword>).

Kolom dikenali dari judulnya (spasi & huruf besar diabaikan), bukan posisinya.
Hasilnya dict murni; penyimpanan di db_mapping.keyword_impor().

Arti kolom yang dipakai mencocokkan:
  • Kata wajib ada   — "OPTIMUS | 5100 | 500GB": SEMUA harus ada di judul/varian.
  • Kata terlarang   — "HEATSINK": satu saja muncul → barang lain.
  • Keyword keluarga — dicari SEKALI per toko; Keyword 1–3 untuk yang belum ketemu.
  • Konfirmasi       — kode pertanyaan di sheet KONFIRMASI (Q1..Q8). Barang
                       berstatus "Perlu jawaban" tidak boleh SAH otomatis.
"""
import re

from . import teks as T
from .excel_baca import GalatBaca, _buka

SHEET_KEYWORD = "KEYWORD"
SHEET_KONFIRMASI = "KONFIRMASI"

_KOLOM_KEYWORD = {
    "SHEETASAL": "sheet", "NAMADITEMPLATE": "nama", "MEREK": "merek",
    "KATEGORI": "kategori", "KAPASITAS": "kapasitas",
    "KEYWORD1(PALINGSPESIFIK)": "kw1", "KEYWORD1": "kw1",
    "KEYWORD2(CADANGAN)": "kw2", "KEYWORD2": "kw2",
    "KEYWORD3(KODE/NAMALAMA)": "kw3", "KEYWORD3": "kw3",
    "KEYWORDKELUARGA(SEKALICARI)": "kw_keluarga", "KEYWORDKELUARGA": "kw_keluarga",
    "KATAWAJIBADA": "kata_wajib", "KATAWAJIB": "kata_wajib",
    "KATATERLARANG": "kata_terlarang", "KODEPABRIK": "kode_pabrik",
    "SUMBERKODEPABRIK": "sumber_kode", "KONFIRMASI": "konfirmasi",
    "STATUS": "status", "CATATAN": "catatan",
}

_KOLOM_KONFIRMASI = {
    "KODE": "kode", "BARANG": "barang", "PERTANYAAN": "pertanyaan",
    "JAWABANANDA": "jawaban", "JAWABAN": "jawaban", "SARANSAYA": "saran",
    "SARAN": "saran", "ALASAN": "alasan", "JUMLAHBARANGTERPENGARUH": "jumlah",
}


def _sheet(wb, nama):
    return next((w for w in wb.worksheets if T.norm_header(w.title) == nama), None)


def _cari_header(baris, peta_kolom, wajib):
    """(indeks baris header, {indeks kolom: kunci}) — baris pertama yang memuat semua `wajib`."""
    for i, row in enumerate(baris[:20]):
        peta = {}
        for j, v in enumerate(row):
            k = peta_kolom.get(T.norm_header(v))
            if k and k not in peta.values():
                peta[j] = k
        if all(w in peta.values() for w in wajib):
            return i, peta
    return None, None


def daftar_kata(v):
    """'OPTIMUS | 5100 | 500GB' → ['OPTIMUS', '5100', '500GB'] (pemisah | atau koma)."""
    return [T.rapikan(x) for x in re.split(r"[|,;]", str(v or "")) if x.strip()]


def baca_keyword(path, wb=None):
    """Sheet KEYWORD → list dict. Galat bila sheet/judul kolom tidak ada."""
    wb = wb or _buka(path)
    ws = _sheet(wb, SHEET_KEYWORD)
    if ws is None:
        raise GalatBaca("Sheet KEYWORD tidak ditemukan di berkas ini.")
    baris = list(ws.iter_rows(values_only=True))
    i, peta = _cari_header(baris, _KOLOM_KEYWORD, ("sheet", "nama", "kata_wajib"))
    if peta is None:
        raise GalatBaca("Judul kolom KEYWORD (Sheet asal, Nama di template, Kata wajib ada) "
                        "tidak terbaca.")
    hasil = []
    for n, row in enumerate(baris[i + 1:], start=i + 2):
        d = {k: (row[j] if j < len(row) else None) for j, k in peta.items()}
        if T.kosong(d.get("nama")) or T.kosong(d.get("sheet")):
            continue
        hasil.append({
            "baris_berkas": n,
            "sheet": T.rapikan(d["sheet"]),
            "nama": T.rapikan(d["nama"]),
            "kunci_produk": T.kunci_produk(d["nama"]),
            "merek": T.rapikan(d.get("merek")),
            "kategori": T.rapikan(d.get("kategori")),
            "kapasitas": T.rapikan(d.get("kapasitas")),
            "kw1": T.rapikan(d.get("kw1")),
            "kw2": T.rapikan(d.get("kw2")),
            "kw3": T.rapikan(d.get("kw3")),
            "kw_keluarga": T.rapikan(d.get("kw_keluarga")),
            "kata_wajib": daftar_kata(d.get("kata_wajib")),
            "kata_terlarang": daftar_kata(d.get("kata_terlarang")),
            "kode_pabrik": daftar_kata(d.get("kode_pabrik")),
            "konfirmasi": T.rapikan(d.get("konfirmasi")).upper(),
            "status_berkas": T.rapikan(d.get("status")) or "Siap",
            "catatan": T.rapikan(d.get("catatan")),
        })
    if not hasil:
        raise GalatBaca("Sheet KEYWORD tidak berisi barang.")
    return hasil


def baca_konfirmasi(path, wb=None):
    """Sheet KONFIRMASI → list dict {kode, barang, pertanyaan, jawaban, saran, alasan, jumlah}.
    Sheet tidak ada → [] (bukan galat: berkas lama mungkin tanpa pertanyaan)."""
    wb = wb or _buka(path)
    ws = _sheet(wb, SHEET_KONFIRMASI)
    if ws is None:
        return []
    baris = list(ws.iter_rows(values_only=True))
    i, peta = _cari_header(baris, _KOLOM_KONFIRMASI, ("kode", "pertanyaan"))
    if peta is None:
        return []
    hasil = []
    for row in baris[i + 1:]:
        d = {k: (row[j] if j < len(row) else None) for j, k in peta.items()}
        kode = T.rapikan(d.get("kode")).upper()
        if not kode:
            continue
        try:
            jumlah = int(d.get("jumlah") or 0)
        except (TypeError, ValueError):
            jumlah = 0
        hasil.append({
            "kode": kode,
            "barang": T.rapikan(d.get("barang")),
            "pertanyaan": T.rapikan(d.get("pertanyaan")),
            "jawaban": T.rapikan(d.get("jawaban")),
            "saran": T.rapikan(d.get("saran")),
            "alasan": T.rapikan(d.get("alasan")),
            "jumlah": jumlah,
        })
    return hasil


def baca_berkas(path):
    """Satu kali buka: {keyword, konfirmasi}. KEYWORD tidak ada → keyword = None."""
    wb = _buka(path)
    try:
        kw = baca_keyword(path, wb)
    except GalatBaca:
        kw = None
    return {"keyword": kw, "konfirmasi": baca_konfirmasi(path, wb)}


_JAWAB_YA = re.compile(r"^\s*(ya|y|yes|iya|boleh|sama|samakan|disamakan|gabung)\b", re.I)


def jawaban_ya(teks):
    """Jawaban bebas → True bila menyetujui ("Ya", "boleh", "sama")."""
    return bool(_JAWAB_YA.match(str(teks or "")))

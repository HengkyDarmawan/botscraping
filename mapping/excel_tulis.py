"""
mapping/excel_tulis.py — menulis ke SALINAN template Excel tim.

Berkas asli tidak pernah ditimpa. Yang berubah hanya sel yang disebut di
`perubahan`; isi dan format sel lain dipertahankan.

Hasil uji round-trip openpyxl atas MAPPING_PRICE_KOMPETITOR.xlsx (ekspor Google
Sheets), dibandingkan di level XML mentah dengan gaya diresolusi:
  * nilai, teks, rumus, font, fill, border tampak, alignment, format angka,
    merge, lebar kolom, tinggi baris, hyperlink: SAMA.
  * Yang berubah dan ditangani di sini:
      - nilai tersimpan (cache) sel rumus hilang — openpyxl tidak menyimpannya.
        Rumusnya tetap; `fullCalcOnLoad` membuat Excel/Sheets menghitung ulang
        saat dibuka.
      - openpyxl selalu menulis <pageMargins> (0,75/1 inci). Sheet yang aslinya
        tidak punya elemen itu diberi nilai bawaan Excel, jadi hasil cetak sama.
  * Yang hilang tetapi tidak tampak: berkas drawing kosong dari Google Sheets,
    dan gaya sel yang tertutup merge (bukan sel kiri-atas).
"""
import os
import re
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path

import openpyxl
import openpyxl.styles
import openpyxl.utils
from openpyxl.styles import PatternFill
from openpyxl.worksheet.page import PageMargins

_NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
       "rel": "http://schemas.openxmlformats.org/package/2006/relationships"}
_R_ID = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"

# Margin cetak bawaan Excel saat <pageMargins> tidak ada di berkas.
_MARGIN_BAWAAN_EXCEL = dict(left=0.7, right=0.7, top=0.75, bottom=0.75,
                            header=0.3, footer=0.3)

# Warna status (spesifikasi <status_hasil>): REVIEW kuning, DIBLOKIR/GAGAL abu-abu.
WARNA = {
    "kuning": PatternFill(fill_type="solid", start_color="FFFFFF00", end_color="FFFFFF00"),
    "abu": PatternFill(fill_type="solid", start_color="FFD9D9D9", end_color="FFD9D9D9"),
}
FORMAT_RUPIAH = "#,##0"


class GalatTulis(Exception):
    pass


def _sheet_tanpa_margin(path):
    """Nama sheet yang XML-nya tidak punya <pageMargins>."""
    hasil = set()
    with zipfile.ZipFile(path) as z:
        wb = ET.fromstring(z.read("xl/workbook.xml"))
        rels = ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))
        target = {r.get("Id"): r.get("Target") for r in rels.findall("rel:Relationship", _NS)}
        for s in wb.findall("m:sheets/m:sheet", _NS):
            t = target.get(s.get(_R_ID), "").lstrip("/")
            if not t.startswith("xl/"):
                t = "xl/" + t
            try:
                isi = z.read(t)
            except KeyError:
                continue
            if b"<pageMargins" not in isi and b":pageMargins" not in isi:
                hasil.add(s.get("name"))
    return hasil


def _cek_sel(ref):
    if not re.fullmatch(r"[A-Z]{1,3}[1-9]\d{0,6}", str(ref or "")):
        raise GalatTulis(f"Alamat sel tidak sah: {ref!r}")


def _tambah_lembar(wb, nama_dasar, judul, baris):
    """Sheet baru di akhir workbook (nama unik). Sheet yang sudah ada tidak disentuh."""
    nama, i = nama_dasar, 2
    while nama in wb.sheetnames:
        nama, i = f"{nama_dasar} {i}", i + 1
    ws = wb.create_sheet(nama)
    ws.append(list(judul))
    for b in baris:
        ws.append(list(b))
    for i, h in enumerate(judul, start=1):
        ws.cell(row=1, column=i).font = openpyxl.styles.Font(bold=True)
        ws.column_dimensions[openpyxl.utils.get_column_letter(i)].width = \
            max(10, min(60, len(str(h)) + 4))
    for row in ws.iter_rows(min_row=2):
        for c in row:
            if isinstance(c.value, int):
                c.number_format = FORMAT_RUPIAH
    ws.freeze_panes = "A2"


def tulis_salinan(sumber, tujuan, perubahan=(), lembar_review=None, lembar_tambahan=None):
    """
    Salin `sumber` ke `tujuan` dan terapkan `perubahan`.

    perubahan: iterable dict
        sheet   — nama sheet
        sel     — alamat sel, mis. "F6"
        nilai   — nilai baru (angka rupiah ditulis int; "-" untuk tidak ditemukan;
                  None = kosongkan sel)
        warna   — opsional "kuning"/"abu" (REVIEW / DIBLOKIR-GAGAL)
        format  — opsional; angka int otomatis memakai #,##0
    lembar_review: opsional (judul_kolom[], baris[][]) → sheet baru "REVIEW" di
        akhir workbook. Sheet yang sudah ada tidak disentuh.
    lembar_tambahan: opsional {nama: (judul_kolom[], baris[][])}, mis. "PERUBAHAN".
    Return: Path tujuan.
    """
    sumber, tujuan = Path(sumber), Path(tujuan)
    if sumber.resolve() == tujuan.resolve():
        raise GalatTulis("Tujuan tidak boleh sama dengan berkas asli.")
    perubahan = list(perubahan)
    for p in perubahan:
        _cek_sel(p.get("sel"))

    tanpa_margin = _sheet_tanpa_margin(sumber)
    wb = openpyxl.load_workbook(sumber, rich_text=True)
    for p in perubahan:
        if p["sheet"] not in wb.sheetnames:
            raise GalatTulis(f"Sheet tidak ada: {p['sheet']!r}")
        sel = wb[p["sheet"]][p["sel"]]
        if type(sel).__name__ == "MergedCell":
            raise GalatTulis(f"{p['sheet']}!{p['sel']} berada di dalam sel gabungan.")
        if "nilai" in p:
            nilai = p["nilai"]
            if isinstance(nilai, float) and nilai.is_integer():
                nilai = int(nilai)
            sel.value = nilai
            fmt = p.get("format") or (FORMAT_RUPIAH if isinstance(nilai, int) else None)
            if fmt:
                sel.number_format = fmt
        if p.get("warna"):
            if p["warna"] not in WARNA:
                raise GalatTulis(f"Warna tidak dikenal: {p['warna']!r}")
            sel.fill = WARNA[p["warna"]]

    for nama in tanpa_margin:
        wb[nama].page_margins = PageMargins(**_MARGIN_BAWAAN_EXCEL)
    lembar = dict(lembar_tambahan or {})
    if lembar_review:
        lembar = {"REVIEW": lembar_review, **lembar}
    for nama, (judul, baris) in lembar.items():
        _tambah_lembar(wb, nama, judul, baris)
    # Nilai tersimpan rumus tidak ikut ditulis openpyxl → hitung ulang saat dibuka.
    wb.calculation.fullCalcOnLoad = True

    tujuan.parent.mkdir(parents=True, exist_ok=True)
    sementara = tujuan.parent / (tujuan.name + ".tmp")
    try:
        wb.save(sementara)
        os.replace(sementara, tujuan)
    finally:
        if sementara.exists():
            sementara.unlink()
    return tujuan


def buat_laporan(tujuan, nama_sheet, judul, baris, info=None):
    """Workbook BARU (bukan salinan template) berisi satu tabel — untuk ekspor pilihan.
    `info`: baris keterangan di atas tabel (mis. proses, saringan, waktu)."""
    tujuan = Path(tujuan)
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = (nama_sheet or "EKSPOR")[:31]
    awal = 1
    for teks in info or []:
        ws.cell(row=awal, column=1, value=teks).font = openpyxl.styles.Font(italic=True, color="FF666666")
        awal += 1
    if info:
        awal += 1
    for i, h in enumerate(judul, start=1):
        c = ws.cell(row=awal, column=i, value=h)
        c.font = openpyxl.styles.Font(bold=True)
        c.fill = PatternFill(fill_type="solid", start_color="FFD9E1F2", end_color="FFD9E1F2")
        ws.column_dimensions[openpyxl.utils.get_column_letter(i)].width = max(10, min(60, len(str(h)) + 6))
    for r, b in enumerate(baris, start=awal + 1):
        for i, v in enumerate(b, start=1):
            c = ws.cell(row=r, column=i, value=v)
            if isinstance(v, int) and not isinstance(v, bool):
                c.number_format = FORMAT_RUPIAH
    ws.freeze_panes = ws.cell(row=awal + 1, column=1)
    ws.auto_filter.ref = f"A{awal}:{openpyxl.utils.get_column_letter(len(judul))}{awal + max(1, len(baris))}"
    tujuan.parent.mkdir(parents=True, exist_ok=True)
    sementara = tujuan.parent / (tujuan.name + ".tmp")
    try:
        wb.save(sementara)
        os.replace(sementara, tujuan)
    finally:
        if sementara.exists():
            sementara.unlink()
    return tujuan

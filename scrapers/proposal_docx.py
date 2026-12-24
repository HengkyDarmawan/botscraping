"""
scrapers/proposal_docx.py — Tata letak dokumen Proposal AI (kop NXTG).

Satu keluarga dengan penawaran dan invoice NXTG: kop, warna, tabel biaya, total,
jadwal bayar, dan kolom tanda tangan memakai fungsi `dokumen_nxtg` yang sama.

Urutannya mengikuti cara klien membaca (docs/riset-proposal-penawaran.md):
nilai dan waktu di atas, lalu masalah mereka, cara kami, jadwal, biaya, bukti,
dan persetujuan. Bagian yang datanya kosong tidak dicetak.
"""
from pathlib import Path

from docx.shared import Twips

from scrapers import docx_inti as inti
from scrapers import dokumen_buat as buat
from scrapers import dokumen_nxtg as nx


def nama_berkas(nomor, klien):
    """'PRO 001 R1 - PT. Lion Wings'; dirangkai sebagai teks, bukan Path.with_suffix."""
    dasar, _, rev = str(nomor).partition("-R")
    return inti._nama_file(f"PRO {dasar.split('/')[0]}{' R' + rev if rev else ''} - {klien}", 80)


def _halaman(doc, atur, nomor):
    s = doc.sections[0]
    s.left_margin = s.right_margin = Twips(nx.MARGIN)
    s.top_margin, s.bottom_margin = Twips(1134), Twips(1020)
    s.header_distance, s.footer_distance = Twips(794), Twips(624)
    nx._kop(s.header, atur)
    inti.pasang_footer(doc, f"{atur.get('catatan_footer') or atur.get('nama_usaha')} · Proposal {nomor}",
                       pt=8, lebar=nx.LEBAR, font=nx.FONT, warna=nx._rgb(nx.ABU))


class _Bagian:
    """Judul bagian bernomor; nomornya hanya naik untuk bagian yang dicetak."""
    def __init__(self, doc):
        self.doc, self.n = doc, 0

    def __call__(self, teks):
        self.n += 1
        nx._p(self.doc, f"{self.n}. {teks}", 14, tebal=True, warna=nx.BIRU, atas=20, bawah=6,
              jaga=True)


def _alinea(doc, teks, bawah=6):
    for baris in str(teks or "").split("\n"):
        if baris.strip():
            p = nx._p(doc, baris.strip(), bawah=bawah)
            p.paragraph_format.line_spacing = 1.15


def _butir(wadah, daftar, tanda="•", warna=nx.BIRU, bawah=3, font=None):
    for teks in daftar:
        p = nx._p(wadah, bawah=bawah, kiri=280)
        p.paragraph_format.first_line_indent = Twips(-280)
        p.paragraph_format.tab_stops.add_tab_stop(Twips(280))
        p.paragraph_format.keep_together = True
        inti.gaya_run(p.add_run(tanda), nx.PT_ISI, font=font or nx.FONT, warna=nx._rgb(warna))
        nx._tulis(p, f"\t{teks}")


def _judul(doc, draf, d, nomor):
    nx._p(doc, "Proposal", nx.PT_ISI, tebal=True, warna=nx.ABU, bawah=2)
    nx._p(doc, draf["judul"], 22, tebal=True, warna=nx.BIRU, bawah=12)
    t = nx._tabel(doc, (5338, 4300))
    r = inti.baris_tabel(t)
    inti.jangan_pecah(r)
    kiri, kanan = r.cells
    nx._p(kiri, "Disiapkan untuk", nx.PT_LABEL, warna=nx.ABU, bawah=2)
    nx._p(kiri, d["pelanggan_nama"], 11.5, tebal=True, bawah=2)
    if d["pelanggan_pic"]:
        nx._p(kiri, "u.p. " + buat._nama_sapaan(d), bawah=1)
    alamat = buat.alamat_lengkap(d)
    if alamat:
        nx._p(kiri, alamat).paragraph_format.right_indent = Twips(500)
    nx._pasangan(kanan, [("Nomor", nomor), ("Tanggal", inti.tanggal_indonesia(d["tanggal"]))],
                 1000, tebal=("Nomor",), bawah=3)


def _lingkup(doc, draf):
    for g in draf["lingkup"]:
        if g["bagian"]:
            nx._p(doc, g["bagian"], nx.PT_BAGIAN, tebal=True, atas=6, bawah=3, jaga=True)
        _butir(doc, g["butir"])
    if draf["tidak_termasuk"]:
        nx._p(doc, "Tidak termasuk", nx.PT_BAGIAN, tebal=True, atas=8, bawah=3, jaga=True)
        _butir(doc, draf["tidak_termasuk"], "✗", nx.ABU, font="Segoe UI Symbol")


def _jadwal(doc, draf):
    if draf["tahapan"]:
        t = nx._tabel(doc, (440, 4198, 1500, 3500))
        r = inti.baris_tabel(t)
        inti.ulang_kepala(r)
        for sel, teks in zip(r.cells, ("No", "Tahap", "Waktu", "Hasil")):
            nx._p(sel, teks, nx.PT_LABEL, tebal=True, warna=nx.ABU, bawah=5, jaga=True)
            inti.garis_sel(sel, nx.TINTA, 8, bottom="single")
        for n, x in enumerate(draf["tahapan"], 1):
            r = inti.baris_tabel(t)
            inti.jangan_pecah(r)
            nx._p(r.cells[0], n, warna=nx.ABU, atas=5, bawah=5)
            nx._p(r.cells[1], x["nama"], tebal=True, atas=5, bawah=5
                  ).paragraph_format.right_indent = Twips(160)
            nx._p(r.cells[2], f"{x['hari']} hari kerja" if x["hari"] else "–", atas=5, bawah=5)
            nx._p(r.cells[3], x["hasil"], atas=5, bawah=5)
            for sel in r.cells:
                inti.garis_sel(sel, nx.GARIS, 4, bottom="single")
        nx._p(doc, "Waktu dihitung sejak pembayaran tahap pertama dan materi lengkap kami terima.",
              nx.PT_LABEL, warna=nx.ABU, atas=5)
    if draf["dari_klien"]:
        nx._p(doc, "Yang kami perlukan dari Bapak/Ibu", nx.PT_BAGIAN, tebal=True, atas=10, bawah=3,
              jaga=True)
        _butir(doc, draf["dari_klien"])


def _biaya(doc, draf, tot):
    nx._rincian(doc, tot, 6, penawaran=True)
    nx._jarak(doc, 8, jaga=True)
    nx._total(doc, nx._rekap(tot, "Total biaya"), lanjut=False)
    if len(tot["jadwal"]) > 1:
        nx._jarak(doc, 14)
        nx._jadwal(doc, tot)
    if draf["opsi"]:
        nx._p(doc, "Pilihan tambahan", nx.PT_BAGIAN, tebal=True, atas=14, bawah=2, jaga=True)
        nx._p(doc, "Belum masuk dalam total di atas. Dapat ditambahkan bila dibutuhkan.",
              nx.PT_LABEL, warna=nx.ABU, bawah=3, jaga=True)
        t = nx._tabel(doc, (7138, 2500))
        for x in draf["opsi"]:
            r = inti.baris_tabel(t)
            inti.jangan_pecah(r)
            nx._p(r.cells[0], x["deskripsi"], tebal=True, atas=5, bawah=1 if x["keterangan"] else 5)
            if x["keterangan"]:
                nx._p(r.cells[0], x["keterangan"], nx.PT_LABEL, warna=nx.ABU, bawah=5)
            satuan = f" per {x['satuan']}" if x["satuan"] else ""
            nx._p(r.cells[1], f"{inti.rupiah(x['harga'])}{satuan}", atas=5, rata=nx.RATA_KANAN)
            for sel in r.cells:
                inti.garis_sel(sel, nx.GARIS, 4, bottom="single")


def rakit(doc, draf, d, k):
    """`k` = {atur, nomor, total, syarat, profil, portofolio, ttd, jenis}."""
    atur, tot = k["atur"], k["total"]
    _halaman(doc, atur, k["nomor"])
    _judul(doc, draf, d, k["nomor"])
    nx._jarak(doc, 16)
    isi = [("Total biaya", inti.rupiah(tot["total"]), nx.BIRU)]
    if d["waktu_kerja"]:
        isi.append(("Waktu pengerjaan", d["waktu_kerja"], nx.TINTA))
    isi.append(("Berlaku sampai", buat._tanggal_berlaku(d, atur), nx.TINTA))
    nx._ringkasan(doc, isi, True)

    bagian = _Bagian(doc)
    bagian("Ringkasan")
    _alinea(doc, draf["ringkasan"])
    if draf["konteks"] or draf["kebutuhan"]:
        bagian("Kebutuhan Bapak/Ibu")
        _alinea(doc, draf["konteks"])
        _butir(doc, draf["kebutuhan"])
    bagian("Solusi dan ruang lingkup")
    _alinea(doc, draf["solusi"])
    _lingkup(doc, draf)
    if draf["tahapan"] or draf["dari_klien"]:
        bagian("Jadwal pengerjaan")
        _jadwal(doc, draf)
    bagian("Biaya dan pembayaran")
    _biaya(doc, draf, tot)
    if k["profil"] or k["portofolio"]:
        bagian("Tentang kami")
        _alinea(doc, k["profil"])
        _butir(doc, k["portofolio"])
    bagian("Syarat dan persetujuan")
    n = 1
    for judul, butir in k["syarat"]:
        nx._p(doc, judul, nx.PT_ISI, tebal=True, atas=6, bawah=3, jaga=True)
        nx._daftar(doc, butir, awal=n, warna=nx.TINTA, kiri=400)
        n += len(butir)
    nx._penutup(doc, d, {**k, "atur": {
        **atur,
        "teks_persetujuan": "Apabila proposal ini disetujui, mohon tanda tangani kolom di bawah ini "
                            "dan kirimkan kembali kepada kami sebagai dasar mulai bekerja.",
        "teks_penutup_cta": "Apabila ada lingkup, jadwal, atau biaya yang ingin disesuaikan, silakan "
                            "sampaikan. Proposal revisi kami kirimkan paling lambat {sla}."}})


def buat_docx(draf, d, tujuan, *, atur, nomor, total, syarat, profil="", portofolio=(), ttd=False):
    """Tulis DOCX ke `tujuan` (Path)."""
    import docx

    template = buat.template_menu("nxtg")
    if not template.exists():
        raise ValueError(f"Template kop tidak ditemukan: {template.name}")
    jalur_ttd = buat.ttd_path("nxtg") if ttd else None
    if jalur_ttd and not jalur_ttd.is_file():
        raise ValueError("Tanda tangan digital belum dibuat. Gambar dulu di Riwayat NXTG, "
                         "Pengaturan Dokumen, atau hapus centangnya.")
    doc = docx.Document(str(template))
    inti.kosongkan_badan(doc)
    rakit(doc, draf, d, {"atur": atur, "nomor": nomor, "total": total, "syarat": syarat,
                         "profil": profil, "portofolio": list(portofolio), "ttd": jalur_ttd,
                         "jenis": "penawaran_layanan"})
    inti.tutup_badan(doc)
    Path(tujuan).parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(tujuan))

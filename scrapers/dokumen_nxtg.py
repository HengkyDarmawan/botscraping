"""
scrapers/dokumen_nxtg.py — Tata letak dokumen menu NXTG: penawaran, invoice, kwitansi.

Terpisah dari blok surat di `dokumen_buat.py` (dipakai menu Dokumen & Surat, PT
lain). Ketiganya satu keluarga: kop, judul, kotak ringkasan, tabel, dan total
memakai fungsi yang sama, jadi perubahan gaya cukup di satu tempat.

Yang dicari pembaca ditaruh paling atas (kotak ringkasan):
    penawaran  berapa, berlaku sampai kapan, berapa yang dibayar dulu
    invoice    berapa, kapan jatuh tempo, sudah lunas atau belum
    kwitansi   berapa yang diterima, lewat apa

Aturan gaya (dasar risetnya di docs/riset-desain-invoice.md):
  • Satu keluarga huruf tanpa kait. Angka Segoe UI sama lebar, jadi kolom uang
    lurus tanpa pengaturan tambahan.
  • Penekanan lewat ukuran dan ketebalan. Biru hanya untuk judul & total.
  • Tabel tanpa kotak: garis tegas di bawah kepala, garis tipis antarbaris.
  • "Rp" cukup di judul kolom dan di angka total.

Semua angka dibaca dari hasil `hitung()`; modul ini tidak menghitung apa pun.
"""
from copy import deepcopy

from docx.enum.text import WD_TAB_ALIGNMENT, WD_TAB_LEADER
from docx.oxml.ns import qn
from docx.shared import Emu, Pt, Twips
from docx.text.paragraph import Paragraph

from scrapers import docx_inti as inti
from scrapers import dokumen_buat as buat
from scrapers.docx_inti import RATA_KANAN, RATA_KIRI, RATA_TENGAH

FONT = "Segoe UI"
FONT_TEBAL = "Segoe UI Semibold"    # keluarga sendiri di Windows, bukan w:b

# Segoe UI 9,5pt setinggi baris Times 11pt dan huruf kecilnya sama besar.
PT_ISI = 9.5
PT_LABEL = 8.5
PT_BAGIAN = 10.5                    # judul bagian: "Rincian biaya", "Catatan"

TINTA = "14213D"
BIRU = "0057CC"                     # biru logo #006FFF digelapkan: 6,5:1 di atas putih
ABU = "556070"                      # 6,4:1 di atas putih, tetap terbaca saat dicetak
GARIS = "D5DBE5"
LATAR = "F2F6FC"
KUNING_TUA = "9A4B00"               # belum lunas: perlu tindakan, belum tentu telat
HIJAU = "067647"

MARGIN = 1134                       # 2 cm
LEBAR = 11906 - 2 * MARGIN          # 9638 twip

KOLOM_ITEM = (440, 4898, 1300, 1500, 1500)      # No|Deskripsi|Qty|Harga|Jumlah
KOLOM_REKAP = (4838, 2800, 2000)                # Terbilang|label|nilai
LOGO_CM = 3.6
PAD = 200                           # jarak isi ke tepi kotak berlatar
JUDUL = {"penawaran_layanan": "Penawaran Harga", "invoice_layanan": "Invoice",
         "kwitansi": "Kuitansi"}          # ejaan baku KBBI; kunci data tetap "kwitansi"


# ─── Alat tulis ───────────────────────────────────────────────────────────────

def _rgb(h):
    return inti.RGBColor.from_string(h)


def _tulis(p, teks, pt=PT_ISI, tebal=False, miring=False, warna=TINTA):
    return inti.gaya_run(p.add_run(str(teks)), pt, miring=miring,
                         font=FONT_TEBAL if tebal else FONT, warna=_rgb(warna))


def _p(wadah, teks="", pt=PT_ISI, tebal=False, warna=TINTA, atas=0, bawah=0,
       rata=None, miring=False, kiri=0, jaga=False):
    """
    Paragraf baru; paragraf bawaan sel yang masih kosong dipakai lebih dulu
    supaya tidak ada baris kosong di awal sel.
    """
    ps = wadah.paragraphs
    awal = hasattr(wadah, "_tc") and len(ps) == 1 and not ps[0].runs \
        and not ps[0]._p.findall(qn("w:pPr"))
    p = ps[0] if awal else wadah.add_paragraph()
    pf = p.paragraph_format
    pf.space_before, pf.space_after, pf.line_spacing = Pt(atas), Pt(bawah), 1.0
    pf.alignment = RATA_KIRI if rata is None else rata
    if kiri:
        pf.left_indent = Twips(kiri)
    if jaga:
        pf.keep_with_next = True
    if teks != "":
        _tulis(p, teks, pt, tebal, miring, warna)
    return p


def _tabel(wadah, lebar, margin_sel=0):
    return inti.tabel(wadah, lebar, garis=False, margin_sel=margin_sel, maks=LEBAR)


def _jarak(doc, pt, jaga=False):
    """Jarak antarbagian yang tingginya persis `pt`. `jaga`: menempel ke bagian sesudahnya."""
    p = doc.add_paragraph()
    pf = p.paragraph_format
    pf.space_before = pf.space_after = Pt(0)
    pf.line_spacing = Pt(pt)
    pf.keep_with_next = jaga or None
    return p


def _pasangan(sel, baris, tab, tebal=(), pt=PT_ISI, bawah=2, kiri=0):
    """Baris 'Label<tab>Nilai'; nilai panjang turun lurus di bawah nilainya."""
    for label, nilai in baris:
        p = _p(sel, bawah=bawah, kiri=kiri + tab)
        p.paragraph_format.first_line_indent = Twips(-tab)
        p.paragraph_format.tab_stops.add_tab_stop(Twips(kiri + tab), WD_TAB_ALIGNMENT.LEFT)
        _tulis(p, label, pt, warna=ABU)
        _tulis(p, f"\t{nilai}", pt, tebal=label in tebal)


def _bagian(doc, teks, atas=0, bawah=4):
    return _p(doc, teks, PT_BAGIAN, tebal=True, atas=atas, bawah=bawah, jaga=True)


def _daftar(doc, butir, awal=1, pt=PT_LABEL, warna=ABU, kiri=300, bawah=2):
    """Daftar bernomor menggantung, satu butir tidak terpecah antarhalaman."""
    for i, teks in enumerate(butir, awal):
        p = _p(doc, bawah=bawah, kiri=kiri)
        p.paragraph_format.first_line_indent = Twips(-kiri)
        p.paragraph_format.tab_stops.add_tab_stop(Twips(kiri), WD_TAB_ALIGNMENT.LEFT)
        p.paragraph_format.keep_together = True
        _tulis(p, f"{i}.\t{teks}", pt, warna=warna)


def _alinea(d, kunci="catatan"):
    return [x.strip() for x in str(d.get(kunci) or "").split("\n") if x.strip()]


# ─── Halaman: kop ringkas & footer ────────────────────────────────────────────

def _halaman(doc, k):
    s = doc.sections[0]
    s.left_margin = s.right_margin = Twips(MARGIN)
    s.top_margin, s.bottom_margin = Twips(1134), Twips(1020)
    s.header_distance, s.footer_distance = Twips(794), Twips(624)
    _kop(s.header, k["atur"])
    inti.pasang_footer(doc, f"{k['atur'].get('catatan_footer') or k['atur'].get('nama_usaha')}"
                            f" · {JUDUL[k['jenis']]} {k['nomor']}",
                       pt=8, lebar=LEBAR, font=FONT, warna=_rgb(ABU))


def _kop(header, atur):
    """
    Kop ringkas: logo di kiri, identitas di kanan.

    Logo diambil dari kop surat yang sama (elemen gambarnya dipindah, jadi
    relationship-nya tetap sah). Mengganti logo di `kop NXTG.docx` otomatis
    berlaku di sini.
    """
    gambar = next(header._element.iter(qn("w:drawing")), None)
    gambar = deepcopy(gambar) if gambar is not None else None
    for anak in list(header._element):
        header._element.remove(anak)
    t = _tabel(_WadahKop(header), (3638, 6000))
    kiri, kanan = inti.baris_tabel(t).cells
    p = _p(kiri)
    p.paragraph_format.left_indent = Twips(-58)     # tepi kosong bawaan PNG logo
    if gambar is not None:
        r = p.add_run()._r
        r.append(gambar)
        _ukuran_gambar(gambar, LOGO_CM)
    else:
        _tulis(p, atur.get("nama_usaha") or "", 14, tebal=True)

    _p(kanan, atur.get("nama_usaha") or "", 10, tebal=True, rata=RATA_KANAN, bawah=1)
    for teks in _dua_baris(atur.get("alamat") or ""):
        _p(kanan, teks, PT_LABEL, warna=ABU, rata=RATA_KANAN)
    kontak = [x for x in (buat.format_telepon(atur.get("telepon")), atur.get("email")) if x]
    if kontak:
        _p(kanan, "  ·  ".join(kontak), PT_LABEL, warna=ABU, rata=RATA_KANAN)
    # Jarak kop ke isi ikut di header, jadi berlaku juga di halaman kedua.
    p = header.add_paragraph()
    p.paragraph_format.space_before = p.paragraph_format.space_after = Pt(0)
    p.paragraph_format.line_spacing = Pt(18)


def _dua_baris(alamat, batas=60):
    """Alamat panjang dibagi di koma yang membuat kedua barisnya paling seimbang."""
    alamat = " ".join(alamat.split())
    potong = [i + 1 for i, h in enumerate(alamat) if h == ","]
    if len(alamat) <= batas or not potong:
        return [alamat] if alamat else []
    i = min(potong, key=lambda i: abs(len(alamat) - 2 * i))
    return [alamat[:i], alamat[i:].strip()]


class _WadahKop:
    """Header.add_table meminta lebar; `inti.tabel` memanggilnya tanpa lebar."""
    def __init__(self, header):
        self.header = header

    def add_table(self, rows, cols):
        return self.header.add_table(rows, cols, Twips(LEBAR))


def _ukuran_gambar(gambar, lebar_cm):
    ukuran = [e for e in gambar.iter()
              if e.tag in (qn("wp:extent"), qn("a:ext")) and e.get("cx")]
    lama = ukuran[0]
    cx = int(inti.Cm(lebar_cm))
    cy = int(Emu(cx * int(lama.get("cy")) // int(lama.get("cx"))))
    for e in ukuran:
        e.set("cx", str(cx))
        e.set("cy", str(cy))


# ─── Bagian isi ───────────────────────────────────────────────────────────────

def _judul(doc, k, longgar, kepada, baris, tebal=(), tab=1500):
    """
    Judul, lalu penerima di kiri dan data pencocokan di kanan.

    `kepada` = [(teks, "label" | "nama" | "")]; `baris` = [(label, nilai)].
    """
    t = _tabel(doc, (5338, 4300))
    r = inti.baris_tabel(t)
    inti.jangan_pecah(r)
    _p(r.cells[0], JUDUL[k["jenis"]], 26, tebal=True, warna=BIRU,
       bawah=8 if longgar else 4, jaga=True)
    r = inti.baris_tabel(t)
    inti.jangan_pecah(r)
    kiri, kanan = r.cells
    for teks, gaya in kepada:
        if not teks:
            continue
        p = _p(kiri, teks, {"label": PT_LABEL, "nama": 11.5}.get(gaya, PT_ISI),
               tebal=gaya == "nama", warna=ABU if gaya == "label" else TINTA,
               bawah=2 if gaya else 1)
        p.paragraph_format.right_indent = Twips(500)
    _pasangan(kanan, baris, tab, tebal=tebal, bawah=3)


def _ringkasan(doc, isi, longgar):
    """
    Kotak ringkasan; angka utama paling kiri dan paling besar.

    `isi` = [(label, teks, warna)], 1 sampai 3 butir; butir pertama yang utama.
    """
    lebar = {1: (LEBAR,), 2: (4838, 4800), 3: (4838, 2800, 2000)}[len(isi)]
    t = _tabel(doc, lebar, margin_sel=PAD)
    pad = 9 if longgar else 6
    atas, bawah = inti.baris_tabel(t), inti.baris_tabel(t)
    for i, (label, teks, warna) in enumerate(isi):
        for r in (atas, bawah):
            inti.jangan_pecah(r)
            inti.warnai(r.cells[i], LATAR)
        _p(atas.cells[i], label, PT_LABEL, warna=ABU, atas=pad, jaga=True)
        # Garis dasar disamakan: angka besar dan teks kecil sama-sama rata bawah.
        inti.anak(bawah.cells[i]._tc.get_or_add_tcPr(), "w:vAlign",
                  inti.URUT_TCPR).set(qn("w:val"), "bottom")
        _p(bawah.cells[i], teks, 11.5 if i else 20, tebal=True, warna=warna,
           bawah=pad + 3 if i else pad)


def _rekap(tot, label_total):
    """Baris rekap `hitung()` dengan label kalimat biasa, tanpa baris yang mengulang total."""
    ganti = {"TOTAL": label_total, "SISA TAGIHAN": "Sisa tagihan"}
    rekap = [(ganti.get(x[0], x[0]), *x[1:]) for x in buat.rekap_baris(tot)]
    return [x for x in rekap[:-1] if (x[0], x[1]) != ("Jumlah", rekap[-1][1])] + rekap[-1:]


def _uang(sel, nilai, tebal=False, pt=PT_ISI, rp=False, warna=TINTA, atas=0, bawah=0):
    return _p(sel, inti.rupiah(nilai) if rp else inti.angka(nilai), pt, tebal, warna,
              atas, bawah, rata=RATA_KANAN)


def _rincian(doc, tot, sela, penawaran=False):
    """Tabel item. `penawaran` ikut mencetak harga perpanjangan normal."""
    t = _tabel(doc, KOLOM_ITEM, margin_sel=0)
    r = inti.baris_tabel(t)
    inti.ulang_kepala(r)
    for sel, teks, rata in zip(r.cells, ("No", "Deskripsi", "Qty", "Harga (Rp)", "Jumlah (Rp)"),
                               (None, None, RATA_TENGAH, RATA_KANAN, RATA_KANAN)):
        _p(sel, teks, PT_LABEL, tebal=True, warna=ABU, bawah=5, rata=rata, jaga=True)
        inti.garis_sel(sel, TINTA, 8, bottom="single")
    bertahap = tot.get("tahap_tagih") or (penawaran and len(tot["jadwal"]) > 1)
    for n, b in enumerate(tot["baris"], 1):
        r = inti.baris_tabel(t)
        inti.jangan_pecah(r)
        no, desk, qty, harga, jumlah = r.cells
        _p(no, n, warna=ABU, atas=sela)
        sub = buat._sub_baris(b, penawaran=penawaran)
        p = _p(desk, b["deskripsi"], tebal=True, atas=sela, bawah=1 if sub else sela)
        p.paragraph_format.right_indent = Twips(160)
        if b["diskon_persen"]:
            _tulis(p, f"  (diskon {b['diskon_persen']}%)", PT_LABEL, warna=ABU)
        # Penanda termin hanya bila pembayarannya memang bertahap; invoice yang
        # menagih seluruhnya sekaligus tidak diberi penanda.
        # Spasi tak-putus: penanda pindah utuh ke baris berikut bila tak muat.
        if bertahap and b["jumlah"] > 0 and b.get("termin") in buat.TERMIN_ITEM:
            tanda = buat.TERMIN_ITEM[b["termin"]]["singkat"].replace(" ", "\u00a0")
            _tulis(p, f"  ({tanda})", PT_LABEL, warna=ABU)
        for j, teks in enumerate(sub):
            _p(desk, teks, PT_LABEL, warna=ABU, bawah=sela if j == len(sub) - 1 else 0
               ).paragraph_format.right_indent = Twips(160)
        _p(qty, f"{inti.angka(b['qty'])} {b.get('satuan') or ''}".strip(), atas=sela,
           rata=RATA_TENGAH)
        mode = b.get("mode_harga", "satuan")
        if mode == "satuan":
            _uang(harga, b["harga"], atas=sela)
        elif mode == "langsung" and b["qty"] == 1:
            # Harga total untuk satu paket = harga satuannya.
            _uang(harga, b["jumlah"] + (b.get("diskon_nilai") or 0), atas=sela)
        else:
            _p(harga, "–", warna=ABU, atas=sela, rata=RATA_KANAN)
        if mode == "tanpa":
            _p(jumlah, b.get("label_tanpa") or buat.LABEL_TANPA[0], warna=HIJAU, atas=sela,
               rata=RATA_KANAN)
        else:
            _uang(jumlah, b["jumlah"], atas=sela)
        for sel in r.cells:
            inti.garis_sel(sel, GARIS, 4, bottom="single")
    for sel in r.cells:         # total tidak pernah sendirian di halaman baru
        for p in sel.paragraphs:
            p.paragraph_format.keep_with_next = True


def _total(doc, rekap, lanjut=True):
    """
    Rekap di kanan, terbilang di kiri sejajar baris pertama rekap.

    `lanjut`: total menempel ke bagian sesudahnya (rekening di invoice).
    """
    t = _tabel(doc, KOLOM_REKAP)
    for i, (label, nilai, tebal, _) in enumerate(rekap):
        r = inti.baris_tabel(t)
        inti.jangan_pecah(r)
        akhir = i == len(rekap) - 1
        jarak = 7 if akhir else 3
        pt = 11.5 if akhir else PT_ISI
        _p(r.cells[1], label, pt, tebal or akhir, TINTA if tebal or akhir else ABU, jarak, jarak)
        _uang(r.cells[2], nilai, tebal or akhir, pt, rp=akhir, warna=BIRU if akhir else TINTA,
              atas=jarak, bawah=jarak)
        if akhir:
            # Tanpa garis bawah: baris tunggal ikut meninggi saat terbilangnya
            # panjang, dan garisnya turun menjauh dari angkanya.
            if len(rekap) > 1:
                for sel in r.cells[1:]:
                    inti.garis_sel(sel, TINTA, 8, top="single")
    kiri = t.rows[0].cells[0]
    if len(t.rows) > 1:
        kiri = kiri.merge(t.rows[-1].cells[0])
        for p in kiri.paragraphs[1:]:       # merge menyisakan paragraf tiap baris
            p._p.getparent().remove(p._p)
    kata = inti.rupiah_kata(rekap[-1][1])
    _p(kiri, "Terbilang", PT_LABEL, warna=ABU, atas=3, bawah=1)
    _p(kiri, kata[:1].upper() + kata[1:]).paragraph_format.right_indent = Twips(500)
    inti.jaga_bersama(t)
    # Sel lanjutan dari sel gabungan tidak terjangkau `rows[i].cells`, padahal
    # Word membaca keepNext dari sel pertama tiap baris: tanpa ini rekening
    # bisa pindah halaman sendirian, terpisah dari totalnya.
    baris_akhir = list(t.rows[-1]._tr.iter(qn("w:p")))
    for px in t._tbl.iter(qn("w:p")):
        pf = Paragraph(px, None).paragraph_format
        pf.keep_with_next = True if lanjut or px not in baris_akhir else None
        if px.find(qn("w:r")) is None:
            pf.space_before = pf.space_after = Pt(0)
            pf.line_spacing = Pt(1)


def _jadwal(doc, tot):
    """
    Jadwal tahap. Di invoice hanya tahap yang ditagih diberi rincian (dan
    disorot); di penawaran semua tahap, karena belum ada yang ditagih.
    """
    sekarang = tot.get("tahap_tagih") or 0
    _bagian(doc, "Jadwal pembayaran")
    t = _tabel(doc, (1900, 5738, 2000), margin_sel=100 if sekarang else 0)
    for tahap in tot["jadwal"]:
        r = inti.baris_tabel(t)
        inti.jangan_pecah(r)
        ini = tahap["ke"] == sekarang
        rinci = ini or not sekarang
        nama, kapan, nominal = r.cells
        _p(nama, f"{tahap['ke']}. {tahap['label']}", tebal=ini, atas=4, bawah=0 if ini else 4)
        if ini:
            _p(nama, "ditagih sekarang", PT_LABEL, warna=BIRU, bawah=4)
        _p(kapan, tahap["pemicu"], atas=4, bawah=0 if rinci else 4)
        if rinci:
            _p(kapan, tahap["rincian"], PT_LABEL, warna=ABU, bawah=4)
        _uang(nominal, tahap["nominal"], tebal=ini, rp=True, atas=4)
        for sel in r.cells:
            inti.garis_sel(sel, GARIS, 4, bottom="single")
            if ini:
                inti.warnai(sel, LATAR)
    inti.jaga_bersama(t)


def _ttd_kami(sel, d, k):
    """Tempat, tanggal, dan tanda tangan NXTG."""
    atur = k["atur"]
    _p(sel, f"{atur.get('kota_surat') or 'Jakarta'}, {inti.tanggal_indonesia(d['tanggal'])}",
       atas=9, bawah=1)
    _p(sel, buat._teks(atur, "teks_hormat"))
    ruang = buat.RUANG_TTD + 4
    if k.get("ttd"):
        buat._gambar_ttd(_p(sel, atas=2, jaga=True), k["ttd"])
        ruang = 0
    _p(sel, atur.get("penanda_nama") or "", PT_BAGIAN, tebal=True, atas=ruang, bawah=1, jaga=True)
    for teks in (atur.get("penanda_jabatan"), atur.get("nama_usaha")):
        if teks:
            _p(sel, teks, warna=ABU)


# ─── Invoice ──────────────────────────────────────────────────────────────────

def _bayar_ttd(doc, d, k):
    atur = k["atur"]
    lunas = d.get("status_bayar") == "lunas"
    t = _tabel(doc, (5338, 700, 3600))
    r = inti.baris_tabel(t)
    inti.jangan_pecah(r)
    kiri, _, kanan = r.cells
    inti.warnai(kiri, LATAR)
    _p(kiri, "Rekening pembayaran" if lunas else "Pembayaran melalui transfer bank",
       PT_BAGIAN, tebal=True, atas=9, bawah=5, kiri=PAD)
    baris = [(label, nilai) for label, nilai in (
        ("Bank", atur.get("bank")), ("No. rekening", atur.get("rekening")),
        ("Atas nama", atur.get("rekening_atas_nama") or atur.get("nama_usaha"))) if nilai]
    _pasangan(kiri, baris, 1300, tebal=("No. rekening",), bawah=5, kiri=PAD)
    if d.get("jatuh_tempo") and not lunas:
        p = _p(kiri, buat._teks(atur, "teks_invoice_layanan_bayar", nomor=k["nomor"],
                                jatuh_tempo=inti.tanggal_indonesia(d["jatuh_tempo"])),
               PT_LABEL, warna=ABU, atas=5, kiri=PAD)
        p.paragraph_format.right_indent = Twips(PAD)
    kiri.paragraphs[-1].paragraph_format.space_after = Pt(10)

    _ttd_kami(kanan, d, k)


def _catatan_invoice(doc, d, k):
    """Catatan bebas dari form, lalu konfirmasi transfer, tahap lanjut, PPh 23."""
    atur, tot = k["atur"], k["total"]
    butir = _alinea(d)
    if d.get("status_bayar") != "lunas":
        butir.append(buat._teks(atur, "teks_sk_b4_konfirmasi", kontak=buat._kontak_bayar(atur)))
        if tot.get("tahap_tagih") and tot["tahap_tagih"] < len(tot["jadwal"]):
            butir.append(buat._teks(atur, "teks_sk_inv_lanjut"))
        butir.append(buat._teks(atur, "teks_sk_inv_pph23"))
    butir = [b for b in butir if b]
    if butir:
        _bagian(doc, "Catatan", atas=11, bawah=3)
        _daftar(doc, butir)


def _invoice(doc, d, k):
    tot = k["total"]
    rekap = _rekap(tot, "Total tagihan")
    # Invoice pendek diberi napas; invoice bertahap/panjang dijaga satu halaman.
    longgar = len(tot["baris"]) <= 4 and not tot.get("tahap_tagih")

    # Jatuh tempo tidak diulang di data kanan: ada di ringkasan tepat di bawahnya.
    baris = [("Nomor invoice", k["nomor"]),
             ("Tanggal terbit", inti.tanggal_indonesia(d["tanggal"]))]
    for label, nilai in (("Tahap tagihan", buat.label_tahap(tot)),
                         ("Nomor PO", d.get("po_nomor")), ("Referensi", d.get("referensi"))):
        if nilai:
            baris.append((label, nilai))
    _judul(doc, k, longgar, [
        ("Ditagihkan kepada", "label"), (d["pelanggan_nama"], "nama"),
        ("u.p. " + buat._nama_sapaan(d) if d.get("pelanggan_pic") else "", ""),
        (buat.alamat_lengkap(d), ""),
        (f"NPWP {d['pelanggan_npwp']}" if d.get("pelanggan_npwp") else "", ""),
    ], baris, tebal=("Nomor invoice", "Tahap tagihan"))

    lunas = d.get("status_bayar") == "lunas"
    isi = [(rekap[-1][0], inti.rupiah(rekap[-1][1]), BIRU)]
    if d.get("jatuh_tempo"):
        isi.append(("Jatuh tempo", inti.tanggal_indonesia(d["jatuh_tempo"]), TINTA))
    isi.append(("Status", "Lunas" if lunas else "Belum lunas", HIJAU if lunas else KUNING_TUA))
    _jarak(doc, 22 if longgar else 10)
    _ringkasan(doc, isi, longgar)
    _jarak(doc, 24 if longgar else 11)
    _rincian(doc, tot, 8 if longgar else 4)
    _jarak(doc, 12 if longgar else 5, jaga=True)
    _total(doc, rekap)
    _jarak(doc, 28 if longgar else 11, jaga=True)
    if tot.get("tahap_tagih"):
        _jadwal(doc, tot)
        _jarak(doc, 11, jaga=True)
    _bayar_ttd(doc, d, k)
    _catatan_invoice(doc, d, k)


# ─── Penawaran ────────────────────────────────────────────────────────────────

def _berlaku(d, k, grup):
    """
    Tanggal berlaku, hanya bila memang tercetak di S&K dokumen ini.

    Butirnya bisa dimatikan atau diganti di form; ringkasan tidak boleh
    menjanjikan tanggal yang tidak ada di syaratnya.
    """
    tgl = buat._tanggal_berlaku(d, k["atur"])
    return tgl if any(tgl in teks for _, butir in grup for teks in butir) else ""


def _pembuka(doc, d, k):
    atur = k["atur"]
    lay = buat.layanan_teks(d.get("layanan") or []) or "website"
    if d.get("transaksi") == "perpanjangan" and d.get("layanan_berakhir"):
        teks = buat._teks(atur, "teks_pembuka_layanan_perpanjangan", layanan=lay,
                          domain=f" untuk domain {d['domain']}" if d.get("domain") else "",
                          pelanggan=d["pelanggan_nama"],
                          berakhir=inti.tanggal_indonesia(d["layanan_berakhir"]))
    else:
        teks = buat._teks(atur, "teks_pembuka_layanan_baru", layanan=lay,
                          pelanggan=d["pelanggan_nama"])
    _p(doc, buat._teks(atur, "teks_salam"), atas=16, bawah=5)
    _p(doc, teks, bawah=12)


def _layanan_aktif(doc, d):
    """Data layanan yang akan diperpanjang (perpanjangan saja)."""
    akhir = d.get("layanan_berakhir")
    if d.get("transaksi") != "perpanjangan" or not akhir:
        return
    sisa = (akhir - d["tanggal"]).days
    baris = [("Layanan", buat.layanan_teks(d.get("layanan") or []))]
    for label, nilai in (("Domain", d.get("domain")), ("Paket saat ini", d.get("paket_lama"))):
        if nilai:
            baris.append((label, nilai))
    if d.get("layanan_aktif_sejak"):
        baris.append(("Aktif sejak", inti.tanggal_indonesia(d["layanan_aktif_sejak"])))
    baris.append(("Berakhir pada", inti.tanggal_indonesia(akhir)))
    baris.append(("Sisa waktu", f"{sisa} hari lagi, terhitung dari tanggal surat" if sisa > 0
                  else "berakhir hari ini" if sisa == 0 else f"sudah lewat {-sisa} hari"))
    if d.get("layanan_mulai"):
        baris.append(("Periode baru mulai", inti.tanggal_indonesia(d["layanan_mulai"])))
    _bagian(doc, "Layanan yang diperpanjang")
    t = _tabel(doc, (2400, 7238))
    for label, nilai in baris:
        r = inti.baris_tabel(t)
        inti.jangan_pecah(r)
        _p(r.cells[0], label, warna=ABU, atas=3, bawah=3)
        _p(r.cells[1], nilai, tebal=label == "Berakhir pada", atas=3, bawah=3)
        for sel in r.cells:
            inti.garis_sel(sel, GARIS, 4, bottom="single")
    inti.jaga_bersama(t)
    _jarak(doc, 16)


def _spesifikasi(doc, d):
    """Satu paket → tabel spesifikasi; 2 atau 3 paket → tabel perbandingan."""
    paket = d.get("paket") or []
    if not paket:
        return
    banyak = len(paket) > 1
    baris = [(label, [p["spek"].get(kunci) for p in paket]) for kunci, label in buat.SPEK
             if any(p["spek"].get(kunci) for p in paket)]
    if any(p.get("harga_teks") for p in paket):
        baris.append(("Harga", [p.get("harga_teks") for p in paket]))
    _bagian(doc, "Perbandingan paket" if banyak else "Spesifikasi paket")
    kolom = (LEBAR - 2400) // len(paket)
    t = _tabel(doc, [LEBAR - kolom * len(paket)] + [kolom] * len(paket), margin_sel=100)
    rata_tepi = Twips(-100)         # label sejajar tepi kiri bagian lain
    r = inti.baris_tabel(t)
    inti.ulang_kepala(r)
    for sel in r.cells:
        inti.garis_sel(sel, TINTA, 8, bottom="single")
        inti.anak(sel._tc.get_or_add_tcPr(), "w:vAlign", inti.URUT_TCPR).set(qn("w:val"), "bottom")
    _p(r.cells[0], "Spesifikasi", PT_LABEL, tebal=True, warna=ABU, atas=5, bawah=5, jaga=True
       ).paragraph_format.left_indent = rata_tepi
    for sel, p in zip(r.cells[1:], paket):
        saran = p.get("rekomendasi") and banyak
        if saran:
            inti.warnai(sel, LATAR)
            _p(sel, "Rekomendasi", PT_LABEL, warna=BIRU, atas=5, jaga=True)
        _p(sel, p["nama"], tebal=True, atas=0 if saran else 5, bawah=5, jaga=True)
    for label, nilai in baris:
        r = inti.baris_tabel(t)
        inti.jangan_pecah(r)
        _p(r.cells[0], label, warna=ABU, atas=4, bawah=4).paragraph_format.left_indent = rata_tepi
        for sel, p, n in zip(r.cells[1:], paket, nilai):
            _p(sel, n or "–", tebal=label == "Harga", atas=4, bawah=4)
            if p.get("rekomendasi") and banyak:
                inti.warnai(sel, LATAR)
        for sel in r.cells:
            inti.garis_sel(sel, GARIS, 4, bottom="single")
    _jarak(doc, 18)


def _cakupan(doc, d):
    """Dua kolom: yang termasuk dan yang tidak termasuk dalam penawaran."""
    kolom = [(j, isi, tanda, warna) for j, isi, tanda, warna in (
        ("Termasuk", d.get("termasuk") or [], "✓", HIJAU),
        ("Tidak termasuk", d.get("tidak_termasuk") or [], "✗", ABU)) if isi]
    if not kolom:
        return
    t = _tabel(doc, (4619, 400, 4619))
    r = inti.baris_tabel(t)
    inti.jangan_pecah(r)
    for sel, (judul, isi, tanda, warna) in zip((r.cells[0], r.cells[2]), kolom):
        _p(sel, judul, PT_BAGIAN, tebal=True, bawah=4, jaga=True)
        for teks in isi:
            p = _p(sel, bawah=3, kiri=280)
            p.paragraph_format.first_line_indent = Twips(-280)
            p.paragraph_format.tab_stops.add_tab_stop(Twips(280), WD_TAB_ALIGNMENT.LEFT)
            inti.gaya_run(p.add_run(tanda), PT_ISI, font="Segoe UI Symbol", warna=_rgb(warna))
            _tulis(p, f"\t{teks}")
    _jarak(doc, 16)


def _syarat(doc, grup):
    """S&K per kelompok; nomornya bersambung supaya bisa dirujuk."""
    if not grup:
        return
    _bagian(doc, "Syarat dan ketentuan", bawah=2)
    n = 1
    for judul, butir in grup:
        if judul:
            _p(doc, judul, PT_ISI, tebal=True, warna=BIRU, atas=6, bawah=3, jaga=True)
        _daftar(doc, butir, awal=n, warna=TINTA, kiri=400)
        n += len(butir)


def _penutup(doc, d, k):
    """Catatan, kalimat penutup, kontak, lalu dua kolom tanda tangan yang selalu bersama."""
    atur = k["atur"]
    catatan = _alinea(d)
    if catatan:
        _bagian(doc, "Catatan", atas=12, bawah=3)
        for teks in catatan:
            _p(doc, teks, bawah=3)
    _p(doc, buat._teks(atur, "teks_penutup_cta", sla=atur.get("sla") or "1x24 jam kerja"),
       atas=14, bawah=5)
    _p(doc, buat._teks(atur, "teks_penutup"), bawah=10)

    _p(doc, buat._teks(atur, "teks_kontak_judul"), bawah=3, jaga=True)
    # Satu baris: dua baris yang dihemat menentukan apakah tanda tangan masih
    # muat di halaman 2 pada penawaran satu layanan.
    wa, telepon = (buat.format_telepon(atur.get(x)) for x in ("penanda_wa", "telepon"))
    p = _p(doc, jaga=True)
    _tulis(p, atur.get("penanda_nama") or "", tebal=True)
    _tulis(p, "".join(f"  ·  {x}" for x in (
        atur.get("penanda_jabatan"), telepon if telepon != wa else "",
        f"WhatsApp {wa}" if wa else "", atur.get("penanda_email") or atur.get("email")) if x))
    _jarak(doc, 14, jaga=True)

    t = _tabel(doc, (3900, 500, 5238))
    r = inti.baris_tabel(t)
    inti.jangan_pecah(r)
    _ttd_kami(r.cells[0], d, k)
    klien = r.cells[2]
    inti.warnai(klien, LATAR)
    _p(klien, "Persetujuan klien", PT_BAGIAN, tebal=True, atas=9, bawah=3, kiri=PAD)
    _p(klien, buat._teks(atur, "teks_persetujuan"), PT_LABEL, warna=ABU, bawah=6, kiri=PAD
       ).paragraph_format.right_indent = Twips(PAD)
    _p(klien, "Disetujui oleh,", bawah=buat.RUANG_TTD - 4, kiri=PAD)
    # Garis isian memakai tab bergaris, jadi panjangnya pasti dan bukan deretan titik.
    for label, nilai in (("Nama", d.get("pelanggan_pic")), ("Jabatan", d.get("pelanggan_jabatan")),
                         ("Tanggal", "")):
        p = _p(klien, bawah=5, kiri=PAD)
        tabs = p.paragraph_format.tab_stops
        tabs.add_tab_stop(Twips(PAD + 1000), WD_TAB_ALIGNMENT.LEFT)
        _tulis(p, f"{label}\t", warna=ABU)
        if nilai:
            _tulis(p, nilai, tebal=label == "Nama")
        else:
            tabs.add_tab_stop(Twips(5238 - PAD), WD_TAB_ALIGNMENT.RIGHT, WD_TAB_LEADER.LINES)
            _tulis(p, "\t", warna=ABU)
    _p(klien, d["pelanggan_nama"], tebal=True, bawah=10, kiri=PAD)


def _penawaran(doc, d, k):
    tot = k["total"]
    rekap = _rekap(tot, "Total penawaran")
    grup = [(judul, [b["teks"] for b in butir if b["aktif"]])
            for judul, butir in buat.syarat_layanan_grup(d, k["atur"], tot)]
    grup = [(j, b) for j, b in grup if b]
    lampiran = d.get("lampiran") or []

    baris = [("Nomor", k["nomor"]), ("Tanggal", inti.tanggal_indonesia(d["tanggal"])),
             ("Hal", k["hal"])]
    if lampiran:
        baris.append(("Lampiran", f"{len(lampiran)} ({inti.angka_ke_kata(len(lampiran))}) "
                                  f"berkas {', '.join(lampiran)}"))
    _judul(doc, k, True, [
        ("Kepada Yth.", "label"), (d["pelanggan_nama"], "nama"),
        ("u.p. " + buat._nama_sapaan(d), ""), (buat.alamat_lengkap(d), ""),
    ], baris, tebal=("Nomor",), tab=1000)
    _pembuka(doc, d, k)

    isi = [(rekap[-1][0], inti.rupiah(rekap[-1][1]), BIRU)]
    berlaku = _berlaku(d, k, grup)
    if berlaku:
        isi.append(("Berlaku sampai", berlaku, TINTA))
    if len(tot["jadwal"]) > 1:
        isi.append(("Pembayaran tahap 1",
                    inti.rupiah(tot["jadwal"][0]["nominal"]), TINTA))
    _ringkasan(doc, isi, True)
    _jarak(doc, 18)
    _layanan_aktif(doc, d)
    _spesifikasi(doc, d)
    _bagian(doc, "Rincian biaya", bawah=6)
    _rincian(doc, tot, 6, penawaran=True)
    _jarak(doc, 8, jaga=True)
    _total(doc, rekap, lanjut=False)
    _jarak(doc, 16)
    if len(tot["jadwal"]) > 1:
        _jadwal(doc, tot)
        _jarak(doc, 16)
    _cakupan(doc, d)
    _syarat(doc, grup)
    _penutup(doc, d, k)


# ─── Kwitansi ─────────────────────────────────────────────────────────────────

def _kotak_meterai(sel, lebar=1500):
    """Tempat menempel meterai, tepat di kiri tanda tangan."""
    p = _p(sel, atas=24, kiri=5338 - lebar, rata=RATA_TENGAH)
    p.paragraph_format.right_indent = Twips(120)    # tanpa ini tepi kanannya terpotong sel
    tepi = inti.anak(p._p.get_or_add_pPr(), "w:pBdr", inti.URUT_PPR)
    for sisi in ("top", "left", "bottom", "right"):
        tepi.append(inti.el("w:" + sisi, val="dashed", sz=6, color="9AA5B5",
                            space=14 if sisi in ("top", "bottom") else 4))
    _tulis(p, "Meterai", PT_LABEL, warna=ABU).add_break()
    _tulis(p, "Rp10.000", PT_LABEL, warna=ABU)


def _kwitansi(doc, d, k):
    atur = k["atur"]
    jumlah = inti.ke_int(d.get("jumlah_terima"), "Jumlah yang diterima")
    baris = [("Nomor kuitansi", k["nomor"]), ("Tanggal", inti.tanggal_indonesia(d["tanggal"]))]
    if d.get("invoice_nomor"):
        baris.append(("Untuk invoice", d["invoice_nomor"]))
    if d.get("invoice_tanggal"):
        baris.append(("Tanggal invoice", inti.tanggal_indonesia(d["invoice_tanggal"])))
    _judul(doc, k, True, [
        ("Sudah terima dari", "label"), (d["pelanggan_nama"], "nama"),
        (buat.alamat_lengkap(d), ""),
    ], baris, tebal=("Nomor kuitansi",), tab=1600)

    _jarak(doc, 22)
    isi = [("Jumlah diterima", inti.rupiah(jumlah), BIRU)]
    if d.get("cara_bayar"):
        isi.append(("Cara pembayaran", d["cara_bayar"], TINTA))
    _ringkasan(doc, isi, True)
    _jarak(doc, 14)

    kata = inti.rupiah_kata(jumlah)
    t = _tabel(doc, (2400, 7238))
    for label, nilai in (
            ("Uang sejumlah", kata[:1].upper() + kata[1:]),
            ("Untuk keperluan", buat._teks(atur, "teks_kwitansi_peruntukan",
                                            peruntukan=d["peruntukan"]))):
        r = inti.baris_tabel(t)
        inti.jangan_pecah(r)
        _p(r.cells[0], label, warna=ABU, atas=8, bawah=8)
        _p(r.cells[1], nilai, tebal=label == "Uang sejumlah", atas=8, bawah=8)
        for sel in r.cells:
            inti.garis_sel(sel, GARIS, 4, bottom="single")
    _jarak(doc, 20)

    t = _tabel(doc, (5338, 700, 3600))
    r = inti.baris_tabel(t)
    inti.jangan_pecah(r)
    kiri, _, kanan = r.cells
    if d.get("catatan"):
        _p(kiri, "Catatan", PT_BAGIAN, tebal=True, atas=9, bawah=3)
        for teks in _alinea(d):
            _p(kiri, teks, PT_LABEL, warna=ABU, bawah=2)
    if jumlah > buat.BATAS_METERAI:     # pengingat bea meterai, bukan jaminan hukum
        _kotak_meterai(kiri)
    _ttd_kami(kanan, d, k)


RAKIT = {"penawaran_layanan": _penawaran, "invoice_layanan": _invoice, "kwitansi": _kwitansi}


def rakit(doc, d, k):
    """Susun satu dokumen NXTG ke `doc` yang badannya sudah dikosongkan."""
    _halaman(doc, k)
    RAKIT[k["jenis"]](doc, d, k)

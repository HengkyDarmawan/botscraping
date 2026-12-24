"""
scrapers/dokumen_buat.py — Penyusun badan dokumen bisnis di atas kop NXTG.

Berbeda dari `dokumen_isb.py` yang mengganti placeholder di template berisi,
`dokumen/template NXTG.docx` hanyalah SHELL: badannya satu paragraf kosong, nol
tabel, nol placeholder, dan seluruh isinya ada di `word/header1.xml`. Jadi
seluruh badan surat dirakit di sini, sementara kop surat, ukuran A4, margin
1440 twip, dan pengulangan kop di setiap halaman tetap diwarisi dari `sectPr`
template.

Menambah jenis dokumen = menambah satu entri di `JENIS`, bukan menulis kode
baru: setiap blok adalah fungsi di `BLOK` dengan tanda tangan yang sama
`(doc, d, k)`, dan jenis hanya menyusun urutan bloknya.

Seluruh kalimat baku ada di `TEKS_BAWAAN` dan disimpan di tabel `pengaturan`
(`dokumen_db`), jadi user mengubah bunyi suratnya lewat UI tanpa menyentuh kode
— pola yang sama dengan `scrapers/pesan_web.py`.

Dua hal yang gampang salah dan sengaja dijaga di sini:

  • Uang selalu bilangan bulat, dan setiap angka yang dicetak diambil dari
    hasil `hitung()` yang tersimpan — tidak pernah dihitung ulang saat render.
  • `_sisa_placeholder()` dari docx_inti TIDAK dipakai pada dokumen hasil
    susunan. Di sini tidak ada placeholder, tapi deskripsi barang dari
    pelanggan seperti 'Monitor LG 24" [refurbished]' akan terbaca sebagai
    placeholder dan membatalkan dokumen yang sebenarnya sah.
"""
import re
import zlib
from datetime import date, datetime, timedelta
from pathlib import Path

from scrapers import docx_inti as inti
from scrapers.docx_inti import (PT_ISI, PT_JUDUL, PT_KECIL, RATA_KANAN,
                                RATA_PENUH, RATA_TENGAH)

TEMPLATE = inti.FOLDER_DOKUMEN / "template NXTG.docx"
FOLDER_KELUARAN = inti.BASE_DIR / "output" / "dokumen"
# Menu NXTG (website/hosting/domain) — PT dan kop sendiri, terpisah dari menu
# Dokumen & Surat. Kopnya versi baru (alamat dua baris, email dibetulkan).
TEMPLATE_NXTG = inti.FOLDER_DOKUMEN / "kop NXTG.docx"
FOLDER_KELUARAN_NXTG = inti.BASE_DIR / "output" / "nxtg"

# ─── Lebar kolom (twips) ──────────────────────────────────────────────────────
# Lebar kerja A4 margin 1 inci = 11906 - 2*1440 = 9026 twip. Setiap set harus
# berjumlah tepat 9026; lebar diukur dari lebar huruf Times New Roman 11pt
# ditambah 216 twip margin sel.
# Kolom Satuan 900 twip, bukan 822: judul "Satuan" ditulis TEBAL dan huruf
# tebal lebih lebar ~4% dari lebar yang diukur dari huruf biasa — di 822 twip
# judulnya terpotong jadi "Satua/n" dua baris.
KOLOM_HARGA = (510, 3419, 740, 900, 1644, 1813)   # No|Deskripsi|Qty|Satuan|Harga|Jumlah
KOLOM_BARANG = (510, 4022, 740, 900, 2854)        # No|Nama Barang|Qty|Satuan|Keterangan
KOLOM_LABEL = (1300, 280, 7446)                   # Label | : | nilai
# Label kwitansi jauh lebih panjang ("Sudah terima dari", "Untuk pembayaran")
# dan terpotong dua baris di 1300 twip.
KOLOM_LABEL_PANJANG = (2200, 280, 6546)
KOLOM_TTD2 = (4513, 4513)
KOLOM_TTD3 = (3008, 3009, 3009)

# ─── Harga per baris ──────────────────────────────────────────────────────────
# satuan   : harga satuan × qty (cara lama)
# langsung : harga satuan kosong, jumlah baris diisi langsung (paket/borongan)
# tanpa    : tidak berharga — tercetak "Termasuk"/"Gratis", tidak ikut dijumlah
MODE_HARGA = ("satuan", "langsung", "tanpa")
LABEL_TANPA = ("Termasuk", "Gratis")

# Ruang tanda tangan: cukup untuk tanda tangan + stempel, tapi tidak boleh
# berlebihan. Blok tanda tangan dijaga tidak terpecah, jadi ruang yang terlalu
# tinggi membuat seluruh bloknya pindah sendirian ke halaman berikutnya.
RUANG_TTD = 42          # pt (~1,5 cm)
TINGGI_TTD = 1100       # twip (~1,9 cm), tinggi minimal baris tanda tangan
BATAS_METERAI = 5_000_000

# ─── PPN ──────────────────────────────────────────────────────────────────────
# PMK 131/2024: barang & jasa non-mewah tetap 11% efektif lewat DPP Nilai Lain
# 11/12 lalu dikali 12%. Barang mewah 12% atas DPP penuh. Penjual non-PKP tidak
# boleh memungut PPN — barisnya DIHILANGKAN, bukan dicetak "Rp 0", karena
# mencantumkan PPN tanpa status PKP adalah masalah pajak.
MODE_PPN = {
    "tidak":    {"label": None, "dpp_lain": False, "tarif": 0},
    "nonmewah": {"label": "PPN 12% atas DPP Nilai Lain (11/12)",
                 "dpp_lain": True, "tarif": 12},
    "mewah":    {"label": "PPN 12%", "dpp_lain": False, "tarif": 12},
}
LABEL_PPN = {"tidak": "Tanpa PPN (non-PKP)",
             "nonmewah": "PPN efektif 11% (barang/jasa non-mewah)",
             "mewah": "PPN 12% (barang mewah)"}

# ─── Kalimat baku (semua bisa diubah user lewat Pengaturan) ──────────────────

TEKS_BAWAAN = {
    "teks_salam": "Dengan hormat,",
    "teks_hormat": "Hormat kami,",
    "teks_pembuka_referensi":
        "Menindaklanjuti permintaan penawaran Bapak/Ibu melalui {referensi}"
        "{tanggal_referensi}, berikut kami sampaikan penawaran harga untuk "
        "kebutuhan {perihal}.",
    "teks_pembuka_polos":
        "Sehubungan dengan kebutuhan {perihal} di {pelanggan}, berikut kami "
        "sampaikan penawaran harga sebagai bahan pertimbangan Bapak/Ibu.",
    "teks_pembuka_proposal":
        "Perkenalkan, kami dari {usaha}. {profil} Melalui surat ini kami "
        "bermaksud menawarkan kerja sama dengan {pelanggan}.",
    "teks_pembuka_pengantar":
        "Bersama surat ini kami sampaikan berkas terlampir untuk menjadi bahan "
        "pertimbangan Bapak/Ibu.",
    # Syarat & ketentuan
    "teks_harga_berlaku":
        "Harga di atas berlaku sampai dengan {berlaku}. Setelah tanggal "
        "tersebut harga dapat berubah mengikuti kondisi pasar dan ketersediaan "
        "stok.",
    "teks_harga_ppn_termasuk": "Harga dalam Rupiah dan sudah termasuk PPN.",
    "teks_harga_ppn_belum":
        "Harga dalam Rupiah dan belum termasuk PPN. PPN ditambahkan pada baris "
        "tersendiri di rincian di atas.",
    "teks_harga_nonpkp":
        "Harga dalam Rupiah. Pajak yang timbul menjadi tanggungan masing-masing "
        "pihak sesuai ketentuan yang berlaku.",
    "teks_harga_jumlah":
        "Harga berlaku untuk pembelian sesuai jumlah pada tabel di atas. "
        "Perubahan jumlah dapat mengubah harga satuan.",
    "teks_pembayaran":
        "Pembayaran {termin}. Pembayaran ditujukan ke rekening {bank} nomor "
        "{rekening} atas nama {atas_nama}. Kami tidak menerima pembayaran ke "
        "rekening pribadi.",
    "teks_waktu":
        "Waktu pengerjaan dan pengiriman {waktu} setelah pesanan dan pembayaran "
        "tahap pertama kami terima.",
    "teks_scope":
        "Pekerjaan di luar rincian di atas, termasuk permintaan tambahan "
        "setelah pekerjaan berjalan, kami hitung sebagai biaya terpisah dan "
        "dibicarakan terlebih dahulu.",
    "teks_garansi": "Garansi {garansi}. Klaim garansi dapat diurus melalui kami.",
    "teks_stok":
        "Ketersediaan stok mengikuti kondisi pada saat pemesanan. Untuk barang "
        "indent, waktu tunggu kami informasikan sebelum pesanan diproses.",
    "teks_dasar_pesanan":
        "Pesanan kami proses setelah menerima konfirmasi tertulis berupa "
        "Purchase Order, persetujuan melalui email, atau penawaran ini yang "
        "telah ditandatangani.",
    "teks_ongkir_belum":
        "Ongkos kirim belum termasuk dan dihitung sesuai alamat pengiriman.",
    # Penutup
    "teks_penutup_cta":
        "Apabila ada spesifikasi atau jumlah yang ingin disesuaikan, silakan "
        "sampaikan dan kami kirimkan penawaran revisi paling lambat {sla}.",
    "teks_penutup":
        "Demikian kami sampaikan. Atas perhatian Bapak/Ibu, kami ucapkan "
        "terima kasih.",
    "teks_kontak_judul":
        "Untuk informasi lebih lanjut, Bapak/Ibu dapat menghubungi:",
    "teks_persetujuan":
        "Apabila penawaran ini disetujui, Bapak/Ibu dapat menandatangani kolom "
        "di bawah ini dan mengirimkannya kembali kepada kami sebagai dasar "
        "pemesanan.",
    # Per jenis
    "teks_invoice_bayar":
        "Mohon pembayaran dilakukan sebelum {jatuh_tempo} ke rekening tersebut "
        "di atas. Setelah pembayaran, mohon kirimkan bukti transfer kepada kami "
        "agar kwitansi dapat kami terbitkan.",
    "teks_sj_periksa":
        "Mohon diperiksa dan ditandatangani sebagai bukti barang telah diterima "
        "dalam keadaan baik dan lengkap. Keluhan mengenai jumlah atau kondisi "
        "barang kami terima paling lambat 2x24 jam setelah barang diterima.",
    "teks_bast_pembuka":
        "Pada hari ini, {hari} tanggal {tanggal}, yang bertanda tangan di bawah "
        "ini:",
    "teks_bast_serah":
        "Pihak Pertama menyerahkan dan Pihak Kedua menerima barang/pekerjaan "
        "sebagaimana tercantum dalam daftar di bawah ini{acuan}, dalam keadaan "
        "baik, lengkap, dan dapat digunakan.",
    "teks_bast_rangkap":
        "Berita acara ini dibuat dalam 2 (dua) rangkap bermaterai cukup, "
        "masing-masing pihak memegang satu rangkap dengan kekuatan hukum yang "
        "sama.",
    "teks_kwitansi_peruntukan": "Pembayaran {peruntukan}",
}

# Kalimat khusus menu NXTG (website/hosting/domain). Disimpan terpisah supaya
# Pengaturan menu Dokumen & Surat tidak ikut dipenuhi kalimat hosting.
#
# Pustaka S&K NXTG (riset & persetujuan user 2026-12-22, docs/riset-penawaran-
# invoice-nxtg.md). Kuncinya SENGAJA baru (`teks_sk_*`), bukan menimpa bunyi
# kunci lama: tombol Simpan di Pengaturan menyimpan SEMUA kunci, jadi kunci lama
# yang bawaannya diubah akan tetap tertimpa nilai lama yang tersimpan di DB.
# Kapan tiap butir dicetak diatur `SK` di bawah.
TEKS_LAYANAN = {
    # A. Umum
    "teks_sk_u1_berlaku":
        "Harga berlaku sampai {berlaku}. Setelah tanggal tersebut, harga dapat berubah "
        "mengikuti harga penyedia layanan dan registry domain.",
    "teks_sk_u2_nonpkp":
        "Harga dalam Rupiah. Kami belum berstatus PKP sehingga tidak memungut PPN. "
        "Pajak lain yang timbul menjadi tanggungan masing-masing pihak sesuai ketentuan "
        "yang berlaku.",
    "teks_sk_u2_ppn":
        "Harga dalam Rupiah dan belum termasuk PPN. PPN dicantumkan terpisah pada rincian "
        "di atas.",
    "teks_sk_u3_pesanan":
        "Pesanan kami proses setelah ada konfirmasi tertulis dan {bayar_awal} kami terima. "
        "Konfirmasi dapat berupa PO, email persetujuan, atau penawaran ini "
        "yang sudah ditandatangani.",
    "teks_sk_u4_lingkup":
        "Pekerjaan atau layanan di luar rincian penawaran ini dihitung terpisah dan "
        "disepakati tertulis lebih dulu.",
    "teks_sk_u5_promo":
        "Harga promo hanya berlaku untuk periode pertama. Perpanjangan berikutnya memakai "
        "harga normal yang tercantum pada rincian.",
    # B. Pembayaran
    "teks_sk_b1_penuh":
        "Pembayaran dilakukan penuh di muka sebelum pekerjaan dimulai atau layanan diaktifkan.",
    "teks_sk_b1_termin":
        "Pembayaran dilakukan bertahap sesuai jadwal pembayaran di atas.",
    "teks_sk_b2_dimuka":
        "Item dengan keterangan 100% di muka, umumnya domain, hosting, dan maintenance, "
        "dibayar penuh bersama pembayaran tahap pertama.",
    "teks_sk_b3_rekening":
        "Pembayaran hanya melalui rekening {bank} {rekening} atas nama {atas_nama}. Kami "
        "tidak menerima pembayaran ke rekening pribadi.",
    "teks_sk_b4_konfirmasi":
        "Setelah transfer, mohon kirimkan bukti pembayaran ke {kontak}. Kuitansi kami "
        "terbitkan setelah dana kami terima.",
    "teks_sk_b5_batal":
        "Pembayaran yang sudah diterima tidak dapat dikembalikan apabila klien "
        "membatalkan pekerjaan yang sudah dimulai, kecuali ada kesepakatan tertulis lain.",
    # C. Pembuatan Website
    "teks_sk_w1_waktu":
        "Waktu pengerjaan {waktu}, terhitung sejak {dp} dan materi lengkap kami terima.",
    "teks_sk_w1_jadwal":
        "Jadwal pengerjaan kami sampaikan setelah {dp} dan materi lengkap kami terima.",
    "teks_sk_w2_materi":
        "Klien menyiapkan materi website seperti logo, teks, foto, dan data produk paling"
        " lambat 14 hari setelah {dp}. Keterlambatan materi akan menggeser jadwal "
        "penyelesaian.",
    "teks_sk_w3_revisi":
        "Revisi desain mencakup 2 kali revisi besar pada tahap desain. Revisi kecil "
        "seperti perubahan teks, warna, atau gambar dapat diajukan selama pengerjaan. "
        "Perubahan konsep setelah desain disetujui dihitung sebagai pekerjaan tambahan.",
    "teks_sk_w4_konten":
        "Klien menjamin materi yang diberikan tidak melanggar hak cipta, merek, atau hukum "
        "yang berlaku, dan bertanggung jawab atas isi website.",
    "teks_sk_w5_hak":
        "Hak atas desain dan kode yang dibuat khusus untuk klien beralih kepada klien "
        "setelah pembayaran lunas. Tema, plugin, font, dan foto stok dari pihak ketiga "
        "tetap mengikuti lisensinya masing-masing.",
    "teks_sk_w6_garansi":
        "Garansi perbaikan bug berlaku {garansi} untuk fungsi yang tercantum dalam "
        "penawaran ini. Garansi tidak berlaku untuk kerusakan akibat perubahan oleh pihak"
        " lain, plugin pihak ketiga, atau serangan siber.",
    "teks_sk_w7_tunda":
        "Apabila dalam 30 hari tidak ada tanggapan atau materi dari klien, proyek kami "
        "anggap ditunda dan pembayaran tahap yang sedang berjalan tetap harus dilunasi.",
    "teks_sk_w8_data":
        "Apabila website menampung data pengunjung, misalnya melalui formulir atau "
        "pendaftaran, klien berkedudukan sebagai pengendali data sesuai UU No. 27 Tahun "
        "2022 tentang Pelindungan Data Pribadi dan bertanggung jawab atas kebijakan "
        "privasinya. Kami hanya memproses data sesuai instruksi klien.",
    "teks_sk_w9_portofolio":
        "Kami dapat mencantumkan nama dan tampilan website di portofolio kami, kecuali "
        "klien keberatan secara tertulis.",
    # D. Hosting
    "teks_sk_h1_aktif":
        "Layanan aktif setelah pembayaran diterima dan berlaku per periode yang tercantum "
        "pada rincian.",
    "teks_sk_h2_batas":
        "Spesifikasi dan batas pemakaian mengikuti paket yang dipilih. Pemakaian yang "
        "mengganggu pengguna lain di server yang sama dapat kami batasi.",
    "teks_sk_h3_konten":
        "Website tidak boleh memuat konten yang melanggar hukum Indonesia, termasuk UU "
        "ITE, misalnya perjudian, pornografi, malware, phishing, atau materi bajakan. "
        "Pelanggaran dapat membuat layanan dihentikan tanpa pengembalian dana.",
    "teks_sk_h4_backup":
        "Backup dilakukan sesuai paket. Klien tetap disarankan menyimpan cadangan data "
        "sendiri secara berkala.",
    "teks_sk_h5_berakhir":
        "Kami mengirim pengingat sebelum masa layanan berakhir. Layanan yang belum "
        "diperpanjang sampai tanggal berakhir dapat ditangguhkan, dan datanya dihapus 30 "
        "hari kemudian.",
    "teks_sk_h6_refund":
        "Biaya hosting yang sudah aktif tidak dapat dikembalikan.",
    # E. VPS / Cloud server
    "teks_sk_v1_unmanaged":
        "Untuk VPS unmanaged, klien bertanggung jawab atas keamanan, pembaruan sistem, "
        "dan aplikasi di dalam server. Akses root diberikan kepada klien.",
    "teks_sk_v2_uptime":
        "Target ketersediaan layanan mengikuti penyedia data center. Gangguan di luar "
        "kendali kami, seperti masalah data center, jaringan, atau bencana alam, tidak "
        "termasuk pelanggaran layanan.",
    # F. Domain
    "teks_sk_d1_pemilik":
        "Domain didaftarkan atas nama klien sebagai pemilik. Kami bertindak sebagai "
        "pengelola teknis.",
    "teks_sk_d2_coid":
        "Pendaftaran domain .co.id memerlukan NIB dan KTP penanggung jawab sesuai kebijakan "
        "PANDI. Domain aktif setelah dokumen diverifikasi.",
    "teks_sk_d3_refund":
        "Biaya domain langsung kami bayarkan ke registry sehingga tidak dapat "
        "dikembalikan.",
    "teks_sk_d4_harga":
        "Harga perpanjangan domain mengikuti ketentuan registry dan dapat berubah.",
    "teks_sk_d5_pandi":
        "Domain .id yang masa berlakunya habis masih dapat diperpanjang dengan biaya "
        "normal selama 45 hari. Setelah itu domain masuk masa penebusan selama 30 hari "
        "dengan denda 400%, dan 7 hari kemudian dapat didaftarkan oleh pihak lain.",
    "teks_sk_d6_epp":
        "Kode EPP untuk memindahkan domain kami berikan atas permintaan klien, selama "
        "tidak ada tagihan yang tertunggak.",
    # G. Maintenance
    "teks_sk_m1_cakupan":
        "Layanan maintenance mencakup pembaruan sistem dan plugin, backup berkala, "
        "pemantauan keamanan, serta perubahan konten kecil sesuai paket.",
    "teks_sk_m2_luar":
        "Pembuatan fitur atau halaman baru, desain ulang, dan migrasi tidak termasuk "
        "dalam maintenance.",
    "teks_sk_m3_respons":
        "Permintaan dapat dikirim melalui WhatsApp atau email dan dikerjakan pada hari "
        "kerja, Senin sampai Jumat pukul 09.00 sampai 17.00 WIB. Kami merespons paling "
        "lambat 1x24 jam kerja.",
    "teks_sk_m4_kuota":
        "Biaya maintenance dibayar di muka per periode. Kuota yang tidak terpakai tidak "
        "dapat diakumulasi ke bulan berikutnya.",
    # H. Perpanjangan
    "teks_sk_p1_batas":
        "Mohon pembayaran kami terima paling lambat {berakhir} agar layanan tidak terhenti.",
    "teks_sk_p2_periode":
        "Periode baru dihitung mulai hari setelah periode sebelumnya berakhir, sehingga "
        "pembayaran lebih awal tidak mengurangi masa layanan.",
    # Catatan invoice
    "teks_sk_inv_pph23":
        "Apabila Bapak/Ibu melakukan pemotongan PPh Pasal 23, mohon kirimkan bukti "
        "potongnya kepada kami.",
    "teks_sk_inv_lanjut":
        "Pekerjaan tahap berikutnya kami lanjutkan setelah pembayaran ini kami terima.",
    # Termasuk / tidak termasuk bawaan per layanan (satu butir per baris)
    "teks_termasuk_website":
        "Desain responsif untuk HP dan komputer\n"
        "Halaman sesuai rincian\n"
        "Formulir kontak dan tombol WhatsApp\n"
        "Optimasi SEO dasar\n"
        "Pelatihan singkat pengelolaan konten",
    "teks_tidak_termasuk_website":
        "Penulisan konten (copywriting)\n"
        "Foto dan video profesional\n"
        "Plugin atau tema berbayar di luar rincian\n"
        "Iklan berbayar seperti Google Ads atau Meta Ads",
    "teks_termasuk_hosting":
        "Aktivasi dan konfigurasi layanan\n"
        "SSL gratis\n"
        "Email domain sesuai paket\n"
        "Backup sesuai paket\n"
        "Dukungan teknis melalui WhatsApp dan email",
    "teks_tidak_termasuk_hosting":
        "Pembuatan atau perubahan desain website\n"
        "Migrasi dari penyedia lain, kecuali disebutkan dalam rincian",
    "teks_termasuk_domain":
        "Pendaftaran atau perpanjangan domain\n"
        "Pengaturan DNS",
    "teks_tidak_termasuk_domain":
        "Biaya penebusan domain bila terlambat diperpanjang",
    "teks_termasuk_maintenance":
        "Pembaruan sistem dan plugin\n"
        "Backup berkala dan pemantauan keamanan\n"
        "Perubahan konten kecil sesuai paket",
    "teks_tidak_termasuk_maintenance":
        "Fitur atau halaman baru, desain ulang, dan migrasi",
    "teks_pembuka_layanan_baru":
        "Menindaklanjuti kebutuhan {pelanggan} akan layanan {layanan}, bersama "
        "surat ini kami sampaikan penawaran beserta rincian biayanya.",
    "teks_pembuka_layanan_perpanjangan":
        "Kami informasikan bahwa layanan {layanan}{domain} milik {pelanggan} akan "
        "berakhir pada {berakhir}. Agar website dan email tetap berjalan tanpa "
        "gangguan, berikut kami sampaikan penawaran perpanjangannya.",
    "teks_invoice_layanan_bayar":
        "Mohon transfer sebelum {jatuh_tempo} dan cantumkan nomor {nomor} pada "
        "berita transfer.",
}

# ─── Layanan (menu NXTG) ──────────────────────────────────────────────────────
LAYANAN = {
    "website": "Pembuatan Website",
    "shared": "Shared Hosting",
    "cloud": "Cloud Hosting",
    "vps": "VPS",
    "domain": "Domain",
    "maintenance": "Maintenance Website",
}
LAYANAN_HOSTING = ("shared", "cloud", "vps")
TRANSAKSI = {"baru": "Pembelian Baru", "perpanjangan": "Perpanjangan"}

# ─── S&K per layanan (menu NXTG) ──────────────────────────────────────────────
# Kelompok dicetak dengan subjudul, urut seperti di sini. Tiap butir: (kunci teks,
# kelompok, kapan dicetak). `c` = konteks dari `_konteks_sk` (set layanan, flag
# perpanjangan, termin, domain .id, ...). Menambah butir = satu teks di
# TEKS_LAYANAN + satu baris di sini.
KELOMPOK_SK = (("umum", "Umum"), ("bayar", "Pembayaran"),
               ("website", "Pembuatan Website"), ("hosting", "Hosting"),
               ("vps", "VPS / Cloud Server"), ("domain", "Domain"),
               ("maintenance", "Maintenance"), ("panjang", "Perpanjangan"),
               ("lain", "Lainnya"))
SK = (
    ("teks_sk_u1_berlaku", "umum", lambda c: True),
    ("teks_sk_u2_nonpkp", "umum", lambda c: not c["ppn"]),
    ("teks_sk_u2_ppn", "umum", lambda c: c["ppn"]),
    ("teks_sk_u3_pesanan", "umum", lambda c: True),
    ("teks_sk_u4_lingkup", "umum", lambda c: True),
    ("teks_sk_u5_promo", "umum", lambda c: c["promo"]),
    ("teks_sk_b1_penuh", "bayar", lambda c: not c["termin"]),
    ("teks_sk_b1_termin", "bayar", lambda c: c["termin"]),
    ("teks_sk_b2_dimuka", "bayar", lambda c: c["termin"] and c["ada_dimuka"]),
    ("teks_sk_b3_rekening", "bayar", lambda c: c["rekening"]),
    ("teks_sk_b4_konfirmasi", "bayar", lambda c: True),
    ("teks_sk_b5_batal", "bayar", lambda c: c["termin"]),
    ("teks_sk_w1_waktu", "website", lambda c: "website" in c["lay"] and c["waktu"]),
    ("teks_sk_w1_jadwal", "website", lambda c: "website" in c["lay"] and not c["waktu"]),
    ("teks_sk_w2_materi", "website", lambda c: "website" in c["lay"]),
    ("teks_sk_w3_revisi", "website", lambda c: "website" in c["lay"]),
    ("teks_sk_w4_konten", "website", lambda c: "website" in c["lay"]),
    ("teks_sk_w5_hak", "website", lambda c: "website" in c["lay"]),
    ("teks_sk_w6_garansi", "website", lambda c: "website" in c["lay"]),
    ("teks_sk_w7_tunda", "website", lambda c: "website" in c["lay"]),
    ("teks_sk_w8_data", "website", lambda c: "website" in c["lay"]),
    ("teks_sk_w9_portofolio", "website", lambda c: "website" in c["lay"]),
    ("teks_sk_h1_aktif", "hosting", lambda c: c["hosting"] and not c["panjang"]),
    ("teks_sk_h2_batas", "hosting", lambda c: bool(c["lay"] & {"shared", "cloud"})),
    ("teks_sk_h3_konten", "hosting", lambda c: c["hosting"]),
    ("teks_sk_h4_backup", "hosting", lambda c: c["hosting"]),
    ("teks_sk_h5_berakhir", "hosting", lambda c: c["hosting"]),
    ("teks_sk_h6_refund", "hosting", lambda c: c["hosting"]),
    ("teks_sk_v1_unmanaged", "vps", lambda c: "vps" in c["lay"]),
    ("teks_sk_v2_uptime", "vps", lambda c: bool(c["lay"] & {"vps", "cloud"})),
    ("teks_sk_d1_pemilik", "domain", lambda c: "domain" in c["lay"] and not c["panjang"]),
    ("teks_sk_d2_coid", "domain", lambda c: "domain" in c["lay"] and c["co_id"]
     and not c["panjang"]),
    ("teks_sk_d3_refund", "domain", lambda c: "domain" in c["lay"]),
    ("teks_sk_d4_harga", "domain", lambda c: "domain" in c["lay"]),
    ("teks_sk_d5_pandi", "domain", lambda c: "domain" in c["lay"] and c["domain_id"]),
    ("teks_sk_d6_epp", "domain", lambda c: "domain" in c["lay"]),
    ("teks_sk_m1_cakupan", "maintenance", lambda c: "maintenance" in c["lay"]),
    ("teks_sk_m2_luar", "maintenance", lambda c: "maintenance" in c["lay"]),
    ("teks_sk_m3_respons", "maintenance", lambda c: "maintenance" in c["lay"]),
    ("teks_sk_m4_kuota", "maintenance", lambda c: "maintenance" in c["lay"]),
    ("teks_sk_p1_batas", "panjang", lambda c: c["panjang"] and c["berakhir"]),
    ("teks_sk_p2_periode", "panjang", lambda c: c["panjang"]),
)

# ─── Skema pembayaran (menu NXTG) ─────────────────────────────────────────────
# Tahap: (persen, label, kapan dibayar). Termin HANYA berlaku untuk biaya
# pembuatan; biaya berulang/pihak ketiga (domain, hosting, maintenance) selalu
# 100% di tahap pertama (keputusan user 2026-12-22).
PEMICU_DP = "Saat penawaran disetujui, sebelum pekerjaan dimulai"
PEMICU_LUNAS = "Sebelum website dipindahkan ke domain utama (online)"
# Termin dipilih PER ITEM: satu dokumen bisa memuat hosting 100% di muka dan
# pembuatan website 50:50. Tahap-tahap semua item digabung menurut kuncinya
# (urut TAHAP_BAYAR), jadi DP = 100% item lunas + porsi DP item bertermin.
TAHAP_BAYAR = {
    "dp": ("DP", PEMICU_DP),
    "desain": ("Termin 2", "Setelah desain disetujui"),
    "lunas": ("Pelunasan", PEMICU_LUNAS),
}
TERMIN_ITEM = {
    "penuh": {"label": "100% di muka", "singkat": "100% di muka", "porsi": {"dp": 100}},
    "50_50": {"label": "50:50 (DP, pelunasan)", "singkat": "termin 50:50",
              "porsi": {"dp": 50, "lunas": 50}},
    "30_40_30": {"label": "30:40:30 (DP, desain, pelunasan)",
                 "singkat": "termin 30:40:30", "porsi": {"dp": 30, "desain": 40, "lunas": 30}},
}
TERMIN_BAWAAN = "50_50"         # item sekali bayar (pembuatan, setup, migrasi)
TAHAP_TUNGGAL = ("Pembayaran penuh", "Sebelum pekerjaan dimulai / layanan diaktifkan")
# Item yang termin otomatisnya 100% di muka: bersatuan periode (bulan/tahun)
# atau deskripsinya menyebut layanan berulang. User bisa memilih lain per item.
KATA_DIMUKA = ("domain", "hosting", "vps", "server", "cloud", "ssl", "maintenance",
               "pemeliharaan", "perpanjangan", "email bisnis", "langganan")
_RE_DIMUKA = re.compile(r"\b(" + "|".join(re.escape(k) for k in KATA_DIMUKA) + r")\b",
                        re.IGNORECASE)

# ─── Termasuk / Tidak termasuk bawaan ─────────────────────────────────────────
# Kelompok cakupan per layanan. Butir "tidak termasuk" yang bertentangan dengan
# layanan lain yang ikut dipilih dibuang (penawaran pembuatan website dulu
# mencetak "Pembuatan desain website" sebagai TIDAK termasuk).
CAKUPAN_LAYANAN = {"website": "website", "shared": "hosting", "cloud": "hosting",
                   "vps": "hosting", "domain": "domain", "maintenance": "maintenance"}
BENTROK_CAKUPAN = {"website": ("desain website", "pembuatan website")}

# ─── Tanda tangan digital ─────────────────────────────────────────────────────
# Satu PNG per menu (digambar sekali di Pengaturan), dibaca saat dipakai supaya
# skrip uji yang mengalihkan FOLDER_TTD tetap berpengaruh. Tinggi dikunci kira-
# kira sama dengan RUANG_TTD sehingga tata letak tidak bergeser.
FOLDER_TTD = inti.BASE_DIR / "data"
TTD_TINGGI_CM = 1.5
TTD_LEBAR_MAKS_CM = 5.0

# Baris spesifikasi paket, urut tampil. Baris yang kosong di semua paket tidak
# dicetak, jadi paket domain/website tidak memunculkan baris CPU kosong.
SPEK = (
    ("cpu", "CPU / vCPU"), ("ram", "RAM"), ("storage", "Storage"),
    ("bandwidth", "Bandwidth"), ("lokasi", "Lokasi data center"),
    ("os", "Sistem operasi"), ("panel", "Control panel"), ("backup", "Backup"),
    ("ssl", "SSL"), ("email", "Akun email"), ("uptime", "Jaminan uptime"),
    ("lain", "Lainnya"),
)
MAKS_PAKET = 3

# ─── Jenis dokumen ────────────────────────────────────────────────────────────
#
# `tabel`  : harga | barang | tanpa
# `lingkup`: bulan | tahun — lingkup nomor urut. Invoice, kwitansi, surat jalan,
#            dan BAST WAJIB per tahun: nomor yang terulang adalah cacat
#            pembukuan, bukan sekadar kosmetik.
# `wajib`  : kolom yang harus terisi, di luar yang wajib untuk semua jenis.

WAJIB_UMUM = ("tanggal", "pelanggan_nama")

JENIS = {
    "penawaran": {
        "label": "Surat Penawaran Harga",
        "judul": None,
        "kode": "SPH",
        "lingkup": "bulan",
        "pola": "{urut:03d}/SPH-NXTG/{romawi}/{tahun}",
        "hal": "Penawaran Harga {perihal}",
        "tabel": "harga",
        "wajib": ("perihal", "item"),
        "blok": ("tanggal_kota", "kepala_surat", "kepada", "salam", "pembuka",
                 "tabel_item", "terbilang", "syarat", "penutup", "kontak",
                 "tanda_tangan", "persetujuan"),
    },
    "proposal": {
        "label": "Proposal Penawaran Kerja Sama",
        "judul": None,
        "kode": "PRP",
        "lingkup": "bulan",
        "pola": "{urut:03d}/PRP-NXTG/{romawi}/{tahun}",
        "hal": "Penawaran Kerja Sama {perihal}",
        "tabel": "tanpa",
        "wajib": ("perihal",),
        "blok": ("tanggal_kota", "kepala_surat", "kepada", "salam", "pembuka",
                 "catatan", "syarat", "penutup", "kontak", "tanda_tangan"),
    },
    "pengantar": {
        "label": "Surat Pengantar / Perkenalan",
        "judul": None,
        "kode": "SP",
        "lingkup": "bulan",
        "pola": "{urut:03d}/SP-NXTG/{romawi}/{tahun}",
        "hal": "{perihal}",
        "tabel": "tanpa",
        "wajib": ("perihal",),
        "blok": ("tanggal_kota", "kepala_surat", "kepada", "salam", "pembuka",
                 "catatan", "penutup", "kontak", "tanda_tangan"),
    },
    "invoice": {
        "label": "Invoice / Surat Tagihan",
        "judul": "INVOICE",
        "kode": "INV",
        "lingkup": "tahun",
        "pola": "INV/{tahun}/{urut:04d}",
        "hal": "{perihal}",
        "tabel": "harga",
        "wajib": ("perihal", "item", "jatuh_tempo"),
        "blok": ("judul", "kepala_dua_kolom", "tabel_item", "terbilang",
                 "rincian_bayar", "catatan", "tanda_tangan"),
    },
    "surat_jalan": {
        "label": "Surat Jalan (Delivery Order)",
        "judul": "SURAT JALAN",
        "kode": "SJ",
        "lingkup": "tahun",
        "pola": "SJ/{tahun}/{urut:04d}",
        "hal": "{perihal}",
        "tabel": "barang",
        "wajib": ("item", "alamat_kirim"),
        "blok": ("judul", "kepala_kirim", "tabel_item", "catatan_kirim",
                 "catatan", "ttd3"),
    },
    "bast": {
        "label": "Berita Acara Serah Terima",
        "judul": "BERITA ACARA SERAH TERIMA",
        "kode": "BAST",
        "lingkup": "tahun",
        "pola": "{urut:03d}/BAST-NXTG/{romawi}/{tahun}",
        "hal": "{perihal}",
        "tabel": "barang",
        "wajib": ("item", "penerima_nama", "penerima_jabatan"),
        "blok": ("judul", "nomor_tengah", "pembuka_bast", "pihak", "serah_bast",
                 "tabel_item", "rangkap_bast", "catatan", "ttd_bast"),
    },
    "kwitansi": {
        "label": "Kwitansi / Tanda Terima Pembayaran",
        "judul": "KWITANSI",
        "kode": "KW",
        "lingkup": "tahun",
        "pola": "KW/{tahun}/{urut:04d}",
        "hal": "{perihal}",
        "tabel": "tanpa",
        "wajib": ("jumlah_terima", "peruntukan"),
        "blok": ("judul", "nomor_tengah", "blok_kwitansi", "meterai",
                 "catatan", "tanda_tangan"),
    },
    # ─── Menu NXTG ───────────────────────────────────────────────────────────
    # `blok` kosong: tata letak menu ini (termasuk kwitansinya) ada di
    # scrapers/dokumen_nxtg.py, bukan susunan blok surat.
    # Satu template untuk pembelian baru & perpanjangan, untuk website, shared/
    # cloud/VPS, dan domain: bagian yang tidak relevan diam sendiri.
    "penawaran_layanan": {
        "label": "Penawaran Website / Hosting / Domain",
        "judul": None,
        "kode": "SPH",
        "lingkup": "bulan",
        "pola": "{urut:03d}/SPH-NXTG/{romawi}/{tahun}",
        "hal": "{perihal}",
        "tabel": "harga",
        "layanan": True,
        "wajib": ("layanan", "item"),
        "blok": (),
    },
    "invoice_layanan": {
        "label": "Invoice Website / Hosting / Domain",
        "judul": "INVOICE",
        "kode": "INV",
        "lingkup": "tahun",
        "pola": "INV/NXTG/{tahun}/{urut:04d}",
        "hal": "{perihal}",
        "tabel": "harga",
        "layanan": True,
        "wajib": ("layanan", "item", "jatuh_tempo"),
        "blok": (),
    },
}

# ─── Menu ─────────────────────────────────────────────────────────────────────
# Dua menu memakai mesin yang sama tapi kop, data, dan jenis dokumen sendiri.
# `folder`/`template` dibaca lewat fungsi (bukan disalin ke dict) supaya skrip
# uji yang mengalihkan FOLDER_KELUARAN* / TEMPLATE* tetap berpengaruh.
MENU = {
    "umum": {
        "label": "Dokumen & Surat",
        "jenis": ("penawaran", "proposal", "pengantar", "invoice", "surat_jalan",
                  "bast", "kwitansi"),
        "pola": {},
    },
    "nxtg": {
        "label": "NXTG — Website & Hosting",
        "jenis": ("penawaran_layanan", "invoice_layanan", "kwitansi"),
        # Nomor kwitansi NXTG dibedakan dari kwitansi menu umum: dua PT yang
        # berbeda tidak boleh menerbitkan teks nomor yang sama.
        "pola": {"kwitansi": "KW/NXTG/{tahun}/{urut:04d}"},
        "label_jenis": {"kwitansi": "Kuitansi / Bukti Penerimaan Pembayaran"},
        # Penawaran, invoice, dan kwitansi NXTG ditujukan ke badan usaha:
        # alamat PT tujuan wajib tercetak di ketiganya.
        "wajib": ("pelanggan_alamat",),
    },
}


def template_menu(menu):
    return TEMPLATE_NXTG if menu == "nxtg" else TEMPLATE


def folder_menu(menu):
    return FOLDER_KELUARAN_NXTG if menu == "nxtg" else FOLDER_KELUARAN


def pola_bawaan(menu):
    m = MENU[menu]
    return {f"pola_nomor_{j}": m["pola"].get(j, JENIS[j]["pola"]) for j in m["jenis"]}


def teks_menu(menu):
    return {**TEKS_BAWAAN, **TEKS_LAYANAN} if menu == "nxtg" else dict(TEKS_BAWAAN)

# Label kolom untuk pesan galat — disebut namanya, bukan "ada kolom yang kosong".
LABEL_KOLOM = {
    "tanggal": "Tanggal",
    "pelanggan_nama": "Nama pelanggan / instansi",
    "pelanggan_alamat": "Alamat lengkap pelanggan",
    "perihal": "Perihal / Hal",
    "item": "Rincian item (minimal satu baris)",
    "jatuh_tempo": "Tanggal jatuh tempo",
    "alamat_kirim": "Alamat pengiriman",
    "penerima_nama": "Nama penerima",
    "penerima_jabatan": "Jabatan penerima",
    "jumlah_terima": "Jumlah yang diterima",
    "peruntukan": "Untuk pembayaran",
    "layanan": "Jenis layanan (minimal satu)",
    "layanan_berakhir": "Tanggal berakhir layanan lama",
}

WAJIB_PENGATURAN = {
    "nama_usaha": "Nama badan usaha",
    "alamat": "Alamat lengkap",
    "kota_surat": "Kota penerbitan surat",
    "telepon": "Telepon / WA kantor",
    "email": "Email kantor",
    "status_pkp": "Status PKP / non-PKP",
    "penanda_nama": "Nama penanda tangan",
    "penanda_jabatan": "Jabatan penanda tangan",
}
# Wajib hanya untuk jenis tertentu.
WAJIB_PENGATURAN_BAYAR = {
    "bank": "Nama bank",
    "rekening": "Nomor rekening",
    "rekening_atas_nama": "Rekening atas nama",
}
JENIS_BUTUH_REKENING = ("invoice", "kwitansi", "invoice_layanan")


# ─── Hitung uang ──────────────────────────────────────────────────────────────

def _isi(nilai):
    return nilai is not None and str(nilai).strip() != ""


def mode_harga(it):
    """
    Cara harga satu baris. Form selalu mengirim `mode_harga`; tebakan di bawah
    hanya untuk data lama/duplikat yang belum punya kolom itu: semua dokumen
    lama berharga satuan, jadi baris berharga tetap 'satuan' seperti dulu.
    """
    m = str(it.get("mode_harga") or "").strip()
    if m in MODE_HARGA:
        return m
    if _isi(it.get("harga")):
        return "satuan"
    if _isi(it.get("jumlah_langsung")):
        return "langsung"
    return "tanpa"


def hitung(d):
    """
    Semua angka uang satu dokumen, bilangan bulat, dalam URUTAN TETAP.

    Urutan pembulatan dikunci di sini supaya angka yang tercetak selalu
    menjumlah: tiap angka di PDF adalah salah satu bilangan bulat di dict ini.
    Baris 'tanpa' (Termasuk/Gratis) selalu bernilai nol dan tidak didiskon.
    """
    baris = []
    for it in d.get("item") or []:
        mode = mode_harga(it)
        qty = inti.ke_int(it.get("qty"), "Jumlah (qty)")
        if mode == "satuan":
            harga = inti.ke_int(it.get("harga"), "Harga satuan")
            bruto = harga * qty
        elif mode == "langsung":
            harga = 0
            bruto = inti.ke_int(it.get("jumlah_langsung"), "Jumlah harga langsung")
        else:
            harga, bruto = 0, 0
        persen = (inti.ke_int(it.get("diskon_persen") or 0, "Diskon item")
                  if mode != "tanpa" else 0)
        diskon = (inti.bagi_bulat(bruto * persen, 100) if persen
                  else inti.ke_int(it.get("diskon_nilai") or 0, "Diskon item")
                  if mode != "tanpa" else 0)
        baris.append({**it, "mode_harga": mode, "harga": harga, "qty": qty,
                      "diskon_persen": persen, "diskon_nilai": diskon,
                      "jumlah": bruto - diskon})

    subtotal = sum(b["jumlah"] for b in baris)
    persen_global = inti.ke_int(d.get("diskon_persen") or 0, "Diskon")
    diskon_global = inti.bagi_bulat(subtotal * persen_global, 100) if persen_global \
        else inti.ke_int(d.get("diskon_nilai") or 0, "Diskon")
    kirim = inti.ke_int(d.get("biaya_kirim") or 0, "Ongkos kirim")
    dpp = subtotal - diskon_global + kirim

    mode = d.get("ppn_mode") or "tidak"
    if mode not in MODE_PPN:
        raise ValueError(f"Mode PPN tidak dikenal: {mode!r}")
    spek = MODE_PPN[mode]
    tarif = spek["tarif"]
    if tarif == 0:
        dpp_lain, ppn = 0, 0
    elif spek["dpp_lain"]:
        dpp_lain = inti.bagi_bulat(dpp * 11, 12)
        ppn = inti.bagi_bulat(dpp_lain * tarif, 100)
    else:
        dpp_lain = dpp
        ppn = inti.bagi_bulat(dpp * tarif, 100)

    total = dpp + ppn
    uang_muka = min(max(inti.ke_int(d.get("uang_muka") or 0, "Uang muka"), 0), total)
    hasil = {
        "baris": baris, "subtotal": subtotal, "diskon_persen": persen_global,
        "diskon_global": diskon_global, "biaya_kirim": kirim, "dpp": dpp,
        "ppn_mode": mode, "ppn_label": spek["label"], "dpp_nilai_lain": dpp_lain,
        "ppn_tarif": tarif, "ppn": ppn, "total": total,
        "uang_muka": uang_muka, "sisa": total - uang_muka,
        "jadwal": [], "tahap_tagih": 0, "tagihan": total - uang_muka,
        "dibayar_sebelumnya": 0,
    }
    # `jadwal` diset _validasi_layanan / form NXTG; `skema_bayar` = dokumen lama.
    if d.get("jadwal_bayar") or d.get("skema_bayar"):
        _hitung_jadwal(d, hasil)
    return hasil


def termin_item(b, d=None):
    """
    Kode termin (kunci TERMIN_ITEM) satu baris item.

    Urutan: pilihan user di baris (`termin`) → format lama `bayar`
    penuh/termin → otomatis (layanan berulang = 100%, lainnya bawaan).
    `skema_bayar` tingkat dokumen hanya dibaca untuk dokumen lama.
    """
    d = d or {}
    pilihan = str(b.get("termin") or "").strip()
    if pilihan in TERMIN_ITEM:
        return pilihan
    lama = d.get("skema_bayar") if d.get("skema_bayar") in TERMIN_ITEM else TERMIN_BAWAAN
    bayar = str(b.get("bayar") or "").strip().lower()
    if bayar == "penuh":
        return "penuh"
    if bayar == "termin":
        return lama if lama != "penuh" else TERMIN_BAWAAN
    if _SATUAN_BULAN.get(str(b.get("satuan") or "").strip().lower()) \
            or _RE_DIMUKA.search(str(b.get("deskripsi") or "")):
        return "penuh"
    return lama


def _rentang(nomor):
    """[1, 2, 3, 5] → '1 sampai 3, 5'."""
    hasil, mulai = [], None
    for i, n in enumerate(nomor):
        if mulai is None:
            mulai = n
        if i + 1 == len(nomor) or nomor[i + 1] != n + 1:
            hasil.append(str(mulai) if mulai == n else
                         f"{mulai}, {n}" if n == mulai + 1 else f"{mulai} sampai {n}")
            mulai = None
    return ", ".join(hasil)


def _hitung_jadwal(d, hasil):
    """
    Jadwal bayar gabungan dari termin tiap item + nominal tahap yang ditagih.

    Porsi tiap tahap = Σ jumlah item × persen tahapnya, lalu diproporsikan ke
    TOTAL (setelah diskon global & PPN); tahap terakhir menampung sisa
    pembulatan — jumlah semua tahap selalu tepat = total.
    """
    total = hasil["total"]
    porsi = {k: 0 for k in TAHAP_BAYAR}              # Σ jumlah × persen
    anggota = {k: {} for k in TAHAP_BAYAR}           # tahap → {persen: [no item]}
    dimuka = 0
    for no, b in enumerate(hasil["baris"], 1):
        kode = termin_item(b, d)
        b["termin"] = kode
        if b["jumlah"] <= 0:
            continue
        for tahap, persen in TERMIN_ITEM[kode]["porsi"].items():
            porsi[tahap] += b["jumlah"] * persen
            anggota[tahap].setdefault(persen, []).append(no)
        if kode == "penuh":
            dimuka += b["jumlah"] * 100
    basis = sum(porsi.values())
    aktif = [k for k in TAHAP_BAYAR if porsi[k]]
    if len(aktif) < 2 or basis <= 0:
        jadwal = [{"ke": 1, "kunci": "dp", "label": TAHAP_TUNGGAL[0], "pemicu": TAHAP_TUNGGAL[1],
                   "nominal": total, "rincian": "100% dari total"}]
    else:
        jadwal, terpakai = [], 0
        for i, k in enumerate(aktif):
            nominal = total - terpakai if i == len(aktif) - 1 \
                else inti.bagi_bulat(porsi[k] * total, basis)
            terpakai += nominal
            # "50% dari item 1 dan 100% dari item 2 sampai 4": nomor = kolom No
            # di tabel rincian.
            kelompok = sorted(anggota[k].items(), key=lambda x: x[1][0])
            bagian = [f"{p}% dari item {_rentang(n)}" for p, n in kelompok]
            rincian = bagian[0] if len(bagian) == 1 else \
                ", ".join(bagian[:-1]) + (", dan " if len(bagian) > 2 else " dan ") + bagian[-1]
            label, pemicu = TAHAP_BAYAR[k]
            if k == "desain" or (i and i < len(aktif) - 1):
                label = f"Termin {i + 1}"
            jadwal.append({"ke": i + 1, "kunci": k, "label": label, "pemicu": pemicu,
                           "nominal": nominal, "rincian": rincian})
    hasil["jadwal"] = jadwal
    hasil["bayar_dimuka"] = inti.bagi_bulat(dimuka * total, basis) if basis else total
    hasil["bertermin"] = total - hasil["bayar_dimuka"]

    n = inti.ke_int(d.get("tahap_tagih") or 0, "Tahap tagihan")
    if 1 <= n <= len(jadwal) and len(jadwal) > 1:
        hasil["tahap_tagih"] = n
        hasil["tagihan"] = jadwal[n - 1]["nominal"]
        hasil["dibayar_sebelumnya"] = sum(t["nominal"] for t in jadwal[:n - 1])
        # `sisa` = yang harus dibayar atas dokumen ini; kwitansi turunan & terbilang
        # membacanya, jadi invoice DP tidak menghasilkan kwitansi 100%.
        hasil["sisa"] = hasil["tagihan"]


def label_tahap(tot):
    """'Termin 1 dari 2 (DP)' untuk invoice bertahap, '' bila bukan."""
    n = tot.get("tahap_tagih") or 0
    if not n:
        return ""
    t = tot["jadwal"][n - 1]
    akhir = f" ({t['label']})" if not t["label"].startswith("Termin") else ""
    return f"Termin {n} dari {len(tot['jadwal'])}{akhir}"


def tahap_berikut(dok):
    """(nomor tahap, label) yang belum ditagih sesudah invoice `dok`, atau None."""
    data = dok.get("data") or {}
    n = inti.ke_int(data.get("tahap_tagih") or 0, "Tahap")
    if not n:
        return None
    try:
        jadwal = hitung(data)["jadwal"]
    except ValueError:
        return None
    if n >= len(jadwal):
        return None
    return n + 1, jadwal[n]["label"]


def teks_jadwal(tot):
    """Jadwal dalam satu kalimat untuk butir S&K."""
    return "; ".join(f"tahap {t['ke']} ({t['label']}) {inti.rupiah(t['nominal'])}, "
                     f"{t['pemicu'][:1].lower() + t['pemicu'][1:]}" for t in tot["jadwal"])


# ─── Validasi ─────────────────────────────────────────────────────────────────

def _kosong(nilai):
    if nilai is None:
        return True
    if isinstance(nilai, (list, tuple, dict)):
        return len(nilai) == 0
    return str(nilai).strip() == ""


KUNCI_TANGGAL = ("tanggal", "jatuh_tempo", "tanggal_referensi",
                 "invoice_tanggal", "tanggal_serah", "layanan_berakhir",
                 "layanan_mulai", "layanan_aktif_sejak")


def tambah_bulan(tgl, n):
    """31 Jan + 1 bulan = 28/29 Feb (hari dipotong ke akhir bulan)."""
    import calendar
    b = tgl.month - 1 + int(n)
    tahun, bulan = tgl.year + b // 12, b % 12 + 1
    return tgl.replace(year=tahun, month=bulan,
                       day=min(tgl.day, calendar.monthrange(tahun, bulan)[1]))


_SATUAN_BULAN = {"bulan": 1, "bln": 1, "bulanan": 1, "month": 1,
                 "tahun": 12, "thn": 12, "th": 12, "tahunan": 12, "year": 12}


def periode_item(it, mulai):
    """
    (mulai, selesai) untuk baris bersatuan waktu, atau None.

    Selesai = mulai + qty bulan/tahun - 1 hari: perpanjangan 1 tahun mulai
    21 Jun 2026 berakhir 20 Jun 2027, bukan 21 Jun 2027 — dua periode yang
    bersambung tidak boleh berbagi satu hari.
    """
    mulai = ke_tanggal(it.get("periode_mulai")) or mulai
    kali = _SATUAN_BULAN.get(str(it.get("satuan") or "").strip().lower())
    if not mulai or not kali:
        return None
    return mulai, tambah_bulan(mulai, kali * int(it.get("qty") or 1)) - timedelta(days=1)


def layanan_teks(kunci):
    nama = [LAYANAN[k] for k in kunci if k in LAYANAN]
    if len(nama) <= 1:
        return "".join(nama)
    return ", ".join(nama[:-1]) + " & " + nama[-1]


def domain_id(d):
    """Domain .id (termasuk .co.id/.web.id dst.) — aturan PANDI berlaku."""
    dom = str(d.get("domain") or "").strip().lower().rstrip(".")
    return dom.endswith(".id")


# Batas satu baris kolom "Hal" (lebar 7446 twip, Times New Roman 11pt). Hal 73
# karakter + nama domain dulu melempar domainnya ke baris kedua.
BATAS_HAL = 72


def awalan_hal(jenis, d):
    spek = JENIS[jenis]
    panjang = d.get("transaksi") == "perpanjangan"
    if spek["judul"] is None:
        return "Penawaran Perpanjangan" if panjang else "Penawaran"
    # Invoice layanan baru: perihalnya sudah menyebut layanan ("Pembuatan
    # Website & Hosting abc.com"); awalan "Pembelian" dulu membuatnya kaku.
    return "Perpanjangan" if panjang else ""


def perihal_otomatis(d, jenis):
    """
    Perihal ringkas dari layanan + domain, muat satu baris bersama awalannya.

    Shared/Cloud diringkas "Hosting" (VPS saja → "VPS"); Domain tidak disebut
    bila nama domainnya ikut tertulis; Maintenance hanya disebut bila tidak ada
    layanan utama lain. Daftar lengkapnya tetap ada di kalimat pembuka.
    """
    lay = [k for k in LAYANAN if k in (d.get("layanan") or [])]
    dom = str(d.get("domain") or "").strip()
    hosting = [k for k in lay if k in LAYANAN_HOSTING]
    nama = []
    if "website" in lay:
        nama.append(LAYANAN["website"])
    if hosting:
        nama.append("VPS" if hosting == ["vps"] else "Hosting")
    if "domain" in lay and (not dom or not nama):
        nama.append(LAYANAN["domain"])
    if "maintenance" in lay and not nama:
        nama.append(LAYANAN["maintenance"])
    elif "maintenance" in lay and len(nama) == 1 and nama[0] != LAYANAN["website"]:
        nama.append("Maintenance")

    def rangkai(daftar):
        teks = daftar[0] if len(daftar) == 1 else ", ".join(daftar[:-1]) + " & " + daftar[-1]
        return f"{teks} {dom}".strip() if daftar else dom

    teks = rangkai(nama) if nama else dom
    awalan = awalan_hal(jenis, d)
    # Pangkas dari layanan paling belakang; nama domain dipertahankan (paling
    # informatif). Tanpa domain, minimal satu layanan tetap tertulis.
    while (len(nama) > 1 or (nama and dom)) and len(f"{awalan} {teks}") > BATAS_HAL:
        nama = nama[:-1]
        teks = rangkai(nama) if nama else dom
    return teks


def cakupan_bawaan(layanan, atur):
    """(termasuk, tidak_termasuk) bawaan gabungan layanan yang dipilih."""
    kelompok = []
    for k in LAYANAN:
        g = CAKUPAN_LAYANAN.get(k)
        if k in (layanan or []) and g and g not in kelompok:
            kelompok.append(g)
    ya, tidak = [], []
    for g in kelompok:
        for s in _daftar_teks(_teks(atur, f"teks_termasuk_{g}")):
            if s not in ya:
                ya.append(s)
        for s in _daftar_teks(_teks(atur, f"teks_tidak_termasuk_{g}")):
            if s not in tidak:
                tidak.append(s)
    for lay, frasa in BENTROK_CAKUPAN.items():
        if lay in (layanan or []):
            tidak = [s for s in tidak if not any(f in s.lower() for f in frasa)]
    return ya, tidak


def ttd_path(menu="umum"):
    return FOLDER_TTD / f"ttd_{menu}.png"


def ukuran_png(jalur):
    """(lebar, tinggi) piksel dari header IHDR — tanpa Pillow."""
    with open(jalur, "rb") as f:
        kepala = f.read(24)
    if kepala[:8] != b"\x89PNG\r\n\x1a\n" or kepala[12:16] != b"IHDR":
        raise ValueError("Berkas tanda tangan bukan PNG yang sah")
    return int.from_bytes(kepala[16:20], "big"), int.from_bytes(kepala[20:24], "big")


def ke_tanggal(nilai, nama="Tanggal"):
    """'2026-10-08' / date / datetime → date. Kosong → None."""
    if nilai is None or nilai == "":
        return None
    if isinstance(nilai, datetime):
        return nilai.date()
    if isinstance(nilai, date):
        return nilai
    try:
        return datetime.strptime(str(nilai).strip()[:10], "%Y-%m-%d").date()
    except ValueError:
        raise ValueError(f"{nama} bukan tanggal yang sah: {nilai!r}") from None


def kolom_wajib(jenis, menu="umum"):
    """
    Daftar kunci wajib untuk `jenis` di `menu`. Dipakai validasi DAN penanda *
    di UI. Kwitansi dipakai dua menu, jadi wajib milik menu ditambahkan di sini,
    bukan di JENIS.
    """
    spek = JENIS.get(jenis)
    if not spek:
        raise ValueError(f"Jenis dokumen tidak dikenal: {jenis!r}")
    return tuple(WAJIB_UMUM) + tuple(spek["wajib"]) + tuple(MENU[menu].get("wajib", ()))


def rapikan_alamat(teks):
    """Baris alamat dari textarea: buang \\r, spasi tepi, dan baris kosong."""
    baris = [s.strip() for s in str(teks or "").replace("\r", "").split("\n")]
    return "\n".join(s for s in baris if s)


def alamat_lengkap(d):
    """
    Alamat pelanggan + kota, siap cetak (baris dipisah "\\n" → <w:br/>).

    Kota tidak ditempel lagi kalau sudah tertulis di alamat: alamat dari
    Google Maps umumnya sudah memuat kota, dan "Jakarta Selatan, Jakarta
    Selatan" di kop tagihan terlihat seperti salah ketik.
    """
    alamat = rapikan_alamat(d.get("pelanggan_alamat"))
    alamat = alamat[:1].upper() + alamat[1:]     # "perkantoran …" → "Perkantoran …"
    kota = str(d.get("pelanggan_kota") or "").strip()
    if kota and kota.lower() not in alamat.lower():
        alamat = f"{alamat}, {kota}" if alamat else kota
    return alamat


def _daftar_teks(nilai):
    if isinstance(nilai, str):
        nilai = nilai.split("\n")
    return [str(s).strip().lstrip("•-* ").strip() for s in (nilai or []) if str(s).strip()]


def _validasi_layanan(d):
    """Normalkan isian khusus menu NXTG (transaksi, layanan, paket, periode)."""
    d["transaksi"] = d.get("transaksi") if d.get("transaksi") in TRANSAKSI else "baru"
    lay = d.get("layanan") or []
    if isinstance(lay, str):
        lay = [s.strip() for s in lay.split(",")]
    d["layanan"] = [k for k in LAYANAN if k in lay]
    d["domain"] = str(d.get("domain") or "").strip()
    d["paket_lama"] = str(d.get("paket_lama") or "").strip()
    d["status_bayar"] = "lunas" if d.get("status_bayar") == "lunas" else "belum"
    if d["transaksi"] == "perpanjangan" and d.get("layanan_berakhir") \
            and not d.get("layanan_mulai"):
        # Periode baru menyambung periode lama, bukan dihitung dari tanggal
        # bayar: klien yang membayar lebih awal tidak boleh kehilangan sisa hari.
        d["layanan_mulai"] = d["layanan_berakhir"] + timedelta(days=1)
    if d["transaksi"] != "perpanjangan":
        d["layanan_berakhir"] = None
        d["layanan_aktif_sejak"] = None
    # Termin kini per item; skema dokumen hanya dibawa dari dokumen lama
    # (bawaan item yang belum memilih) — lihat termin_item().
    d["skema_bayar"] = d.get("skema_bayar") if d.get("skema_bayar") in TERMIN_ITEM else ""
    d.pop("skema_custom", None)
    d["jadwal_bayar"] = True
    d["sk_mati"] = [str(k) for k in (d.get("sk_mati") or []) if str(k).startswith("teks_sk_")]

    paket = []
    for p in (d.get("paket") or [])[:MAKS_PAKET]:
        nama = str(p.get("nama") or "").strip()
        spek = {k: str((p.get("spek") or {}).get(k) or "").strip() for k, _ in SPEK}
        spek = {k: v for k, v in spek.items() if v}
        if not nama and not spek:
            continue
        paket.append({"nama": nama or f"Paket {len(paket) + 1}", "spek": spek,
                      "harga_teks": str(p.get("harga_teks") or "").strip(),
                      "rekomendasi": bool(p.get("rekomendasi"))})
    d["paket"] = paket
    d["termasuk"] = _daftar_teks(d.get("termasuk"))
    d["tidak_termasuk"] = _daftar_teks(d.get("tidak_termasuk"))
    # Penawaran pembuatan website tidak boleh sekaligus menyatakan "desain
    # website tidak termasuk" (bug SPH 005: sisa teks bawaan lama yang ikut
    # tersalin lewat Duplikat/Edit).
    for lay, frasa in BENTROK_CAKUPAN.items():
        if lay in d["layanan"]:
            d["tidak_termasuk"] = [s for s in d["tidak_termasuk"]
                                   if not any(f in s.lower() for f in frasa)]
    return d


def peringatan(jenis, d):
    """Hal yang sah tapi patut dicek ulang user — tidak menggagalkan dokumen."""
    hasil = []
    if not JENIS[jenis].get("layanan") or d.get("transaksi") != "perpanjangan":
        return hasil
    akhir = d.get("layanan_berakhir")
    if akhir and d.get("jatuh_tempo") and d["jatuh_tempo"] > akhir:
        hasil.append(f"Jatuh tempo {inti.tanggal_indonesia(d['jatuh_tempo'])} melewati "
                     f"tanggal berakhirnya layanan {inti.tanggal_indonesia(akhir)} — "
                     f"layanan bisa terhenti sebelum klien membayar.")
    if akhir and akhir < d["tanggal"]:
        hasil.append(f"Layanan sudah berakhir {(d['tanggal'] - akhir).days} hari "
                     f"sebelum tanggal dokumen.")
    return hasil


def validasi(jenis, d, menu="umum"):
    """
    Periksa kolom wajib lalu kembalikan data yang sudah dinormalkan.

    Raise ValueError yang MENYEBUT NAMA KOLOM yang kosong — pesan umum membuat
    user menebak-nebak kolom mana yang salah.
    """
    spek = JENIS.get(jenis)
    if not spek:
        raise ValueError(f"Jenis dokumen tidak dikenal: {jenis!r}")
    d = dict(d or {})
    if "pelanggan_alamat" in d:
        d["pelanggan_alamat"] = rapikan_alamat(d["pelanggan_alamat"])
    # Tanggal dinormalkan lebih dulu: form mengirim string, skrip uji mengirim
    # date, dan seluruh blok di bawah mengandaikan objek date.
    for kunci in KUNCI_TANGGAL:
        if kunci in d:
            d[kunci] = ke_tanggal(d[kunci], LABEL_KOLOM.get(kunci, kunci))

    if spek.get("layanan"):
        d = _validasi_layanan(d)
        # perihal_auto: form edit/perbarui mengosongkan kolomnya lagi, supaya
        # perihal ikut berubah saat layanan/domain diubah, bukan membeku.
        if d.get("perihal_auto") or not str(d.get("perihal") or "").strip():
            d["perihal"] = perihal_otomatis(d, jenis)
            d["perihal_auto"] = True
        else:
            d["perihal_auto"] = False
        # Tahap tagihan hanya bermakna di invoice; penawaran memuat seluruh jadwal.
        d["tahap_tagih"] = (inti.ke_int(d.get("tahap_tagih") or 0, "Tahap tagihan")
                            if spek["judul"] is not None else 0)
    d["ttd_digital"] = str(d.get("ttd_digital")).lower() in ("1", "true", "on", "ya")

    kurang = [LABEL_KOLOM.get(k, k) for k in kolom_wajib(jenis, menu) if _kosong(d.get(k))]
    if spek.get("layanan") and d.get("transaksi") == "perpanjangan" \
            and not d.get("layanan_berakhir"):
        kurang.append(LABEL_KOLOM["layanan_berakhir"])
    if kurang:
        raise ValueError("Belum diisi: " + ", ".join(kurang))

    mulai = d.get("layanan_mulai")
    item = []
    for i, it in enumerate(d.get("item") or [], 1):
        deskripsi = str(it.get("deskripsi") or "").strip()
        if not deskripsi:
            raise ValueError(f"Baris {i}: deskripsi belum diisi")
        qty = inti.ke_int(it.get("qty") or 0, f"Baris {i}: jumlah (qty)")
        if qty <= 0:
            raise ValueError(f"Baris {i}: jumlah (qty) harus lebih dari nol")
        baris = {
            "deskripsi": deskripsi,
            "qty": qty,
            "satuan": str(it.get("satuan") or "").strip(),
            "keterangan": str(it.get("keterangan") or "").strip(),
            "diskon_persen": inti.ke_int(it.get("diskon_persen") or 0,
                                         f"Baris {i}: diskon"),
        }
        if spek["tabel"] == "harga":
            mode = mode_harga(it)
            baris["mode_harga"] = mode
            if mode == "satuan":
                if not _isi(it.get("harga")):
                    raise ValueError(f"Baris {i}: harga satuan belum diisi (atau "
                                     f"pilih cara harga 'Langsung' / 'Termasuk')")
                baris["harga"] = inti.ke_int(it.get("harga"), f"Baris {i}: harga satuan")
                if baris["harga"] < 0:
                    raise ValueError(f"Baris {i}: harga satuan tidak boleh minus")
            elif mode == "langsung":
                baris["harga"] = 0
                baris["jumlah_langsung"] = inti.ke_int(
                    it.get("jumlah_langsung"), f"Baris {i}: jumlah harga langsung")
                if baris["jumlah_langsung"] <= 0:
                    raise ValueError(f"Baris {i}: jumlah harga langsung belum diisi")
            else:
                baris["harga"] = 0
                baris["diskon_persen"] = 0
                label = str(it.get("label_tanpa") or "").strip().capitalize()
                baris["label_tanpa"] = label if label in LABEL_TANPA else LABEL_TANPA[0]
            if _isi(it.get("harga_perpanjangan")):
                baris["harga_perpanjangan"] = inti.ke_int(
                    it.get("harga_perpanjangan"), f"Baris {i}: harga perpanjangan")
        else:
            # Surat jalan & BAST beredar di gudang dan sering difotokopi pihak
            # lain — harga tidak boleh ikut, bahkan kalau dikirim dari form.
            baris["harga"] = 0
        if spek.get("layanan"):
            if _isi(it.get("periode_mulai")):
                baris["periode_mulai"] = ke_tanggal(it["periode_mulai"],
                                                    f"Baris {i}: periode mulai")
            per = periode_item(baris, mulai)
            if per:
                baris["periode"] = [per[0], per[1]]
        if it.get("syarat_bawaan"):
            baris["syarat_bawaan"] = list(it["syarat_bawaan"])
        if spek.get("layanan"):
            # Disimpan apa adanya (otomatis ditentukan ulang saat dihitung),
            # kecuali user memilih termin di baris ini.
            if str(it.get("termin") or "") in TERMIN_ITEM:
                baris["termin"] = it["termin"]
            elif str(it.get("bayar") or "") in ("penuh", "termin"):
                baris["bayar"] = it["bayar"]
        item.append(baris)
    d["item"] = item

    if spek["tabel"] != "harga":
        d["ppn_mode"] = "tidak"
        d["diskon_persen"] = 0
        d["biaya_kirim"] = 0
    if jenis == "kwitansi":
        d["jumlah_terima"] = inti.ke_int(d.get("jumlah_terima"), "Jumlah yang diterima")
        if d["jumlah_terima"] <= 0:
            raise ValueError("Jumlah yang diterima harus lebih dari nol")
    return d


def cek_siap(atur, jenis=None):
    """Kolom Pengaturan wajib yang masih kosong (kosong = siap dipakai)."""
    wajib = dict(WAJIB_PENGATURAN)
    if jenis is None or jenis in JENIS_BUTUH_REKENING:
        wajib.update(WAJIB_PENGATURAN_BAYAR)
    if str(atur.get("status_pkp") or "").lower() == "pkp":
        wajib["npwp"] = "NPWP"
    return [label for k, label in wajib.items() if _kosong(atur.get(k))]


# ─── Helper teks ──────────────────────────────────────────────────────────────

class _Isian(dict):
    """format_map yang membiarkan placeholder tak dikenal apa adanya."""
    def __missing__(self, kunci):
        return "{" + kunci + "}"


def _teks(atur, kunci, **isian):
    pola = atur.get(kunci) or TEKS_BAWAAN.get(kunci) or TEKS_LAYANAN.get(kunci) or ""
    return str(pola).format_map(_Isian(isian)).strip()


def _nama_sapaan(d):
    pic = str(d.get("pelanggan_pic") or "").strip()
    jab = str(d.get("pelanggan_jabatan") or "").strip()
    if not pic:
        return "Bapak/Ibu Pimpinan"
    return f"{pic} ({jab})" if jab else pic


def _tanggal_berlaku(d, atur):
    hari = inti.ke_int(atur.get("berlaku_hari") or 14, "Masa berlaku")
    return inti.tanggal_indonesia(d["tanggal"] + timedelta(days=max(hari, 1)))


def syarat_otomatis(d, atur, jenis):
    """Daftar syarat & ketentuan yang dirakit dari pengaturan + isi dokumen."""
    if d.get("syarat"):
        return [str(s).strip() for s in d["syarat"] if str(s).strip()]
    spek = JENIS[jenis]
    if spek.get("layanan"):
        return syarat_layanan(d, atur)
    butir = []
    if spek["tabel"] == "harga":
        butir.append(_teks(atur, "teks_harga_berlaku", berlaku=_tanggal_berlaku(d, atur)))
        mode = d.get("ppn_mode") or "tidak"
        butir.append(_teks(atur, "teks_harga_nonpkp" if mode == "tidak"
                           else "teks_harga_ppn_belum"))
        butir.append(_teks(atur, "teks_harga_jumlah"))
    if atur.get("bank") and atur.get("rekening"):
        butir.append(_teks(atur, "teks_pembayaran",
                           termin=d.get("termin") or atur.get("termin") or "sesuai kesepakatan",
                           bank=atur.get("bank"), rekening=atur.get("rekening"),
                           atas_nama=atur.get("rekening_atas_nama") or atur.get("nama_usaha")))
    waktu = d.get("waktu_kerja") or atur.get("waktu_kerja")
    if waktu:
        butir.append(_teks(atur, "teks_waktu", waktu=waktu))
    if not inti.ke_int(d.get("biaya_kirim") or 0) and spek["tabel"] == "harga":
        butir.append(_teks(atur, "teks_ongkir_belum"))
    garansi = d.get("garansi") or atur.get("garansi")
    if garansi:
        butir.append(_teks(atur, "teks_garansi", garansi=garansi))
    butir.append(_teks(atur, "teks_stok"))
    butir.append(_teks(atur, "teks_scope"))
    butir.append(_teks(atur, "teks_dasar_pesanan"))
    # Butir tambahan yang menempel di produk katalog (mis. masa langganan SaaS).
    for it in d.get("item") or []:
        for s in it.get("syarat_bawaan") or []:
            s = str(s).strip()
            if s and s not in butir:
                butir.append(s)
    return [b for b in butir if b]


def syarat_layanan(d, atur):
    """Syarat penawaran website/hosting/domain sebagai daftar datar (disimpan di DB)."""
    return [b["teks"] for _, butir in syarat_layanan_grup(d, atur) for b in butir
            if b["aktif"]]


def format_telepon(nomor):
    """'082186629996' / '+62 821…' → '0821-8662-9996'; format lain dibiarkan."""
    angka = re.sub(r"\D", "", str(nomor or ""))
    if angka.startswith("62"):
        angka = "0" + angka[2:]
    if not (angka.startswith("08") and 10 <= len(angka) <= 13):
        return str(nomor or "").strip()
    return f"{angka[:4]}-{angka[4:8]}-{angka[8:]}"


def _kontak_bayar(atur):
    wa = format_telepon(atur.get("penanda_wa") or atur.get("telepon"))
    email = atur.get("penanda_email") or atur.get("email")
    return " atau ".join(x for x in (f"WhatsApp {wa}" if wa else "",
                                     f"email {email}" if email else "") if x) or "kami"


def _konteks_sk(d, atur, tot):
    lay = set(d.get("layanan") or [])
    dom = str(d.get("domain") or "").strip().lower().rstrip(".")
    return {
        "lay": lay,
        "panjang": d.get("transaksi") == "perpanjangan",
        "hosting": bool(lay & set(LAYANAN_HOSTING)),
        "ppn": (d.get("ppn_mode") or "tidak") != "tidak",
        "promo": any(it.get("harga_perpanjangan") for it in d.get("item") or []),
        "termin": len(tot.get("jadwal") or []) > 1,
        "ada_dimuka": bool(tot.get("bayar_dimuka")),
        "rekening": bool(atur.get("bank") and atur.get("rekening")),
        "waktu": bool(d.get("waktu_kerja") or atur.get("waktu_kerja")),
        "domain_id": dom.endswith(".id"),
        "co_id": dom.endswith(".co.id"),
        "berakhir": bool(d.get("layanan_berakhir")),
    }


def _butir_bebas(teks, mati):
    """
    Butir tanpa kunci pengaturan (syarat bawaan produk). Kuncinya diturunkan dari
    teksnya supaya centang yang dilepas di form benar-benar tidak tercetak.
    """
    kunci = f"teks_sk_bebas_{zlib.crc32(teks.encode('utf-8')):08x}"
    return {"kunci": kunci, "teks": teks, "aktif": kunci not in mati}


def syarat_layanan_grup(d, atur, tot=None):
    """
    [(judul_kelompok, [{kunci, teks, aktif}])] — butir yang berlaku untuk isi
    dokumen ini. `aktif=False` = dimatikan user untuk dokumen ini (`sk_mati`);
    tetap dikembalikan supaya form bisa menampilkannya sebagai centang kosong.
    """
    mati = set(d.get("sk_mati") or [])
    if d.get("syarat"):
        return [("", [_butir_bebas(str(s).strip(), mati)
                      for s in d["syarat"] if str(s).strip()])]
    tot = tot if tot is not None else hitung(d)
    c = _konteks_sk(d, atur, tot)
    isian = {
        "berlaku": _tanggal_berlaku(d, atur),
        "jadwal": teks_jadwal(tot) if tot.get("jadwal") else "",
        "bank": atur.get("bank") or "", "rekening": atur.get("rekening") or "",
        "atas_nama": atur.get("rekening_atas_nama") or atur.get("nama_usaha") or "",
        "kontak": _kontak_bayar(atur),
        # Tanpa termin tidak ada DP maupun tahap: kalimatnya ikut menyesuaikan.
        "dp": "DP" if c["termin"] else "pembayaran",
        "bayar_awal": "pembayaran tahap pertama" if c["termin"] else "pembayaran",
        "waktu": d.get("waktu_kerja") or atur.get("waktu_kerja") or "",
        "garansi": d.get("garansi") or atur.get("garansi") or "30 hari setelah website online",
        "berakhir": inti.tanggal_indonesia(d["layanan_berakhir"])
        if d.get("layanan_berakhir") else "",
    }
    grup = {k: [] for k, _ in KELOMPOK_SK}
    for kunci, kelompok, kapan in SK:
        if kapan(c):
            teks = _teks(atur, kunci, **isian)
            if teks:
                grup[kelompok].append({"kunci": kunci, "teks": teks,
                                       "aktif": kunci not in mati})
    sudah = {b["teks"] for g in grup.values() for b in g}
    for it in d.get("item") or []:
        for s in it.get("syarat_bawaan") or []:
            s = str(s).strip()
            if s and s not in sudah:
                sudah.add(s)
                grup["lain"].append(_butir_bebas(s, mati))
    return [(judul, grup[k]) for k, judul in KELOMPOK_SK if grup[k]]


# ─── Blok penyusun badan surat ────────────────────────────────────────────────
#
# Setiap blok punya tanda tangan sama: (doc, d, k) di mana `k` berisi konteks
# turunan (jenis, spek, atur, hasil hitung, nomor). Itulah yang membuat jenis
# dokumen baru cukup menyusun ulang daftar nama blok.

def blok_tanggal_kota(doc, d, k):
    inti.paragraf(doc, f"{k['atur'].get('kota_surat') or 'Jakarta'}, "
                       f"{inti.tanggal_indonesia(d['tanggal'])}",
                  rata=RATA_KANAN, spasi_sesudah=10)


def blok_judul(doc, d, k):
    # Jarak sesudah judul tidak boleh nol: blok "Nomor/Tanggal" di bawahnya
    # adalah tabel, dan tabel yang menempel persis di bawah paragraf membuat
    # baris pertamanya terbaca sejajar dengan judul.
    inti.paragraf(doc, k["spek"]["judul"], pt=PT_JUDUL, tebal=True,
                  rata=RATA_TENGAH, spasi_sesudah=8)


def blok_nomor_tengah(doc, d, k):
    inti.paragraf(doc, f"Nomor: {k['nomor']}", rata=RATA_TENGAH, spasi_sesudah=12)


def _label_baris(doc, baris, lebar=KOLOM_LABEL, spasi_sesudah=0):
    """
    Blok "Label : nilai" sebagai tabel tanpa garis.

    Template ISB memakai karakter tab untuk ini dan hasilnya salah rata begitu
    panjang label atau nilainya berubah. Dengan tabel, kolom titik dua membuat
    semua ":" sejajar dan nilai yang panjang membungkus rapi di bawah dirinya
    sendiri, bukan kembali ke margin kiri.
    """
    t = inti.tabel(doc, lebar, garis=False, margin_sel=0)
    for label, nilai in baris:
        r = inti.baris_tabel(t)
        inti.isi_sel(r.cells[0], label)
        inti.isi_sel(r.cells[1], ":")
        inti.isi_sel(r.cells[2], nilai)
        inti.jangan_pecah(r)
    if spasi_sesudah:
        inti.paragraf(doc, spasi_sesudah=spasi_sesudah)
    return t


def blok_kepala_surat(doc, d, k):
    lampiran = d.get("lampiran") or []
    baris = [("Nomor", k["nomor"])]
    if lampiran:
        baris.append(("Lampiran", f"{len(lampiran)} ({inti.angka_ke_kata(len(lampiran))}) "
                                  f"berkas {', '.join(lampiran)}"))
    baris.append(("Hal", k["hal"]))
    _label_baris(doc, baris)
    inti.paragraf(doc, spasi_sesudah=6)


def blok_kepada(doc, d, k):
    inti.paragraf(doc, "Kepada Yth.", spasi_sesudah=0)
    inti.paragraf(doc, _nama_sapaan(d), spasi_sesudah=0)
    inti.paragraf(doc, d["pelanggan_nama"], tebal=True, spasi_sesudah=0)
    alamat = alamat_lengkap(d)
    if alamat:
        inti.paragraf(doc, alamat, spasi_sesudah=0)
    inti.paragraf(doc, spasi_sesudah=6)


def blok_kepala_dua_kolom(doc, d, k):
    """Kepala invoice: identitas tagihan di kiri, nomor & tanggal di kanan."""
    t = inti.tabel(doc, KOLOM_TTD2, garis=False, margin_sel=0)
    r = inti.baris_tabel(t)
    kiri, kanan = r.cells
    inti.isi_sel(kiri, "Kepada Yth.", tebal=True)
    for teks in (_nama_sapaan(d), d["pelanggan_nama"],
                 str(d.get("pelanggan_alamat") or "").strip(),
                 str(d.get("pelanggan_kota") or "").strip(),
                 (f"NPWP {d['pelanggan_npwp']}" if d.get("pelanggan_npwp") else "")):
        if teks:
            inti.paragraf(kiri, teks, spasi_sesudah=0)
    kanan_baris = [("Nomor", k["nomor"]),
                   ("Tanggal", inti.tanggal_indonesia(d["tanggal"]))]
    if d.get("jatuh_tempo"):
        kanan_baris.append(("Jatuh tempo", inti.tanggal_indonesia(d["jatuh_tempo"])))
    if d.get("po_nomor"):
        kanan_baris.append(("No. PO", d["po_nomor"]))
    p = inti.isi_sel(kanan, "")
    for i, (label, nilai) in enumerate(kanan_baris):
        if i:
            p = inti.paragraf(kanan, spasi_sesudah=0)
        inti.gaya_run(p.add_run(f"{label} : "), PT_ISI, tebal=True)
        inti.gaya_run(p.add_run(str(nilai)), PT_ISI)
    inti.jangan_pecah(r)
    inti.paragraf(doc, spasi_sesudah=8)


def blok_kepala_kirim(doc, d, k):
    baris = [("Nomor", k["nomor"]),
             ("Tanggal", inti.tanggal_indonesia(d["tanggal"])),
             ("Kepada", d["pelanggan_nama"]),
             ("Alamat kirim", d["alamat_kirim"])]
    for label, kunci in (("No. PO", "po_nomor"), ("Ekspedisi", "ekspedisi"),
                         ("No. kendaraan", "kendaraan"), ("Pengemudi", "pengemudi")):
        if d.get(kunci):
            baris.append((label, d[kunci]))
    _label_baris(doc, baris)
    inti.paragraf(doc, spasi_sesudah=8)


def blok_salam(doc, d, k):
    inti.paragraf(doc, _teks(k["atur"], "teks_salam"), spasi_sesudah=8)


def blok_pembuka(doc, d, k):
    atur, jenis = k["atur"], k["jenis"]
    if jenis == "proposal":
        teks = _teks(atur, "teks_pembuka_proposal", usaha=atur.get("nama_usaha"),
                     profil=atur.get("profil_usaha") or "",
                     pelanggan=d["pelanggan_nama"])
    elif jenis == "pengantar":
        teks = _teks(atur, "teks_pembuka_pengantar")
    elif d.get("referensi"):
        tgl_ref = d.get("tanggal_referensi")
        teks = _teks(atur, "teks_pembuka_referensi", referensi=d["referensi"],
                     tanggal_referensi=(f" tanggal {inti.tanggal_indonesia(tgl_ref)}"
                                        if tgl_ref else ""),
                     perihal=d.get("perihal") or "")
    else:
        teks = _teks(atur, "teks_pembuka_polos", perihal=d.get("perihal") or "",
                     pelanggan=d["pelanggan_nama"])
    inti.paragraf(doc, teks, rata=RATA_PENUH, spasi_sesudah=8)


def blok_pembuka_bast(doc, d, k):
    tgl = d["tanggal"]
    inti.paragraf(doc, _teks(k["atur"], "teks_bast_pembuka",
                             hari=inti.hari_indonesia(tgl),
                             tanggal=inti.tanggal_indonesia(tgl)),
                  rata=RATA_PENUH, spasi_sesudah=8)


def blok_pihak(doc, d, k):
    atur = k["atur"]
    _label_baris(doc, [("Nama", atur.get("penanda_nama")),
                       ("Jabatan", atur.get("penanda_jabatan")),
                       ("Perusahaan", atur.get("nama_usaha"))])
    inti.paragraf(doc, "selanjutnya disebut PIHAK PERTAMA.", spasi_sesudah=8)
    _label_baris(doc, [("Nama", d["penerima_nama"]),
                       ("Jabatan", d["penerima_jabatan"]),
                       ("Perusahaan", d["pelanggan_nama"])])
    inti.paragraf(doc, "selanjutnya disebut PIHAK KEDUA.", spasi_sesudah=8)


def blok_serah_bast(doc, d, k):
    acuan = str(d.get("acuan") or "").strip()
    inti.paragraf(doc, _teks(k["atur"], "teks_bast_serah",
                             acuan=(f", sesuai dengan {acuan}" if acuan else "")),
                  rata=RATA_PENUH, spasi_sesudah=8)


def blok_rangkap_bast(doc, d, k):
    inti.paragraf(doc, _teks(k["atur"], "teks_bast_rangkap"), rata=RATA_PENUH,
                  spasi_sesudah=10)


def _kepala_tabel(t, judul):
    r = inti.baris_tabel(t)
    for i, teks in enumerate(judul):
        inti.isi_sel(r.cells[i], teks, tebal=True, rata=RATA_TENGAH)
        inti.warnai(r.cells[i])
    inti.ulang_kepala(r)
    return r


def blok_tabel_item(doc, d, k):
    if k["spek"]["tabel"] == "barang":
        return _tabel_barang(doc, d, k)
    return _tabel_harga(doc, d, k)


def _tabel_barang(doc, d, k):
    lebar = KOLOM_BARANG
    t = inti.tabel(doc, lebar)
    _kepala_tabel(t, ("No", "Nama Barang / Pekerjaan", "Qty", "Satuan",
                      "Keterangan"))
    for i, b in enumerate(k["total"]["baris"], 1):
        r = inti.baris_tabel(t)
        inti.isi_sel(r.cells[0], i, rata=RATA_TENGAH)
        inti.isi_sel(r.cells[1], b["deskripsi"])
        inti.isi_sel(r.cells[2], inti.angka(b["qty"]), rata=RATA_TENGAH)
        inti.isi_sel(r.cells[3], b["satuan"] or "-", rata=RATA_TENGAH)
        inti.isi_sel(r.cells[4], b.get("keterangan") or "")
        inti.jangan_pecah(r)
    inti.paragraf(doc, spasi_sesudah=8)
    return t


def _baris_rekap(t, lebar, label, nilai, tebal=False, atas=None):
    """
    Baris rekap di DALAM tabel item lewat gridSpan.

    Hanya dengan begitu tepi kanan kolom "Jumlah" lurus dengan angka totalnya.
    Sel digabung SEBELUM diisi teks: merge() menggabungkan paragraf yang sudah
    ada, jadi mengisi lebih dulu menghasilkan teks ganda.
    """
    r = inti.baris_tabel(t)
    gab = r.cells[0].merge(r.cells[len(lebar) - 2])
    inti.isi_sel(gab, label, tebal=tebal, rata=RATA_KANAN)
    inti.sel_uang(r.cells[-1], nilai, lebar[-1], tebal=tebal)
    if atas:
        inti.garis_sel(gab, top=atas)
        inti.garis_sel(r.cells[-1], top=atas)
    inti.jangan_pecah(r)
    return r


def _tabel_harga(doc, d, k):
    lebar = KOLOM_HARGA
    tot = k["total"]
    t = inti.tabel(doc, lebar)
    _kepala_tabel(t, ("No", "Deskripsi / Spesifikasi", "Qty", "Satuan",
                      "Harga Satuan", "Jumlah"))
    for i, b in enumerate(tot["baris"], 1):
        r = inti.baris_tabel(t)
        inti.isi_sel(r.cells[0], i, rata=RATA_TENGAH)
        p = inti.isi_sel(r.cells[1], b["deskripsi"])
        if b["diskon_persen"]:
            inti.gaya_run(p.add_run(f"  (diskon {b['diskon_persen']}%)"),
                          PT_KECIL, miring=True)
        for teks in _sub_baris(b):
            inti.paragraf(r.cells[1], teks, pt=PT_KECIL, miring=True)
        inti.isi_sel(r.cells[2], inti.angka(b["qty"]), rata=RATA_TENGAH)
        inti.isi_sel(r.cells[3], b["satuan"] or "-", rata=RATA_TENGAH)
        _sel_harga(r.cells[4], b, lebar[4])
        _sel_jumlah(r.cells[5], b, lebar[5])
        inti.jangan_pecah(r)

    for label, nilai, tebal, atas in rekap_baris(tot):
        _baris_rekap(t, lebar, label, nilai, tebal=tebal, atas=atas)
    inti.paragraf(doc, spasi_sesudah=6)
    return t


def rekap_baris(tot, label_total="TOTAL"):
    """[(label, nilai, tebal, garis_atas)] — satu urutan untuk semua tabel harga."""
    rekap = [("Subtotal", tot["subtotal"], False, "single")]
    if tot["diskon_global"]:
        label = ("Diskon" + (f" {tot['diskon_persen']}%" if tot["diskon_persen"] else ""))
        rekap.append((label, -tot["diskon_global"], False, None))
    if tot["biaya_kirim"]:
        rekap.append(("Ongkos kirim", tot["biaya_kirim"], False, None))
    if tot["dpp"] != tot["subtotal"]:
        # Tanpa baris ini pembaca tidak bisa memeriksa sendiri bahwa
        # TOTAL = (Subtotal - Diskon + Ongkir) + PPN; angka dasar pengenaan
        # pajaknya hilang di antara diskon dan PPN.
        rekap.append(("Dasar Pengenaan Pajak" if tot["ppn_tarif"] else "Jumlah",
                      tot["dpp"], False, "single"))
    if tot["ppn_tarif"]:
        if tot["dpp_nilai_lain"] != tot["dpp"]:
            rekap.append(("DPP Nilai Lain (11/12)", tot["dpp_nilai_lain"], False, None))
        rekap.append((tot["ppn_label"], tot["ppn"], False, None))
    if tot.get("tahap_tagih"):
        # Invoice bertahap: total proyek tetap terlihat, yang disorot = tagihan
        # tahap ini (label_total), setelah dikurangi tahap yang sudah dibayar.
        if len(rekap) == 1 and tot["subtotal"] == tot["total"]:
            rekap.pop()     # Subtotal = Nilai total: satu baris cukup
        rekap.append(("Nilai total", tot["total"], True, "double" if rekap else "single"))
        if tot["dibayar_sebelumnya"]:
            rekap.append(("Dibayar sebelumnya", -tot["dibayar_sebelumnya"], False, None))
        if tot["tagihan"] != tot["total"] - tot["dibayar_sebelumnya"]:
            n = tot["tahap_tagih"]
            sisa = "Sisa untuk pelunasan" if n + 1 == len(tot["jadwal"]) \
                else "Sisa untuk tahap berikutnya"
            rekap.append((sisa, -(tot["total"] - tot["dibayar_sebelumnya"]
                                  - tot["tagihan"]), False, None))
        rekap.append((label_total, tot["tagihan"], True, "single"))
        return rekap
    if len(rekap) == 1 and tot["subtotal"] == tot["total"]:
        rekap.pop()     # tanpa diskon/ongkir/PPN: Subtotal = Total, cukup satu baris
    rekap.append((label_total, tot["total"], True, "double" if rekap else "single"))
    if tot["uang_muka"]:
        rekap.append(("Uang muka diterima", -tot["uang_muka"], False, None))
        rekap.append(("SISA TAGIHAN", tot["sisa"], True, "single"))
    return rekap


def tgl_pendek(t):
    return f"{t.day} {inti.BULAN[t.month - 1][:3]} {t.year}"


def _sub_baris(b, penawaran=False):
    """Baris kecil di bawah deskripsi: periode, keterangan, harga perpanjangan."""
    hasil = []
    per = b.get("periode")
    if per:
        mulai, akhir = (ke_tanggal(x) for x in per)
        hasil.append(f"Periode {tgl_pendek(mulai)} s.d. {tgl_pendek(akhir)}")
    if b.get("keterangan"):
        hasil.append(b["keterangan"])
    if penawaran and b.get("harga_perpanjangan"):
        satuan = f" / {b['satuan']}" if b.get("satuan") else ""
        hasil.append(f"Harga perpanjangan normal: {inti.rupiah(b['harga_perpanjangan'])}"
                     f"{satuan}")
    return hasil


def _sel_harga(sel, b, lebar, warna=None):
    """Harga satuan; '–' untuk baris tanpa harga dan harga total qty > 1."""
    if b.get("mode_harga", "satuan") == "satuan":
        return inti.sel_uang(sel, b["harga"], lebar)
    if b.get("mode_harga") == "langsung" and b.get("qty") == 1:
        return inti.sel_uang(sel, b["jumlah"] + (b.get("diskon_nilai") or 0), lebar)
    return inti.isi_sel(sel, "–", rata=RATA_TENGAH)


def _sel_jumlah(sel, b, lebar):
    if b.get("mode_harga") == "tanpa":
        return inti.isi_sel(sel, b.get("label_tanpa") or LABEL_TANPA[0],
                            miring=True, rata=RATA_KANAN)
    return inti.sel_uang(sel, b["jumlah"], lebar)


def blok_terbilang(doc, d, k):
    nilai = k["total"]["tagihan"]
    p = inti.paragraf(doc, spasi_sesudah=10, rata=RATA_PENUH)
    inti.gaya_run(p.add_run("Terbilang: "), PT_ISI, tebal=True)
    inti.gaya_run(p.add_run(f"# {inti.rupiah_kata(nilai)} #"), PT_ISI, miring=True)


def blok_syarat(doc, d, k):
    butir = syarat_otomatis(d, k["atur"], k["jenis"])
    if not butir:
        return
    inti.paragraf(doc, "Syarat dan ketentuan:", tebal=True, spasi_sesudah=4,
                  jaga=True)
    inti.daftar_nomor(doc, butir)
    inti.paragraf(doc, spasi_sesudah=6)


def blok_rincian_bayar(doc, d, k):
    atur = k["atur"]
    baris = []
    if atur.get("bank"):
        baris.append(("Bank", atur["bank"]))
    if atur.get("rekening"):
        baris.append(("No. rekening", atur["rekening"]))
    if atur.get("rekening_atas_nama"):
        baris.append(("Atas nama", atur["rekening_atas_nama"]))
    if baris:
        inti.paragraf(doc, "Pembayaran ditujukan ke:", tebal=True, spasi_sesudah=4,
                      jaga=True)
        _label_baris(doc, baris)
        inti.paragraf(doc, spasi_sesudah=6)
    if d.get("jatuh_tempo"):
        inti.paragraf(doc, _teks(atur, "teks_invoice_bayar",
                                 jatuh_tempo=inti.tanggal_indonesia(d["jatuh_tempo"])),
                      rata=RATA_PENUH, spasi_sesudah=10)


def blok_blok_kwitansi(doc, d, k):
    jumlah = inti.ke_int(d.get("jumlah_terima"), "Jumlah yang diterima")
    acuan = ""
    if d.get("invoice_nomor"):
        acuan = f", sesuai Invoice No. {d['invoice_nomor']}"
        if d.get("invoice_tanggal"):
            acuan += f" tanggal {inti.tanggal_indonesia(d['invoice_tanggal'])}"
    _label_baris(doc, [
        ("Sudah terima dari", d["pelanggan_nama"]),
        ("Uang sejumlah", f"# {inti.rupiah_kata(jumlah)} #"),
        ("Untuk pembayaran", _teks(k["atur"], "teks_kwitansi_peruntukan",
                                   peruntukan=d["peruntukan"]) + acuan),
    ], lebar=KOLOM_LABEL_PANJANG)
    inti.paragraf(doc, spasi_sesudah=10)
    p = inti.paragraf(doc, spasi_sesudah=10)
    inti.gaya_run(p.add_run(inti.rupiah(jumlah)), PT_JUDUL + 2, tebal=True)
    if d.get("cara_bayar"):
        inti.paragraf(doc, f"Cara pembayaran: {d['cara_bayar']}", spasi_sesudah=8)


def blok_meterai(doc, d, k):
    """Pengingat bea meterai, bukan jaminan hukum."""
    if inti.ke_int(d.get("jumlah_terima") or 0) > BATAS_METERAI:
        inti.paragraf(doc, "Bermaterai Rp10.000", pt=PT_KECIL, miring=True,
                      spasi_sesudah=6)


def blok_catatan_kirim(doc, d, k):
    inti.paragraf(doc, _teks(k["atur"], "teks_sj_periksa"), rata=RATA_PENUH,
                  spasi_sesudah=10)


def blok_catatan(doc, d, k):
    teks = str(d.get("catatan") or "").strip()
    if not teks:
        return
    for alinea in teks.split("\n"):
        if alinea.strip():
            inti.paragraf(doc, alinea.strip(), rata=RATA_PENUH, spasi_sesudah=6)
    inti.paragraf(doc, spasi_sesudah=4)


def blok_penutup(doc, d, k):
    atur = k["atur"]
    if k["spek"]["tabel"] == "harga":
        inti.paragraf(doc, _teks(atur, "teks_penutup_cta",
                                 sla=atur.get("sla") or "1x24 jam kerja"),
                      rata=RATA_PENUH, spasi_sesudah=6)
    inti.paragraf(doc, _teks(atur, "teks_penutup"), rata=RATA_PENUH,
                  spasi_sesudah=8)


def blok_kontak(doc, d, k):
    atur = k["atur"]
    baris = [("Nama", f"{atur.get('penanda_nama')} ({atur.get('penanda_jabatan')})")]
    for label, kunci in (("Telepon", "telepon"), ("WhatsApp", "penanda_wa"),
                         ("Email", "penanda_email")):
        if atur.get(kunci):
            baris.append((label, atur[kunci]))
    if not atur.get("penanda_email") and atur.get("email"):
        baris.append(("Email", atur["email"]))
    inti.paragraf(doc, _teks(atur, "teks_kontak_judul"), spasi_sesudah=4, jaga=True)
    # Blok kontak diikat ke blok tanda tangan di bawahnya: kalau tidak muat,
    # keduanya pindah bersama, bukan menyisakan halaman yang hanya berisi
    # "Hormat kami".
    inti.jaga_bersama(_label_baris(doc, baris))
    p = inti.paragraf(doc, spasi_sesudah=10)
    p.paragraph_format.keep_with_next = True


def _gambar_ttd(p, jalur):
    """Sisipkan PNG tanda tangan ke paragraf `p`, tinggi terkunci, lebar dibatasi."""
    lebar_px, tinggi_px = ukuran_png(jalur)
    tinggi = TTD_TINGGI_CM
    lebar = tinggi * lebar_px / max(tinggi_px, 1)
    if lebar > TTD_LEBAR_MAKS_CM:
        lebar = TTD_LEBAR_MAKS_CM
        tinggi = lebar * tinggi_px / max(lebar_px, 1)
    p.add_run().add_picture(str(jalur), width=inti.Cm(lebar), height=inti.Cm(tinggi))
    return p


def _kolom_ttd(sel, atas, nama, jabatan, ruang=RUANG_TTD, ttd=None):
    """
    Satu kolom tanda tangan.

    Ruang tanda tangan dibuat dengan space_before pada paragraf nama, BUKAN
    dengan paragraf kosong: satu node, tingginya pasti, dan tidak bisa
    tertinggal sebagai baris kosong yatim di halaman berikutnya. Dengan `ttd`
    (PNG tanda tangan digital), gambar setinggi ruang itu menggantikannya.
    """
    p0 = sel.paragraphs[0]
    pf = p0.paragraph_format
    pf.space_after = inti.Pt(0)
    pf.line_spacing = 1.0
    pf.keep_with_next = True
    inti.gaya_run(p0.add_run(atas), PT_ISI)
    if ttd:
        _gambar_ttd(inti.paragraf(sel, spasi_sebelum=2, spasi_sesudah=0, baris=1.0, jaga=True),
                    ttd)
        ruang = 0
    pn = inti.paragraf(sel, spasi_sebelum=ruang, spasi_sesudah=0, baris=1.0, jaga=True)
    inti.gaya_run(pn.add_run(nama or "(" + "." * 26 + ")"), PT_ISI, tebal=bool(nama))
    inti.garis_bawah_paragraf(pn)
    inti.paragraf(sel, jabatan or "", spasi_sesudah=0, baris=1.0)


def _tabel_ttd(doc, d, k, kolom, isi, ttd=()):
    """`ttd` = indeks kolom yang diberi tanda tangan digital (bila aktif)."""
    t = inti.tabel(doc, kolom, garis=False, margin_sel=0)
    r = inti.baris_tabel(t)
    inti.jangan_pecah(r, tinggi_min=TINGGI_TTD)
    for i, (sel, (atas, nama, jabatan)) in enumerate(zip(r.cells, isi)):
        if atas:            # kolom kosong dibiarkan benar-benar kosong
            _kolom_ttd(sel, atas, nama, jabatan,
                       ttd=k.get("ttd") if i in ttd else None)
    return t


def blok_tanda_tangan(doc, d, k):
    atur = k["atur"]
    _tabel_ttd(doc, d, k, KOLOM_TTD2, [
        (_teks(atur, "teks_hormat"), atur.get("penanda_nama"),
         f"{atur.get('penanda_jabatan')}, {atur.get('nama_usaha')}"),
        ("", "", ""),
    ], ttd=(0,))


def blok_persetujuan(doc, d, k):
    inti.paragraf(doc, _teks(k["atur"], "teks_persetujuan"), rata=RATA_PENUH,
                  spasi_sebelum=6, spasi_sesudah=4, jaga=True)
    _tabel_ttd(doc, d, k, KOLOM_TTD2, [
        ("Disetujui oleh,", str(d.get("pelanggan_pic") or ""),
         ", ".join(x for x in (str(d.get("pelanggan_jabatan") or ""),
                               d["pelanggan_nama"]) if x)),
        ("Tanggal,", "", ""),
    ])


def blok_ttd3(doc, d, k):
    _tabel_ttd(doc, d, k, KOLOM_TTD3, [
        ("Diterima oleh,", "", d["pelanggan_nama"]),
        ("Pengemudi / Ekspedisi,", str(d.get("pengemudi") or ""),
         str(d.get("ekspedisi") or "")),
        ("Pengirim,", k["atur"].get("penanda_nama"), k["atur"].get("nama_usaha")),
    ])


def blok_ttd_bast(doc, d, k):
    atur = k["atur"]
    _tabel_ttd(doc, d, k, KOLOM_TTD2, [
        ("PIHAK PERTAMA", atur.get("penanda_nama"), atur.get("penanda_jabatan")),
        ("PIHAK KEDUA", d.get("penerima_nama"), d.get("penerima_jabatan")),
    ])


BLOK = {
    "tanggal_kota": blok_tanggal_kota,
    "judul": blok_judul,
    "nomor_tengah": blok_nomor_tengah,
    "kepala_surat": blok_kepala_surat,
    "kepala_dua_kolom": blok_kepala_dua_kolom,
    "kepala_kirim": blok_kepala_kirim,
    "kepada": blok_kepada,
    "salam": blok_salam,
    "pembuka": blok_pembuka,
    "pembuka_bast": blok_pembuka_bast,
    "pihak": blok_pihak,
    "serah_bast": blok_serah_bast,
    "rangkap_bast": blok_rangkap_bast,
    "tabel_item": blok_tabel_item,
    "terbilang": blok_terbilang,
    "syarat": blok_syarat,
    "rincian_bayar": blok_rincian_bayar,
    "blok_kwitansi": blok_blok_kwitansi,
    "meterai": blok_meterai,
    "catatan_kirim": blok_catatan_kirim,
    "catatan": blok_catatan,
    "penutup": blok_penutup,
    "kontak": blok_kontak,
    "tanda_tangan": blok_tanda_tangan,
    "persetujuan": blok_persetujuan,
    "ttd3": blok_ttd3,
    "ttd_bast": blok_ttd_bast,
}


# ─── Perakit ──────────────────────────────────────────────────────────────────

def hal_dokumen(jenis, d):
    """Teks "Hal" otomatis dari jenis + perihal."""
    spek = JENIS[jenis]
    perihal = str(d.get("perihal") or "").strip()
    if spek.get("layanan"):
        return f"{awalan_hal(jenis, d)} {perihal}".strip()
    return spek["hal"].format(perihal=perihal).strip()


def nama_berkas(jenis, nomor, d):
    """
    Nama file tanpa ekstensi, mis. 'SPH 007 - PT. Lion Wings'.

    Letak nomor urut berbeda antar pola: surat memakai "001/SPH-NXTG/X/2026"
    (urut di depan), sedangkan invoice dkk memakai "INV/2026/0001" (kode di
    depan, urut di belakang). Tanpa membedakannya, nama file invoice jadi
    "INV INV - ...". Akhiran revisi dipertahankan supaya revisi tidak menimpa
    berkas aslinya.
    """
    kode = JENIS[jenis]["kode"]
    teks, rev = str(nomor), ""
    if "-R" in teks:
        teks, _, r = teks.rpartition("-R")
        rev = f" R{r}"
    bagian = [b for b in teks.split("/") if b]
    if not bagian:
        urut = teks
    elif bagian[0].upper() == kode.upper():
        urut = bagian[-1]
    else:
        urut = bagian[0]
    return inti._nama_file(f"{kode} {urut}{rev} - "
                           f"{d.get('pelanggan_nama') or 'Dokumen'}", 80)


def buat(jenis, d, nomor, tujuan_docx, atur=None, menu="umum"):
    """
    Rakit satu dokumen ke `tujuan_docx`. Return dict info + hasil hitung.

    `tujuan_docx` adalah parameter, bukan dihitung di dalam, supaya skrip uji
    bisa menulis ke scratchpad tanpa menyentuh output/dokumen produksi.
    `menu` memilih kop: NXTG dan Dokumen & Surat adalah dua PT berbeda.
    """
    import docx

    if jenis not in MENU[menu]["jenis"]:
        raise ValueError(f"Jenis {jenis!r} bukan bagian menu {MENU[menu]['label']}")
    template = template_menu(menu)
    if not template.exists():
        raise ValueError(f"Template kop tidak ditemukan: {template.name}")
    atur = dict(atur or {})
    kurang = cek_siap(atur, jenis)
    if kurang:
        raise ValueError("Lengkapi dulu Pengaturan Dokumen: " + ", ".join(kurang))

    d = validasi(jenis, d, menu)
    spek = JENIS[jenis]
    ttd = None
    if d.get("ttd_digital"):
        ttd = ttd_path(menu)
        if not ttd.is_file():
            raise ValueError("Tanda tangan digital belum dibuat. Gambar dulu di "
                             "Pengaturan Dokumen → Tanda tangan digital, atau hapus "
                             "centang 'Bubuhkan tanda tangan digital'.")
    k = {"jenis": jenis, "spek": spek, "atur": atur, "nomor": nomor, "menu": menu,
         "hal": hal_dokumen(jenis, d), "total": hitung(d), "ttd": ttd}

    doc = docx.Document(str(template))
    inti.kosongkan_badan(doc)
    if menu == "nxtg":
        from scrapers import dokumen_nxtg       # di sini: modul itu mengimpor modul ini
        dokumen_nxtg.rakit(doc, d, k)
    else:
        inti.pasang_footer(doc, atur.get("catatan_footer") or atur.get("nama_usaha") or "")
        for nama in spek["blok"]:
            BLOK[nama](doc, d, k)
    inti.tutup_badan(doc)

    tujuan_docx = _siapkan(tujuan_docx)
    doc.save(str(tujuan_docx))
    return {"jenis": jenis, "nomor": nomor, "hal": k["hal"], "docx": tujuan_docx,
            "total": k["total"], "data": d, "peringatan": peringatan(jenis, d)}


def _siapkan(jalur):
    jalur = Path(jalur)
    jalur.parent.mkdir(parents=True, exist_ok=True)
    return jalur


def folder_hari(tgl=None, menu="umum"):
    return inti.folder_hari(folder_menu(menu), tgl or date.today())


def daftar_jenis(menu="umum"):
    """Jenis dokumen satu menu untuk dropdown di UI."""
    label = MENU[menu].get("label_jenis", {})
    return [{"kunci": k, "label": label.get(k, JENIS[k]["label"]), "tabel": JENIS[k]["tabel"],
             "layanan": bool(JENIS[k].get("layanan")),
             "penawaran": JENIS[k]["judul"] is None,
             "wajib": list(kolom_wajib(k, menu)),
             "label_wajib": {w: LABEL_KOLOM.get(w, w) for w in kolom_wajib(k, menu)}}
            for k in MENU[menu]["jenis"]]

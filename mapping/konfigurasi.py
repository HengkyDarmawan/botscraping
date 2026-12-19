"""
mapping/konfigurasi.py — nilai bawaan menu Mapping Harga.

Semua nilai di sini bisa ditimpa lewat tab Pengaturan (tabel `pengaturan`
data/mapping.db). Alias TOKO tidak ditulis di sini: sumbernya sheet MASTER TOKO
(tabel `master_toko`), supaya daftar toko tidak pernah tertanam di kode.
"""

# Nama di sheet JADWAL MAPPING tidak selalu sama dengan nama sheet.
ALIAS_JADWAL = {
    "SYNOLOGY": "SYNO",
    "SANDISK": "SANDISK LEXAR",
    "LEXAR": "SANDISK LEXAR",
}

# Disimpan sebagai teks di tabel pengaturan (db.kv_simpan menyimpan TEXT).
PENGATURAN_BAWAAN = {
    # satu baris "ALIAS = NAMA SHEET"
    "alias_jadwal": "\n".join(f"{k} = {v}" for k, v in ALIAS_JADWAL.items()),
    # Penjaga harga (spesifikasi <alur> langkah 7) — dipakai mulai Fase 2.
    "penjaga_rasio_min": "0.80",
    "penjaga_rasio_maks": "1.35",
    "penjaga_ubah_maks": "0.15",
    "penjaga_modal_min": "0.70",
    # Anggaran AI (Rp). Harian dihitung zona Asia/Jakarta oleh APLIKASI, karena
    # Helipod hanya punya batas bulanan per kunci. 0 = tanpa batas bulanan/proses.
    "anggaran_ai_harian": "25000",
    "anggaran_ai_bulanan": "0",
    "anggaran_ai_proses": "0",
    # Tarif token model AI. Helipod TIDAK mengirim biaya per panggilan dan
    # daftar modelnya tidak memuat harga, jadi tarif diisi user dari dashboard
    # Helipod. Kosong = AI tidak dipanggil (anggaran tidak bisa dijaga).
    "tarif_mata_uang": "IDR",          # IDR | USD
    "tarif_kurs_usd": "",              # Rp per 1 USD, wajib bila USD
    "tarif_masuk_per_juta": "",        # per 1 juta token input
    "tarif_keluar_per_juta": "",       # per 1 juta token output (termasuk reasoning)
    "tarif_cache_per_juta": "",        # per 1 juta token input dari cache (kosong = tarif masuk)
    # Panggilan AI bersamaan (spesifikasi: maksimal 10).
    "ai_bersamaan": "4",
    # Jam sibuk DeepSeek (Senin–Jumat 08–11 & 13–17 WIB): keputusan AI ditunda.
    "hindari_jam_sibuk": "1",
    # Kandidat hasil pencarian toko dipakai ulang selama ini (jam).
    "umur_cache_jam": "24",
    # Secara bawaan aplikasi TIDAK menulis ke Google Sheets tim (Fase 5).
    "tulis_balik_sheets": "0",
}

# Pengaturan yang boleh diubah lewat tab Pengaturan (selain alias_jadwal).
PENGATURAN_ANGKA = {
    "penjaga_rasio_min": (0.1, 1.0), "penjaga_rasio_maks": (1.0, 5.0),
    "penjaga_ubah_maks": (0.01, 1.0), "penjaga_modal_min": (0.1, 1.0),
    "anggaran_ai_harian": (0, 10_000_000), "anggaran_ai_bulanan": (0, 100_000_000),
    "anggaran_ai_proses": (0, 10_000_000), "tarif_kurs_usd": (1, 1_000_000),
    "tarif_masuk_per_juta": (0, 100_000_000), "tarif_keluar_per_juta": (0, 100_000_000),
    "tarif_cache_per_juta": (0, 100_000_000), "ai_bersamaan": (1, 10),
    "umur_cache_jam": (0, 168),
}
PENGATURAN_BOLEH_KOSONG = ("alias_jadwal", "tarif_kurs_usd", "tarif_masuk_per_juta",
                           "tarif_keluar_per_juta", "tarif_cache_per_juta")

# Jam sibuk DeepSeek, WIB: (hari 0=Senin..4=Jumat, jam mulai, jam selesai).
JAM_SIBUK = [(range(0, 5), 8, 11), (range(0, 5), 13, 17)]

# Kode pertanyaan KONFIRMASI yang jawabannya mengubah cara mencocokkan:
# Q4 = listing bernama lama (WD Blue SN5100 dst.) boleh disamakan dengan nama
# baru Sandisk Optimus? Jawaban "ya/sama/boleh" → nama_lama_disamakan di Prompt B.
KONFIRMASI_NAMA_LAMA = "Q4"

# Status hasil per produk × toko (spesifikasi <status_hasil>).
STATUS = ("SAH", "TIDAK_DITEMUKAN", "STOK_HABIS", "REVIEW", "DIBLOKIR", "GAGAL")

HARI = ["SENIN", "SELASA", "RABU", "KAMIS", "JUMAT", "SABTU", "MINGGU"]

# Angka acuan parser dari spesifikasi (Bagian 1, <struktur_excel>). Hanya
# untuk ditampilkan berdampingan dengan hasil baca — bukan untuk mengubah hasil.
ACUAN = {
    "baris_per_sisi": {
        "WD": {"tokopedia": 62, "shopee": 62},
        "SYNO": {"tokopedia": 25, "shopee": 25},
        "MONITOR SAMSUNG": {"tokopedia": 73, "shopee": 73},
        "SANDISK LEXAR": {"tokopedia": 62, "shopee": 61},
        "MONITOR ASUS": {"tokopedia": 79, "shopee": 79},
        "MONITOR LENOVO": {"tokopedia": 39, "shopee": 39},
        "MONITOR MSI": {"tokopedia": 65, "shopee": 65},
        "SSD MSI": {"tokopedia": 31, "shopee": 31},
        "MONITOR GBT & VIEWSONIC": {"tokopedia": 23, "shopee": 23},
    },
    "tidak_lengkap": {"SANDISK LEXAR": {"shopee": 1}},
    "total_baris": 917,
    "total_slot": 2559,
    "slot_angka": 1206,
    "slot_tidak_usah_cek": 24,
    "perbandingan_blok": [8, 8, 64],
}


def urai_alias(teks):
    """'A = B' per baris → {A: B} (kunci huruf kapital, spasi dirapikan)."""
    hasil = {}
    for baris in str(teks or "").splitlines():
        if "=" not in baris:
            continue
        kiri, kanan = baris.split("=", 1)
        kiri, kanan = " ".join(kiri.split()).upper(), " ".join(kanan.split())
        if kiri and kanan:
            hasil[kiri] = kanan
    return hasil

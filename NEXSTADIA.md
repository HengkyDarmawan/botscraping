# Menu NEXSTADIA: Lead Venue Olahraga

Grup menu sidebar **NEXSTADIA**:

| Halaman | URL | Isi |
|---|---|---|
| Scraper Venue | `/nexstadia` | Paket sweep siap pakai, atau pilih jenis venue × wilayah sendiri (104 kata kunci, 13 sektor) |
| Antrean Siap BD | `/nexstadia/leads?tab=siap` | Hanya lead yang lolos AI, disetujui manusia, lolos saringan kualitas & belum dihubungi |
| Semua Leads Venue | `/nexstadia/leads` | CRM lengkap: filter cabor, cara booking, pesaing, paket, kota, BD. Template WA/email, export |
| Analitik & Kinerja BD | `/nexstadia/analitik` | Kinerja per BD, peluang per kota, peta kota × segmen, pesaing, corong, cakupan pencarian |
| Panduan BD | `/nexstadia/panduan` | SOP harian, sudut pitch, jawaban keberatan, aturan aman, paket |

## Alur: bot → AI → manusia → dihubungi

1. Scraper mengumpulkan venue.
2. Validasi AI menilai valid / ragu / tidak valid.
3. Yang valid masuk tab **Perlu Review**. User atau BD menekan **Setujui** atau **Tolak** (nama & tanggal tercatat di
   `direview_oleh`, `tanggal_review`). Lead yang belum lolos AI tidak bisa disetujui. Bila validasi AI dimatikan,
   tab ini berisi semua lead yang belum direview. Lead manual dianggap sudah disetujui.
4. Sebelum disetujui, tombol pesan tidak aktif dan status "terkirim" ditolak server (`nexstadia.alasan_tahan_kontak`).

**LinkedIn**: tombol di baris lead membuka tautan pencarian PIC di tab baru, menyimpan `nama_pic` & `linkedin_pic`, dan
menyiapkan draf undangan. Aplikasi tidak mengambil data LinkedIn dan tidak mengirim apa pun.
**WhatsApp**: hanya setelah ada izin. Kolom `izin_wa` mencatat tanggal & pencatatnya; tanpa izin muncul peringatan.
**Pemeriksa pesan** (`nexstadia.periksa_pesan`): panjang, bagian kosong, frasa promosi generik, dan klaim tanpa bukti.

## Lead "Siap BD" (aman & potensial)

Saringan berjalan otomatis setelah setiap run (dan lewat tombol **Cek kualitas**). Lead masuk antrean BD bila:
lolos AI · disetujui user/BD · pemilik venue · ada WA seluler, email ber-domain hidup (cek MX), atau LinkedIn PIC · buka · bukan fasilitas umum / nama generik ·
listing terbukti aktif (ulasan / IG / website) · **satu nomor WA = satu lead** (cabang dengan nomor sama ditahan) ·
skor ≥ ambang di Pengaturan (bawaan 50) · belum di Nexstadia · bukan Tidak Tertarik / Jangan Hubungi.
Alasan lead ditahan tampil merah di daftar.

## Tim BD

* Pengaturan → **Tim BD**: `Nama | 08xx | email` per baris. Pesan untuk lead milik BD otomatis memakai identitas BD itu.
* Bar **Saya BD** di halaman Leads: lead saya, follow-up saya, klaim terpilih, lepas, **bagi rata ke tim**
  (lead siap yang belum punya BD dibagi per kota ke BD dengan beban paling ringan).
* Pengaman: lead tanpa BD otomatis jadi milik BD yang pertama menandai pesan terkirim; mengubah lead milik BD
  lain butuh konfirmasi; klaim tidak memindahkan lead milik BD lain.

Datanya ada di `data/nexstadia.db` (terpisah dari leads.db & komponen.db, ikut backup harian).

## Penilaian setiap lead (`scrapers/nexstadia.py`)

Skor 0-100 = **Fit** (maks 30) + **Rasa sakit booking** (maks 25) + **Kontak** (maks 25) + **Skala** (maks 20).
Tier: Tinggi ≥ 70, Sedang ≥ 50, Rendah < 50. Bisnis tutup = 0. Venue yang sudah di Nexstadia maksimal 20.

* **Segmen**: Padel, Mini Soccer & Sepak Bola, Futsal, Badminton, Biliar, Tenis & Pickleball,
  Basket & Voli, Sport Center Multi-Cabor (≥ 2 kelompok cabor), lalu non-venue: Penyelenggara
  Turnamen, Komunitas & Klub, Calon Sponsor, Mitra Kanal (Kontraktor Lapangan).
* **Cara booking sekarang** (sinyal terkuat):
  Manual (WA/telepon) 25 · Link-in-bio / Form 22 · Website tanpa booking 19 ·
  Pakai platform pesaing 15 · Belum diketahui 12 · Website + booking sendiri 6.
* **Pesaing terdeteksi** dari URL di Google Maps + semua link/iframe/script di website venue:
  AYO Indonesia, GoSport, Gelora, Courtside, Match Up, Book and Go, Rezerv, Playtomic, Reclub, majoo.
  Payment gateway (Midtrans, Xendit, ...) = venue punya booking sendiri.
* **Paket disarankan** (sesuai nexstadia.com/pricing): 1-2 cabang → Promo Nexstadia; ≥ 3 cabang → Paket Custom.
* **Sinyal venue** dari nama, kategori, jam buka, dan website: F&B, Turnamen, Member, Coaching,
  Mabar, 24 jam, plus perkiraan jumlah lapangan/meja.

Daftar pesaing, pola cabor, bobot skor, dan template pesan bawaan ada di `scrapers/nexstadia.py`.
Setelah mengubah aturan, tekan **Hitung ulang skor** di Leads Venue (tanpa scraping ulang).

## Disaring saat scraping

* Fasilitas umum dari namanya (lapangan desa/RT/RW, alun-alun, SD/SMP/SMA negeri).
* Kategori di Pengaturan (sekolah, masjid, hotel, restoran, ...), kecuali namanya jelas venue
  ("Hotel X Padel Court" tetap diambil).
* Mode kontak bawaan: WhatsApp ATAU email. Email ganda antar-cabang dilewati.

## File yang ditambah / diubah

Baru: `scrapers/nexstadia.py`, `db_nexstadia.py`, `nexstadia_routes.py`,
`data/keywords_nexstadia.json`, `templates/nexstadia*.html`, `NEXSTADIA.md`.

Diubah (kecil, tidak mengubah perilaku menu lain):
`db.py` (ruang nexstadia + kolom), `scrapers/gmaps.py` (profil nexstadia, `run_scrape_nexstadia`,
aturan pengecualian per ruang), `scrapers/enrich.py` (kunci sementara `_web_teks` & `_web_hosts`,
tidak pernah disimpan; platform booking sebagai "bukan website sendiri"), `ekspor.py`, `app.py`,
`templates/base.html`, `templates/dashboard.html`, `static/css/style.css`, `backup.py` (komentar).

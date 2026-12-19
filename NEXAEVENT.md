# Menu NEXA EVENT: Vendor Acara (Google Maps + Threads)

Grup menu sidebar **NEXA EVENT** untuk mencari calon vendor rekanan: MUA, dekorasi, venue/gedung,
WO/EO, catering, foto & video, sound & lighting, busana pengantin, florist, rental tenda, MC & hiburan,
undangan & souvenir, kue.

| Halaman | URL | Isi |
|---|---|---|
| Scraper Vendor | `/nexaevent` | Tab **Google Maps** (88 kata kunci, 8 paket sweep, bintang minimal) dan tab **Threads** |
| Review Vendor | `/nexaevent/leads?tab=review` | Antrean vendor yang belum direview |
| Siap Dihubungi | `/nexaevent/leads?tab=disetujui` | Vendor disetujui & belum dihubungi |
| Semua Vendor | `/nexaevent/leads` | Semua data, filter bintang / ulasan / followers / sumber / duplikat |

Data: `data/nexaevent.db` (terpisah, ikut backup harian).

## Alur kerja

1. Scrape dari Google Maps dan/atau Threads.
2. **Review**: lihat bintang & jumlah ulasan (Maps) atau followers & bio (Threads), buka link Maps/Threads/IG.
   Tekan ✓ Setujui atau ✗ Tolak (bisa massal), tambahkan catatan review. Nama reviewer tercatat.
3. Hanya vendor **Disetujui** yang bisa dihubungi: tombol WA/DM/email dan status kontak dikunci di
   server untuk vendor yang belum disetujui.
4. Template pesan kerja sama (WA, DM Threads/IG, email, FU H+3/H+7) terisi otomatis per vendor;
   edit di **Pengaturan pesan**. Status "WA/Email/DM Terkirim" menjadwalkan follow-up otomatis.

## Google Maps

Bintang minimal & ulasan minimal bisa diatur di form (bawaan: semua, bintang tetap ditampilkan).
Vendor dengan bintang di bawah 4 (≥10 ulasan) skornya dibatasi dan diberi catatan "cek ulasan dulu".

## Filter ketat venue (bawaan aktif)

Tidak setiap kafe/resto bisa jadi venue acara. Untuk kategori **Venue & Gedung**:

* **Jaringan kafe/gerai cepat saji** (Tomoro, Kopi Kenangan, Janji Jiwa, Fore, Point Coffee, Starbucks,
  KFC, McD, Mixue, dll.) dan **kios minuman** tidak dibuka sama sekali saat scraping. Daftar bisa diedit
  di Pengaturan pesan.
* Kafe/resto/hotel/outdoor dinilai dari bukti di nama, kategori, **panel Google Maps (keterangan &
  cuplikan ulasan)**, website, dan bio Threads:
  * bukti kuat: ruang privat/VIP, function/meeting room, ballroom/hall/aula, paket acara, sewa tempat/buyout,
    wedding/lamaran, disebut "venue"
  * petunjuk: rooftop, garden/outdoor, tempat luas/bertingkat, dipakai untuk acara, live music, parkir luas,
    cocok untuk grup
  * kapasitas tertulis ("kapasitas 80 pax", "muat 15 orang")
* Hasil: **Layak** (gedung/ballroom, atau bukti kuat/kapasitas cukup) · **Perlu dicek** (ada petunjuk,
  atau hotel tanpa bukti) · **Tidak layak** (jaringan, kapasitas < minimal, atau tanpa bukti).
* Venue **Tidak layak** disembunyikan dari antrean review (tautan "Lihat & periksa" di halaman Review).
  Reviewer bisa menetapkan kelayakan manual per venue; penetapan manual tidak ditimpa scraping ulang.
* Kapasitas minimal bawaan 30 orang (form scraper / Pengaturan). Mengubah aturan menilai ulang semua venue.

## Threads

* **Login sekali**: tombol "Login Threads" membuka jendela browser di komputer ini; masuk lewat akun
  Instagram. Sesi tersimpan di `data/threads_profile/` (sudah di `.gitignore`). Pakai akun khusus kerja.
* Pencarian: kata kunci × kota → akun dari hasil pencarian → profil dibuka satu per satu (nama, bio,
  followers, centang biru, link di bio). Link-in-bio/website dibuka untuk mencari WA & email.
* Disimpan hanya bila nama/bio jelas vendor acara, followers ≥ batas, dan (bawaan) ada WA/email.
* Pelan: 4-9 detik per profil, istirahat tiap 25 profil, maks. 300 profil per run.
* Threads bisa mengubah tampilannya kapan saja; parser membaca JSON halaman + meta tag sebagai cadangan.
  Bila hasil tiba-tiba nol, cek log run.

## Rencana Kunjungan (rute 1 hari)

Alur utama mengikuti kerja harian di **Siap Dihubungi**:

1. **Siap Dihubungi** (vendor disetujui, belum dihubungi) → kirim WA/DM. Vendor otomatis pindah ke tab
   **Sudah dihubungi · atur meeting** (menu sidebar *Sudah Dihubungi → Meeting*), jadi tidak hilang.
2. Vendor setuju bertemu → tombol **Set meeting** di baris vendor → isi tanggal, jam, petugas, catatan.
   - Vendor otomatis masuk **Rencana Kunjungan** tanggal itu (dibuat bila belum ada; dipisah per petugas).
   - Status CRM jadi *Meeting / Presentasi*, follow-up = tanggal meeting. Badge tanggal & jam tampil di baris.
   - Ganti tanggal/jam = reschedule (jadwal lama dipindah, tidak dobel). Ada tombol *Batalkan meeting*.
   - Memilih status *Meeting / Presentasi* di dropdown juga langsung membuka form ini.
3. Tab **Meeting terjadwal** = semua vendor yang punya jadwal kunjungan mendatang.
4. Buka rencana hari itu → **Susun rute optimal**: jam meeting dikunci (tidak telat sedikit pun bila
   memungkinkan), vendor lain diselipkan di sela, urutan A→B→C dan jam tiba dihitung.
5. Menambah vendor lain ke hari itu:
   - **dari data yang ada**: panel library (hanya vendor disetujui, urut dari yang terdekat; filter kota,
     kategori, dan status kontak: sudah dihubungi / sudah membalas / belum);
   - **manual**: *Tambah manual* untuk vendor yang belum ada di data (kenalan, rekomendasi). Tersimpan
     sebagai vendor manual yang langsung disetujui; bila nomor WA / nama sama dengan vendor yang ada,
     data lama yang dipakai.
6. Hari-H: **Buka rute di Google Maps**, WA **OTW**, lalu status *Selesai dikunjungi* → pilih hasil
   (Deal / Lanjut negosiasi / Perlu follow-up / Tidak tertarik / Hanya perkenalan). Hasil dicatat di
   catatan vendor dan status CRM ikut berubah. Export Excel untuk tim lapangan.

Pengaturan sekali saja di halaman Rencana Kunjungan: link Google Maps kantor (titik berangkat), jam
mulai/batas, durasi kunjungan, template WA (minta janji, pengingat H-1, OTW).

Cara hitung: jarak jalan dari OSRM (gratis) × faktor macet; bila OSRM tidak bisa dihubungi dipakai
perkiraan garis lurus × 1,4 pada kecepatan kota. Tanpa janji: nearest-neighbour + 2-opt. Dengan
janji: janji jadi kerangka, vendor lain disisipkan agar selesai paling awal tanpa membuat janji
telat. Peringatan muncul bila ada vendor tanpa lokasi, janji mustahil terkejar, menunggu ≥ 45 menit,
atau melewati batas jam. "Hitung jam (urutan tetap)" mempertahankan urutan yang diatur manual (▲▼).

## Duplikat lintas sumber

Setelah setiap run, vendor dengan nomor WA / Instagram / email yang sama ditandai "Duplikat dari ..."
(yang utama: sudah direview → skor tertinggi → hasil Maps). Filter "Sembunyikan duplikat" di halaman Review.

## File

Baru: `scrapers/nexaevent.py`, `scrapers/threads.py`, `db_nexaevent.py`, `nexaevent_routes.py`,
`data/keywords_nexaevent.json`, `templates/nexaevent.html`, `templates/nexaevent_leads.html`.
Diubah: `db.py`, `scrapers/gmaps.py`, `ekspor.py`, `app.py`, `backup.py`, `templates/base.html`,
`templates/_tab_leads.html`, `templates/dashboard.html`, `static/css/style.css`,
`static/js/email-popup.js` (tab DM), `.gitignore`.
Rencana kunjungan: baru `scrapers/rute.py`, `db_kunjungan.py`, `templates/nexaevent_kunjungan.html`,
`templates/nexaevent_kunjungan_detail.html`; tabel `kunjungan_rencana` & `kunjungan_stop` di `data/nexaevent.db`.

 Ready to code?

 Here is Claude's plan:
╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌
 Scrape "semua", pilih semua toko, grup toko + saran kata kunci, multi kata kunci tanpa dobel

 Context

 Permintaan user untuk menu Price Comparison (mode Toko / Keyword + Toko):
 1. Bisa scrape semua produk yang cocok, lintas pagination, tanpa harus mengisi 20/200.
 2. Ada centang pilih semua toko, karena jumlah toko akan terus bertambah (sekarang 11).
 3. Grup toko, misalnya "VGA" berisi toko-toko tertentu, lengkap dengan daftar kata kunci
    dan saran kata kunci. Jalankan grup = semua kata kunci di semua toko grup, satu run, satu file.
 4. Dengan beberapa kata kunci (mis. rtx, 5090), produk yang sudah didapat dari kata
    kunci sebelumnya tidak diproses lagi.

 Kondisi kode sekarang:
 - API toko Tokopedia sudah bisa pindah halaman (mp_api.tokopedia_produk_toko, 40
   produk/halaman, berhenti sendiri saat habis). Yang membatasi adalah:
   - max_results dari form (bawaan 20, max 100)
   - jalur kata kunci memotong di min(max(maks*3, 40), 120) (mp_api.py:788)
   - halaman DOM maksimal 10 (_panen_halaman)
   - etalase hanya membaca halaman 1, padahal shop_etalase_halaman sudah ada di mp_endpoints.py:67
   - rem mp_session.Pacer(maks_req=120) untuk satu run, berapa pun jumlah tokonya
 - Data tidak menumpuk: satu produk = satu baris, riwayat 1 titik/hari kecuali harga berubah.
   Yang belum ada: dedup antar kata kunci dalam satu run. Produk RTX 5090 yang
   ditemukan oleh "rtx" lalu "5090" dibaca varian dan disimpan dua kali.

 1. Mode "Semua produk"

 - UI (templates/pricing.html:200, static/js/pricing.js:241): centang "Semua
   produk yang cocok (lintas halaman)" di samping "Max Produk". Bila dicentang, input angka
   dinonaktifkan dan dikirim max_results: 0. Ada catatan bahwa mode ini bisa makan
   puluhan menit untuk banyak toko.
 - pricing._async_main: max_results == 0 → maks = MAKS_SEMUA (2000 per toko per
   kata kunci, sebagai jaring pengaman) dan semua=True diteruskan ke _scrape_store →
   mp_api.panen_toko(semua=).
 - mp_api.panen_toko dengan semua:
   - Lapis API: maks tidak dipotong 120, dan semua istilah dari istilah_cari dijalankan
     (tidak berhenti saat target tercapai). Hasil tetap di-dedup lewat terlihat lalu
     disaring saring_keyword.
   - Lapis DOM _panen_halaman: maks_halaman 10 → 40.
   - Lapis etalase mp_cari.cari_di_toko(semua=): lanjut ke shop_etalase_halaman halaman
     2, 3, … selama satu halaman masih berisi ≥80 kartu.
 - Pacer: anggaran request = 120 + 60 × jumlah toko × jumlah kata kunci bila semua.
   Jeda antar-request dan rem saat gagal beruntun tetap sama (anti-blokir).
 - Mode Toko tanpa kata kunci + Semua = seluruh katalog toko lewat API (produk_toko dengan maks besar).
 - Batas baca varian (mp_varian.MAKS_PRODUK = 15 per toko) tidak diubah: satu
   varian = satu halaman produk. Ini disebutkan di UI.

 2. Pilih semua toko

 pricing.js loadStores(): baris kepala di atas daftar berisi centang "Pilih semua
 (n toko)", tautan per platform ("semua Tokopedia"), dan penghitung "x dari n dipilih".
 Hanya front-end.

 3. Grup toko + saran kata kunci

 - Tabel mp_grup di SCHEMA_MP (db.py): id, nama, store_ids (JSON), kata_kunci (JSON), created_at, updated_at. Fungsi DB: mp_grup_list, mp_grup_simpan
   (insert/update), mp_grup_hapus. delete_store ikut menghapus id toko dari setiap grup.
 - Route (app.py, pola /pricing/stores): GET /pricing/grup, POST /pricing/grup
   (simpan), POST /pricing/grup/hapus, POST /pricing/grup/saran {nama, store_ids, kata_kunci}.
 - UI di atas daftar toko (mode Toko / Keyword + Toko):
   - dropdown Grup. Memilih grup langsung mencentang tokonya dan mengisi kata kuncinya.
   - tombol Simpan sebagai grup (toko tercentang + kata kunci sekarang, minta nama),
     Perbarui, dan Hapus.
   - tombol Saran kata kunci → chip yang bisa diklik untuk ditambahkan ke kolom kata kunci.
 - Saran kata kunci (pricing.saran_kata_kunci(nama, store_ids, kata_kunci)), dari data tersimpan:
   a. Judul produk toko-toko grup yang cocok dengan nama grup atau kata kunci yang sudah ada
      (mp_api.saring_keyword + mp_lexicon.bangun_dari_db).
   b. Dari judul itu dihitung kata seri, yaitu token yang diikuti kode model (rtx, rx,
      gtx, arc, i5, ryzen), dan keluarga model teratas (5090, 5060). Pakai
      mp_lexicon.normalisasi/kelas/keluarga. Ranking berdasarkan jumlah toko lalu jumlah produk.
      Ditampilkan sebagai "rtx · 287 produk · 3 toko".
   c. Bila belum ada data (toko baru), saran diambil dari nama etalase toko-toko itu yang
      cocok dengan nama grup (mp_cari.pilih_etalase), misalnya "VGA NVIDIA GEFORCE" →
      nvidia, geforce.

 4. Beberapa kata kunci dalam satu run, tanpa proses ulang

 - UI: kolom kata kunci menerima banyak kata kunci dipisah koma (rtx, 5090, rx).
   Placeholder dan petunjuknya diperbarui.
 - _async_main: keyword dipecah jadi daftar. Loop per toko → per kata kunci,
   dengan satu himpunan sudah = {(store_id, url_kunci)} per run.
   - _scrape_store(..., sudah=): baris yang sudah ada di sudah dibuang sebelum baca
     varian dan sebelum simpan. Log: "↳ 12 produk sudah didapat dari kata kunci 'rtx' — dilewati".
   - Setiap baris diberi field kata_kunci (kata kunci pertama yang menemukannya), dan
     kolom ekspor baru "Kata Kunci" (KOLOM_EKSPOR, grup Produk).
   - mp_runs.kueri dan meta.keyword diisi "rtx, 5090".
 - Varian di hari yang sama: mp_varian.perluas_varian memakai baris varian dari DB bila
   listing induknya sudah dibaca variannya hari ini (db.mp_varian_hari_ini(parent_key)),
   tanpa membuka halaman produk lagi.

 File

 - scrapers/pricing.py: _async_main, _scrape_store, KOLOM_EKSPOR, delete_store, saran_kata_kunci, route helper grup
 - scrapers/mp_api.py: panen_toko, _panen_halaman
 - scrapers/mp_cari.py: cari_di_toko (paginasi etalase)
 - scrapers/mp_varian.py: pakai ulang varian hari ini
 - db.py: tabel dan fungsi mp_grup_*, mp_varian_hari_ini
 - app.py: route grup
 - templates/pricing.html, static/js/pricing.js: centang Semua, pilih semua toko, panel grup, chip saran, multi kata kunci

 Verifikasi

 1. Unit: saran_kata_kunci('VGA', [expert, jayapc]) memuat rtx dan keluarga 5060/5070.
    saran_kata_kunci('processor', ...) memuat i5/i7/ryzen.
 2. Unit: dedup antar kata kunci. Panggil _scrape_store dua kali dengan sudah bersama
    memakai baris palsu; panggilan kedua melewati produk yang sama.
 3. Flask test client: CRUD /pricing/grup, lalu hapus toko → id hilang dari grup.
 4. Live (setelah restart Flask): grup "VGA" (jayapc + expert), kata kunci rtx, 5090,
    centang Semua. Target: log menampilkan halaman API 2, 3, …; jumlah produk "rtx" melebihi
    run sebelumnya (241); "5090" mencatat "sudah didapat — dilewati"; file punya kolom Kata Kunci.
 5. Pilih semua toko mencentang 11 toko, dan penghitung benar.
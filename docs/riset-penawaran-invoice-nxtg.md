# Riset: Penawaran & Invoice NXTG yang lengkap dan benar

Status: **disetujui 2026-12-22** ("oke semua"). Ttd digital dipasang di PDF **dan** DOCX.
Status pajak belum dipilih → invoice memakai kalimat PPh 23 umum (opsi c).
Isi file ini menjadi teks bawaan di menu NXTG. Semua teks tetap bisa diedit di Pengaturan.

Catatan: ini riset praktik bisnis dan aturan yang terbuka untuk umum, **bukan nasihat hukum/pajak**.
Untuk kontrak bernilai besar atau sengketa, tetap konsultasikan ke konsultan.

---

## 0. Keputusan yang perlu Anda ambil

1. Skema pembayaran bawaan untuk pembuatan website: **DP 50% / pelunasan 50%** (usulan).
2. Domain, hosting, dan maintenance **selalu 100% di muka** (usulan), meskipun website memakai termin.
3. Angka-angka usulan di S&K (tandai bila mau diubah):
   - Revisi desain: **2 kali** revisi mayor + revisi minor selama pengerjaan.
   - Materi dari klien: paling lambat **14 hari** setelah DP.
   - Garansi perbaikan bug: **30 hari** setelah website online.
   - Tidak ada kabar dari klien selama **30 hari** = proyek dianggap selesai/ditunda.
   - Data hosting dihapus **30 hari** setelah layanan berakhir tanpa perpanjangan.
4. Status pajak NXTG (menentukan catatan di invoice). Yang mana?
   - (a) Punya NPWP badan, **tanpa** Surat Keterangan PP 55 → klien PT boleh memotong PPh 23 sebesar 2%.
   - (b) Punya **Suket PP 55** (PPh final UMKM 0,5%) → klien tidak memotong 2%, cukup 0,5%.
   - (c) Belum tahu → invoice memakai kalimat umum saja (usulan sementara).
5. Tanda tangan digital: hanya di PDF (usulan) atau di Word juga.

---

## 1. Isi wajib surat penawaran (SPH)

Tanda: ✓ sudah ada di app · ✗ belum ada / akan ditambah

- ✓ Kop perusahaan: nama PT, alamat, telepon, email
- ✓ Nomor surat unik + tanggal + kota
- ✓ Perihal (Hal). ✗ **Diringkas jadi 1 baris** (lihat bagian 8)
- ✓ Penerima: nama PT, alamat lengkap, u.p. PIC
- ✓ Kalimat pembuka yang menyebut layanan
- ✓ Rincian harga per item: deskripsi, qty, satuan/periode, harga, jumlah
- ✓ Subtotal, diskon, total, terbilang
- ✓ Masa berlaku penawaran
- ✗ **Jadwal pembayaran** (tahap, persen, nominal, kapan dibayar)
- ✓ Termasuk / Tidak termasuk. ✗ **Bawaan dipilih per layanan** (sekarang salah untuk pembuatan website)
- ✗ **S&K per layanan, dikelompokkan dengan subjudul**
- ✓ Rekening tujuan atas nama PT (bukan rekening pribadi)
- ✓ Kontak PIC NXTG
- ✓ Tanda tangan NXTG. ✗ **Opsi ttd digital**
- ✓ Kolom persetujuan klien (ttd + tanggal)

## 2. Isi wajib invoice

- ✓ Kata "INVOICE", nomor unik berurutan, tanggal terbit
- ✓ Status: Belum lunas / Lunas
- ✓ Penjual: nama PT, alamat, kontak (dari kop)
- ✓ Pembeli: nama PT, alamat, NPWP (bila ada)
- ✓ Jatuh tempo
- ✓ Rincian item, subtotal, total, terbilang
- ✗ **Referensi No. Penawaran (SPH) / PO** tercetak di kotak info
- ✗ **Tahap tagihan**: "Termin 1 dari 2 (DP 50%)" atau "Pelunasan"
- ✗ **Rekap bertahap**: nilai proyek → tagihan tahap ini → sudah dibayar → **total yang harus dibayar**
- ✓ Rekening tujuan atas nama PT + instruksi berita transfer
- ✗ **Konfirmasi pembayaran**: kirim bukti transfer ke WA/email, kwitansi diterbitkan setelah dana masuk
- ✗ **Catatan pajak** sesuai status NXTG (bagian 6)
- ✓ PPN: tidak dicetak, karena NXTG belum PKP
- ✓ Tanda tangan. ✗ **Opsi ttd digital**

Untuk invoice pelunasan: invoice merinci DP yang sudah dibayar (nomor invoice DP + tanggal bayar),
supaya klien dan pembukuan bisa mencocokkan.

---

## 3. Skema pembayaran

Pilihan di form (penawaran dan invoice):

| Kode | Tahap | Kapan dibayar |
|---|---|---|
| `penuh` | 100% | Sebelum pekerjaan dimulai / layanan diaktifkan |
| `50_50` (usulan bawaan website) | 50% DP · 50% pelunasan | DP saat penawaran disetujui. Pelunasan sebelum website dipindah ke domain utama (online) / serah terima |
| `30_40_30` | 30% · 40% · 30% | DP saat setuju · desain disetujui · sebelum online |
| `custom` | persen bebas, total 100% | pemicu diketik sendiri |

Aturan:
- Domain, hosting (shared/cloud/VPS), dan maintenance = **100% di muka** di tahap pertama.
  Alasan: biaya diteruskan ke registry/penyedia server, tidak bisa ditarik kembali, dan sifatnya berulang.
- Termin hanya berlaku untuk item pembuatan website. Contoh Abadi:
  Hosting Rp2.000.000 (100%) + Website Rp5.000.000 (50:50)
  → **Tahap 1 = Rp2.000.000 + Rp2.500.000 = Rp4.500.000**, **Tahap 2 = Rp2.500.000**.
- Website dipindah ke domain utama setelah pelunasan. Sebelumnya bisa dilihat di alamat uji/staging.

---

## 4. Pustaka S&K (dicetak otomatis sesuai layanan yang dicentang)

Kode di kurung siku hanya untuk penanda di program, tidak ikut dicetak.
`{...}` diisi otomatis dari isian form.

### A. Umum (selalu)
- [U1] Harga berlaku sampai {berlaku}. Setelah itu harga dapat berubah mengikuti harga penyedia layanan dan registry domain.
- [U2] Harga dalam Rupiah. NXTG belum berstatus PKP sehingga tidak memungut PPN. Pajak lain yang timbul menjadi tanggungan masing-masing pihak sesuai ketentuan yang berlaku.
- [U3] Pesanan diproses setelah kami menerima konfirmasi tertulis (PO, email persetujuan, atau penawaran ini yang telah ditandatangani) **dan** pembayaran tahap pertama.
- [U4] Pekerjaan atau layanan di luar rincian penawaran ini dihitung terpisah dan disepakati tertulis lebih dulu.

### B. Pembayaran (selalu, isinya mengikuti skema)
- [B1] Skema pembayaran: {jadwal}. Contoh 50:50: "DP 50% dibayar saat penawaran disetujui sebelum pekerjaan dimulai; pelunasan 50% dibayar sebelum website dipindahkan ke domain utama."
- [B2] Biaya domain, hosting, dan maintenance dibayar penuh di muka bersama tahap pertama.
- [B3] Pembayaran hanya ke rekening {bank} {rekening} a.n. {atas_nama}. Kami tidak menerima pembayaran ke rekening pribadi.
- [B4] Mohon kirimkan bukti transfer ke {wa}/{email}. Kwitansi kami terbitkan setelah dana kami terima.
- [B5] (hanya jika termin) Pembayaran yang sudah diterima tidak dapat dikembalikan bila pekerjaan dibatalkan oleh klien setelah dimulai, kecuali disepakati lain secara tertulis.

### C. Pembuatan Website (bila dicentang)
- [W1] Waktu pengerjaan {waktu_kerja} hari kerja, dihitung sejak DP **dan** materi lengkap kami terima.
- [W2] Materi (logo, teks, foto, data produk, akun media sosial) disediakan klien paling lambat 14 hari setelah DP. Keterlambatan materi menggeser jadwal penyelesaian.
- [W3] Revisi desain termasuk 2 kali revisi mayor pada tahap desain. Revisi minor (teks, warna, gambar) dapat diajukan selama pengerjaan. Perubahan konsep setelah desain disetujui dihitung sebagai pekerjaan tambahan.
- [W4] Klien menjamin materi yang diberikan tidak melanggar hak cipta, merek, atau hukum yang berlaku, dan bertanggung jawab atas isi website.
- [W5] Hak atas desain dan kode yang dibuat khusus untuk klien beralih kepada klien setelah pembayaran lunas. Komponen pihak ketiga (tema, plugin, font, foto stok) tetap mengikuti lisensi masing-masing.
- [W6] Garansi perbaikan bug selama 30 hari setelah website online, untuk fungsi yang tercantum di penawaran. Kerusakan akibat perubahan oleh pihak lain, plugin pihak ketiga, atau serangan siber di luar garansi.
- [W7] Bila klien tidak memberi tanggapan atau materi selama 30 hari, proyek dianggap ditunda dan tahap pembayaran yang sedang berjalan tetap terutang.
- [W8] Website yang menampung data pengunjung (formulir, pendaftaran): klien adalah pengendali data menurut UU No. 27/2022 (PDP) dan bertanggung jawab atas kebijakan privasi. Kami memproses data hanya sesuai instruksi klien.
- [W9] Kami dapat mencantumkan nama/tampilan website di portofolio kami, kecuali klien keberatan secara tertulis.

### D. Hosting — shared/cloud (bila dicentang)
- [H1] Layanan aktif setelah pembayaran diterima, berlaku per periode yang tercantum pada rincian.
- [H2] Spesifikasi dan batas pemakaian mengikuti paket. Pemakaian yang mengganggu server lain dapat dibatasi.
- [H3] Dilarang menyimpan konten yang melanggar hukum Indonesia (UU ITE), seperti perjudian, pornografi, malware, phishing, atau materi bajakan. Pelanggaran dapat menyebabkan layanan dihentikan tanpa pengembalian dana.
- [H4] Backup dilakukan sesuai paket. Klien tetap disarankan menyimpan cadangan data sendiri secara berkala.
- [H5] Kami mengirim pengingat sebelum masa layanan berakhir. Layanan yang belum diperpanjang sampai tanggal berakhir dapat ditangguhkan (suspend), dan datanya **dihapus 30 hari** kemudian.
- [H6] Biaya hosting yang sudah aktif tidak dapat dikembalikan.

### E. VPS / Cloud server (bila dicentang)
- [V1] Untuk VPS tanpa layanan kelola (unmanaged), klien bertanggung jawab atas keamanan, pembaruan sistem, dan aplikasi di dalam server. Akses root diberikan kepada klien.
- [V2] Target ketersediaan mengikuti penyedia data center. Gangguan di luar kendali kami (data center, jaringan, bencana) tidak dihitung sebagai pelanggaran layanan.

### F. Domain (bila dicentang)
- [D1] Domain didaftarkan **atas nama klien** sebagai pemilik (registrant). Kami bertindak sebagai pengelola teknis.
- [D2] (hanya .co.id / .id) Pendaftaran domain .co.id memerlukan NIB dan KTP penanggung jawab, sesuai kebijakan PANDI. Domain aktif setelah dokumen diverifikasi.
- [D3] Biaya domain langsung diteruskan ke registry dan tidak dapat dikembalikan.
- [D4] Harga perpanjangan domain mengikuti ketentuan registry dan dapat berubah.
- [D5] (hanya .id) Setelah masa berlaku habis, domain masih dapat diperpanjang dengan biaya normal selama 45 hari. Setelah itu masuk masa penebusan 30 hari dengan denda 400%, lalu 7 hari kemudian dapat didaftarkan pihak lain.
- [D6] Kode transfer (EPP/auth code) diberikan kepada klien atas permintaan, selama tidak ada tagihan yang tertunggak.

### G. Maintenance (bila dicentang)
- [M1] Cakupan maintenance: pembaruan sistem/plugin, backup berkala, pemantauan keamanan, dan perubahan konten kecil sampai {kuota} per bulan.
- [M2] Pembuatan fitur atau halaman baru, desain ulang, dan migrasi tidak termasuk maintenance.
- [M3] Permintaan dikirim via WhatsApp/email dan dikerjakan pada jam kerja (Senin–Jumat 09.00–17.00), maksimal 1x24 jam kerja untuk respons awal.
- [M4] Biaya maintenance dibayar di muka per periode. Kuota yang tidak terpakai tidak dapat diakumulasi ke bulan berikutnya.

### H. Khusus perpanjangan (otomatis bila transaksi = Perpanjangan)
- [P1] Mohon pembayaran kami terima paling lambat {berakhir} agar layanan tidak terhenti.
- [P2] Periode baru dimulai sehari setelah periode lama berakhir, bukan dari tanggal bayar.
- [P3] Harga promo hanya untuk periode pertama. Perpanjangan memakai harga normal.

---

## 5. Termasuk / Tidak termasuk bawaan per layanan

(memperbaiki bug: penawaran website sekarang mencetak "Pembuatan desain website" sebagai TIDAK termasuk)

- **Pembuatan Website**
  - Termasuk: desain responsif (HP & komputer) · halaman sesuai rincian · form kontak & tombol WhatsApp · SSL · optimasi dasar SEO on-page · pelatihan singkat pengelolaan konten
  - Tidak termasuk: penulisan konten/copywriting · foto/video profesional · plugin/tema berbayar di luar rincian · iklan berbayar (Google/Meta Ads)
- **Hosting**
  - Termasuk: aktivasi & konfigurasi · SSL gratis · email domain sesuai paket · backup sesuai paket · dukungan teknis WA/email
  - Tidak termasuk: pembuatan/perubahan desain website · migrasi dari penyedia lain (kecuali tertulis)
- **Domain**
  - Termasuk: pendaftaran/perpanjangan · pengaturan DNS
  - Tidak termasuk: biaya penebusan (redemption) bila terlambat
- **Maintenance**
  - Termasuk: lihat M1
  - Tidak termasuk: lihat M2

Aturan gabung: bila Website dicentang, butir "pembuatan/perubahan desain website" otomatis dihapus dari Tidak termasuk.

---

## 6. Pajak dan meterai

**PPN.** NXTG belum PKP, jadi **tidak memungut PPN** dan invoice tidak boleh mencantumkan PPN.
Sudah benar di app sekarang.

**PPh Pasal 23** (klien berbentuk PT/badan yang menjadi pemotong pajak):
- Jasa pembuatan dan/atau pengelolaan website tercantum sebagai objek PPh 23 dalam PMK 141/PMK.03/2015, dengan tarif **2%** dari bruto, atau 4% bila penerima tidak punya NPWP.
- Hosting: kemungkinan juga objek (jasa internet/penyimpanan data), tetapi sumber tidak tegas. Domain: tidak ditemukan ketentuan khusus.
- Akibatnya, klien PT bisa membayar 98% lalu memberi **bukti potong** (e-Bupot Unifikasi di Coretax). Ini bukan kurang bayar.
- Bila NXTG punya **Suket PP 55/2022** (PPh final UMKM 0,5%), klien cukup memotong 0,5% atau tidak memotong 2%, dengan menunjukkan suket.
- Usulan kalimat invoice (bawaan, sampai status pajak dipastikan):
  "Apabila Bapak/Ibu melakukan pemotongan PPh Pasal 23, mohon kirimkan bukti potongnya kepada kami."
- Bila pilihan (b) di bagian 0: "NXTG dikenai PPh final 0,5% berdasarkan PP 55/2022. Surat Keterangan kami lampirkan atas permintaan."

**Bea meterai** (UU 10/2020, Rp10.000 per dokumen):
- **Kwitansi** di atas Rp5.000.000 (dokumen yang menyebut penerimaan uang) → kena meterai. Pengingat ini sudah ada di app.
- **Invoice**: menurut analisis hukum, tagihan biasa tidak wajib meterai karena bukan bukti penerimaan uang. Jangan menulis "telah diterima" di invoice yang belum lunas.
- **Penawaran yang ditandatangani klien** berfungsi seperti perjanjian. Meterai **bukan syarat sah** perjanjian, tetapi dibutuhkan bila dokumen dipakai sebagai alat bukti di pengadilan. Usulan: tidak dicetak otomatis, cukup catatan di proyek bernilai besar.

---

## 7. Tanda tangan digital

- Tanda tangan yang digambar/ditempel (gambar ttd) termasuk **tanda tangan elektronik tidak tersertifikasi** (PP 71/2019 ps. 60). Tetap sah dan punya akibat hukum bila memenuhi syarat UU ITE ps. 11, tetapi kekuatan pembuktiannya lebih lemah daripada ttd tersertifikasi (PrivyID, dsb.).
- Cukup untuk penawaran, invoice, dan kwitansi sehari-hari.
- Untuk kontrak bernilai besar, usulan tetap ttd basah atau ttd tersertifikasi.
- Pengamanan: ttd hanya ditempel di PDF (Word yang bisa diedit tidak membawa gambar ttd). File ttd disimpan lokal di `data/`, tidak di git.

---

## 8. Perihal (Hal) satu baris

Rumus:
1. Awalan: "Penawaran" / "Penawaran Perpanjangan".
2. Layanan diringkas: Shared/Cloud/VPS → "Hosting". Domain tidak disebut bila nama domain ada (tersirat). Maintenance tidak disebut di Hal (sudah ada di pembuka).
3. Akhiran: nama domain.
4. Bila masih > 70 karakter (batas 1 baris kolom Hal ±80 karakter): layanan dipotong ke yang utama saja (Website > Hosting > Domain).

Contoh:
- Website + Shared + Domain + Maintenance + abaditransportasimandiri.com
  → **Penawaran Pembuatan Website & Hosting abaditransportasimandiri.com** (68 karakter, muat 1 baris di kolom Hal)
- Perpanjangan Cloud + Domain gemaap.co.id → **Penawaran Perpanjangan Hosting gemaap.co.id**
- Domain saja → **Penawaran Perpanjangan Domain gemaap.co.id**

Kolom Perihal tampil di form NXTG: terisi otomatis dari rumus, tetap bisa diketik manual.

---

## Sumber

- PMK 141/PMK.03/2015 (jenis jasa lain objek PPh 23): [JDIH Kemenkeu](https://jdih.kemenkeu.go.id/FullText/2015/141~PMK.03~2015Per.pdf) · [Berita Negara bn1086-2015](https://peraturan.go.id/files/bn1086-2015.pdf) · [Klikpajak: jasa lain PPh 23](https://klikpajak.id/blog/apa-saja-jasa-lain-yang-dipotong-pph-23-dalam-pmk-141-tahun-2015/) · [DJP: PPh Pasal 23](https://pajak.go.id/id/pph-pasal-23)
- Bukti potong unifikasi & tarif 4% tanpa NPWP: [Ortax](https://ortax.org/memahami-konsep-pemotongan-pph-pasal-23) · [Klikpajak](https://klikpajak.id/blog/berita-regulasi/pajak-pph-23-tarif-pajak-penghasilan-pasal-23)
- Suket PP 55/2022 di Coretax: [DJP leaflet](https://pajak.go.id/id/edukasi-pajak/sumber-belajar-pajak/leaflet-pengajuan-surat-keterangan-pp-55-tahun-2022-pada-coretax-umkm-v20261006) · [DDTC: WP UMKM ber-suket tidak dipotong PPh 23](https://news.ddtc.co.id/berita/nasional/1819350/sudah-punya-suket-pp-552022-wp-masih-kena-potong-pph-pasal-23)
- Bea meterai UU 10/2020: [DJP](https://pajak.go.id/id/bea-meterai) · [Hukumonline: fungsi meterai & dokumen wajib meterai](https://www.hukumonline.com/klinik/a/fungsi-meterai-dan-dokumen-dokumen-yang-wajib-bermeterai-lt51426f0a4f0ee) · [DDTC: dokumen tidak kena meterai](https://news.ddtc.co.id/berita/nasional/1823566/jangan-keliru-ini-10-jenis-dokumen-yang-tidak-dikenakan-bea-meterai)
- Tanda tangan elektronik: [PP 71/2019](https://peraturan.go.id/files/LN185-PP71.pdf) · [Hukumonline: tetap sah tanpa ttd basah](https://www.hukumonline.com/berita/a/tetap-sah-tanpa-tanda-tangan-basah-lt6405c2406c42e?page=all) · [Hukumonline: pentingnya TTE tersertifikasi](https://www.hukumonline.com/berita/a/cepat-belum-tentu-aman--pentingnya-tanda-tangan-elektronik-tersertifikasi-lt68f4e9ec7ba3f)
- Domain .co.id: [PANDI Kebijakan Pendaftaran Nama Domain v9.0](https://pandi.id/public/files/2024/10/kebijakan-pendaftaran-nama-domain-versi-9-0-bilingual-new-1729151599.pdf) · [Hostinger: syarat domain .id](https://www.hostinger.com/support/8650182-requirements-to-register-id-domains-at-hostinger/)
- UU PDP 27/2022 (pengendali vs prosesor): [BPK](https://peraturan.bpk.go.id/Details/229798/uu-no-27-) · [Hukumonline: pengendali vs prosesor](https://www.hukumonline.com/klinik/a/perbedaan-pengendali-dan-prosesor-data-pribadi-menurut-uu-pdp-lt636d1861766bc)
- Contoh S&K hosting: [Hostinger ID ketentuan layanan](https://www.hostinger.com/id/legal/perjanjian-layanan-hosting) · [Hostinger ID refund](https://www.hostinger.com/id/legal/kebijakan-pengembalian-uang) · [Biznet Gio legal](https://biznetgio.com/en/legal) · [Exabytes ketentuan layanan 2026](https://www.exabytes.co.id/download/legal/2026_0227-Exabytes_Terms_Ketentuan_Jasa_Layanan_[Updated_2026].pdf)
- Isi invoice & termin: [Jurnal.id: invoice termin proyek](https://www.jurnal.id/id/blog/invoice-termin-proyek/) · [Online-Pajak: cara membuat invoice yang benar](https://www.online-pajak.com/bisnis/cara-membuat-invoice-yang-benar/)
- Masa tenggang domain .id (PANDI ps. 10: 45 hari, redemption 30 hari denda 400%, pending delete 7 hari): dari riset sesi sebelumnya, dokumen kebijakan PANDI di atas.

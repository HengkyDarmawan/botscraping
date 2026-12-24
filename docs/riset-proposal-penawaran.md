# Riset proposal penawaran dan Proposal AI

Dibaca Desember 2026. Dasar isi menu **NXTG → Proposal AI**. Syarat, termin, pajak, meterai, dan
tanda tangan tidak diulang di sini; lihat `riset-penawaran-invoice-nxtg.md`.

## Seberapa kuat datanya

Dua sumber utama adalah data vendor aplikasi proposal. Datanya besar, tetapi hanya menunjukkan
hubungan, bukan sebab. Penggunanya juga kebanyakan agensi di luar Indonesia.

- Nusii, 9.022 proposal agensi: https://nusii.com/blog/how-to-win-proposals/
- Proposify, 742.137 proposal: https://www.proposify.com/blog/sales-closing-statistics

## Temuan dan penerapannya

| Temuan | Diterapkan di menu |
|---|---|
| Proposal diterima median 7 bagian, yang tidak diterima 9 (Nusii). Pemenang rata-rata 11 halaman dan 7 bagian (Proposify) | Dokumen dibatasi 7 bagian, bagian kosong tidak dicetak |
| Tulis masalah dengan kata-kata klien sendiri | Ringkasan dibuka dari isi chat klien |
| Klien membaca bagian harga paling lama, sekitar 7,7 menit (Proposify) | Total, waktu, dan masa berlaku tampil di halaman pertama |
| Proposal dengan opsi yang bisa dipilih diterima 38,1%, tanpa opsi 57,0% (Nusii). Proposify menyatakan sebaliknya untuk harga interaktif | Opsi paling banyak dua dan di luar total |
| Makin besar nilai, makin kecil peluang: di bawah $1.000 70,2%, di atas $50.000 29,2% (Nusii) | Untuk proyek besar, tawarkan tahap awal berbayar yang kecil |
| 63,4% persetujuan datang dalam seminggu. 37,6% proposal tidak pernah dijawab, 12,2% ditolak (Nusii) | Pengingat follow-up 3 hari setelah ditandai terkirim |
| Yang dikirim ulang atau ditindaklanjuti diterima 57,6%, tanpa itu 48,3% (Nusii) | Sama dengan di atas |
| Klien lama 71,8%, klien baru 43,6% (Nusii) | Klien tersimpan ke buku pelanggan NXTG |
| Sejarah perusahaan dan layanan yang tidak diminta sebaiknya dipotong | "Tentang kami" pendek, dekat akhir, dan hanya dari profil yang Anda isi |

Tidak ditemukan data yang layak tentang pengaruh mengirim proposal dalam 24 jam.

## Isi dokumen

1. Ringkasan
2. Kebutuhan Bapak/Ibu
3. Solusi dan ruang lingkup, termasuk yang tidak termasuk
4. Jadwal pengerjaan dan yang diperlukan dari klien
5. Biaya, jadwal pembayaran, dan pilihan tambahan
6. Tentang kami, bila profil atau portofolio diisi
7. Syarat dan persetujuan

Hak cipta karya pesanan tetap pada pembuat kecuali diperjanjikan lain (UU 28/2014 Pasal 36), jadi
peralihan haknya ditulis di syarat. Penjelasan:
https://www.hukumonline.com/klinik/a/hukum-duplikasi-iwebsite-i-perusahaan-lt5dcd15d662247

## Batas AI

AI bisa menulis hal yang meyakinkan tetapi tidak benar
(https://abmagazine.accaglobal.com/content/abmagazine/global/articles/2026/aug/business/ai-content-review-is-crucial.html).
Karena itu:

- Harga hanya sah bila ada di katalog atau ditulis tim. Harga lain menahan pembuatan PDF.
- Anggaran klien dicatat, tidak pernah dijadikan harga.
- Total, termin, PPN, nomor, syarat, dan tanda tangan dihitung kode.
- Item yang ditagih tetapi juga tertulis di "Tidak termasuk" menahan pembuatan PDF.
- Angka asing, klaim tanpa bukti, dan kata promosi umum ditandai untuk diperiksa.
- Teks klien diperlakukan sebagai bahan, bukan perintah.
- Nama pemeriksa wajib diisi. Tidak ada yang dikirim otomatis ke klien.

Pemeriksa kata hanya menangkap yang ada di daftarnya. Orang tetap harus membaca isinya.

## Pilihan model lewat Helipod

Satu kunci Helipod membuka 74 model saat dicek. Harga per 1 juta token, masuk/keluar:
https://helipod.io/en/ai-gateway/claude-api dan https://helipod.io/en/ai-gateway/deepseek-api

Uji dengan klien fiktif, 24 Desember 2026. Contohnya sedikit, jadi ini petunjuk awal saja.

| Model | Harga | Draf pertama | Revisi (3 kali) | Hasil revisi |
|---|---|---|---|---|
| Claude Haiku 5.5 (bawaan) | Rp2.047 / Rp10.235 | 26 dtk, Rp76 | 14 dtk, Rp42 sampai Rp44 | 5/5 benar |
| DeepSeek V4.1 Flash | Rp2.670 / Rp10.680 | 33 dtk, Rp47 | 43 sampai 119 dtk, Rp59 sampai Rp70 | 5/5 benar |
| DeepSeek, penalaran rendah | sama | tidak diuji | 25 sampai 45 dtk, Rp48 sampai Rp60 | 5/5 benar |
| Claude Sonnet 5.5 | Rp40.940 / Rp204.700 | 26 dtk, Rp1.000 | 10 dtk, Rp466 (1 kali) | benar |

Haiku dan DeepSeek juga membaca satu tangkapan layar chat dengan tepat. Helipod menolak mode JSON
untuk model Claude, sehingga kode tidak mengirimnya.

## Data klien

Isi chat dikirim ke Helipod dan penyedia modelnya. Jangan menempel data yang tidak dibutuhkan untuk
proposal, seperti nomor identitas atau data pasien. Dasarnya UU 27/2022 tentang Pelindungan Data
Pribadi.

# Riset: desain dokumen NXTG (invoice, penawaran, kwitansi)

Diterapkan 2026-12-22 di `scrapers/dokumen_nxtg.py`. Isi wajib invoice ada di
`riset-penawaran-invoice-nxtg.md`; berkas ini khusus tata letak dan gaya.

## Temuan dan penerapannya

| Temuan | Sumber | Penerapan |
|---|---|---|
| Total dan jatuh tempo harus ditemukan lebih dulu, lewat ukuran dan ketebalan, tidak hanya warna | [InvoiceQuickly](https://invoicequickly.com/guides/invoice-design-guide) | Ringkasan di atas tabel: total 20 pt, jatuh tempo, status |
| IBM Cloud memindahkan total dan cara bayar ke atas halaman 1; 30 dari 30 peserta uji menemukan total biayanya | [Studi kasus Austin Auth](https://austin-auth.com/full-case-studies/fixing-cloud-invoicing) | Total muncul sebelum rincian, lalu diulang di akhir tabel |
| Nomor invoice dan jatuh tempo di bagian atas karena dicari bagian keuangan | [Wallester](https://wallester.com/blog/business-insights/invoice-design-and-delivery-best-practices-for-faster-payment) | Data invoice sejajar dengan nama klien |
| Huruf tanpa kait yang netral, satu atau dua keluarga | InvoiceQuickly, Wallester | Segoe UI saja, menggantikan Times New Roman |
| Angka rata kanan, judul kolom mengikuti rata isinya, angka sama lebar | [A List Apart](https://alistapart.com/article/web-typography-tables/), InvoiceQuickly | Kolom Harga dan Jumlah rata kanan |
| Warna merek untuk aksen; hindari latar penuh karena boros tinta; kontras minimal 4,5:1 | InvoiceQuickly | Blok biru pekat dibuang, abu-abu teks 6,4:1 |
| Semua data pembayaran di satu tempat; total dan instruksi bayar di halaman yang sama | InvoiceQuickly | Satu kotak rekening yang diikat ke total |

Keputusan sendiri, tanpa sumber: "Rp" hanya di judul kolom dan total, supaya kolom angka bersih.

## Penawaran dan kwitansi

Riset di atas khusus invoice. Penawaran dan kwitansi mengikuti gaya yang sama supaya ketiganya
seragam; isi kotak ringkasannya keputusan sendiri:

- Penawaran: total, berlaku sampai, pembayaran tahap 1. Tanggal berlaku hanya tampil bila
  butirnya memang tercetak di syarat dan ketentuan.
- Kwitansi: jumlah diterima dan cara pembayaran.

## Batas riset

Halaman FreshBooks menolak dibaca (403). Contoh gambar di Smashing Magazine dan HubSpot tidak
bisa dilihat, hanya teksnya. Sebagian panduan ditulis penjual aplikasi invoice.

/*
 * dokumen.js — Form "Buat Dokumen" (menu Dokumen & Surat dan menu NXTG).
 *
 * Tiga hal yang dijaga di sini:
 *
 *  1. Kolom wajib per jenis dokumen datang dari server (window.DOK_JENIS,
 *     dirakit dari dokumen_buat.kolom_wajib). Tanda * dan kolom yang muncul
 *     TIDAK ditulis ulang di JS, supaya daftar wajib di layar tidak pernah
 *     berbeda dengan yang ditolak server.
 *  2. Rekap total dihitung di SERVER (/dokumen/hitung), bukan di browser.
 *     Angka yang terlihat di layar harus angka yang sama dengan yang masuk
 *     PDF — dua implementasi pembulatan berarti dua jawaban.
 *  3. Nilai apa pun dari katalog/lead diperlakukan sebagai teks, selalu
 *     lewat escapeHtml (didefinisikan global di progress.js).
 *
 * Semua URL diawali window.DOK_P ('' untuk Dokumen & Surat, '/nxtg' untuk
 * menu NXTG): satu berkas melayani dua menu dengan database terpisah.
 */
(() => {
  const P = window.DOK_P || '';
  const JENIS = window.DOK_JENIS || [];
  const SPEK = window.DOK_SPEK || [];
  const el = (id) => document.getElementById(id);
  // Wadah kartu item (dulu <tbody>; nama variabel dipertahankan).
  const tbody = document.getElementById('daftarItem');
  let urutItem = 0;

  const KOLOM_TEKS = ['pelanggan_nama', 'pelanggan_alamat', 'pelanggan_kota',
    'pelanggan_pic', 'pelanggan_jabatan', 'pelanggan_telepon', 'pelanggan_email',
    'pelanggan_npwp', 'perihal', 'referensi', 'po_nomor', 'alamat_kirim',
    'ekspedisi', 'kendaraan', 'pengemudi', 'penerima_nama', 'penerima_jabatan',
    'acuan', 'peruntukan', 'invoice_nomor', 'cara_bayar', 'termin',
    'waktu_kerja', 'garansi', 'catatan', 'domain', 'paket_lama'];
  const KOLOM_TANGGAL = ['tanggal', 'jatuh_tempo', 'tanggal_referensi', 'invoice_tanggal',
    'layanan_berakhir', 'layanan_mulai', 'layanan_aktif_sejak'];
  const KOLOM_UANG = ['biaya_kirim', 'uang_muka', 'jumlah_terima'];
  const LABEL_TANPA = ['Termasuk', 'Gratis'];
  const BULAN = ['Jan', 'Feb', 'Mar', 'Apr', 'Mei', 'Jun', 'Jul', 'Agu', 'Sep', 'Okt', 'Nov', 'Des'];

  function spek() {
    return JENIS.find((j) => j.kunci === el('jenis').value) || JENIS[0];
  }

  // Tanggal dari <input type=date> → Date lokal (tanpa geser zona waktu).
  function keTanggal(s) {
    if (!s) return null;
    const [y, m, d] = s.split('-').map(Number);
    return new Date(y, m - 1, d);
  }
  function isoTanggal(t) {
    const p = (n) => String(n).padStart(2, '0');
    return `${t.getFullYear()}-${p(t.getMonth() + 1)}-${p(t.getDate())}`;
  }
  function tglPendek(t) { return `${t.getDate()} ${BULAN[t.getMonth()]} ${t.getFullYear()}`; }

  // ─── Baris item ───────────────────────────────────────────────────────────
  // Kotak deskripsi tumbuh mengikuti isinya. Dengan tinggi tetap, spesifikasi
  // dua baris terpotong di bagian atas dan user tidak bisa membaca ulang apa
  // yang sudah diketiknya.
  function tumbuhkan(ta) {
    ta.style.height = 'auto';
    ta.style.height = `${ta.scrollHeight + 2}px`;
  }

  // Nilai <select> cara harga: 'satuan' | 'langsung' | 'Termasuk' | 'Gratis'.
  // Dua yang terakhir = mode 'tanpa' di server dengan label masing-masing.
  function nilaiMode(d) {
    let mode = d.mode_harga;
    if (!mode) {
      if (d.harga !== undefined && d.harga !== null && String(d.harga) !== '') mode = 'satuan';
      else if (d.jumlah_langsung) mode = 'langsung';
      else mode = d.deskripsi ? 'tanpa' : 'satuan';
    }
    if (mode === 'tanpa') return LABEL_TANPA.includes(d.label_tanpa) ? d.label_tanpa : 'Termasuk';
    return mode;
  }

  function terapkanMode(tr) {
    const m = tr.querySelector('.f-mode').value;
    const tanpa = LABEL_TANPA.includes(m);
    tr.querySelectorAll('.f-cara').forEach((r) => { r.checked = r.value === m; });
    tr.querySelector('.f-harga').classList.toggle('d-none', m !== 'satuan');
    tr.querySelector('.f-langsung').classList.toggle('d-none', m !== 'langsung');
    tr.querySelector('.label-harga').textContent = m === 'langsung' ? 'Harga total' : 'Harga satuan';
    // Termasuk/Gratis: tidak ada harga maupun diskon yang perlu diisi.
    tr.querySelector('.kol-harga').classList.toggle('invisible', tanpa);
    tr.querySelector('.kol-diskon').classList.toggle('invisible', tanpa);
    const disk = tr.querySelector('.f-diskon');
    disk.disabled = tanpa;
    if (tanpa) disk.value = '';
  }

  // Harga ditampilkan dengan titik ribuan saat diketik ("6.000.000"); server
  // membaca titik itu sebagai pemisah ribuan (inti.ke_int).
  function ribuan(teks) {
    const angka = String(teks || '').replace(/\D/g, '').replace(/^0+(?=\d)/, '');
    return angka.replace(/\B(?=(\d{3})+(?!\d))/g, '.');
  }
  function pasangRibuan(input) {
    input.value = ribuan(input.value);
    input.addEventListener('input', () => {
      const pos = input.selectionStart || 0;
      const digitSebelum = input.value.slice(0, pos).replace(/\D/g, '').length;
      input.value = ribuan(input.value);
      // Kursor tetap sesudah digit yang sama, tidak melompat ke ujung.
      let i = 0, hitung = 0;
      while (i < input.value.length && hitung < digitSebelum) {
        if (/\d/.test(input.value[i])) hitung += 1;
        i += 1;
      }
      input.setSelectionRange(i, i);
    });
  }

  const CARA_HARGA = [['satuan', 'Harga satuan'], ['langsung', 'Harga total'],
    ['Termasuk', 'Termasuk'], ['Gratis', 'Gratis']];

  function barisBaru(data) {
    const d = data || {};
    const tr = document.createElement('div');
    tr.className = 'item-kartu';
    const id = `item${++urutItem}`;
    tr.innerHTML = `
      <div class="d-flex align-items-start gap-2">
        <span class="item-nomor nomor-baris"></span>
        <textarea class="form-control f-deskripsi flex-grow-1" rows="1"
             placeholder="Nama barang, jasa, atau layanan"></textarea>
        <button type="button" class="btn btn-sm btn-light text-danger f-hapus mt-1" title="Hapus item">
          <i class="bi bi-trash3"></i></button>
      </div>
      <div class="item-isi">
        <div class="mt-2 kolom-harga">
          <div class="btn-group btn-group-sm cara-harga flex-wrap" role="group" aria-label="Cara harga">
            ${CARA_HARGA.map(([v, l]) => `
              <input type="radio" class="btn-check f-cara" name="${id}" id="${id}${v}" value="${v}">
              <label class="btn btn-outline-secondary" for="${id}${v}">${l}</label>`).join('')}
          </div>
          <select class="f-mode d-none">${CARA_HARGA.map(([v]) => `<option value="${v}">${v}</option>`).join('')}</select>
        </div>
        <div class="row g-2 mt-0 align-items-end">
          <div class="col-6 col-md-3">
            <label class="label-mini">Qty</label>
            <div class="input-group input-group-sm">
              <input type="number" class="form-control f-qty" min="1" value="1" style="max-width:4.2rem">
              <input type="text" class="form-control f-satuan" placeholder="satuan" list="pilihanSatuan">
            </div>
          </div>
          <div class="col-6 col-md-4 kolom-harga kol-harga">
            <label class="label-mini label-harga">Harga satuan</label>
            <div class="input-group input-group-sm">
              <span class="input-group-text">Rp</span>
              <input type="text" class="form-control text-end f-harga" inputmode="numeric" placeholder="0">
              <input type="text" class="form-control text-end f-langsung d-none" inputmode="numeric" placeholder="0">
            </div>
          </div>
          <div class="col-5 col-md-2 kolom-harga kol-diskon">
            <label class="label-mini">Diskon</label>
            <div class="input-group input-group-sm">
              <input type="number" class="form-control f-diskon" min="0" max="100" placeholder="0">
              <span class="input-group-text">%</span>
            </div>
          </div>
          <div class="col-7 col-md-3 kolom-harga text-end">
            <label class="label-mini">Subtotal</label>
            <div class="item-jumlah f-jumlah text-muted">Rp 0</div>
          </div>
        </div>
        <div class="row g-2 mt-0">
          <div class="col-12">
            <input type="text" class="form-control form-control-sm f-keterangan"
                 placeholder="Keterangan untuk klien (opsional), misalnya termasuk SSL dan 5 akun email">
          </div>
          <div class="col-md-5 kol-panjang">
            <input type="text" class="form-control form-control-sm f-harga-panjang"
                 placeholder="Harga perpanjangan normal, bila harga ini promo">
          </div>
          <div class="col-md-7 kol-termin d-none">
            <div class="input-group input-group-sm">
              <span class="input-group-text" title="Termin pembayaran item ini">Pembayaran</span>
              <select class="form-select f-termin">
                ${Object.entries(window.DOK_TERMIN || {}).map(([k, l]) =>
                  `<option value="${k}">${escapeHtml(l)}</option>`).join('')}
              </select>
            </div>
          </div>
        </div>
      </div>`;
    tr.querySelectorAll('.f-cara').forEach((r) => r.addEventListener('change', () => {
      tr.querySelector('.f-mode').value = r.value;
      terapkanMode(tr);
      segarkan();
    }));
    tr.querySelector('.f-deskripsi').value = d.deskripsi || '';
    if (d.qty) tr.querySelector('.f-qty').value = d.qty;
    tr.querySelector('.f-satuan').value = d.satuan || '';
    tr.querySelector('.f-mode').value = nilaiMode(d);
    tr.querySelector('.f-harga').value = (d.harga !== undefined && d.harga !== null
      && (d.mode_harga || 'satuan') === 'satuan') ? d.harga : '';
    tr.querySelector('.f-langsung').value = d.jumlah_langsung || '';
    ['.f-harga', '.f-langsung', '.f-harga-panjang'].forEach((k) => pasangRibuan(tr.querySelector(k)));
    if (d.diskon_persen) tr.querySelector('.f-diskon').value = d.diskon_persen;
    tr.querySelector('.f-keterangan').value = d.keterangan || '';
    tr.querySelector('.f-harga-panjang').value = d.harga_perpanjangan || '';
    tr.dataset.syarat = JSON.stringify(d.syarat_bawaan || []);
    // Termin per item. '' = otomatis (server: bersatuan bulan/tahun atau
    // menyebut domain/hosting/maintenance → 100% di muka, lainnya 50:50);
    // begitu user memilih sendiri, pilihannya dikirim dan tidak ditimpa lagi.
    tr.dataset.termin = d.termin || '';
    tr.dataset.bayar = d.bayar || '';      // format lama, dibaca server bila termin kosong
    tr.querySelector('.f-termin').addEventListener('change', (ev) => {
      tr.dataset.termin = ev.target.value;
      segarkan();
    });
    tr.querySelector('.f-hapus').addEventListener('click', () => {
      tr.remove();
      if (!tbody.children.length) barisBaru();
      segarkan();
    });
    tr.querySelectorAll('input, textarea').forEach((i) => {
      i.addEventListener('input', segarkan);
    });
    tr.querySelector('.f-mode').addEventListener('change', () => { terapkanMode(tr); segarkan(); });
    const desk = tr.querySelector('.f-deskripsi');
    desk.addEventListener('input', () => tumbuhkan(desk));
    tbody.appendChild(tr);
    tumbuhkan(desk);
    terapkanMode(tr);
    terapkanKolom();
    return tr;
  }

  function bacaItem() {
    return [...tbody.children].map((tr) => {
      const m = tr.querySelector('.f-mode').value;
      const tanpa = LABEL_TANPA.includes(m);
      return {
        deskripsi: tr.querySelector('.f-deskripsi').value.trim(),
        qty: tr.querySelector('.f-qty').value,
        satuan: tr.querySelector('.f-satuan').value.trim(),
        mode_harga: tanpa ? 'tanpa' : m,
        label_tanpa: tanpa ? m : '',
        harga: m === 'satuan' ? tr.querySelector('.f-harga').value : '',
        jumlah_langsung: m === 'langsung' ? tr.querySelector('.f-langsung').value : '',
        diskon_persen: tanpa ? '' : tr.querySelector('.f-diskon').value,
        keterangan: tr.querySelector('.f-keterangan').value.trim(),
        harga_perpanjangan: tr.querySelector('.f-harga-panjang').value.trim(),
        syarat_bawaan: JSON.parse(tr.dataset.syarat || '[]'),
        termin: tr.dataset.termin || '',
        bayar: tr.dataset.termin ? '' : (tr.dataset.bayar || ''),
      };
    }).filter((i) => i.deskripsi);
  }

  // ─── Paket & spesifikasi (penawaran NXTG) ─────────────────────────────────
  const daftarPaket = el('daftarPaket');

  function kartuPaket(data) {
    if (!daftarPaket || daftarPaket.children.length >= 3) return;
    const p = data || {};
    const kol = document.createElement('div');
    kol.className = 'col-md-4';
    kol.innerHTML = `
      <div class="kartu-paket">
        <div class="d-flex gap-1 mb-1">
          <input type="text" class="form-control form-control-sm fw-semibold p-nama" placeholder="Nama paket">
          <button type="button" class="btn btn-sm btn-link text-danger p-0 p-hapus" title="Hapus paket">
            <i class="bi bi-x-lg"></i></button>
        </div>
        <div class="form-check form-check-inline small mb-1">
          <input class="form-check-input p-rek" type="checkbox">
          <label class="form-check-label">Rekomendasi</label>
        </div>
        <input type="text" class="form-control form-control-sm mb-1 p-harga"
               placeholder="Harga (teks), mis. Rp 1.623.708 / tahun">
        ${SPEK.map(([k, label]) => `<input type="text" class="form-control form-control-sm mb-1 p-spek"
               data-kunci="${k}" placeholder="${escapeHtml(label)}">`).join('')}
      </div>`;
    kol.querySelector('.p-nama').value = p.nama || '';
    kol.querySelector('.p-harga').value = p.harga_teks || '';
    kol.querySelector('.p-rek').checked = !!p.rekomendasi;
    kol.querySelectorAll('.p-spek').forEach((i) => { i.value = (p.spek || {})[i.dataset.kunci] || ''; });
    const kartu = kol.querySelector('.kartu-paket');
    const tandai = () => kartu.classList.toggle('rekomendasi', kol.querySelector('.p-rek').checked);
    kol.querySelector('.p-rek').addEventListener('change', tandai);
    kol.querySelector('.p-hapus').addEventListener('click', () => { kol.remove(); aturTombolPaket(); });
    tandai();
    daftarPaket.appendChild(kol);
    aturTombolPaket();
  }

  function aturTombolPaket() {
    if (el('btnTambahPaket')) el('btnTambahPaket').disabled = daftarPaket.children.length >= 3;
  }

  function bacaPaket() {
    if (!daftarPaket) return [];
    return [...daftarPaket.children].map((kol) => {
      const s = {};
      kol.querySelectorAll('.p-spek').forEach((i) => {
        if (i.value.trim()) s[i.dataset.kunci] = i.value.trim();
      });
      return {
        nama: kol.querySelector('.p-nama').value.trim(),
        harga_teks: kol.querySelector('.p-harga').value.trim(),
        rekomendasi: kol.querySelector('.p-rek').checked,
        spek: s,
      };
    }).filter((p) => p.nama || Object.keys(p.spek).length);
  }

  // ─── Layanan: transaksi, sisa hari, periode ───────────────────────────────
  function transaksi() {
    const r = document.querySelector('input[name="transaksi"]:checked');
    return r ? r.value : 'baru';
  }

  function segarkanLayanan() {
    const s = spek();
    const kartu = el('kartuLayanan');
    if (!kartu) return;
    kartu.classList.toggle('d-none', !s.layanan);
    document.querySelectorAll('.khusus-layanan').forEach((n) => n.classList.toggle('d-none', !s.layanan));
    if (!s.layanan) return;
    const panjang = transaksi() === 'perpanjangan';
    document.querySelectorAll('.khusus-panjang').forEach((n) => n.classList.toggle('d-none', !panjang));
    document.querySelectorAll('.khusus-penawaran').forEach((n) => n.classList.toggle('d-none', !s.penawaran));
    document.querySelectorAll('.khusus-invoice').forEach((n) => n.classList.toggle('d-none', s.penawaran));

    const akhir = keTanggal(el('layanan_berakhir').value);
    const tgl = keTanggal(el('tanggal').value);
    let sisa = '';
    if (panjang && akhir && tgl) {
      const hari = Math.round((akhir - tgl) / 86400000);
      sisa = hari > 0 ? `${hari} hari lagi dari tanggal dokumen`
        : (hari === 0 ? 'Berakhir hari ini' : `Sudah lewat ${-hari} hari`);
    }
    el('sisaHari').textContent = sisa;
    let ket = 'Kosongkan bila menunggu aktivasi.';
    if (panjang && akhir && !el('layanan_mulai').value) {
      const mulai = new Date(akhir.getFullYear(), akhir.getMonth(), akhir.getDate() + 1);
      ket = `Otomatis ${tglPendek(mulai)} (sehari setelah berakhir).`;
    }
    el('ketPeriode').textContent = ket;
    const tempo = keTanggal(el('jatuh_tempo').value);
    if (panjang && akhir && tempo && tempo > akhir && !s.penawaran) {
      el('ketPeriode').innerHTML += ' <span class="text-danger">Jatuh tempo melewati tanggal berakhir.</span>';
    }
  }

  // ─── Visibilitas kolom per jenis ──────────────────────────────────────────
  function terapkanKolom() {
    const s = spek();
    const pakaiHarga = s.tabel === 'harga';
    document.querySelectorAll('.kolom-harga').forEach((n) => {
      n.classList.toggle('d-none', !pakaiHarga);
    });
    document.querySelectorAll('.kol-panjang').forEach((n) => {
      n.classList.toggle('d-none', !(s.layanan && s.penawaran));
    });
    el('kartuItem').classList.toggle('d-none', s.tabel === 'tanpa');
    document.querySelectorAll('.kolom-jenis').forEach((n) => {
      n.classList.toggle('d-none', !s.wajib.includes(n.dataset.untuk));
    });
    [...tbody.children].forEach((tr, i) => {
      tr.querySelector('.nomor-baris').textContent = i + 1;
    });
    const n = bacaItem().length;
    el('jumlahItem').textContent = n ? `${n} item` : '';
    segarkanLayanan();
  }

  // ─── Rekap dari server ────────────────────────────────────────────────────
  let jedaRekap = null;

  function segarkan() {
    terapkanKolom();
    tbody.querySelectorAll('.f-deskripsi').forEach(tumbuhkan);
    clearTimeout(jedaRekap);
    jedaRekap = setTimeout(hitung, 250);
    if (spek().layanan) muatSyaratNanti();
  }

  // Isian skema yang dikirim ke /hitung dan /buat (menu NXTG saja).
  function isianSkema() {
    if (!spek().layanan) return {};
    const sel = el('tahap_tagih');
    // Sebelum pilihan tahap terisi dari jadwal pertama, pakai nilai dokumen asal.
    const tahap = sel.dataset.siap ? +sel.value : +(sel.dataset.awal || 0);
    return {
      jadwal_bayar: true,
      tahap_tagih: spek().penawaran ? 0 : (tahap || 0),
    };
  }

  // Pilihan "Yang ditagih di invoice ini" mengikuti jadwal dari server.
  function isiPilihanTahap(jadwal) {
    const sel = el('tahap_tagih');
    if (!sel) return;
    const dipilih = sel.dataset.siap ? sel.value : String(sel.dataset.awal || 0);
    const opsi = [['0', 'Seluruhnya (sekali bayar)']].concat(
      jadwal.length > 1 ? jadwal.map((t) => [String(t.ke),
        `Tahap ${t.ke}: ${t.label}, ${t.nominal_teks}`]) : []);
    sel.innerHTML = opsi.map(([v, l]) => `<option value="${v}">${escapeHtml(l)}</option>`).join('');
    sel.value = opsi.some(([v]) => v === dipilih) ? dipilih : '0';
    sel.dataset.siap = '1';
  }

  function tampilJadwal(jadwal, tahap) {
    const kotak = el('isiJadwal');
    if (!kotak) return;
    if (!jadwal || jadwal.length < 2) {
      kotak.innerHTML = jadwal && jadwal.length
        ? '<div class="text-muted">Pembayaran: lunas 100% di muka.</div>' : '';
      return;
    }
    kotak.innerHTML = '<div class="fw-semibold mb-1">Jadwal pembayaran</div>'
      + jadwal.map((t) => `<div class="rekap-baris${tahap && t.ke === +el('tahap_tagih').value ? ' fw-bold text-primary' : ''}">
          <span>${t.ke}. ${escapeHtml(t.label)}</span><span>${escapeHtml(t.nominal_teks)}</span></div>
          <div class="text-muted" style="font-size:.72rem;margin-top:-.15rem">${escapeHtml(t.rincian)}</div>`).join('');
  }

  async function hitung() {
    const s = spek();
    if (s.tabel !== 'harga') {
      el('isiRekap').innerHTML = '<span class="text-muted small">Jenis dokumen ini '
        + 'tidak memuat harga.</span>';
      el('terbilang').textContent = '';
      return;
    }
    const item = bacaItem();
    if (!item.length) {
      el('isiRekap').innerHTML = '<span class="text-muted small">Isi rincian item dulu.</span>';
      el('terbilang').textContent = '';
      return;
    }
    const muatan = {
      jenis: el('jenis').value,
      item,
      ppn_mode: el('ppn_mode').value,
      diskon_persen: el('diskon_persen').value,
      biaya_kirim: el('biaya_kirim').value,
      uang_muka: el('uang_muka').value,
      ...isianSkema(),
    };
    try {
      const r = await fetch(P + '/dokumen/hitung', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(muatan),
      });
      const d = await r.json();
      if (!d.ok) {
        el('isiRekap').innerHTML = `<span class="text-danger small">${escapeHtml(d.error)}</span>`;
        el('terbilang').textContent = '';
        return;
      }
      // Baris tanpa deskripsi tidak dikirim, jadi indeks hasil dipetakan ke
      // baris yang berdeskripsi saja.
      const terisi = [...tbody.children].filter((tr) => tr.querySelector('.f-deskripsi').value.trim());
      [...tbody.children].forEach((tr) => {
        tr.querySelector('.f-jumlah').textContent = 'Rp 0';
        tr.querySelector('.f-jumlah').classList.add('text-muted');
        tr.querySelector('.kol-termin').classList.add('d-none');
      });
      terisi.forEach((tr, i) => {
        const b = d.baris[i];
        if (!b) return;
        tr.querySelector('.f-jumlah').textContent = b.teks;
        tr.querySelector('.f-jumlah').classList.toggle('text-muted', !b.jumlah);
        // Pilihan termin per item (menu NXTG, item berharga). Nilai yang tampil =
        // termin efektif dari server, termasuk yang ditentukan otomatis.
        const pilih = tr.querySelector('.f-termin');
        if (spek().layanan && b.termin && b.jumlah > 0) {
          pilih.value = b.termin;
          tr.querySelector('.kol-termin').classList.remove('d-none');
        }
      });
      el('isiRekap').innerHTML = d.rekap.map((b) => {
        const total = ['TOTAL', 'SISA TAGIHAN', 'TOTAL TAGIHAN'].includes(b.label);
        return `<div class="rekap-baris${total ? ' total' : ''}">
          <span>${escapeHtml(b.label)}</span><span>${escapeHtml(b.teks)}</span></div>`;
      }).join('');
      el('terbilang').textContent = `Terbilang: ${d.terbilang}`;
      isiPilihanTahap(d.jadwal || []);
      tampilJadwal(d.jadwal || [], d.tahap);
    } catch (e) {
      el('isiRekap').innerHTML = '<span class="text-danger small">Server tidak '
        + 'merespons, coba lagi.</span>';
    }
  }

  // ─── Autocomplete pelanggan ───────────────────────────────────────────────
  let jedaCari = null;
  const kotakSaran = el('saranPelanggan');

  function tutupSaran() { kotakSaran.style.display = 'none'; }

  el('pelanggan_nama').addEventListener('input', () => {
    clearTimeout(jedaCari);
    const q = el('pelanggan_nama').value.trim();
    if (q.length < 2) { tutupSaran(); return; }
    jedaCari = setTimeout(async () => {
      try {
        const d = await (await fetch(P + '/dokumen/cari-pelanggan?q=' + encodeURIComponent(q))).json();
        if (!d.ok || !d.hasil.length) { tutupSaran(); return; }
        kotakSaran.innerHTML = d.hasil.map((h, i) => `
          <button type="button" class="list-group-item list-group-item-action py-1" data-i="${i}">
            <div class="fw-semibold small">${escapeHtml(h.nama)}</div>
            <div class="text-muted" style="font-size:.72rem">
              ${escapeHtml(h.sumber)}${h.pelanggan_kota ? ' · ' + escapeHtml(h.pelanggan_kota) : ''}
            </div>
          </button>`).join('');
        kotakSaran.querySelectorAll('button').forEach((b) => {
          b.addEventListener('click', () => {
            const h = d.hasil[+b.dataset.i];
            ['pelanggan_nama', 'pelanggan_alamat', 'pelanggan_kota', 'pelanggan_pic',
              'pelanggan_jabatan', 'pelanggan_telepon', 'pelanggan_email',
              'pelanggan_npwp'].forEach((k) => {
              if (el(k) && h[k]) el(k).value = h[k];
            });
            el('place_key').value = h.place_key || '';
            el('ruang').value = h.ruang || '';
            tutupSaran();
          });
        });
        kotakSaran.style.display = 'block';
      } catch (e) { tutupSaran(); }
    }, 250);
  });
  document.addEventListener('click', (ev) => {
    if (!kotakSaran.contains(ev.target) && ev.target !== el('pelanggan_nama')) tutupSaran();
  });

  // ─── Katalog produk ───────────────────────────────────────────────────────
  let modalProduk = null;

  async function muatProduk() {
    const q = encodeURIComponent(el('cariProduk').value.trim());
    const kat = encodeURIComponent(el('filterKategori').value);
    const kotak = el('hasilProduk');
    try {
      const d = await (await fetch(`${P}/dokumen/produk/cari?q=${q}&kategori=${kat}`)).json();
      if (!d.ok || !d.hasil.length) {
        kotak.innerHTML = '<div class="text-muted small p-2">Tidak ada produk yang cocok.</div>';
        return;
      }
      kotak.innerHTML = d.hasil.map((p, i) => `
        <button type="button" class="list-group-item list-group-item-action" data-i="${i}">
          <div class="d-flex justify-content-between gap-2">
            <div>
              <div class="fw-semibold small">${escapeHtml(p.nama)}</div>
              <div class="text-muted" style="font-size:.72rem">
                ${escapeHtml(p.kategori || '-')}${p.satuan ? ' · per ' + escapeHtml(p.satuan) : ''}
                ${p.siklus && p.siklus !== 'sekali' ? ' · ' + escapeHtml(p.siklus) : ''}
              </div>
            </div>
            <div class="text-nowrap small">Rp ${escapeHtml(String(p.harga).replace(/\B(?=(\d{3})+(?!\d))/g, '.'))}</div>
          </div>
        </button>`).join('');
      kotak.querySelectorAll('button').forEach((b) => {
        b.addEventListener('click', () => {
          const p = d.hasil[+b.dataset.i];
          tambahProduk(p);
          segarkan();
        });
      });
    } catch (e) {
      kotak.innerHTML = '<div class="text-danger small p-2">Gagal memuat katalog.</div>';
    }
  }

  function tambahProduk(p) {
    const kosong = [...tbody.children].find(
      (tr) => !tr.querySelector('.f-deskripsi').value.trim());
    if (kosong) kosong.remove();
    barisBaru({
      deskripsi: p.nama,
      keterangan: p.deskripsi || p.keterangan || '',
      qty: p.qty || 1, satuan: p.satuan, harga: p.harga, mode_harga: p.mode_harga,
      label_tanpa: p.label_tanpa, jumlah_langsung: p.jumlah_langsung,
      syarat_bawaan: p.syarat_bawaan || [],
    });
  }

  el('btnCariProduk').addEventListener('click', () => {
    modalProduk = modalProduk || new bootstrap.Modal(el('modalProduk'));
    modalProduk.show();
    muatProduk();
  });
  el('cariProduk').addEventListener('input', () => {
    clearTimeout(jedaCari);
    jedaCari = setTimeout(muatProduk, 250);
  });
  el('filterKategori').addEventListener('change', muatProduk);
  document.querySelectorAll('.btn-paket').forEach((b) => {
    b.addEventListener('click', () => {
      (JSON.parse(b.dataset.items || '[]')).forEach(tambahProduk);
      segarkan();
    });
  });

  // ─── S&K, Termasuk/Tidak termasuk & perihal otomatis (menu NXTG) ─────────
  // Satu sumber dengan PDF: server menghitung daftar yang akan dicetak dari
  // layanan, transaksi, skema bayar & domain. Centang yang dilepas → sk_mati.
  const skMati = new Set(window.DOK_SK_MATI || []);
  let cakupanManual = !!window.DOK_CAKUPAN_MANUAL;
  let jedaSyarat = null;
  let urutSyarat = 0;
  ['termasuk', 'tidak_termasuk'].forEach((k) => {
    if (el(k)) el(k).addEventListener('input', () => { cakupanManual = true; });
  });

  function muatSyaratNanti() {
    clearTimeout(jedaSyarat);
    jedaSyarat = setTimeout(muatSyarat, 350);
  }

  async function muatSyarat() {
    if (!spek().layanan || !el('daftarSyarat')) return;
    const ke = ++urutSyarat;
    const d = kumpulkan();
    try {
      const r = await fetch(P + '/dokumen/syarat', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(d),
      });
      const h = await r.json();
      if (ke !== urutSyarat) return;          // jawaban lama, sudah ada yang lebih baru
      if (!h.ok) {
        el('daftarSyarat').innerHTML = `<span class="text-danger">${escapeHtml(h.error)}</span>`;
        return;
      }
      el('perihal').placeholder = h.perihal ? `Otomatis: ${h.perihal}` : 'Otomatis dari layanan & domain';
      if (el('ketPerihal')) {
        const hal = `${h.awalan_hal} ${el('perihal').value.trim() || h.perihal}`.trim();
        el('ketPerihal').textContent = `Hal: ${hal} (${hal.length} karakter`
          + (hal.length > 72 ? ', bisa terlipat dua baris)' : ')');
        el('ketPerihal').classList.toggle('text-warning', hal.length > 72);
      }
      if (!cakupanManual && spek().penawaran) {
        el('termasuk').value = h.termasuk.join('\n');
        el('tidak_termasuk').value = h.tidak_termasuk.join('\n');
      }
      gambarSyarat(h.grup.filter((g) => g.butir.length));
    } catch (e) { /* pratinjau saja — dokumen tetap bisa dibuat */ }
  }

  // Daftar per kategori. Centang judul = seluruh kategori; setengah terisi
  // (indeterminate) bila hanya sebagian butirnya dipilih. skMati satu-satunya
  // sumber kebenaran: layar digambar darinya, dan itu pula yang dikirim.
  function gambarSyarat(grup) {
    el('daftarSyarat').innerHTML = grup.map((g, i) => `
      <div class="sk-grup${i ? ' border-top pt-2 mt-2' : ''}">
        <div class="form-check mb-1">
          <input class="form-check-input f-sk-grup" type="checkbox" id="skg_${i}">
          <label class="form-check-label fw-semibold" for="skg_${i}">${escapeHtml(g.judul || 'Syarat khusus')}
            <span class="text-muted fw-normal sk-hitung"></span></label>
        </div>
        <div class="ps-4">${g.butir.map((b) => `<div class="form-check mb-1">
          <input class="form-check-input f-sk" type="checkbox" id="sk_${escapeHtml(b.kunci)}"
                 data-kunci="${escapeHtml(b.kunci)}">
          <label class="form-check-label" for="sk_${escapeHtml(b.kunci)}">${escapeHtml(b.teks)}</label></div>`).join('')}</div>
      </div>`).join('') || '<span class="text-muted">Centang jenis layanan dulu.</span>';
    segarkanSyarat();
  }

  function segarkanSyarat() {
    let pilih = 0;
    let semua = 0;
    el('daftarSyarat').querySelectorAll('.sk-grup').forEach((g) => {
      const butir = [...g.querySelectorAll('.f-sk')];
      butir.forEach((c) => {
        c.checked = !skMati.has(c.dataset.kunci);
        c.nextElementSibling.classList.toggle('text-decoration-line-through', !c.checked);
        c.nextElementSibling.classList.toggle('text-muted', !c.checked);
      });
      const n = butir.filter((c) => c.checked).length;
      const kepala = g.querySelector('.f-sk-grup');
      kepala.checked = n === butir.length;
      kepala.indeterminate = n > 0 && n < butir.length;
      g.querySelector('.sk-hitung').textContent = `(${n} dari ${butir.length})`;
      pilih += n;
      semua += butir.length;
    });
    el('hitungSyarat').textContent = semua ? `${pilih} dari ${semua} butir` : '';
  }

  function pilihSyarat(kotak, nyala) {
    kotak.forEach((c) => {
      if (nyala) skMati.delete(c.dataset.kunci); else skMati.add(c.dataset.kunci);
    });
    segarkanSyarat();
  }

  if (el('daftarSyarat')) {
    const semuaButir = () => el('daftarSyarat').querySelectorAll('.f-sk');
    el('daftarSyarat').addEventListener('change', (e) => {
      const c = e.target;
      if (c.classList.contains('f-sk')) pilihSyarat([c], c.checked);
      else if (c.classList.contains('f-sk-grup')) {
        pilihSyarat(c.closest('.sk-grup').querySelectorAll('.f-sk'), c.checked);
      }
    });
    el('btnSkSemua').addEventListener('click', () => pilihSyarat(semuaButir(), true));
    el('btnSkKosong').addEventListener('click', () => pilihSyarat(semuaButir(), false));
  }

  // ─── Mode Perbarui ────────────────────────────────────────────────────────
  // Setelah dokumen jadi, tombol utama menimpa dokumen itu (nomor tetap) —
  // tidak perlu pindah tab, mengisi ulang, atau menumpuk nomor baru.
  const TEKS_BUAT = '<i class="bi bi-file-earmark-pdf me-1"></i>Buat Dokumen (PDF + Word)';
  function teksTombol() {
    const id = el('perbarui_id').value;
    return id ? `<i class="bi bi-arrow-clockwise me-1"></i>Perbarui ${escapeHtml(el('perbarui_id').dataset.nomor)} (PDF + Word)`
      : TEKS_BUAT;
  }
  function aturPerbarui(id, nomor) {
    el('perbarui_id').value = id || '';
    el('perbarui_id').dataset.nomor = nomor || '';
    el('btnBuat').innerHTML = teksTombol();
    el('aksiLanjut').classList.toggle('d-none', !id);
  }

  // ─── Kirim ────────────────────────────────────────────────────────────────
  function kumpulkan() {
    const d = { jenis: el('jenis').value, induk_id: el('induk_id').value || null,
                perbarui_id: el('perbarui_id').value || null };
    KOLOM_TEKS.concat(KOLOM_TANGGAL, KOLOM_UANG).forEach((k) => {
      if (el(k)) d[k] = el(k).value.trim();
    });
    d.ppn_mode = el('ppn_mode').value;
    d.diskon_persen = el('diskon_persen').value;
    d.place_key = el('place_key').value;
    d.ruang = el('ruang').value;
    d.lampiran = el('lampiran').value.split(',').map((s) => s.trim()).filter(Boolean);
    d.item = spek().tabel === 'tanpa' ? [] : bacaItem();
    if (spek().layanan) {
      d.transaksi = transaksi();
      d.layanan = [...document.querySelectorAll('.f-layanan:checked')].map((x) => x.value);
      d.status_bayar = el('status_bayar').value;
      d.paket = spek().penawaran ? bacaPaket() : [];
      d.termasuk = spek().penawaran ? el('termasuk').value : '';
      d.tidak_termasuk = spek().penawaran ? el('tidak_termasuk').value : '';
      Object.assign(d, isianSkema());
      if (el('invoice_sebelumnya').value && !spek().penawaran) {
        d.invoice_sebelumnya = el('invoice_sebelumnya').value;
      }
      d.sk_mati = [...skMati];
      // Perihal NXTG kosong = otomatis; ditandai supaya Duplikat/Perbarui ikut
      // menghitung ulang, bukan membekukan perihal lama.
      d.perihal_auto = !d.perihal;
    }
    if (el('ttd_digital')) d.ttd_digital = el('ttd_digital').checked;
    return d;
  }

  async function kirim(sebagaiRevisi) {
    const btn = el('btnBuat');
    const pesan = el('pesanForm');
    const muatan = kumpulkan();
    if (sebagaiRevisi) {
      // Revisi = nomor baru berakhiran -R dari dokumen yang sedang dibuka.
      muatan.induk_id = muatan.perbarui_id;
      muatan.perbarui_id = null;
    }
    btn.disabled = true;
    btn.innerHTML = `<span class="spinner-border spinner-border-sm me-2"></span>${muatan.perbarui_id ? 'Memperbarui' : 'Membuat'}...`;
    pesan.innerHTML = '';
    try {
      const r = await fetch(P + '/dokumen/buat', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(muatan),
      });
      const d = await r.json();
      if (!d.ok) {
        pesan.innerHTML = `<div class="alert alert-danger py-2 small mb-0">
          ${escapeHtml(d.error)}
          ${d.pengaturan ? ` <a href="${P}/dokumen" class="alert-link">Buka Pengaturan</a>` : ''}
        </div>`;
        return;
      }
      pesan.innerHTML = `<div class="alert alert-success py-2 small mb-0">
        <div class="fw-semibold mb-1">${escapeHtml(d.jenis)} ${escapeHtml(d.nomor)}
          ${d.diperbarui ? 'diperbarui (nomor tetap).' : 'siap.'}</div>
        <div class="d-flex gap-2 flex-wrap">
          ${d.pdf ? `<a href="${d.pdf}" class="btn btn-sm btn-danger">
            <i class="bi bi-file-earmark-pdf me-1"></i>Unduh PDF</a>
            <a href="${d.pdf}?lihat=1" target="_blank" class="btn btn-sm btn-outline-danger">Lihat</a>` : ''}
          <a href="${d.docx}" class="btn btn-sm btn-outline-primary">
            <i class="bi bi-file-earmark-word me-1"></i>Word</a>
        </div>
        ${d.berikut ? `<div class="mt-2 pt-2 border-top">
          Tahap berikutnya: <strong>${escapeHtml(d.berikut.label)}</strong> ${escapeHtml(d.berikut.nominal_teks)}.
          <a href="${d.berikut.url}" class="btn btn-sm btn-success ms-1">
            <i class="bi bi-receipt me-1"></i>Buat invoice ${escapeHtml(d.berikut.label.toLowerCase())}</a>
          <div class="text-muted" style="font-size:.75rem">Buat saat tahap itu sudah waktunya ditagih. Isian disalin otomatis.</div>
        </div>` : ''}
        ${d.peringatan ? `<div class="mt-2 text-warning">${escapeHtml(d.peringatan)}</div>` : ''}
      </div>`;
      el('induk_id').value = '';
      aturPerbarui(d.id, d.nomor);
    } catch (e) {
      pesan.innerHTML = '<div class="alert alert-danger py-2 small mb-0">Server tidak '
        + 'merespons. Pastikan <code>python app.py</code> masih jalan.</div>';
    } finally {
      btn.disabled = false;
      btn.innerHTML = teksTombol();
    }
  }

  el('btnBuat').addEventListener('click', () => kirim(false));
  el('btnRevisi').addEventListener('click', () => kirim(true));

  // ─── Awal ─────────────────────────────────────────────────────────────────
  el('jenis').addEventListener('change', () => {
    // Jenis lain = dokumen lain: tombol kembali ke "Buat", bukan menimpa.
    if (el('perbarui_id').value) aturPerbarui('', '');
    segarkan();
  });
  document.querySelectorAll('.f-layanan').forEach((c) => c.addEventListener('change', segarkan));
  if (el('tahap_tagih')) el('tahap_tagih').addEventListener('change', segarkan);
  // Teks yang ikut membentuk S&K / perihal / jadwal custom.
  if (el('kartuLayanan')) {
    ['domain', 'perihal', 'waktu_kerja', 'garansi'].forEach((k) => {
      if (el(k)) el(k).addEventListener('input', segarkan);
    });
  }
  if (el('perbarui_id').value) aturPerbarui(el('perbarui_id').value, el('perbarui_id').dataset.nomor);
  ['ppn_mode', 'diskon_persen', 'biaya_kirim', 'uang_muka'].forEach((k) => {
    el(k).addEventListener('input', segarkan);
    el(k).addEventListener('change', segarkan);
  });
  el('btnBarisBaru').addEventListener('click', () => { barisBaru(); segarkan(); });

  // Jatuh tempo cepat: tanggal dokumen + 7 / 14 / 30 hari.
  document.querySelectorAll('.btn-tempo').forEach((b) => {
    b.addEventListener('click', () => {
      const t = keTanggal(el('tanggal').value) || new Date();
      t.setDate(t.getDate() + Number(b.dataset.hari));
      el('jatuh_tempo').value = isoTanggal(t);
      segarkanLayanan();
    });
  });
  ['tanggal', 'jatuh_tempo', 'layanan_berakhir', 'layanan_mulai'].forEach((k) => {
    if (el(k)) el(k).addEventListener('change', segarkanLayanan);
  });
  document.querySelectorAll('input[name="transaksi"]').forEach((r) => {
    r.addEventListener('change', segarkan);
  });
  if (el('btnTambahPaket')) {
    el('btnTambahPaket').addEventListener('click', () => kartuPaket());
    (window.DOK_AWAL_PAKET || []).forEach(kartuPaket);
  }

  // Item awal hanya ada saat Duplikat/Revisi; di luar itu satu baris kosong.
  const awalItem = window.DOK_AWAL_ITEM || [];
  if (awalItem.length) awalItem.forEach(barisBaru);
  else barisBaru();
  segarkan();
})();

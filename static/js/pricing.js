/* pricing.js — logika halaman Price Comparison.
 *
 * Dipindahkan dari <script> inline di templates/pricing.html supaya bisa
 * bertambah tanpa membuat templatenya jadi tidak terbaca.
 *
 * Dua bagian:
 *   1. Panen  — konfigurasi + tombol scraping (memakai startJob dari progress.js)
 *   2. Cek Harga — tanya server dari data yang SUDAH dipanen, tanpa browser.
 *      Mengubah modal atau persentase biaya tidak boleh memicu scraping ulang;
 *      user akan mengutak-atik angka itu berkali-kali.
 */

/* ── Util ── */

function rupiah(n) {
  if (n === null || n === undefined || n === '' || isNaN(n)) return '-';
  return 'Rp ' + Math.round(n).toLocaleString('id-ID');
}

function bacaLokal(k, awal) {
  try { const v = localStorage.getItem('pricing:' + k); return v === null ? awal : v; } catch (e) { return awal; }
}
function tulisLokal(k, v) {
  try { localStorage.setItem('pricing:' + k, v); } catch (e) { /* abaikan */ }
}

function angkaDari(id) {
  const v = (document.getElementById(id).value || '').replace(/[^\d,.-]/g, '')
    .replace(/\./g, '').replace(',', '.');
  return v === '' ? null : parseFloat(v);
}

/* ── Konfigurasi panen ── */

function switchMode(mode) {
  const showStores = (mode === 'toko' || mode === 'keyword_toko');
  document.getElementById('sectionProduk').style.display = mode === 'produk' ? 'block' : 'none';
  document.getElementById('sectionToko').style.display = showStores ? 'block' : 'none';
  document.getElementById('sectionKwToko').style.display = mode === 'keyword_toko' ? 'block' : 'none';
  document.getElementById('sectionVarian').style.display = showStores ? 'block' : 'none';
  // Varian default aktif untuk Keyword + Toko (produknya sedikit & spesifik),
  // nonaktif untuk Pilih Toko (bisa ratusan produk = ratusan halaman).
  const cb = document.getElementById('bacaVarian');
  if (cb) cb.checked = bacaLokal('varian:' + mode, mode === 'keyword_toko' ? '1' : '0') === '1';
  // "Semua produk" hanya berlaku untuk mode toko; di Cari Produk angka Max dipakai.
  document.getElementById('semuaWrap').style.display = showStores ? 'block' : 'none';
  toggleSemua(document.getElementById('semuaProduk'));
  if (showStores) { loadStores(); muatGrup(); }
}

function modeAktif() {
  return document.querySelector('input[name="mode"]:checked').value;
}

function semuaAktif() {
  const m = modeAktif();
  return (m === 'toko' || m === 'keyword_toko') && document.getElementById('semuaProduk').checked;
}

function toggleSemua(cb) {
  const aktif = semuaAktif();
  document.getElementById('maxPriceResults').disabled = aktif;
  document.getElementById('semuaInfo').style.display = (cb && cb.checked) ? 'block' : 'none';
}

/* ── Metode median (dua select disinkronkan) ── */

function metodeMedian() {
  const el = document.querySelector('.metode-median');
  return el ? el.value : 'termurah';
}

function setMetode(v) {
  document.querySelectorAll('.metode-median').forEach(el => { el.value = v; });
  tulisLokal('metode', v);
}

function toggleProxy(cb) {
  document.getElementById('proxySection').style.display = cb.checked ? 'block' : 'none';
}

function switchEngine(engine) {
  document.getElementById('chromePanel').style.display = engine === 'my_chrome' ? 'block' : 'none';
  if (engine === 'my_chrome') checkChromeStatus();
}

function launchChrome(btn) {
  btn.disabled = true;
  btn.innerHTML = '<span class="spinner-border spinner-border-sm me-1"></span>Membuka...';
  fetch('/pricing/launch-chrome', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: '{}'})
    .then(r => r.json()).then(d => {
      btn.disabled = false;
      btn.innerHTML = '<i class="bi bi-box-arrow-up-right me-1"></i>Buka Chrome Scraping';
      if (!d.ok) { alert(d.error || 'Gagal membuka Chrome'); return; }
      setTimeout(checkChromeStatus, 2500);
    }).catch(() => { btn.disabled = false; });
}

function checkChromeStatus() {
  const el = document.getElementById('chromeStatus');
  el.className = 'badge bg-secondary'; el.textContent = 'Status: mengecek...';
  fetch('/pricing/chrome-status').then(r => r.json()).then(d => {
    if (d.connected) { el.className = 'badge bg-success'; el.textContent = '✓ Terhubung (port ' + d.port + ')'; }
    else { el.className = 'badge bg-danger'; el.textContent = '✗ Belum terhubung — klik "Buka Chrome Scraping"'; }
  });
}

/* ── Database toko ── */

let STORES = [];
// Centang toko bertahan walau daftar dimuat ulang (setelah edit/tandai milik).
let TERCENTANG = new Set();

function loadStores() {
  TERCENTANG = new Set(Array.from(document.querySelectorAll('.store-cb:checked')).map(c => c.value));
  fetch('/pricing/stores').then(r => r.json()).then(data => {
    STORES = data.stores || [];
    const el = document.getElementById('storeList');
    if (!el) return;
    if (!STORES.length) {
      el.innerHTML = '<div class="text-muted small">Belum ada toko. Tambah di bawah.</div>';
      renderKepalaToko();
      return;
    }
    let html = '';
    ['tokopedia', 'shopee'].forEach(plat => {
      const group = STORES.filter(s => s.platform === plat);
      if (!group.length) return;
      html += `<div class="fw-bold small text-uppercase text-muted mt-1">${plat === 'tokopedia' ? '🟢 Tokopedia' : '🛒 Shopee'}</div>`;
      group.forEach(s => {
        // Penanda toko sendiri ditampilkan sebagai badge yang bisa diklik:
        // penandaan inilah yang menentukan baris mana dikeluarkan dari
        // statistik pasar, jadi harus terlihat dan bisa dibetulkan sekali klik.
        const own = s.is_own ? 1 : 0;
        const badge = own
          ? '<span class="badge bg-primary ms-1" style="font-size:.6rem">TOKO SAYA</span>'
          : '<span class="badge bg-light text-muted ms-1" style="font-size:.6rem">pesaing</span>';
        const galat = s.last_error
          ? `<i class="bi bi-exclamation-triangle-fill text-warning ms-1" style="font-size:.75rem"
               title="Panen terakhir gagal: ${escapeHtml(s.last_error.slice(0, 300))}"></i>` : '';
        const dicentang = TERCENTANG.has(s.id) ? 'checked' : '';
        html += `<div class="store-row" data-id="${escapeHtml(s.id)}">
          <div class="form-check d-flex align-items-center">
            <input class="form-check-input store-cb" type="checkbox" value="${escapeHtml(s.id)}" id="cb_${escapeHtml(s.id)}" ${dicentang}>
            <label class="form-check-label flex-grow-1 ms-1" for="cb_${escapeHtml(s.id)}">${escapeHtml(s.nama)}
              <a href="${escapeHtml(s.url)}" target="_blank" rel="noopener" class="text-muted ms-1" style="font-size:.7rem">↗</a>${galat}</label>
            <button class="btn btn-sm py-0 px-1 border-0" type="button"
                    title="Klik untuk menandai toko sendiri / pesaing"
                    onclick="toggleOwn('${s.id}', ${own ? 0 : 1})">${badge}</button>
            <button class="btn btn-sm text-primary py-0 px-1" type="button" title="Edit toko"
                    onclick="editStore('${s.id}')"><i class="bi bi-pencil"></i></button>
            <button class="btn btn-sm text-danger py-0 px-1" type="button" title="Hapus"
                    onclick="delStore('${s.id}')"><i class="bi bi-trash"></i></button>
          </div>
          <div class="store-edit"></div>
        </div>`;
      });
    });
    el.innerHTML = html;
    renderKepalaToko();
  });
}

/* ── Pilih semua toko ── */

function tokoTercentang() {
  return Array.from(document.querySelectorAll('.store-cb:checked')).map(c => c.value);
}

function renderKepalaToko() {
  const head = document.getElementById('storeHead');
  if (!head) return;
  const n = STORES.length;
  if (!n) { head.innerHTML = ''; return; }
  const plats = ['tokopedia', 'shopee'].filter(p => STORES.some(s => s.platform === p));
  const tautan = plats.length > 1 ? plats.map(p =>
    `<a href="#" class="text-decoration-none" onclick="centangPlatform('${p}'); return false;">semua ${p === 'tokopedia' ? 'Tokopedia' : 'Shopee'}</a>`
  ).join(' · ') : '';
  head.innerHTML = `
    <div class="form-check mb-0">
      <input class="form-check-input" type="checkbox" id="cbSemuaToko" onchange="centangSemuaToko(this.checked)">
      <label class="form-check-label" for="cbSemuaToko">Pilih semua (${n} toko)</label>
    </div>
    ${tautan ? `<span class="text-muted">|</span> ${tautan}` : ''}
    <span class="ms-auto text-muted" id="storeCounter"></span>`;
  perbaruiPenghitung();
}

function perbaruiPenghitung() {
  const semua = document.querySelectorAll('.store-cb');
  const n = tokoTercentang().length;
  const el = document.getElementById('storeCounter');
  if (el) el.textContent = `${n} dari ${semua.length} dipilih`;
  const cb = document.getElementById('cbSemuaToko');
  if (cb) {
    cb.checked = semua.length > 0 && n === semua.length;
    cb.indeterminate = n > 0 && n < semua.length;
  }
}

function centangSemuaToko(nyala) {
  document.querySelectorAll('.store-cb').forEach(c => { c.checked = nyala; });
  perbaruiPenghitung();
}

function centangPlatform(plat) {
  const ids = new Set(STORES.filter(s => s.platform === plat).map(s => s.id));
  document.querySelectorAll('.store-cb').forEach(c => { c.checked = ids.has(c.value); });
  perbaruiPenghitung();
}

function centangToko(ids) {
  const set = new Set(ids || []);
  document.querySelectorAll('.store-cb').forEach(c => { c.checked = set.has(c.value); });
  perbaruiPenghitung();
}

document.addEventListener('change', ev => {
  if (ev.target && ev.target.classList && ev.target.classList.contains('store-cb')) perbaruiPenghitung();
});

/* ── Grup toko + saran kata kunci ── */

let GRUP = [];

function grupTerpilih() {
  const id = document.getElementById('grupPilih').value;
  return GRUP.find(g => String(g.id) === id) || null;
}

function statusGrup(html) {
  const el = document.getElementById('grupStatus');
  if (el) el.innerHTML = html || '';
}

function muatGrup(pilihId) {
  return fetch('/pricing/grup').then(r => r.json()).then(d => {
    GRUP = d.grup || [];
    const sel = document.getElementById('grupPilih');
    if (!sel) return;
    const lama = pilihId !== undefined ? String(pilihId) : sel.value;
    sel.innerHTML = '<option value="">— tanpa grup —</option>' + GRUP.map(g =>
      `<option value="${g.id}">${escapeHtml(g.nama)} (${g.store_ids.length} toko · ${g.kata_kunci.length} kata kunci)</option>`
    ).join('');
    sel.value = GRUP.some(g => String(g.id) === lama) ? lama : '';
    tombolGrup();
  }).catch(() => {});
}

function tombolGrup() {
  const ada = !!grupTerpilih();
  document.getElementById('grupHapusBtn').disabled = !ada;
  document.getElementById('grupPerbaruiBtn').disabled = !ada;
}

function kataKunciSekarang() {
  return (document.getElementById('kwToko').value || '').split(/[,;\n]+/)
    .map(k => k.trim()).filter(Boolean);
}

function pilihGrup(id) {
  tombolGrup();
  statusGrup('');
  const g = grupTerpilih();
  if (!g) return;
  centangToko(g.store_ids);
  if (g.kata_kunci.length) {
    // Grup berkata kunci dijalankan sebagai Keyword + Toko.
    if (modeAktif() !== 'keyword_toko') {
      // switchMode memuat ulang daftar toko; centang di atas ikut dipertahankan
      // karena loadStores menyimpan centang yang ada sebelum memuat ulang.
      document.getElementById('modeKwToko').checked = true;
      switchMode('keyword_toko');
    }
    document.getElementById('kwToko').value = g.kata_kunci.join(', ');
  }
  statusGrup(`<span class="text-success">✓ ${g.store_ids.length} toko dicentang` +
    (g.kata_kunci.length ? `, kata kunci: ${escapeHtml(g.kata_kunci.join(', '))}` : '') + '</span>');
}

function kirimGrup(body) {
  return fetch('/pricing/grup', {
    method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)
  }).then(r => r.json());
}

function simpanGrupBaru() {
  const ids = tokoTercentang();
  if (!ids.length) { statusGrup('<span class="text-danger">Centang dulu toko-toko untuk grup ini.</span>'); return; }
  const nama = (prompt('Nama grup (mis. VGA, Processor):') || '').trim();
  if (!nama) return;
  kirimGrup({nama, store_ids: ids, kata_kunci: kataKunciSekarang()}).then(d => {
    if (!d.ok) { statusGrup(`<span class="text-danger">${escapeHtml(d.error || 'Gagal')}</span>`); return; }
    muatGrup(d.grup.id).then(() => statusGrup(`<span class="text-success">✓ Grup '${escapeHtml(d.grup.nama)}' disimpan.</span>`));
  });
}

function perbaruiGrup() {
  const g = grupTerpilih();
  if (!g) return;
  const ids = tokoTercentang();
  if (!ids.length) { statusGrup('<span class="text-danger">Tidak ada toko dicentang.</span>'); return; }
  kirimGrup({id: g.id, nama: g.nama, store_ids: ids, kata_kunci: kataKunciSekarang()}).then(d => {
    if (!d.ok) { statusGrup(`<span class="text-danger">${escapeHtml(d.error || 'Gagal')}</span>`); return; }
    muatGrup(g.id).then(() => statusGrup(`<span class="text-success">✓ Grup '${escapeHtml(g.nama)}' diperbarui
      (${d.grup.store_ids.length} toko, ${d.grup.kata_kunci.length} kata kunci).</span>`));
  });
}

function hapusGrup() {
  const g = grupTerpilih();
  if (!g || !confirm(`Hapus grup '${g.nama}'? Tokonya tidak ikut terhapus.`)) return;
  fetch('/pricing/grup/hapus', {
    method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({id: g.id})
  }).then(r => r.json()).then(() => muatGrup('').then(() => statusGrup('Grup dihapus.')));
}

function saranKataKunci() {
  const g = grupTerpilih();
  const box = document.getElementById('saranBox');
  if (modeAktif() !== 'keyword_toko') {
    document.getElementById('modeKwToko').checked = true;
    switchMode('keyword_toko');
  }
  const ids = tokoTercentang();
  let nama = g ? g.nama : '';
  if (!nama && !kataKunciSekarang().length) {
    nama = (prompt('Saran untuk kategori apa? (mis. VGA, processor, memory)') || '').trim();
    if (!nama) return;
  }
  box.style.display = 'block';
  box.innerHTML = '<span class="small text-muted"><span class="spinner-border spinner-border-sm me-1"></span>Mencari saran...</span>';
  fetch('/pricing/grup/saran', {
    method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({nama, store_ids: ids.length ? ids : (g ? g.store_ids : []), kata_kunci: kataKunciSekarang()})
  }).then(r => r.json()).then(d => {
    if (!d.ok) { box.innerHTML = `<span class="small text-danger">${escapeHtml(d.error || 'Gagal')}</span>`; return; }
    if (!d.saran.length) {
      box.innerHTML = `<span class="small text-muted">Belum ada saran${nama ? ` untuk '${escapeHtml(nama)}'` : ''} —
        panen toko-toko ini sekali dulu (mode Pilih Toko), lalu coba lagi.</span>`;
      return;
    }
    const judul = {seri: 'Seri', model: 'Model', spek: 'Spesifikasi', etalase: 'Dari nama etalase'};
    const per = {};
    d.saran.forEach(s => { (per[s.jenis] = per[s.jenis] || []).push(s); });
    let html = `<div class="small text-muted mb-1">Saran${nama ? ` untuk <strong>${escapeHtml(nama)}</strong>` : ''}
      (klik untuk menambah ke kolom kata kunci):</div>`;
    Object.keys(per).forEach(j => {
      html += `<div class="mb-1"><span class="small text-muted me-1">${judul[j] || j}:</span>` +
        per[j].map(s => `<button type="button" class="btn btn-sm btn-outline-secondary py-0 px-2 me-1 mb-1 chip-saran"
            data-kata="${escapeHtml(s.kata)}" onclick="tambahKata(this)"
            title="${s.n_produk} produk di ${s.n_toko} toko">${escapeHtml(s.kata)}
            <span class="text-muted" style="font-size:.7rem">· ${s.n_produk} produk · ${s.n_toko} toko</span></button>`).join('') +
        '</div>';
    });
    box.innerHTML = html;
  }).catch(() => { box.innerHTML = '<span class="small text-danger">Tidak bisa menghubungi server.</span>'; });
}

function tambahKata(btn) {
  const kata = btn.getAttribute('data-kata');
  const ada = kataKunciSekarang();
  if (!ada.some(k => k.toLowerCase() === kata.toLowerCase())) ada.push(kata);
  document.getElementById('kwToko').value = ada.join(', ');
  btn.classList.remove('btn-outline-secondary');
  btn.classList.add('btn-secondary');
  btn.disabled = true;
}

function editStore(id) {
  const s = STORES.find(x => x.id === id);
  const row = document.querySelector(`.store-row[data-id="${CSS.escape(id)}"] .store-edit`);
  if (!s || !row) return;
  if (row.innerHTML) { row.innerHTML = ''; return; }   // klik lagi = tutup
  row.innerHTML = `<div class="p-2 bg-light rounded my-1 border">
      <div class="row g-1 mb-1">
        <div class="col-4">
          <select class="form-select form-select-sm ed-platform">
            <option value="tokopedia" ${s.platform === 'tokopedia' ? 'selected' : ''}>Tokopedia</option>
            <option value="shopee" ${s.platform === 'shopee' ? 'selected' : ''}>Shopee</option>
          </select>
        </div>
        <div class="col-8"><input type="text" class="form-control form-control-sm ed-nama"
             placeholder="Nama toko" value="${escapeHtml(s.nama || '')}"></div>
      </div>
      <input type="text" class="form-control form-control-sm mb-1 ed-url"
             placeholder="URL / username toko" value="${escapeHtml(s.url || '')}">
      <div class="form-check form-switch mb-1">
        <input class="form-check-input ed-own" type="checkbox" id="edOwn_${escapeHtml(id)}" ${s.is_own ? 'checked' : ''}>
        <label class="form-check-label small" for="edOwn_${escapeHtml(id)}">Toko saya sendiri</label>
      </div>
      <div class="small text-muted mb-1" style="font-size:.7rem">Mengganti URL membuat toko di-resolve ulang
        saat panen berikutnya. Produk & riwayat harga yang sudah tersimpan tetap ada.</div>
      <div class="d-flex gap-1">
        <button class="btn btn-sm btn-primary flex-grow-1" type="button" onclick="simpanEdit('${id}')">
          <i class="bi bi-save me-1"></i>Simpan</button>
        <button class="btn btn-sm btn-outline-secondary" type="button" onclick="editStore('${id}')">Batal</button>
      </div>
      <div class="ed-status small mt-1"></div>
    </div>`;
}

function simpanEdit(id) {
  const box = document.querySelector(`.store-row[data-id="${CSS.escape(id)}"] .store-edit`);
  if (!box) return;
  const st = box.querySelector('.ed-status');
  const body = {
    id: id,
    platform: box.querySelector('.ed-platform').value,
    nama: box.querySelector('.ed-nama').value.trim(),
    url: box.querySelector('.ed-url').value.trim(),
    is_own: box.querySelector('.ed-own').checked,
  };
  if (!body.url) { st.innerHTML = '<span class="text-danger">URL / username wajib diisi.</span>'; return; }
  fetch('/pricing/stores/update', {
    method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)
  }).then(r => r.json()).then(d => {
    if (!d.ok) { st.innerHTML = `<span class="text-danger">${escapeHtml(d.error || 'Gagal')}</span>`; return; }
    loadStores();
  }).catch(() => { st.innerHTML = '<span class="text-danger">Tidak bisa menghubungi server.</span>'; });
}

function toggleOwn(id, isOwn) {
  fetch('/pricing/stores/own', {
    method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({id: id, is_own: !!isOwn})
  }).then(r => r.json()).then(() => loadStores());
}

function addStore() {
  const platform = document.getElementById('newStorePlatform').value;
  const nama = document.getElementById('newStoreNama').value.trim();
  const url = document.getElementById('newStoreUrl').value.trim();
  const isOwn = document.getElementById('newStoreOwn').checked;
  const st = document.getElementById('addStoreStatus');
  if (!url) { st.innerHTML = '<span class="text-danger">URL / username wajib diisi.</span>'; return; }
  fetch('/pricing/stores', {
    method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({platform, nama, url, is_own: isOwn})
  }).then(r => r.json()).then(d => {
    if (d.ok) {
      st.innerHTML = '<span class="text-success">✓ Toko ditambahkan.</span>';
      document.getElementById('newStoreNama').value = '';
      document.getElementById('newStoreUrl').value = '';
      document.getElementById('newStoreOwn').checked = false;
      loadStores();
    } else { st.innerHTML = `<span class="text-danger">${escapeHtml(d.error || 'Gagal')}</span>`; }
  });
}

function delStore(id) {
  if (!confirm('Hapus toko ini beserta produk & riwayat harganya?')) return;
  fetch('/pricing/stores/delete', {
    method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({id})
  }).then(r => r.json()).then(() => { loadStores(); muatStatData(); });
}

/* ── Jalankan panen ── */

function runPricing() {
  const mode = document.querySelector('input[name="mode"]:checked').value;
  const engine = document.querySelector('input[name="engine"]:checked').value;
  const params = {
    mode: mode,
    engine: engine,
    // 0 = semua produk yang cocok, lintas halaman (mode toko saja).
    max_results: semuaAktif() ? 0 : (parseInt(document.getElementById('maxPriceResults').value) || 20),
    headless: !document.getElementById('showBrowser').checked,
    use_proxy: document.getElementById('useProxy').checked,
    proxy_server: document.getElementById('proxyServer').value.trim(),
    proxy_username: document.getElementById('proxyUser').value.trim(),
    proxy_password: document.getElementById('proxyPass').value.trim(),
    metode_median: metodeMedian(),
  };

  if (mode === 'produk') {
    const kw = document.getElementById('keyword').value.trim();
    if (!kw) { alert('Masukkan keyword produk terlebih dahulu.'); return; }
    const sources = [];
    if (document.getElementById('srcTokopedia').checked) sources.push('tokopedia');
    if (document.getElementById('srcShopee').checked) sources.push('shopee');
    if (document.getElementById('srcCustom').checked) sources.push('custom');
    if (!sources.length) { alert('Pilih minimal satu sumber data.'); return; }
    Object.assign(params, {
      keyword: kw,
      sources: sources,
      custom_url: document.getElementById('customUrl').value.trim(),
      custom_sel_harga: document.getElementById('customSelHarga').value.trim(),
      custom_sel_nama: document.getElementById('customSelNama').value.trim(),
      use_gemini: document.getElementById('useGemini').checked,
      gemini_api_key: document.getElementById('geminiApiKey').value.trim(),
    });
  } else {
    const ids = Array.from(document.querySelectorAll('.store-cb:checked')).map(c => c.value);
    if (!ids.length) { alert('Pilih minimal satu toko.'); return; }
    params.store_ids = ids;
    params.baca_varian = document.getElementById('bacaVarian').checked;
    if (mode === 'keyword_toko') {
      const kws = kataKunciSekarang();
      if (!kws.length) { alert('Masukkan kata kunci produk terlebih dahulu.'); return; }
      params.keyword = kws.join(', ');
    }
  }

  HASIL_TERAKHIR = null;
  startJob('/pricing/run', params, function (d) {
    if (d && d.filename) HASIL_TERAKHIR = d.filename;
    muatStatData();
  });
}

/* ── Download: popup pilih kolom ── */

let HASIL_TERAKHIR = null;

function bukaDownloadFile(filename) {
  if (typeof ExportPicker === 'undefined') { window.location = '/download/' + filename; return; }
  ExportPicker.buka({
    kunci: 'pricing-v2',
    judul: 'Download hasil perbandingan',
    katalogUrl: '/pricing/export/kolom',
    exportUrl: '/pricing/export',
    pratinjauUrl: '/pricing/export/pratinjau',
    syarat: false,
    payload: () => ({ filename: filename, metode: metodeMedian() }),
    info: () => `File hasil: <strong>${escapeHtml(filename)}</strong>. Pilih salah satu kartu di bawah
      (⭐ = paling enak dibaca), lihat pratinjaunya, lalu Export. Median dihitung antar toko
      (${metodeMedian() === 'termurah' ? 'harga termurah tiap toko' : 'median listing tiap toko'}).`,
  });
}

function bukaDownload(ev) {
  const href = (ev.currentTarget && ev.currentTarget.getAttribute('href')) || '';
  const nama = HASIL_TERAKHIR || decodeURIComponent(href.replace(/^.*\/download\//, ''));
  if (!nama || nama === '#') return true;
  ev.preventDefault();
  bukaDownloadFile(nama);
  return false;
}

/* ── Cek Harga ── */

let CEK_KUNCI = null;

function muatStatData() {
  fetch('/pricing/data').then(r => r.json()).then(d => {
    const el = document.getElementById('cekStatProduk');
    if (!el || !d.ok) return;
    const s = d.stats;
    el.textContent = `${s.produk} produk · ${s.toko} toko`;
  }).catch(() => {});
}

/* Panen bertarget: buka browser, cari produk ini di etalase toko pembanding.
 * Sengaja terpisah dari "Cek Harga" — yang itu instan dan hanya membaca DB. */
function cariDiToko() {
  const kueri = document.getElementById('cekKueri').value.trim();
  if (!kueri) {
    document.getElementById('cekHasil').innerHTML =
      '<div class="text-danger small">Ketik dulu nama produknya.</div>';
    return;
  }
  const ids = Array.from(document.querySelectorAll('.store-cb:checked')).map(c => c.value);
  const engineEl = document.querySelector('input[name="engine"]:checked');
  const showEl = document.getElementById('showBrowser');
  startJob('/pricing/cari-toko', {
    kueri: kueri,
    store_ids: ids.length ? ids : null,
    engine: engineEl ? engineEl.value : 'camoufox',
    headless: showEl ? !showEl.checked : false,
  }, function () {
    // Job ini tidak menghasilkan file, jadi progress.js menandainya
    // "⚠ Tanpa hasil". Untuk alur ini itu keliru — hasilnya ada, cuma di DB.
    const st = document.getElementById('statusBadge');
    if (st) { st.textContent = '✅ Selesai'; st.className = 'badge bg-success'; }
    const bar = document.getElementById('progressBar');
    if (bar) bar.className = 'progress-bar bg-success';
    const run = document.getElementById('runBtn');
    if (run) run.innerHTML = '<i class="bi bi-play-fill me-2"></i>Panen Harga';
    muatStatData();
    cekHarga();
  });
}

function cekHarga(kunci) {
  const kueri = document.getElementById('cekKueri').value.trim();
  const hasil = document.getElementById('cekHasil');
  if (!kueri) { hasil.innerHTML = '<div class="text-danger small">Ketik dulu nama produknya.</div>'; return; }
  CEK_KUNCI = (typeof kunci === 'string') ? kunci : null;

  hasil.innerHTML = '<div class="text-muted small"><span class="spinner-border spinner-border-sm me-2"></span>Menghitung...</div>';
  fetch('/pricing/cek', {
    method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({
      kueri: kueri,
      kunci: CEK_KUNCI,
      modal: angkaDari('cekModal'),
      metode: metodeMedian(),
      fee_persen: angkaDari('cekFee'),
      biaya_tetap: angkaDari('cekTetap'),
      margin_target: angkaDari('cekMargin'),
    })
  }).then(r => r.json()).then(renderCek)
    .catch(e => { hasil.innerHTML = `<div class="text-danger small">Gagal: ${escapeHtml(String(e))}</div>`; });
}

function cekHargaUlang() {
  // Dipanggil saat metode median diganti dari panel Cek Harga: hitung ulang
  // dari DB, tanpa membuka browser.
  if (document.getElementById('cekKueri').value.trim() && document.getElementById('cekHasil').innerHTML)
    cekHarga(CEK_KUNCI);
}

function badgePerubahan(r) {
  if (!r.perubahan) return '';
  const naik = r.perubahan > 0;
  const tgl = r.tgl_harga_sebelumnya ? ` (sebelumnya ${rupiah(r.harga_sebelumnya)}, ${r.tgl_harga_sebelumnya.slice(0, 10)})` : '';
  return `<span class="badge ${naik ? 'bg-danger-subtle text-danger-emphasis' : 'bg-success-subtle text-success-emphasis'} ms-1"
            title="${naik ? 'Naik' : 'Turun'} ${rupiah(Math.abs(r.perubahan))}${escapeHtml(tgl)}">
            ${naik ? '▲' : '▼'} ${rupiah(Math.abs(r.perubahan)).replace('Rp ', '')}</span>`;
}

function lihatRiwayat(btn, key) {
  const tr = btn.closest('tr');
  const lanjut = tr.nextElementSibling;
  if (lanjut && lanjut.classList.contains('riwayat-row')) { lanjut.remove(); return; }
  const baris = document.createElement('tr');
  baris.className = 'riwayat-row';
  baris.innerHTML = '<td colspan="5" class="bg-light small text-muted">Memuat riwayat...</td>';
  tr.after(baris);
  fetch('/pricing/riwayat?product_key=' + encodeURIComponent(key)).then(r => r.json()).then(d => {
    const r = (d.riwayat || []);
    if (!r.length) { baris.firstChild.textContent = 'Belum ada riwayat harga.'; return; }
    baris.firstChild.innerHTML = '<div class="fw-bold mb-1">Riwayat harga (dicatat saat berubah)</div>'
      + '<div class="d-flex flex-wrap gap-2">' + r.slice(0, 12).map((x, i) => {
        const sebelum = r[i + 1];
        const arah = sebelum ? (x.harga > sebelum.harga ? '▲' : x.harga < sebelum.harga ? '▼' : '') : '';
        return `<span class="border rounded px-2 py-1 bg-white">${escapeHtml((x.captured_at || '').slice(0, 16))}
                <strong class="ms-1">${rupiah(x.harga)}</strong> ${arah}</span>`;
      }).join('') + '</div>';
  }).catch(() => { baris.firstChild.textContent = 'Gagal memuat riwayat.'; });
}

function renderCek(d) {
  const varianEl = document.getElementById('cekVarian');
  const el = document.getElementById('cekHasil');
  if (!d.ok) {
    varianEl.innerHTML = '';
    el.innerHTML = `<div class="alert alert-warning py-2 small mb-0">${escapeHtml(d.error || 'Gagal')}</div>`;
    return;
  }

  // ── Disambiguasi varian ──
  // "intel 7 gen 12" sah cocok ke 12700K, 12700F, dan 12700KF sekaligus.
  // Menggabungkannya jadi satu "harga pasar" akan mencampur produk yang
  // harganya terpaut ratusan ribu, jadi user memilih dulu.
  if (d.varian && d.varian.length > 1) {
    let v = '<div class="small fw-bold mb-1">Ketemu ' + d.varian.length + ' varian — pilih yang kamu maksud:</div>';
    v += '<div class="list-group list-group-flush mb-2" style="max-height:180px;overflow-y:auto">';
    d.varian.forEach(x => {
      v += `<button type="button" class="list-group-item list-group-item-action py-1 px-2 ${x.dipilih ? 'active' : ''}"
              onclick="cekHarga('${x.kunci.replace(/'/g, "\\'")}')">
              <span class="fw-bold">${escapeHtml(x.label)}</span>
              <span class="badge ${x.dipilih ? 'bg-light text-dark' : 'bg-secondary'} ms-1">${x.n_toko} toko</span>
              ${x.punya_sendiri ? '<span class="badge bg-info ms-1">ada produk kita</span>' : ''}
              <span class="float-end small">${rupiah(x.harga_min)} – ${rupiah(x.harga_maks)}</span>
            </button>`;
    });
    v += '</div>';
    varianEl.innerHTML = v;
  } else {
    varianEl.innerHTML = '';
  }

  const s = d.statistik || {};
  const kelasKeyakinan = {
    'BAIK': 'success', 'LEMAH': 'warning', 'SEBARAN LEBAR': 'warning', 'KOSONG': 'danger'
  }[d.keyakinan.tingkat] || 'secondary';

  let h = `<div class="d-flex justify-content-between align-items-center mb-2">
      <h6 class="fw-bold mb-0">${escapeHtml(d.label || d.kueri)}</h6>
      <span class="badge bg-${kelasKeyakinan}">${escapeHtml(d.keyakinan.tingkat)}</span>
    </div>
    <div class="small text-muted mb-2">${escapeHtml(d.keyakinan.alasan)}</div>`;

  if (!s.n) {
    el.innerHTML = h + (d.catatan || []).map(c =>
      `<div class="alert alert-warning py-2 small mb-0">${escapeHtml(c)}</div>`).join('');
    return;
  }

  // ── Stat tiles ──
  h += '<div class="row g-2 mb-3">';
  [['Termurah', s.min, 'success'], ['Median antar toko', s.median, 'primary'],
   ['Termahal', s.maks, 'secondary'],
   ['Pembanding', s.n + ' toko' + (s.n_listing && s.n_listing !== s.n ? ` · ${s.n_listing} listing` : ''), 'dark']
  ].forEach(([label, nilai, warna]) => {
    const teks = (typeof nilai === 'number') ? rupiah(nilai) : nilai;
    h += `<div class="col-3"><div class="stat-card border-${warna}" style="border-left:4px solid">
            <div class="stat-label">${label}</div>
            <div class="fw-bold" style="font-size:1rem;color:#1a3a5c">${teks}</div>
          </div></div>`;
  });
  h += '</div>';

  // ── Harga wakil tiap toko (dasar median) ──
  if (s.per_toko && s.per_toko.length) {
    h += `<div class="small mb-2"><span class="text-muted">Harga tiap toko
      (${escapeHtml(d.metode_label || '')}):</span> ` + s.per_toko.map(t =>
        `<span class="badge bg-light text-dark border ms-1">${escapeHtml(t.toko || '')}
           <strong>${rupiah(t.harga)}</strong>${t.harga === s.median ? ' · median' : ''}</span>`).join('') + '</div>';
  }

  // ── Status per toko ──
  // "Toko ini tidak menjualnya" itu jawaban yang sah, tapi hanya kalau
  // dikatakan. Kalau tokonya cuma hilang dari tabel, user tidak bisa
  // membedakannya dari panen yang gagal.
  if (d.toko_status && d.toko_status.length) {
    h += '<div class="d-flex flex-wrap gap-1 mb-3">';
    d.toko_status.forEach(t => {
      const warna = t.punya ? 'success' : (t.n_produk_tersimpan ? 'secondary' : 'warning');
      const ikon = t.punya ? 'check-circle' : (t.n_produk_tersimpan ? 'dash-circle' : 'question-circle');
      const ket = t.punya ? 'punya produk ini'
        : (t.n_produk_tersimpan ? 'tidak menjual produk ini'
                                : 'belum pernah dipanen');
      h += `<span class="badge bg-${warna}-subtle text-${warna}-emphasis border border-${warna}-subtle"
              title="${escapeHtml(ket)} · ${t.n_produk_tersimpan} produk tersimpan">
              <i class="bi bi-${ikon} me-1"></i>${escapeHtml(t.nama || '')}
              ${t.is_own ? '<span class="badge bg-primary ms-1" style="font-size:.55rem">KITA</span>' : ''}
            </span>`;
    });
    h += '</div>';
  }

  // ── Posisi harga kita ──
  if (!d.harga_kita && s.n) {
    h += `<div class="alert alert-info py-2 small mb-3">
        <i class="bi bi-lightbulb me-1"></i>
        <strong>Belum dijual di toko kamu.</strong> Angka di bawah adalah rentang
        harga masuk yang wajar kalau mau mulai menjualnya.
      </div>`;
  }
  if (d.harga_kita) {
    const v = d.verdict || d.posisi;
    h += `<div class="d-flex align-items-center gap-2 mb-3 p-2 rounded" style="background:#f6f9fc">
        <div class="harga-badge harga-${(v || '').replace(/\s+/g, '_')}">${rupiah(d.harga_kita)}</div>
        <div class="small">
          <div class="fw-bold">${escapeHtml(v || '')}</div>
          <div class="text-muted">${escapeHtml(d.peringkat || '')} ·
            ${d.selisih_median > 0 ? '+' : ''}${d.selisih_median_persen}% vs median</div>
        </div>`;
    if (d.laba_kita !== undefined) {
      h += `<div class="ms-auto text-end small">
              <div class="text-muted">laba/unit</div>
              <div class="fw-bold ${d.laba_kita < 0 ? 'text-danger' : 'text-success'}">
                ${rupiah(d.laba_kita)} (${d.margin_kita}%)</div>
            </div>`;
    }
    h += '</div>';
  }

  // ── Band rekomendasi ──
  h += '<div class="row g-2 mb-3">';
  (d.band || []).forEach(b => {
    const warna = b.nama === 'Seimbang' ? 'primary'
      : b.nama === 'Agresif' ? 'success'
      : b.nama === 'Harga Impas Minimum' ? 'danger' : 'secondary';
    const lebar = (d.band.length === 1) ? 12 : 4;
    h += `<div class="col-md-${lebar}">
      <div class="card h-100 border-${warna}">
        <div class="card-header bg-${warna} text-white py-1 px-2 small fw-bold">${escapeHtml(b.nama)}</div>
        <div class="card-body p-2">
          <div class="fw-bold mb-2" style="font-size:1.25rem;color:#1a3a5c">${escapeHtml(b.harga_tampil)}</div>
          <table class="table table-sm mb-2" style="font-size:.75rem">
            <tr><td class="text-muted ps-0">Potongan ${d.biaya.fee_persen}%</td>
                <td class="text-end pe-0 text-danger">−${rupiah(b.potongan)}</td></tr>
            <tr><td class="text-muted ps-0">Biaya tetap</td>
                <td class="text-end pe-0 text-danger">−${rupiah(b.biaya_tetap)}</td></tr>
            <tr class="border-top"><td class="ps-0 fw-bold">Uang bersih</td>
                <td class="text-end pe-0 fw-bold">${rupiah(b.uang_bersih)}</td></tr>
          </table>
          <div class="p-2 rounded" style="background:#fff8e1;font-size:.75rem">
            <div>Modal harus <strong>di bawah ${rupiah(b.modal_maks_impas)}</strong> supaya tidak rugi</div>
            <div class="text-muted">di bawah ${rupiah(b.modal_maks_margin)} untuk margin
              ${Math.round(d.biaya.margin_target * 100)}%</div>
          </div>`;
    if (b.laba !== undefined) {
      h += `<div class="mt-2 small ${b.laba < 0 ? 'text-danger' : 'text-success'}">
              Laba ${rupiah(b.laba)} (${b.margin_persen}%)</div>`;
    }
    h += `<div class="text-muted mt-2" style="font-size:.7rem">${escapeHtml(b.alasan)}</div>
        </div></div></div>`;
  });
  h += '</div>';

  // ── Catatan ──
  (d.catatan || []).forEach(c => {
    h += `<div class="alert alert-warning py-2 small">${escapeHtml(c)}</div>`;
  });

  // ── Tabel pembanding ──
  h += `<div class="fw-bold small mb-1">Harga pembanding</div>
    <div class="table-responsive"><table class="table table-sm table-hover table-results mb-0" style="font-size:.78rem">
    <thead><tr><th>Toko</th><th>Produk</th><th class="text-end">Harga</th>
    <th class="text-end">Terjual</th><th></th></tr></thead><tbody>`;
  const semua = (d.milik || []).concat(d.rival || []);
  semua.sort((a, b) => (a.harga || 0) - (b.harga || 0));
  semua.forEach(r => {
    const key = (r.product_key || '').replace(/'/g, "\\'");
    h += `<tr class="${r.is_own ? 'table-info' : ''}">
      <td>${escapeHtml(r.toko || r.store_id || '-')}${r.is_own ? ' <span class="badge bg-primary" style="font-size:.55rem">KITA</span>' : ''}</td>
      <td class="text-truncate" style="max-width:260px" title="${escapeHtml(r.nama_produk || '')}">${escapeHtml(r.nama_produk || '')}
        ${r.varian_toko ? `<span class="badge bg-secondary-subtle text-secondary-emphasis ms-1">${escapeHtml(r.varian_toko)}</span>` : ''}</td>
      <td class="text-end fw-bold text-nowrap">${rupiah(r.harga)}${badgePerubahan(r)}</td>
      <td class="text-end text-muted">${escapeHtml(String(r.terjual ?? '-'))}</td>
      <td class="text-nowrap">${r.product_key ? `<a href="#" class="text-muted me-1" title="Riwayat harga"
            onclick="lihatRiwayat(this, '${key}'); return false;"><i class="bi bi-clock-history"></i></a>` : ''}${r.url ? `<a href="${escapeHtml(r.url)}" target="_blank" rel="noopener" class="text-muted">↗</a>` : ''}</td>
    </tr>`;
  });
  h += '</tbody></table></div>';

  el.innerHTML = h;
}

/* ── Init ── */

document.addEventListener('DOMContentLoaded', function () {
  const custom = document.getElementById('srcCustom');
  if (custom) {
    custom.addEventListener('change', function () {
      document.getElementById('customUrlSection').style.display = this.checked ? 'block' : 'none';
    });
  }
  setMetode(bacaLokal('metode', 'termurah'));
  document.querySelectorAll('.metode-median').forEach(el =>
    el.addEventListener('change', () => setMetode(el.value)));
  const varian = document.getElementById('bacaVarian');
  if (varian) varian.addEventListener('change', () => {
    const mode = document.querySelector('input[name="mode"]:checked').value;
    tulisLokal('varian:' + mode, varian.checked ? '1' : '0');
  });
  loadStores();
  muatStatData();
});

/**
 * export-picker.js — Modal "pilih kolom sebelum export" (Leads web, Leads Komponen,
 * Price Comparison).
 *
 * Pemakaian:
 *   ExportPicker.buka({
 *     kunci: 'komponen',                  // nama simpanan pilihan di localStorage
 *     katalogUrl: '/komponen/export/kolom',
 *     exportUrl: '/komponen/export',
 *     payload: () => ({ filter: {...}, keys: [...] }),   // data tambahan ke server
 *     info: () => 'Mengekspor 12 baris terpilih',
 *     syarat: false,                      // sembunyikan "Hanya baris yang punya WA/email"
 *     judul: 'Download hasil',            // judul modal (opsional)
 *     pratinjauUrl: '/pricing/export/pratinjau',   // opsional: tabel "hasilnya seperti ini"
 *   });
 *
 * Katalog boleh menyertakan (semua opsional — export Leads tidak memakainya):
 *   sheet        [{k, label}]                 checkbox sheet Excel
 *   preset_info  {key: {label, ikon, desc, kolom, sheet, baris, urut, rekomendasi}}
 *                → pilihan cepat tampil sebagai KARTU berpenjelasan
 *   preset_awal  preset bawaan saat belum pernah memilih
 *   opsi         [{k, label, awal, pilihan: [{v, label}]}]   dropdown tambahan
 *
 * Pilihan terakhir diingat per halaman, jadi export harian cukup satu klik.
 */
const ExportPicker = (() => {
  let opsi = null, katalog = null, modal = null, presetAktif = null;
  const PRESET_LABEL = {
    nama_wa: 'Nama + WA', nama_wa_email: 'Nama + WA + Email',
    kontak: 'Kontak lengkap', lengkap: 'Semua kolom'
  };

  function simpanan(k) {
    try { return JSON.parse(localStorage.getItem('export:' + k) || 'null'); } catch (e) { return null; }
  }
  function simpan(k, v) {
    try { localStorage.setItem('export:' + k, JSON.stringify(v)); } catch (e) { /* abaikan */ }
  }

  function pastikanModal() {
    if (document.getElementById('exportModal')) return;
    document.body.insertAdjacentHTML('beforeend', `
<div class="modal fade" id="exportModal" tabindex="-1">
  <div class="modal-dialog modal-xl modal-dialog-scrollable">
    <div class="modal-content">
      <div class="modal-header bg-success text-white">
        <h5 class="modal-title"><i class="bi bi-file-earmark-excel me-2"></i><span id="expJudul">Export — pilih kolom</span></h5>
        <button type="button" class="btn-close btn-close-white" data-bs-dismiss="modal"></button>
      </div>
      <div class="modal-body">
        <div id="expInfo" class="alert alert-light border py-2 mb-3" style="font-size:.85rem"></div>
        <div class="mb-3">
          <div class="form-label mb-1 fw-semibold">Pilihan cepat</div>
          <div id="expPreset" class="d-flex flex-wrap gap-1"></div>
        </div>

        <div class="d-flex justify-content-between align-items-center mb-1">
          <div class="form-label mb-0 fw-semibold">Kolom</div>
          <a href="#" id="expTogKolom" class="small text-decoration-none d-none"></a>
        </div>
        <div id="expKolomBox">
          <div class="row g-3" id="expKolom"></div>
        </div>
        <div class="mt-2 p-2 bg-light rounded" style="font-size:.82rem">
          <div class="fw-semibold mb-1">Urutan kolom di file:</div>
          <div id="expUrutan" class="d-flex flex-wrap gap-1"></div>
        </div>

        <div id="expSheetBox" class="mt-3 d-none">
          <div class="form-label mb-1 fw-semibold">Sheet yang ikut di file Excel</div>
          <div id="expSheet" class="d-flex flex-wrap gap-3"></div>
          <div class="form-text">Urutan sheet = urutan dicentang. CSV hanya bisa satu tabel — yang ditulis sheet pertama.</div>
        </div>

        <div class="row g-2 mt-2" id="expOpsi"></div>
        <div class="row g-2 mt-1">
          <div class="col-md-7" id="expWajibBox">
            <label class="form-label mb-1">Hanya baris yang punya</label>
            <select id="expWajib" class="form-select form-select-sm">
              <option value="">Semua baris (tanpa syarat)</option>
              <option value="wa">Nomor WhatsApp</option>
              <option value="email">Email</option>
              <option value="wa_atau_email">WhatsApp atau email</option>
              <option value="wa_dan_email">WhatsApp dan email</option>
            </select>
          </div>
          <div class="col-md-5">
            <label class="form-label mb-1">Format</label>
            <select id="expFormat" class="form-select form-select-sm">
              <option value="xlsx">Excel (.xlsx)</option>
              <option value="csv">CSV (.csv)</option>
            </select>
          </div>
        </div>

        <div id="expPratinjauBox" class="mt-3 d-none">
          <div class="d-flex justify-content-between align-items-center mb-1">
            <div class="fw-semibold"><i class="bi bi-eye me-1"></i>Hasilnya akan seperti ini</div>
            <div id="expPratinjauInfo" class="small text-muted"></div>
          </div>
          <div id="expPratinjau" class="border rounded" style="max-height:260px;overflow:auto"></div>
        </div>
        <div id="expGalat" class="text-danger mt-2 small"></div>
      </div>
      <div class="modal-footer">
        <button type="button" class="btn btn-outline-secondary" data-bs-dismiss="modal">Batal</button>
        <button type="button" class="btn btn-success" id="expJalan">
          <i class="bi bi-download me-1"></i>Export
        </button>
      </div>
    </div>
  </div>
</div>`);
    document.getElementById('expJalan').onclick = jalankan;
    document.getElementById('expFormat').onchange = jadwalPratinjau;
    document.getElementById('expTogKolom').onclick = (e) => {
      e.preventDefault();
      setKolomTerbuka(document.getElementById('expKolomBox').classList.contains('d-none'));
    };
  }

  /* ── Kolom ── */

  function terpilih() {
    // Urutan = urutan dicentang (disimpan di data-urut), bukan urutan tampil.
    return [...document.querySelectorAll('#expKolom input:checked')]
      .sort((a, b) => (+a.dataset.urut) - (+b.dataset.urut))
      .map(i => i.value);
  }

  let penghitung = 0;
  function tandai(kolom) {
    penghitung = 0;
    document.querySelectorAll('#expKolom input').forEach(i => { i.checked = false; i.dataset.urut = ''; });
    (kolom || []).forEach(k => {
      const el = document.querySelector(`#expKolom input[value="${CSS.escape(k)}"]`);
      if (el) { el.checked = true; el.dataset.urut = ++penghitung; }
    });
    tampilUrutan();
  }

  function tampilUrutan() {
    const label = Object.fromEntries(katalog.kolom.map(k => [k.k, k.label]));
    const pilih = terpilih();
    document.getElementById('expUrutan').innerHTML = pilih.length
      ? pilih.map((k, i) => `<span class="badge bg-success">${i + 1}. ${escapeHtml(label[k] || k)}</span>`).join('')
      : '<span class="text-danger">Belum ada kolom dipilih</span>';
  }

  function setKolomTerbuka(buka) {
    const pakaiKartu = !!katalog.preset_info;
    document.getElementById('expKolomBox').classList.toggle('d-none', pakaiKartu && !buka);
    const tog = document.getElementById('expTogKolom');
    tog.classList.toggle('d-none', !pakaiKartu);
    tog.innerHTML = buka ? '<i class="bi bi-chevron-up me-1"></i>Sembunyikan'
                         : '<i class="bi bi-sliders me-1"></i>Atur kolom sendiri';
  }

  /* ── Sheet ── */

  let urutSheet = 0;
  function sheetTerpilih() {
    return [...document.querySelectorAll('#expSheet input:checked')]
      .sort((a, b) => (+a.dataset.urut) - (+b.dataset.urut))
      .map(i => i.value);
  }
  function tandaiSheet(daftar) {
    urutSheet = 0;
    document.querySelectorAll('#expSheet input').forEach(i => { i.checked = false; i.dataset.urut = ''; });
    (daftar || []).forEach(k => {
      const el = document.querySelector(`#expSheet input[value="${CSS.escape(k)}"]`);
      if (el) { el.checked = true; el.dataset.urut = ++urutSheet; }
    });
  }

  /* ── Opsi tambahan (dropdown dari katalog) ── */

  function nilaiOpsi() {
    const hasil = {};
    (katalog.opsi || []).forEach(o => {
      const el = document.getElementById('expOpsi_' + o.k);
      if (el) hasil[o.k] = el.value;
    });
    return hasil;
  }
  function setOpsi(nilai) {
    (katalog.opsi || []).forEach(o => {
      const el = document.getElementById('expOpsi_' + o.k);
      if (el) el.value = (nilai && nilai[o.k]) || o.awal || (o.pilihan[0] || {}).v;
    });
  }

  /* ── Preset ── */

  function tandaiPresetAktif(kunci) {
    presetAktif = kunci;
    document.querySelectorAll('#expPreset [data-p]').forEach(el => {
      const aktif = el.dataset.p === kunci;
      el.classList.toggle('border-success', aktif);
      el.classList.toggle('bg-success-subtle', aktif);
      el.setAttribute('aria-pressed', aktif ? 'true' : 'false');
    });
    const kustom = document.getElementById('expPresetKustom');
    if (kustom) kustom.classList.toggle('d-none', !!kunci);
  }

  function pakaiPreset(kunci) {
    const info = (katalog.preset_info || {})[kunci];
    tandai(katalog.preset[kunci]);
    if (info) {
      if (info.sheet) tandaiSheet(info.sheet);
      setOpsi({ baris: info.baris, urut: info.urut });
    } else {
      // "Nama + WA" tanpa baris yang nomornya kosong — itu yang dimaksud user.
      const wajib = { nama_wa: 'wa', nama_wa_email: 'wa_atau_email' }[kunci] || '';
      document.getElementById('expWajib').value = wajib;
    }
    tandaiPresetAktif(kunci);
    jadwalPratinjau();
  }

  function renderPreset() {
    const urut = katalog.urutan_preset || Object.keys(katalog.preset);
    const info = katalog.preset_info;
    const box = document.getElementById('expPreset');
    if (!info) {
      const labelPreset = Object.assign({}, PRESET_LABEL, katalog.preset_label || {});
      box.className = 'd-flex flex-wrap gap-1';
      box.innerHTML = urut.map(p =>
        `<button type="button" class="btn btn-outline-success btn-sm" data-p="${p}">${escapeHtml(labelPreset[p] || p)}</button>`
      ).join('');
    } else {
      const labelSheet = Object.fromEntries((katalog.sheet || []).map(s => [s.k, s.label.split(' (')[0]]));
      box.className = 'row g-2';
      box.innerHTML = urut.map(p => {
        const x = info[p] || {};
        return `<div class="col-12 col-sm-6 col-lg-4">
          <button type="button" class="card h-100 w-100 text-start p-2 border ${x.rekomendasi ? 'border-2' : ''}"
                  data-p="${escapeHtml(p)}" style="cursor:pointer">
            <div class="d-flex align-items-center gap-2 mb-1">
              <i class="bi ${escapeHtml(x.ikon || 'bi-table')} ${x.rekomendasi ? 'text-warning' : 'text-success'}"></i>
              <span class="fw-semibold small">${escapeHtml(x.label || p)}</span>
              ${x.rekomendasi ? '<span class="badge bg-warning text-dark ms-auto" style="font-size:.6rem">⭐ Rekomendasi</span>' : ''}
            </div>
            <div class="text-muted" style="font-size:.74rem;line-height:1.3">${escapeHtml(x.desc || '')}</div>
            <div class="mt-1 d-flex flex-wrap gap-1">
              ${(x.sheet || []).map(s => `<span class="badge bg-light text-dark border" style="font-size:.6rem">
                 <i class="bi bi-file-spreadsheet me-1"></i>${escapeHtml(labelSheet[s] || s)}</span>`).join('')}
              <span class="badge bg-light text-muted border" style="font-size:.6rem">${(x.kolom || []).length} kolom</span>
            </div>
          </button>
        </div>`;
      }).join('') + `<div class="col-12 d-none" id="expPresetKustom">
          <span class="badge bg-secondary"><i class="bi bi-pencil me-1"></i>Pilihan kustom</span>
          <span class="small text-muted ms-1">— kolom/opsi diubah manual dari pilihan cepat.</span></div>`;
    }
    box.querySelectorAll('[data-p]').forEach(b => b.onclick = () => pakaiPreset(b.dataset.p));
  }

  function render() {
    const grup = {};
    katalog.kolom.forEach(k => (grup[k.grup] = grup[k.grup] || []).push(k));
    document.getElementById('expKolom').innerHTML = Object.entries(grup).map(([g, isi]) => `
      <div class="col-6 col-md-4 col-lg-2">
        <div class="fw-semibold small text-muted mb-1">${escapeHtml(g)}</div>
        ${isi.map(k => `
          <div class="form-check">
            <input class="form-check-input" type="checkbox" value="${escapeHtml(k.k)}" id="exp_${escapeHtml(k.k)}">
            <label class="form-check-label small" for="exp_${escapeHtml(k.k)}">${escapeHtml(k.label)}</label>
          </div>`).join('')}
      </div>`).join('');
    document.querySelectorAll('#expKolom input').forEach(i => i.onchange = () => {
      i.dataset.urut = i.checked ? ++penghitung : '';
      tampilUrutan();
      tandaiPresetAktif(null);
      jadwalPratinjau();
    });

    renderPreset();

    const sheet = katalog.sheet || [];
    document.getElementById('expSheetBox').classList.toggle('d-none', !sheet.length);
    document.getElementById('expSheet').innerHTML = sheet.map(sh => `
      <div class="form-check">
        <input class="form-check-input" type="checkbox" value="${escapeHtml(sh.k)}" id="expSh_${escapeHtml(sh.k)}">
        <label class="form-check-label small" for="expSh_${escapeHtml(sh.k)}">${escapeHtml(sh.label)}</label>
      </div>`).join('');
    document.querySelectorAll('#expSheet input').forEach(i => i.onchange = () => {
      i.dataset.urut = i.checked ? ++urutSheet : '';
      tandaiPresetAktif(null);
      jadwalPratinjau();
    });

    document.getElementById('expOpsi').innerHTML = (katalog.opsi || []).map(o => `
      <div class="col-md-6">
        <label class="form-label mb-1" for="expOpsi_${escapeHtml(o.k)}">${escapeHtml(o.label)}</label>
        <select class="form-select form-select-sm" id="expOpsi_${escapeHtml(o.k)}">
          ${o.pilihan.map(p => `<option value="${escapeHtml(p.v)}">${escapeHtml(p.label)}</option>`).join('')}
        </select>
      </div>`).join('');
    (katalog.opsi || []).forEach(o => {
      document.getElementById('expOpsi_' + o.k).onchange = () => { tandaiPresetAktif(null); jadwalPratinjau(); };
    });
  }

  /* ── Pratinjau ── */

  let timerPratinjau = null, nomorPratinjau = 0;
  function jadwalPratinjau() {
    if (!opsi || !opsi.pratinjauUrl || !katalog.pratinjau) return;
    clearTimeout(timerPratinjau);
    timerPratinjau = setTimeout(muatPratinjau, 300);
  }

  async function muatPratinjau() {
    const nomor = ++nomorPratinjau;
    const el = document.getElementById('expPratinjau');
    const info = document.getElementById('expPratinjauInfo');
    const kolom = terpilih();
    if (!kolom.length) { el.innerHTML = '<div class="p-2 small text-muted">Pilih minimal satu kolom.</div>'; info.textContent = ''; return; }
    info.innerHTML = '<span class="spinner-border spinner-border-sm"></span>';
    try {
      const r = await fetch(opsi.pratinjauUrl, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(Object.assign({ kolom, sheet: sheetTerpilih() }, nilaiOpsi(),
                                           opsi.payload ? opsi.payload() : {}))
      });
      const d = await r.json();
      if (nomor !== nomorPratinjau) return;          // sudah ada permintaan yang lebih baru
      if (!d.ok) { el.innerHTML = `<div class="p-2 small text-danger">${escapeHtml(d.error || 'Gagal memuat pratinjau')}</div>`; info.textContent = ''; return; }
      const csv = document.getElementById('expFormat').value === 'csv';
      info.innerHTML = `<strong>${d.total}</strong> baris akan diexport` +
        (d.sheet && d.sheet.length ? ' · ' + d.sheet.map((s, i) =>
          `<span class="${csv && i ? 'text-decoration-line-through' : ''}">${escapeHtml(s.label.split(' (')[0])}: ${escapeHtml(s.isi)}</span>`).join(' · ') : '');
      if (!d.total) {
        el.innerHTML = '<div class="p-2 small text-warning">Tidak ada baris yang cocok — ubah "Baris yang ikut".</div>';
        return;
      }
      el.innerHTML = `<table class="table table-sm table-striped mb-0" style="font-size:.75rem">
        <thead class="table-success"><tr>${d.kolom.map(k => `<th class="text-nowrap">${escapeHtml(k)}</th>`).join('')}</tr></thead>
        <tbody>${d.baris.map(b => `<tr>${b.map(v => `<td class="text-nowrap">${escapeHtml(v)}</td>`).join('')}</tr>`).join('')}</tbody>
      </table>` + (d.total > d.baris.length
        ? `<div class="px-2 py-1 small text-muted border-top">… dan ${d.total - d.baris.length} baris lainnya</div>` : '');
    } catch (e) {
      if (nomor === nomorPratinjau) { el.innerHTML = '<div class="p-2 small text-danger">Tidak bisa menghubungi server.</div>'; info.textContent = ''; }
    }
  }

  /* ── Buka & jalankan ── */

  async function buka(o) {
    opsi = o;
    pastikanModal();
    document.getElementById('expGalat').textContent = '';
    document.getElementById('expInfo').innerHTML = o.info ? o.info() : '';
    if (!katalog || katalog._url !== o.katalogUrl) {
      katalog = await (await fetch(o.katalogUrl)).json();
      katalog._url = o.katalogUrl;
      render();
    }
    document.getElementById('expJudul').textContent = o.judul || 'Export — pilih kolom';
    const denganSyarat = o.syarat !== false;
    document.getElementById('expWajibBox').classList.toggle('d-none', !denganSyarat);
    document.getElementById('expPratinjauBox').classList.toggle('d-none', !(o.pratinjauUrl && katalog.pratinjau));

    const lama = simpanan(o.kunci);
    const awal = katalog.preset_awal && katalog.preset[katalog.preset_awal] ? katalog.preset_awal
      : (katalog.preset.nama_wa ? 'nama_wa' : Object.keys(katalog.preset)[0]);
    if (lama && lama.kolom && lama.kolom.length) {
      tandai(lama.kolom);
      tandaiSheet((lama.sheet && lama.sheet.length) ? lama.sheet : (katalog.sheet || []).map(sh => sh.k));
      setOpsi(lama.opsi || {});
      document.getElementById('expWajib').value = denganSyarat ? (lama.wajib || '') : '';
      tandaiPresetAktif(lama.preset && katalog.preset[lama.preset] ? lama.preset : null);
    } else {
      tandaiSheet((katalog.sheet || []).map(sh => sh.k));
      setOpsi({});
      document.getElementById('expWajib').value = denganSyarat ? 'wa' : '';
      pakaiPreset(awal);
    }
    document.getElementById('expFormat').value = lama ? (lama.format || 'xlsx') : 'xlsx';
    // Dengan kartu preset, daftar centang kolom disembunyikan dulu supaya popup
    // tidak menakutkan — tetap bisa dibuka lewat "Atur kolom sendiri".
    setKolomTerbuka(!katalog.preset_info || !presetAktif);
    modal = modal || new bootstrap.Modal(document.getElementById('exportModal'));
    modal.show();
    jadwalPratinjau();
  }

  async function jalankan() {
    const kolom = terpilih();
    const galat = document.getElementById('expGalat');
    if (!kolom.length) { galat.textContent = 'Pilih minimal satu kolom.'; return; }
    const wajib = opsi.syarat === false ? '' : document.getElementById('expWajib').value;
    const format = document.getElementById('expFormat').value;
    const sheet = sheetTerpilih();
    if ((katalog.sheet || []).length && !sheet.length) { galat.textContent = 'Pilih minimal satu sheet.'; return; }
    const tambahan = nilaiOpsi();
    simpan(opsi.kunci, { kolom, wajib, format, sheet, opsi: tambahan, preset: presetAktif });
    const btn = document.getElementById('expJalan');
    btn.disabled = true;
    btn.innerHTML = '<span class="spinner-border spinner-border-sm me-1"></span>Menyiapkan...';
    try {
      const r = await fetch(opsi.exportUrl, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(Object.assign({ kolom, wajib, format, sheet }, tambahan,
                                           opsi.payload ? opsi.payload() : {}))
      });
      const d = await r.json();
      if (!d.ok) { galat.textContent = d.error || 'Export gagal.'; return; }
      window.location = d.url;
      galat.innerHTML = `<span class="text-success">${d.jumlah} baris diekspor.</span>`;
      setTimeout(() => modal.hide(), 800);
    } catch (e) {
      galat.textContent = 'Tidak bisa menghubungi server.';
    } finally {
      btn.disabled = false;
      btn.innerHTML = '<i class="bi bi-download me-1"></i>Export';
    }
  }

  return { buka };
})();

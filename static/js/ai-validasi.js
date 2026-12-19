/**
 * ai-validasi.js — Validasi & cleansing AI untuk semua halaman Leads.
 *
 * Konfigurasi dari templates/_ai_validasi.html (window.AI_KONFIG). Memakai
 * global halaman: FILTER_AKTIF, kunciTerpilih(), barisDari(), escapeHtml(),
 * sambungJob()/stopJob() (progress.js). Route: /ai/<ruang>/... (ai_routes.py).
 */
const AI = (() => {
  const K = window.AI_KONFIG || {};
  const BASE = '/ai/' + K.ruang;
  const el = id => document.getElementById(id);
  const fmt = n => Number(n || 0).toLocaleString('id-ID');
  const LABEL_STATUS = { aktif: 'aktif', tidak_aktif: 'tidak aktif', ada: 'ada (aktivitas tidak terbaca)',
                         tidak_ada: 'tidak ada / mati', tidak_terbaca: 'tidak terbaca (diblokir)', tidak_dicek: 'tidak dicek' };
  const WARNA = { aktif: 'success', tidak_aktif: 'warning', ada: 'info', tidak_ada: 'danger', tidak_terbaca: 'secondary', tidak_dicek: 'secondary' };
  let key = null, modalBukti = null;

  async function kirim(url, body) {
    const r = await fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' },
                                 body: JSON.stringify(body || {}) });
    return r.json();
  }

  // Tombol yang butuh baris tercentang.
  function perbaruiTombol() {
    const n = document.querySelectorAll('.pilih-baris:checked').length;
    document.querySelectorAll('[data-ai-pilih]').forEach(b => b.disabled = !n);
  }
  document.addEventListener('change', e => {
    if (e.target.matches('.pilih-baris, #pilihSemua')) setTimeout(perbaruiTombol, 0);
  });

  function selesai() { el('aiMuatUlang').classList.remove('d-none'); }

  // Detik per lead dari uji 2026-12-18 (3 paralel): ±9 dengan cek IG/FB, ±3 tanpa.
  let detikPerLead = 9;
  fetch(BASE + '/pengaturan').then(r => r.json())
    .then(d => { detikPerLead = String(d.ai_cek_sosmed) === '1' ? 9 : 3; }).catch(() => {});

  /** POST job validasi; body = {keys} atau {filter}, plus batas & ulang. */
  async function mulai(body) {
    const d = await kirim(BASE + '/validasi', body);
    if (!d.job_id) return d.error || 'Tidak bisa memulai validasi.';
    el('aiMuatUlang').classList.add('d-none');
    el('progressSection').classList.remove('d-none');
    sambungJob(d.job_id, selesai);
    el('progressSection').scrollIntoView({ behavior: 'smooth', block: 'center' });
    return '';
  }

  // ─── Dialog validasi & bersihkan ───
  const DJ = (() => {
    let modal = null, keys = [], hitung = { total: 0, belum: 0, sudah: 0 }, tunda = null;
    const isian = [...document.querySelectorAll('.aj-f')];
    const LABEL_FIX = { ai_fix_nama: 'nama', ai_fix_segmen: 'segmen', ai_fix_kota: 'kota & alamat',
                        ai_fix_kontak: 'email/WA tidak valid' };

    const mode = () => el('ajMode').value;
    const tersedia = () => mode() === 'belum' ? hitung.belum : hitung.total;

    /** Filter dari panel Target (nama parameter = form filter halaman). */
    function filterTarget() {
      const f = {};
      (K.filterIkut || []).forEach(k => { if (FILTER_AKTIF[k]) f[k] = FILTER_AKTIF[k]; });
      isian.forEach(i => { if (i.value) f[i.dataset.f] = i.value; });
      if (mode() === 'ragu') f.ai = 'ragu';
      return f;
    }
    const badan = () => keys.length ? { keys } : { filter: filterTarget() };

    function perbarui() {
      const maks = tersedia();
      const n = Math.min(Math.max(parseInt(el('ajJumlah').value, 10) || 0, 0), maks);
      const sumber = keys.length ? `${fmt(keys.length)} lead terpilih` : 'Lead sesuai target';
      el('ajRingkas').innerHTML = mode() === 'ragu'
        ? `${sumber}: <strong>${fmt(hitung.total)}</strong> berstatus Ragu.`
        : `${sumber}: <strong>${fmt(hitung.belum)}</strong> belum dicek AI`
          + (hitung.sudah ? ` · ${fmt(hitung.sudah)} sudah divalidasi ${mode() === 'semua'
              ? '<span class="text-warning">(ikut dicek ulang)</span>' : '<span class="text-muted">(dilewati)</span>'}` : '') + '.';
      el('ajJumlah').max = maks;
      const menit = Math.ceil(n * detikPerLead / 60);
      el('ajInfo').innerHTML = maks
        ? `Akan memproses <strong>${fmt(n)}</strong> dari ${fmt(maks)} lead, skor tertinggi dulu · perkiraan ±${menit >= 90 ? (menit / 60).toFixed(1) + ' jam' : menit + ' menit'}. Bisa di-Stop kapan saja; hasil yang selesai tetap tersimpan.`
        : (mode() === 'belum'
           ? 'Tidak ada lead yang belum dicek pada target ini. Ubah target, atau pilih "Semua, termasuk yang sudah dicek".'
           : 'Tidak ada lead yang cocok dengan target ini.');
      el('ajMulai').disabled = !n;
    }

    async function muatHitung(aturJumlah) {
      el('ajRingkas').textContent = 'Menghitung...';
      el('ajMulai').disabled = true;
      try { hitung = await kirim(BASE + '/hitung', badan()); }
      catch (e) { hitung = { total: 0, belum: 0, sudah: 0 }; }
      const sekarang = parseInt(el('ajJumlah').value, 10) || 0;
      if (keys.length) el('ajJumlah').value = tersedia();
      else if (aturJumlah || !sekarang || sekarang > tersedia()) el('ajJumlah').value = Math.min(sekarang || 100, tersedia());
      perbarui();
    }
    function muatNanti() { clearTimeout(tunda); tunda = setTimeout(() => muatHitung(false), 300); }

    async function buka(k) {
      keys = k || [];
      el('ajMode').value = 'belum';
      el('ajGalat').textContent = '';
      el('ajJumlah').value = '';
      el('ajTarget').classList.toggle('d-none', keys.length > 0);
      // Target terisi awal dari filter halaman; nilai yang tidak ada di pilihan → "Semua".
      isian.forEach(i => {
        i.value = FILTER_AKTIF[i.dataset.f] || '';
        if (i.tagName === 'SELECT' && !i.querySelector(`option[value="${CSS.escape(i.value)}"]`)) i.value = '';
      });
      let atur = {};
      try { atur = await (await fetch(BASE + '/pengaturan')).json(); } catch (e) { /* bawaan */ }
      const aktif = Object.entries(LABEL_FIX)
        .filter(([kk]) => (kk !== 'ai_fix_segmen' || K.punyaSegmen) && String(atur[kk] ?? '1') === '1')
        .map(([, v]) => v);
      el('ajPerbaikan').innerHTML = '<i class="bi bi-magic me-1"></i>' + (aktif.length
        ? `Perbaikan otomatis: ${aktif.join(', ')}. Nama asli Google Maps tetap disimpan.`
        : 'Perbaikan otomatis dimatikan — AI hanya menilai & memberi saran.')
        + ' <a href="#" id="ajKePengaturan">Ubah di Pengaturan AI</a>';
      el('ajKePengaturan').addEventListener('click', e => { e.preventDefault(); modal.hide(); Pengaturan.buka(); });
      modal = modal || new bootstrap.Modal(el('aiJumlahModal'));
      modal.show();
      muatHitung(true);
    }

    async function jalan() {
      const batas = Math.min(parseInt(el('ajJumlah').value, 10) || 0, tersedia());
      if (!batas) return;
      el('ajMulai').disabled = true;
      try {
        const galat = await mulai(Object.assign(badan(), { batas, ulang: mode() !== 'belum' }));
        if (galat) { el('ajGalat').textContent = galat; return; }
        modal.hide();
      } catch (e) {
        el('ajGalat').textContent = 'Tidak bisa menghubungi server.';
      } finally { el('ajMulai').disabled = false; }
    }

    isian.forEach(i => i.addEventListener(i.tagName === 'INPUT' ? 'input' : 'change', muatNanti));
    el('ajMode').addEventListener('change', () => muatHitung(false));
    el('ajJumlah').addEventListener('input', perbarui);
    document.querySelectorAll('[data-aj]').forEach(b => b.addEventListener('click', () => {
      el('ajJumlah').value = b.dataset.aj === 'semua' ? tersedia() : Math.min(+b.dataset.aj, tersedia());
      perbarui();
    }));
    el('ajMulai').addEventListener('click', jalan);
    return { buka };
  })();

  // ─── Pengaturan AI ───
  const Pengaturan = (() => {
    let modal = null;
    const sakelar = () => [...document.querySelectorAll('#aiPengaturanModal [data-k]')];
    const teks = () => [...document.querySelectorAll('#aiPengaturanModal [data-t]')];
    async function buka() {
      const d = await (await fetch(BASE + '/pengaturan')).json();
      sakelar().forEach(i => i.checked = String(d[i.dataset.k] ?? '1') === '1');
      teks().forEach(i => i.value = d[i.dataset.t] || '');
      el('apHasil').textContent = '';
      el('apGalat').textContent = '';
      modal = modal || new bootstrap.Modal(el('aiPengaturanModal'));
      modal.show();
    }
    async function simpan() {
      const body = {};
      sakelar().forEach(i => body[i.dataset.k] = i.checked ? '1' : '0');
      teks().forEach(i => body[i.dataset.t] = i.value);
      const d = await kirim(BASE + '/pengaturan', body);
      if (!d.ok) { el('apGalat').textContent = d.error; return; }
      detikPerLead = String(d.pengaturan.ai_cek_sosmed) === '1' ? 9 : 3;
      modal.hide();
    }
    async function tes() {
      const btn = el('apTes'), hasil = el('apHasil');
      btn.disabled = true;
      hasil.className = 'text-muted';
      hasil.textContent = 'Menghubungi Helipod...';
      try {
        const d = await kirim(BASE + '/tes', { ai_base_url: el('apBase').value, ai_model: el('apModel').value,
                                              ai_api_key: el('apKey').value });
        hasil.className = d.ok ? 'text-success' : 'text-danger';
        hasil.textContent = (d.ok ? '✓ ' : '✗ ') + d.pesan;
      } catch (e) {
        hasil.className = 'text-danger'; hasil.textContent = 'Tidak bisa menghubungi server.';
      } finally { btn.disabled = false; }
    }
    el('apSimpan').addEventListener('click', simpan);
    el('apTes').addEventListener('click', tes);
    return { buka };
  })();

  // ─── Laporan kualitas data ───
  const Laporan = (() => {
    let modal = null, kelompok = 'area_pencarian';
    const pct = (v, baik) => v == null ? '<span class="text-muted">-</span>'
      : `<span class="badge bg-${baik ? (v >= 60 ? 'success' : v >= 35 ? 'warning' : 'danger')
                                    : (v >= 40 ? 'danger' : v >= 20 ? 'warning' : 'success')}">${v}%</span>`;
    async function muat() {
      el('lkIsi').textContent = 'Memuat...';
      document.querySelectorAll('[data-lk]').forEach(b => b.classList.toggle('active', b.dataset.lk === kelompok));
      const d = await (await fetch(`${BASE}/laporan?kelompok=${kelompok}`)).json();
      const baris = d.baris || [];
      if (!baris.length) { el('lkIsi').innerHTML = '<p class="text-muted mb-0">Belum ada data.</p>'; return; }
      el('lkIsi').innerHTML = `<table class="table table-sm table-hover align-middle mb-0">
        <thead><tr><th>${{ area_pencarian: 'Kata kunci', kategori: 'Kategori', kota: 'Kota' }[kelompok]}</th>
          <th class="text-end">Lead</th><th class="text-end">Ada kontak</th><th class="text-end">Belum dicek</th>
          <th class="text-end">Valid</th><th class="text-end">Ragu</th><th class="text-end">Tidak valid</th>
          <th class="text-center">% valid</th><th class="text-end">Dikontak</th><th class="text-end">Tertarik</th>
          <th class="text-end">Data buruk</th><th class="text-center">% buruk</th></tr></thead>
        <tbody>${baris.map(r => `<tr>
          <td>${escapeHtml(r.nama)}</td><td class="text-end">${fmt(r.total)}</td><td class="text-end">${fmt(r.ada_kontak)}</td>
          <td class="text-end text-muted">${fmt(r.belum)}</td><td class="text-end text-success">${fmt(r.valid)}</td>
          <td class="text-end text-warning">${fmt(r.ragu)}</td><td class="text-end text-danger">${fmt(r.tidak_valid)}</td>
          <td class="text-center">${pct(r.pct_valid, true)}</td><td class="text-end">${fmt(r.dikontak)}</td>
          <td class="text-end text-success">${fmt(r.tertarik)}</td><td class="text-end text-danger">${fmt(r.buruk)}</td>
          <td class="text-center">${pct(r.pct_buruk, false)}</td></tr>`).join('')}</tbody></table>`;
    }
    document.querySelectorAll('[data-lk]').forEach(b => b.addEventListener('click', () => { kelompok = b.dataset.lk; muat(); }));
    function buka() {
      modal = modal || new bootstrap.Modal(el('aiLaporanModal'));
      modal.show();
      muat();
    }
    return { buka };
  })();

  // ─── Kembalikan / setujui ───
  async function kembalikan(keys) {
    if (!keys.length) return;
    const d = await kirim(BASE + '/kembalikan', { keys });
    if (!d.ok) { alert(d.error); return; }
    window.location.reload();
  }

  async function setujuiRekomendasi() {
    const keys = kunciTerpilih();
    const lingkup = keys.length ? `${keys.length} vendor terpilih` : 'semua vendor sesuai filter halaman';
    if (!confirm(`Setujui vendor rekomendasi AI (valid & belum direview) dari ${lingkup}?`)) return;
    const oleh = (document.getElementById('reviewer')?.value || '').trim();
    const d = await kirim(BASE + '/setujui-rekomendasi', keys.length ? { keys, oleh } : { filter: FILTER_AKTIF, oleh });
    if (!d.ok) { alert(d.error); return; }
    alert(`${d.jumlah} vendor disetujui.`);
    window.location.reload();
  }

  // ─── Modal bukti AI ───
  function rincian(kanal, b) {
    const isi = [];
    if (b.pengikut != null) isi.push(`${fmt(b.pengikut)} pengikut`);
    if (b.posting != null) isi.push(`${b.posting} posting`);
    if (b.posting_terakhir) isi.push(`posting terakhir ${b.posting_terakhir} (${b.hari_sejak_posting} hari lalu)`);
    if (b.suka != null) isi.push(`${fmt(b.suka)} suka`);
    if (b.kategori) isi.push(b.kategori);
    if (b.tahun_update) isi.push(`update terakhir ${b.tahun_update}`);
    if (b.platform) isi.push(b.platform);
    if (b.terakhir_online) isi.push(`online ${b.terakhir_online}`);
    if (b.privat) isi.push('akun privat');
    if (b.catatan) isi.push(b.catatan);
    const url = b.url ? ` <a href="${escapeHtml(b.url)}" target="_blank" rel="noopener" class="small"><i class="bi bi-box-arrow-up-right"></i></a>` : '';
    return `<tr><td class="text-nowrap fw-semibold">${escapeHtml(kanal)}${url}</td>
      <td><span class="badge bg-${WARNA[b.status] || 'secondary'}">${escapeHtml(LABEL_STATUS[b.status] || b.status || '-')}</span></td>
      <td class="small">${escapeHtml(isi.join(' · '))}</td></tr>`;
  }

  async function buka(k) {
    key = k;
    const d = await (await fetch(BASE + '/detail/' + encodeURIComponent(k))).json();
    if (d.error) { alert(d.error); return; }
    el('aiJudul').textContent = d.nama_bisnis || 'Validasi AI';
    let html = '';
    if (!d.ai_status) {
      html = '<p class="text-muted mb-0">Lead ini belum divalidasi AI. Tekan "Validasi ulang lead ini" untuk memulai.</p>';
    } else {
      const warna = { valid: 'success', ragu: 'warning', tidak_valid: 'danger' }[d.ai_status];
      html += `<div class="alert alert-${warna} py-2"><strong>${escapeHtml(K.label[d.ai_status])}</strong>
        · skor keaktifan ${d.ai_skor ?? '-'} / 100<br>${escapeHtml(d.ai_alasan || '')}
        <div class="small text-muted mt-1">Dicek ${escapeHtml(d.ai_tanggal || '-')}</div></div>`;
      if (d.ai_pembuka) html += `<div class="border rounded p-2 mb-2 small"><i class="bi bi-chat-quote text-success me-1"></i>
        <strong>Catatan pembuka untuk BD:</strong> ${escapeHtml(d.ai_pembuka)}</div>`;
      const kanal = Object.entries(d.bukti || {});
      html += kanal.length
        ? `<table class="table table-sm align-middle"><thead><tr><th>Kanal</th><th>Status</th><th>Rincian</th></tr></thead>
             <tbody>${kanal.map(([k2, b]) => rincian(k2, b)).join('')}</tbody></table>`
        : '<p class="small text-muted">Tidak ada website / media sosial tercatat — dinilai dari data Google Maps saja.</p>';
      const s = d.saran || {};
      const LBL = { nama_bisnis: 'Nama', segmen: 'Segmen', kota: 'Kota', alamat: 'Alamat', email: 'Email',
                    email_lain: 'Email lain', whatsapp_link: 'WhatsApp', website_utama: 'Website' };
      const ubah = s.perubahan || [];
      if (ubah.length) {
        html += `<h6 class="mt-3"><i class="bi bi-magic me-1"></i>Perbaikan yang diterapkan</h6>
          <table class="table table-sm small align-middle"><tbody>${ubah.map(([k3, a, b]) => `<tr>
            <td class="text-nowrap fw-semibold">${escapeHtml(LBL[k3] || k3)}</td>
            <td class="text-muted text-decoration-line-through">${escapeHtml(a || '-')}</td>
            <td><i class="bi bi-arrow-right"></i> ${escapeHtml(b || '(dihapus)')}</td></tr>`).join('')}</tbody></table>`;
      }
      if (d.nama_gmaps && d.nama_gmaps !== d.nama_bisnis)
        html += `<button class="btn btn-outline-secondary btn-sm mb-2" id="aiBalikNama"><i class="bi bi-arrow-counterclockwise me-1"></i>Kembalikan nama Google Maps (${escapeHtml(d.nama_gmaps)})</button>`;
      const nama = s.nama_bersih && s.nama_bersih !== d.nama_bisnis;
      html += `<h6 class="mt-3">Saran AI</h6><ul class="small mb-0">
        <li>Nama: ${nama ? `<strong>${escapeHtml(s.nama_bersih)}</strong>
            <button class="btn btn-outline-primary btn-sm py-0 ms-1" id="aiPakaiNama">Terapkan nama ini</button>` : '<span class="text-muted">sudah rapi</span>'}</li>
        ${K.punyaSegmen ? `<li>Segmen: ${escapeHtml(s.segmen || '-')}</li>` : ''}
        <li>Kota: ${escapeHtml(s.kota || '-')}</li>
        <li>Email dibuang: ${s.email_buang && s.email_buang.length ? escapeHtml(s.email_buang.join(', ')) : '-'}</li></ul>`;
    }
    let tersembunyi = false;
    if (d.verifikasi === 'disaring') {
      tersembunyi = true;
      html += `<div class="alert alert-secondary py-2 small mt-3 mb-0"><i class="bi bi-funnel me-1"></i>Disembunyikan: ${escapeHtml(d.alasan_saring || '')}</div>`;
    } else if (K.tolakReview && d.status_review === 'Ditolak') {
      tersembunyi = true;
      html += `<div class="alert alert-secondary py-2 small mt-3 mb-0"><i class="bi bi-x-octagon me-1"></i>Ditolak oleh ${escapeHtml(d.direview_oleh || '-')}</div>`;
    }
    el('aiBody').innerHTML = html;
    el('aiKembalikan').classList.toggle('d-none', !tersembunyi);
    el('aiKembalikanLabel').textContent = K.tolakReview ? 'Kembalikan ke antrean review' : 'Kembalikan dari Disaring';
    el('aiPakaiNama')?.addEventListener('click', async () => {
      const r = await kirim(BASE + '/terapkan-nama', { place_key: key });
      if (!r.ok) { alert(r.error); return; }
      window.location.reload();
    });
    el('aiBalikNama')?.addEventListener('click', async () => {
      const r = await kirim(BASE + '/kembalikan-nama', { place_key: key });
      if (!r.ok) { alert(r.error); return; }
      window.location.reload();
    });
    modalBukti = modalBukti || new bootstrap.Modal(el('aiModal'));
    modalBukti.show();
  }

  // Tombol per lead = perintah eksplisit: lead yang sudah divalidasi pun dicek ulang.
  el('aiUlang').addEventListener('click', async () => {
    modalBukti.hide();
    const galat = await mulai({ keys: [key], ulang: true, batas: 1 });
    if (galat) alert(galat);
  });
  el('aiKembalikan').addEventListener('click', () => kembalikan([key]));

  // ─── Per baris: badge, salin pembuka, hasil kontak ───
  document.querySelectorAll('.btn-ai').forEach(b => b.addEventListener('click', () => buka(barisDari(b).dataset.key)));
  document.querySelectorAll('.ai-kembalikan').forEach(a => a.addEventListener('click', e => {
    e.preventDefault(); kembalikan([barisDari(a).dataset.key]);
  }));
  document.querySelectorAll('.ai-salin').forEach(a => a.addEventListener('click', async e => {
    e.preventDefault();
    const t = a.closest('.ai-pembuka').querySelector('.ai-pembuka-teks').textContent.trim();
    try { await navigator.clipboard.writeText(t); a.innerHTML = '<i class="bi bi-check2"></i>'; }
    catch (err) { window.prompt('Salin catatan pembuka:', t); }
    setTimeout(() => { a.innerHTML = '<i class="bi bi-clipboard"></i>'; }, 1200);
  }));
  document.querySelectorAll('.ai-hasil-kontak').forEach(s => s.addEventListener('change', async () => {
    const tr = barisDari(s);
    s.classList.add('border-warning');
    try {
      const d = await kirim(BASE + '/hasil-kontak', { place_key: tr.dataset.key, hasil: s.value, oleh: (document.getElementById('reviewer')?.value || '').trim() });
      s.classList.remove('border-warning');
      if (!d.ok) { s.classList.add('border-danger'); alert(d.error); return; }
      s.classList.add('border-success');
      if (d.disembunyikan) {
        tr.classList.add('opacity-50');
        tr.title = 'Disembunyikan dari daftar (umpan balik BD) — muat ulang untuk merapikan.';
      } else if (d.wa_dihapus) {
        tr.title = 'Nomor WA dihapus; lead tetap tampil karena masih punya email.';
      }
      setTimeout(() => s.classList.remove('border-success'), 1200);
    } catch (e) {
      s.classList.remove('border-warning'); s.classList.add('border-danger');
    }
  }));

  // Validasi yang masih berjalan tampil lagi saat halaman dibuka ulang.
  fetch('/jobs/aktif?jenis=' + encodeURIComponent(K.ruang + '_ai')).then(r => r.json()).then(d => {
    const j = (d.jobs || [])[0];
    if (j && j.status === 'running') {
      el('progressSection').classList.remove('d-none');
      sambungJob(j.job_id, selesai);
    }
  }).catch(() => {});

  return { dialog: DJ.buka, kembalikan, pengaturan: Pengaturan.buka, laporan: Laporan.buka,
           setujuiRekomendasi, buka };
})();

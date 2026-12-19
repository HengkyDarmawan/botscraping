// static/js/mapping.js — menu Mapping Harga (templates/mapping.html).
// Semua isi dari Excel tim di-escape sebelum disisipkan (escapeHtml dari progress.js).

const Mapping = (() => {
  const CFG = window.MAPPING || {};
  const rp = n => (n === null || n === undefined || n === '') ? '—'
    : Number(n).toLocaleString('id-ID');

  function pesan(teks, jenis = 'success') {
    const el = document.getElementById('pesanGlobal');
    if (!el) { alert(teks); return; }
    el.innerHTML = `<div class="alert alert-${jenis} alert-dismissible small">
      ${escapeHtml(teks)}<button type="button" class="btn-close" data-bs-dismiss="alert"></button></div>`;
    window.scrollTo({ top: 0, behavior: 'smooth' });
  }

  async function kirimJson(url, data) {
    const r = await fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' },
                                 body: JSON.stringify(data || {}) });
    let d = {};
    try { d = await r.json(); } catch (e) { d = { ok: false, error: `Server galat (${r.status})` }; }
    return d;
  }

  async function kirimBerkas(url, form, tombol) {
    const asli = tombol ? tombol.innerHTML : '';
    if (tombol) { tombol.disabled = true; tombol.innerHTML = '<span class="spinner-border spinner-border-sm"></span> Membaca…'; }
    try {
      const r = await fetch(url, { method: 'POST', body: new FormData(form) });
      try { return await r.json(); } catch (e) { return { ok: false, error: `Server galat (${r.status})` }; }
    } finally {
      if (tombol) { tombol.disabled = false; tombol.innerHTML = asli; }
    }
  }

  // ─── Sumber data ────────────────────────────────────────────────────────
  async function unggah(ev) {
    ev.preventDefault();
    const d = await kirimBerkas('/mapping/unggah', ev.target, document.getElementById('btnUnggah'));
    if (!d.ok) { pesan(d.error || 'Gagal mengunggah.', 'danger'); return; }
    sessionStorage.setItem('mappingPesan', d.pesan || 'Template terbaca.');
    location.href = `/mapping?tab=sumber&sumber=${d.sumber_id}`;
  }

  async function aksi(id, jenis) {
    const d = await kirimJson(`/mapping/sumber/${id}/${jenis}`);
    if (!d.ok) { pesan(d.error || 'Gagal.', 'danger'); return; }
    sessionStorage.setItem('mappingPesan', jenis === 'aktif' ? 'Sumber aktif diganti.' : 'Template dibaca ulang.');
    location.href = `/mapping?tab=sumber&sumber=${id}`;
  }

  async function hapus(id, nama) {
    if (!confirm(`Hapus unggahan #${id} (${nama}) beserta hasil bacanya?\nBerkas unggahannya ikut dihapus dari disk.`)) return;
    const d = await kirimJson(`/mapping/sumber/${id}/hapus`);
    if (!d.ok) { pesan(d.error || 'Gagal menghapus.', 'danger'); return; }
    sessionStorage.setItem('mappingPesan', `Unggahan #${id} dihapus.`);
    location.href = '/mapping?tab=sumber';
  }

  function saringMasalah(tingkat) {
    document.querySelectorAll('#daftarMasalah [data-tingkat]').forEach(el => {
      el.classList.toggle('d-none', !!tingkat && el.dataset.tingkat !== tingkat);
    });
  }

  // ─── Tabel barang ───────────────────────────────────────────────────────
  const KELAS_ISI = { strip: 'isi-strip', kosong: 'isi-kosong', teks: 'text-warning fw-semibold' };
  const LABEL_TOKO = {
    alias: ['bg-info text-dark', 'alias'], luar_daftar: ['bg-warning text-dark', 'di luar daftar blok'],
    tak_dikenal: ['bg-danger', 'tak dikenal'], tanpa_nama: ['bg-danger', 'tanpa nama'],
  };

  function sel_isi(s) {
    if (s.isi_jenis === 'angka') return `<span>${rp(s.harga_angka)}</span>`;
    if (s.isi_jenis === 'kosong') return '<span class="isi-kosong">kosong</span>';
    if (s.isi_jenis === 'tidak_usah_cek') return '<span class="badge bg-secondary">TIDAK USAH CEK</span>';
    return `<span class="${KELAS_ISI[s.isi_jenis] || ''}">${escapeHtml(s.isi_asli)}</span>`;
  }

  function barisHtml(b) {
    const slot = (b.slot || []).map(s => {
      const lab = LABEL_TOKO[s.status_toko];
      return `<span class="slot" title="${escapeHtml(s.sel_harga)}">
        <span class="nm">${escapeHtml(s.kompetitor_asli || '?')}
          ${lab ? `<span class="badge ${lab[0]}">${lab[1]}</span>` : ''}</span>${sel_isi(s)}</span>`;
    }).join('');
    const modal = b.modal_jenis === 'angka' || b.modal_jenis === 'angka_teks'
      ? rp(b.modal_angka) + (b.modal_jenis === 'angka_teks' ? ' <span class="badge bg-light text-dark border" title="tersimpan sebagai teks">teks</span>' : '')
      : `<span class="text-muted">${escapeHtml(b.modal_asli || '')}</span>`;
    const hj = b.harga_jual_jenis === 'angka' ? rp(b.harga_jual_angka)
      : `<span class="${b.harga_jual_jenis === 'catatan' ? 'text-primary' : 'text-muted'}">${escapeHtml(b.harga_jual_asli || '')}</span>`;
    const catatan = [b.masalah, b.perubahan_asli ? `perubahan: ${b.perubahan_asli}` : ''].filter(Boolean).join('; ');
    return `<tr class="${b.lengkap ? '' : 'table-warning'}">
      <td class="text-nowrap">${b.baris}<div class="text-muted" style="font-size:.66rem">blok ${b.blok_ke}</div></td>
      <td>${b.platform === 'shopee' ? 'Shopee' : 'Tokopedia'}</td>
      <td>${escapeHtml(b.produk_rapi)}${b.ganda ? ` <span class="badge bg-info text-dark">ganda ×${b.ganda}</span>` : ''}</td>
      <td class="text-end text-nowrap">${b.modal_jenis === undefined || b.modal_jenis === null ? '' : modal}</td>
      <td>${escapeHtml(b.toko_sendiri || '')}</td>
      <td class="text-end text-nowrap">${b.harga_jual_jenis ? hj : ''}</td>
      <td>${slot}</td>
      <td class="text-muted">${escapeHtml(catatan)}</td></tr>`;
  }

  async function muatBaris() {
    const tbody = document.getElementById('tbodyBaris');
    if (!tbody || !CFG.sumber_id) return;
    const q = new URLSearchParams({
      sheet: document.getElementById('fSheet').value,
      platform: document.getElementById('fPlatform').value,
      cari: document.getElementById('fCari').value,
      masalah: document.getElementById('fMasalah').checked ? '1' : '',
    });
    tbody.innerHTML = '<tr><td colspan="8" class="text-center text-muted p-4">Memuat…</td></tr>';
    const r = await fetch(`/mapping/sumber/${CFG.sumber_id}/data?${q}`);
    const d = await r.json();
    if (!d.ok) { tbody.innerHTML = `<tr><td colspan="8" class="text-danger p-3">${escapeHtml(d.error || 'Gagal memuat')}</td></tr>`; return; }
    tbody.innerHTML = d.baris.length ? d.baris.map(barisHtml).join('')
      : '<tr><td colspan="8" class="text-center text-muted p-4">Tidak ada baris.</td></tr>';
    const lengkap = d.baris.filter(b => b.lengkap).length;
    document.getElementById('infoBaris').textContent =
      `${d.baris.length} baris (${lengkap} lengkap)`;
  }

  let tunda = null;
  function muatBarisTunda() { clearTimeout(tunda); tunda = setTimeout(muatBaris, 300); }

  // ─── Pengaturan ─────────────────────────────────────────────────────────
  async function unggahMaster(ev) {
    ev.preventDefault();
    const d = await kirimBerkas('/mapping/master-toko', ev.target, ev.target.querySelector('button'));
    if (!d.ok) { pesan(d.error || 'Gagal mengimpor.', 'danger'); return; }
    sessionStorage.setItem('mappingPesan', d.pesan);
    location.reload();
  }

  async function simpanAlias(id) {
    const d = await kirimJson('/mapping/master-toko/alias',
                              { id, alias: document.getElementById(`alias${id}`).value });
    pesan(d.ok ? 'Alias disimpan. Sumber aktif dibaca ulang.' : (d.error || 'Gagal.'), d.ok ? 'success' : 'danger');
  }

  async function simpanAliasJadwal() {
    const d = await kirimJson('/mapping/pengaturan',
                              { alias_jadwal: document.getElementById('aliasJadwal').value });
    pesan(d.ok ? `Alias jadwal disimpan (${Object.keys(d.alias_jadwal).length} alias). Sumber aktif dibaca ulang.`
               : (d.error || 'Gagal.'), d.ok ? 'success' : 'danger');
  }

  // ─── Pengaturan Fase 2 ──────────────────────────────────────────────────
  async function jawab(kode) {
    const d = await kirimJson('/mapping/konfirmasi', { kode, jawaban: document.getElementById(`jawab${kode}`).value });
    if (!d.ok) { pesan(d.error || 'Gagal.', 'danger'); return; }
    sessionStorage.setItem('mappingPesan', `Jawaban ${kode} disimpan. Keyword: ${d.ringkas.siap} siap, ${d.ringkas.perlu} menunggu jawaban.`);
    location.reload();
  }

  async function simpanAtur() {
    const data = {};
    document.querySelectorAll('[data-atur]').forEach(el => {
      data[el.dataset.atur] = el.type === 'checkbox' ? (el.checked ? '1' : '0') : el.value;
    });
    const d = await kirimJson('/mapping/pengaturan', data);
    pesan(d.ok ? 'Pengaturan disimpan.' : (d.error || 'Gagal.'), d.ok ? 'success' : 'danger');
  }

  async function muatKoneksi() {
    const el = document.getElementById('kBase');
    if (!el) return;
    const d = await (await fetch('/mapping/koneksi')).json();
    el.value = d.ai_base_url || '';
    document.getElementById('kModel').value = d.ai_model || '';
    document.getElementById('kKunci').value = d.ai_api_key || '';
  }

  const nilaiKoneksi = () => ({ ai_base_url: document.getElementById('kBase').value,
                                ai_model: document.getElementById('kModel').value,
                                ai_api_key: document.getElementById('kKunci').value });

  async function simpanKoneksi() {
    const d = await kirimJson('/mapping/koneksi', nilaiKoneksi());
    if (!d.ok) { pesan(d.error || 'Gagal.', 'danger'); return; }
    document.getElementById('kKunci').value = d.ai_api_key || '';
    pesan('Koneksi AI disimpan (berlaku untuk semua menu).');
  }

  async function tesKoneksi() {
    const el = document.getElementById('hasilTes');
    el.innerHTML = '<span class="spinner-border spinner-border-sm"></span> Menguji…';
    const d = await kirimJson('/mapping/koneksi/tes', nilaiKoneksi());
    el.innerHTML = `<span class="${d.ok ? 'text-success' : 'text-danger'}">${escapeHtml(d.pesan || d.error || '')}</span>`;
  }

  // ─── Jalankan ───────────────────────────────────────────────────────────
  function isiBlok() {
    const wadah = document.getElementById('jBlok');
    if (!wadah) return;
    const sheet = document.getElementById('jSheet').value;
    const platform = document.getElementById('jPlatform').value;
    const blok = (CFG.struktur[sheet] || []).filter(b => b.platform === platform);
    wadah.innerHTML = blok.map(b => `<div class="form-check form-check-inline me-0 border rounded px-2 py-1">
        <input class="form-check-input ms-0 me-1" type="checkbox" value="${b.blok_ke}" id="blok${b.blok_ke}">
        <label class="form-check-label" for="blok${b.blok_ke}">Blok ${b.blok_ke}
          <span class="text-muted">(${escapeHtml(b.toko.join(', '))})</span></label></div>`).join('')
      || '<span class="text-muted">Tidak ada blok di sisi ini.</span>';
    document.getElementById('kartuPratinjau').classList.add('d-none');
  }

  function pilihanForm() {
    const blok = [...document.querySelectorAll('#jBlok input:checked')].map(x => +x.value);
    const toko = [...document.querySelectorAll('#isiPratinjau input[data-toko]:checked')].map(x => +x.dataset.toko);
    return {
      sheet: document.getElementById('jSheet').value, platform: document.getElementById('jPlatform').value,
      blok, toko_ids: toko, cari: document.getElementById('jCari').value,
      pakai_ai: document.getElementById('jAi').checked, abaikan_jam_sibuk: document.getElementById('jSibuk').checked,
      paksa_segar: document.getElementById('jSegar').checked, banding_prompt_a: document.getElementById('jBanding').checked,
      tampilkan_browser: document.getElementById('jBrowser').checked,
    };
  }

  let tokoPratinjau = null;
  async function pratinjau(ulangToko) {
    const pil = pilihanForm();
    if (!ulangToko) pil.toko_ids = [];
    const d = await kirimJson('/mapping/jalankan/pratinjau', pil);
    const kartu = document.getElementById('kartuPratinjau');
    const isi = document.getElementById('isiPratinjau');
    kartu.classList.remove('d-none');
    if (!d.ok) { isi.innerHTML = `<div class="text-danger">${escapeHtml(d.error || 'Gagal')}</div>`; return; }
    if (!ulangToko) tokoPratinjau = d.toko;
    const dipilih = new Set(pil.toko_ids);
    const b = d.biaya || {};
    const biaya = b.tarif_terisi
      ? `Perkiraan biaya AI <b>maksimum</b> Rp ${rp(Math.round(b.maks))} (${d.panggilan_a} panggilan Prompt A, ≤ ${d.panggilan_b_maks} panggilan Prompt B — sebagian besar keputusan diambil aturan, jadi biaya nyata jauh lebih kecil).`
      : `<span class="text-danger">${escapeHtml(b.pesan || 'Tarif belum diisi.')}</span>`;
    isi.innerHTML = `
      <div class="mb-2"><b>${d.sel}</b> sel harga · <b>${d.produk}</b> barang · ${ulangToko ? `${dipilih.size} dari ` : ''}${tokoPratinjau.length} toko
        ${d.lewati ? ` · ${d.lewati} sel TIDAK USAH CEK dilewati` : ''}
        ${d.tanpa_toko ? ` · <span class="text-warning">${d.tanpa_toko} sel tokonya belum dikenal (masuk REVIEW)</span>` : ''}</div>
      ${d.tanpa_keyword.length ? `<div class="text-warning mb-1">${d.tanpa_keyword.length} barang tanpa keyword → Prompt A.</div>` : ''}
      ${d.perlu_jawaban ? `<div class="text-warning mb-1">${d.perlu_jawaban} barang menunggu jawaban ${escapeHtml(d.kode_perlu.join(', '))} → hasilnya masuk REVIEW.</div>` : ''}
      <div class="mb-1">${biaya}</div>
      <div class="mb-2 text-muted">AI terpakai hari ini Rp ${rp(Math.round(d.terpakai_hari_ini))} dari Rp ${rp(d.anggaran_harian)}.
        ${d.jam_sibuk && d.hindari_jam_sibuk ? '<span class="text-warning">Sekarang jam sibuk DeepSeek: AI ditunda kecuali dicentang "tetap pakai AI".</span>' : ''}
        ${!d.koneksi.kunci_terisi ? '<span class="text-danger">Kunci API belum diisi.</span>' : ''}</div>
      <div class="mb-2"><b>Toko</b> (sel · barang):<div class="d-flex flex-wrap gap-2 mt-1">
        ${tokoPratinjau.map(t => `<div class="form-check form-check-inline border rounded px-2 py-1 me-0">
          <input class="form-check-input ms-0 me-1" type="checkbox" data-toko="${t.master_id}" id="tk${t.master_id}"
            ${!ulangToko || dipilih.has(t.master_id) ? 'checked' : ''} onchange="Mapping.pratinjau(true)">
          <label class="form-check-label" for="tk${t.master_id}">${escapeHtml(t.nama)} <span class="text-muted">${t.sel} · ${t.produk}</span>
            ${t.sendiri ? '<span class="badge bg-success">sendiri</span>' : ''}</label></div>`).join('')}</div></div>
      <button class="btn btn-primary btn-sm" onclick="Mapping.mulai()" ${d.sel ? '' : 'disabled'}><i class="bi bi-play-fill me-1"></i>Jalankan</button>`;
  }

  let jobId = null;
  async function mulai() {
    const d = await kirimJson('/mapping/jalankan', pilihanForm());
    if (!d.ok) { pesan(d.error || 'Gagal memulai.', 'danger'); return; }
    sambung(d.job_id, `#${d.proses_id}`);
  }

  async function lanjut(pid) {
    const d = await kirimJson(`/mapping/proses/${pid}/lanjut`);
    if (!d.ok) { pesan(d.error || 'Gagal.', 'danger'); return; }
    location.href = '/mapping?tab=jalankan';
  }

  function sambung(id, label) {
    jobId = id;
    const kartu = document.getElementById('kartuProgres');
    if (!kartu) return;
    kartu.classList.remove('d-none');
    document.getElementById('labelProses').textContent = label || '';
    const log = document.getElementById('logProgres');
    log.textContent = '';
    document.getElementById('selesaiProgres').innerHTML = '';
    document.getElementById('btnStop').disabled = false;
    const es = new EventSource(`/stream/${id}`);
    es.onmessage = ev => {
      const d = JSON.parse(ev.data);
      if (d.error && !d.status) { es.close(); return; }
      if (d.progress !== null && d.progress !== undefined) document.getElementById('barProgres').style.width = `${d.progress}%`;
      if (d.logs && d.logs.length) { log.textContent += d.logs.join('\n') + '\n'; log.scrollTop = log.scrollHeight; }
      if (['done', 'error', 'dibatalkan'].includes(d.status)) {
        es.close();
        document.getElementById('btnStop').disabled = true;
        document.getElementById('selesaiProgres').innerHTML = d.status === 'error'
          ? `<span class="text-danger">Berhenti karena galat: ${escapeHtml(d.error || '')}</span> <a href="/mapping?tab=hasil">Lihat hasil sementara</a>`
          : CFG.tab === 'review'
            ? `<button class="btn btn-sm btn-success" onclick="location.reload()"><i class="bi bi-arrow-repeat me-1"></i>Muat ulang</button>`
            : `<a class="btn btn-sm btn-success" href="/mapping?tab=hasil"><i class="bi bi-table me-1"></i>Lihat hasil</a>`;
      }
    };
  }

  async function stop() {
    if (!jobId) return;
    const d = await kirimJson(`/job/${jobId}/stop`);
    if (!d.ok) pesan(d.error || 'Gagal menghentikan.', 'danger');
  }

  async function sambungJobAktif() {
    const d = await (await fetch('/jobs/aktif?jenis=mapping')).json();
    const j = (d.jobs || []).find(x => x.status === 'running') || (d.jobs || [])[0];
    if (j) sambung(j.job_id, j.label);
  }

  // ─── Hasil & review ─────────────────────────────────────────────────────
  const WARNA_STATUS = { SAH: 'bg-success', TIDAK_DITEMUKAN: 'bg-secondary', STOK_HABIS: 'bg-dark',
                         REVIEW: 'bg-warning text-dark', DIBLOKIR: 'bg-danger', GAGAL: 'bg-danger', LEWATI: 'bg-light text-dark border' };
  let hasilSemua = [];

  const tautan = h => h.url ? `<a href="${escapeHtml(h.url)}" target="_blank" rel="noopener">${escapeHtml((h.judul || h.url).slice(0, 70))}</a>${h.varian ? ` <span class="text-muted">· ${escapeHtml(h.varian)}</span>` : ''}` : '';

  function barisHasil(h) {
    const tampil = [h.harga_tampil ? rp(h.harga_tampil) : '', h.nilai_kupon ? `kupon ${rp(h.nilai_kupon)}` : '',
                    h.stok !== null && h.stok !== undefined && h.url ? `stok ${h.stok}` : ''].filter(Boolean).join(' · ');
    return `<tr><td><input class="form-check-input" type="checkbox" ${dipilih.has(h.id) ? 'checked' : ''} onchange="Mapping.pilihBaris(${h.id}, this.checked)"></td>
      <td class="text-nowrap">${escapeHtml(h.sheet)}!${escapeHtml(h.sel_tujuan)}<div class="text-muted" style="font-size:.66rem">${h.peran === 'sendiri' ? 'HARGA JUAL' : 'kompetitor'}</div></td>
      <td>${escapeHtml(h.produk)}</td><td>${escapeHtml(h.toko)}</td>
      <td><span class="badge ${WARNA_STATUS[h.status] || 'bg-light text-dark'}">${h.status}</span>${h.tindakan === 'review_saja' ? '<div class="text-muted" style="font-size:.66rem">tidak ditulis</div>' : ''}</td>
      <td>${escapeHtml(h.langkah || '')}</td>
      <td class="text-end text-nowrap fw-semibold">${h.harga_dasar ? rp(h.harga_dasar) : ''}</td>
      <td class="text-end text-nowrap ${h.harga_dasar && String(h.isi_lama) !== String(h.harga_dasar) && h.isi_lama ? 'text-primary' : 'text-muted'}">${h.isi_lama === null ? '' : (/^\d+$/.test(String(h.isi_lama)) ? rp(h.isi_lama) : escapeHtml(String(h.isi_lama)))}</td>
      <td class="text-end text-nowrap">${selPerubahan(h.perubahan)}</td>
      <td class="text-end text-nowrap text-muted">${tampil}</td>
      <td>${tautan(h)}</td><td class="text-muted">${escapeHtml(h.catatan || '')}</td></tr>`;
  }

  const WARNA_UBAH = { naik: 'text-danger', turun: 'text-success', tetap: 'text-muted', baru: 'text-primary',
                       hilang: 'text-danger fw-bold', tetap_kosong: 'text-muted', tidak_ditulis: 'text-secondary' };
  function selPerubahan(p) {
    if (!p) return '';
    const w = WARNA_UBAH[p.kategori] || '';
    if (p.kategori === 'naik' || p.kategori === 'turun')
      return `<span class="${w}">${p.kategori === 'naik' ? '▲' : '▼'} ${p.selisih > 0 ? '+' : '−'}${rp(Math.abs(p.selisih))}${p.pct !== null ? ` (${p.pct > 0 ? '+' : ''}${String(p.pct).replace('.', ',')}%)` : ''}</span>`;
    return `<span class="${w}" title="${escapeHtml(p.catatan || '')}">${escapeHtml(LABEL_UBAH[p.kategori] || p.kategori)}</span>`;
  }
  let LABEL_UBAH = {}, saringUbah = '';
  let dipilih = new Set(), barisTampil = [];

  function labelEkspor() {
    document.getElementById('labelEkspor').textContent =
      dipilih.size ? `Ekspor ${dipilih.size} dipilih` : `Ekspor yang tampil (${barisTampil.length})`;
    const s = document.getElementById('pilihSemua');
    s.checked = barisTampil.length > 0 && barisTampil.every(h => dipilih.has(h.id));
  }
  function pilihBaris(id, ya) { ya ? dipilih.add(id) : dipilih.delete(id); labelEkspor(); }
  function pilihSemua(ya) {
    barisTampil.forEach(h => ya ? dipilih.add(h.id) : dipilih.delete(h.id));
    document.getElementById('tbodyHasil').querySelectorAll('input[type=checkbox]').forEach(c => { c.checked = ya; });
    labelEkspor();
  }

  async function eksporPilihan() {
    const pid = CFG.proses;
    const ids = dipilih.size ? [...dipilih] : barisTampil.map(h => h.id);
    if (!pid || !ids.length) { pesan('Tidak ada baris untuk diekspor.', 'warning'); return; }
    const saring = [['Perubahan', document.getElementById('hPerubahan')], ['Status', document.getElementById('hStatus')],
                    ['Sheet', document.getElementById('hSheet')], ['Toko', document.getElementById('hToko')]]
      .filter(([, el]) => el.value).map(([k, el]) => `${k}: ${el.options[el.selectedIndex].text}`).join(' · ');
    const keterangan = dipilih.size ? 'baris dicentang' : (saring ? `saringan ${saring}` : 'semua baris');
    const r = await fetch(`/mapping/proses/${pid}/ekspor`, { method: 'POST', headers: { 'Content-Type': 'application/json' },
                                                             body: JSON.stringify({ ids, keterangan }) });
    if (!r.ok) { const d = await r.json().catch(() => ({})); pesan(d.error || 'Gagal mengekspor.', 'danger'); return; }
    const nama = ((r.headers.get('Content-Disposition') || '').match(/filename="?([^";]+)"?/) || [])[1] || `mapping_${pid}.xlsx`;
    const a = document.createElement('a');
    a.href = URL.createObjectURL(await r.blob()); a.download = nama;
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href), 5000);
  }

  function kartuPerubahan(hit) {
    const el = document.getElementById('kartuPerubahan');
    el.innerHTML = Object.entries(LABEL_UBAH).map(([k, lbl]) => `
      <button class="btn btn-sm ${saringUbah === k ? 'btn-dark' : 'btn-outline-secondary'} text-start" onclick="Mapping.saringPerubahan('${k}')">
        <div class="fs-5 fw-bold ${WARNA_UBAH[k] || ''}">${hit[k] || 0}</div><div style="font-size:.72rem">${escapeHtml(lbl)}</div></button>`).join('');
    const sel = document.getElementById('hPerubahan');
    sel.innerHTML = '<option value="">Semua perubahan</option>' +
      Object.entries(LABEL_UBAH).map(([k, l]) => `<option value="${k}" ${saringUbah === k ? 'selected' : ''}>${escapeHtml(l)} (${hit[k] || 0})</option>`).join('');
  }

  function saringPerubahan(k) {
    saringUbah = saringUbah === k ? '' : k;
    document.getElementById('hPerubahan').value = saringUbah;
    saringHasil();
  }

  function tampilKesehatan(sc, hasil, el) {
    const tanpaSel = hasil === null;       // set uji: tidak ada sel Excel
    hasil = hasil || [];
    const hilang = hasil.filter(h => h.perubahan && h.perubahan.kategori === 'hilang' && h.status === 'TIDAK_DITEMUKAN');
    const gagal = hasil.filter(h => h.status === 'DIBLOKIR' || h.status === 'GAGAL');
    if (!sc || !sc.ada_log) {
      el.innerHTML = `<div class="text-muted mb-2">Jejak pencarian per toko tidak tersedia untuk proses ini (dibuat sebelum jejak disimpan).</div>
        ${ringkasCuriga(hilang, gagal)}`;
      return;
    }
    const T = sc.total;
    const ikon = { ok: '✅', diblokir: '⛔', gagal: '❌', dihentikan: '⏹' };
    el.innerHTML = `<div class="mb-2 ${T.toko_gagal || T.galat || hilang.length ? '' : 'text-success'}">
        <b>${T.toko_gagal}</b> toko gagal/diblokir · <b>${T.galat}</b> galat (halaman ${T.halaman_gagal}) ·
        ${T.pencarian} pencarian (${T.kosong} tanpa hasil, ${T.info} etalase tidak ada)</div>
      ${tanpaSel ? '' : ringkasCuriga(hilang, gagal)}
      <table class="table table-sm mb-0"><tbody>${sc.toko.map((t, i) => `
        <tr role="button" onclick="document.getElementById('scr${i}').classList.toggle('d-none')">
          <td>${ikon[t.status] || '•'} ${escapeHtml(t.toko || '?')}</td><td class="text-end">${t.pencarian} cari</td>
          <td class="text-end ${t.kosong ? 'text-muted' : ''}">${t.kosong} kosong</td>
          <td class="text-end ${t.galat ? 'text-danger fw-bold' : 'text-muted'}">${t.galat} galat</td></tr>
        <tr class="d-none" id="scr${i}"><td colspan="4"><div style="max-height:200px;overflow-y:auto">${t.baris.map(b => `
          <div class="${b.tingkat === 'galat' || b.tingkat === 'blokir' ? 'text-danger' : b.tingkat === 'kosong' ? 'text-muted' : ''}">
            ${escapeHtml(b.jenis)} ${b.kata ? `'${escapeHtml(b.kata)}'` : ''} ${b.sumber ? `[${escapeHtml(b.sumber)}]` : ''}: ${b.jenis === 'toko' ? escapeHtml(b.tingkat) : `${b.n} listing`}
            ${b.galat ? `— ${escapeHtml(b.galat)}` : ''}</div>`).join('')}</div></td></tr>`).join('')}</tbody></table>`;
  }

  function ringkasCuriga(hilang, gagal) {
    let s = '';
    if (hilang.length) s += `<div class="alert alert-warning py-1 px-2 mb-2"><b>${hilang.length} sel hilang padahal tim punya harga</b> — cek manual (pencarian bisa meleset):
      <div style="max-height:120px;overflow-y:auto">${hilang.map(h => `<div>${escapeHtml(h.sheet)}!${escapeHtml(h.sel_tujuan)} · ${escapeHtml(h.produk)} · ${escapeHtml(h.toko)} (tim ${rp(h.perubahan.lama)})</div>`).join('')}</div></div>`;
    if (gagal.length) s += `<div class="alert alert-danger py-1 px-2 mb-2"><b>${gagal.length} sel tidak bisa diambil</b> (toko diblokir / scraping gagal) — ditandai abu-abu di Excel.</div>`;
    if (!s) s = '<div class="text-success mb-2">Tidak ada sel yang hilang padahal tim punya harga, dan tidak ada sel gagal.</div>';
    return s;
  }

  function infoAI(p) {
    const r = (p && p.ringkasan) || {};
    const el = document.getElementById('infoAI');
    if (!el) return;
    if (r.ai_boleh === false) { el.innerHTML = `<span class="badge bg-secondary">AI tidak dipakai</span> <span class="text-muted">${escapeHtml(r.ai_alasan || '')} — kasus ragu masuk REVIEW.</span>`; return; }
    const d = (r.langkah || {}).d || 0;
    el.innerHTML = `<span class="badge bg-success">AI aktif</span> <span class="text-muted">Prompt B ${r.ai_b || 0} panggilan (+${r.ai_b_cache || 0} dari cache), Prompt A ${r.ai_a || 0}, gagal ${r.ai_galat || 0} ·
      ${d} sel diputuskan AI (langkah d) · biaya Rp ${rp(Math.round(p.biaya_ai || 0))}</span>`;
  }

  function barisReview(h) {
    const kand = ((h.bukti || {}).kandidat_ragu || []).map(c =>
      `<div><a href="${escapeHtml(c.url || '#')}" target="_blank" rel="noopener">${escapeHtml((c.judul || '').slice(0, 80))}</a>${c.varian ? ` · ${escapeHtml(c.varian)}` : ''}
       ${c.alasan || c.ragu ? `<span class="text-muted">— ${escapeHtml(c.alasan || c.ragu)}</span>` : ''}</div>`).join('');
    return `<tr><td class="text-nowrap">${escapeHtml(h.sheet)}!${escapeHtml(h.sel_tujuan)}</td><td>${escapeHtml(h.produk)}</td>
      <td>${escapeHtml(h.toko)}</td><td class="text-end text-nowrap">${h.harga_dasar ? rp(h.harga_dasar) : '—'}</td>
      <td>${escapeHtml(h.catatan || '')}</td><td>${tautan(h)}${kand}</td></tr>`;
  }

  async function muatHasil(mode, pid) {
    pid = pid || (mode === 'review' ? document.getElementById('rProses').value : CFG.proses);
    if (!pid) return;
    const d = await (await fetch(`/mapping/proses/${pid}/hasil`)).json();
    if (!d.ok) { pesan(d.error || 'Gagal memuat.', 'danger'); return; }
    hasilSemua = d.hasil;
    LABEL_UBAH = Object.fromEntries(d.label_perubahan || []);
    if (mode === 'review') {
      const rows = hasilSemua.filter(h => h.status === 'REVIEW' || h.tindakan === 'review_saja');
      document.getElementById('tbodyReview').innerHTML = rows.length ? rows.map(barisReview).join('')
        : '<tr><td colspan="6" class="text-center text-muted p-4">Tidak ada yang perlu direview.</td></tr>';
      return;
    }
    document.querySelectorAll('[id^=rowProses]').forEach(r => r.classList.toggle('table-primary', r.id === `rowProses${pid}`));
    document.getElementById('judulHasil').textContent = `#${pid}`;
    document.getElementById('judulPerubahan').textContent = `proses #${pid}`;
    saringUbah = '';
    dipilih = new Set();
    kartuPerubahan(d.ringkasan_perubahan || {});
    tampilKesehatan(d.scraping, hasilSemua, document.getElementById('kesehatanScraping'));
    infoAI(d.proses);
    const isi = (id, nilai) => { const el = document.getElementById(id); const awal = el.options[0].outerHTML;
      el.innerHTML = awal + [...new Set(nilai)].filter(Boolean).sort().map(v => `<option>${escapeHtml(v)}</option>`).join(''); };
    isi('hSheet', hasilSemua.map(h => h.sheet));
    isi('hToko', hasilSemua.map(h => h.toko));
    saringHasil();
  }

  function saringHasil() {
    const s = document.getElementById('hStatus').value;
    saringUbah = document.getElementById('hPerubahan').value;
    const sh = document.getElementById('hSheet').value, tk = document.getElementById('hToko').value;
    const rows = hasilSemua.filter(h => (!s || h.status === s) && (!sh || h.sheet === sh) && (!tk || h.toko === tk)
      && (!saringUbah || (h.perubahan && h.perubahan.kategori === saringUbah)));
    const hitU = {};
    hasilSemua.forEach(h => { if (h.perubahan) hitU[h.perubahan.kategori] = (hitU[h.perubahan.kategori] || 0) + 1; });
    kartuPerubahan(hitU);
    barisTampil = rows;
    document.getElementById('tbodyHasil').innerHTML = rows.map(barisHasil).join('')
      || '<tr><td colspan="12" class="text-center text-muted p-4">Tidak ada.</td></tr>';
    labelEkspor();
    const hit = {};
    hasilSemua.forEach(h => { hit[h.status] = (hit[h.status] || 0) + 1; });
    document.getElementById('infoHasil').textContent =
      `${rows.length} sel — ` + Object.entries(hit).map(([k, v]) => `${k} ${v}`).join(' · ');
  }

  function pilihProses(pid) { CFG.proses = pid; muatHasil('hasil', pid); }

  // ─── Fase 3: set uji berlabel ───────────────────────────────────────────
  let setId = null, pasangan = [], posisi = 0, daftarTampil = [];

  async function kumpulUji() {
    const sheets = [...document.querySelectorAll('#uSheets input:checked')].map(x => x.value);
    const d = await kirimJson('/mapping/uji/kumpul', {
      sheets, maks_produk: document.getElementById('uProduk').value,
      maks_toko: document.getElementById('uToko').value, target: document.getElementById('uTarget').value,
      tambah_ke: document.getElementById('uTambah').checked ? setId : null, seed: Date.now() % 1000 });
    if (!d.ok) { pesan(d.error || 'Gagal memulai.', 'danger'); return; }
    sambung(d.job_id, `Kumpul set uji #${d.set_id}`);
  }

  async function pilihSet(id) {
    setId = id;
    document.querySelectorAll('[id^=rowSet]').forEach(r => r.classList.toggle('table-primary', r.id === `rowSet${id}`));
    const d = await (await fetch(`/mapping/uji/${id}/pasangan`)).json();
    if (!d.ok) { pesan(d.error || 'Gagal memuat.', 'danger'); return; }
    pasangan = d.pasangan;
    document.getElementById('kartuOpini').classList.toggle('d-none', !pasangan.length);
    document.getElementById('kartuScrapingSet').classList.toggle('d-none', !(d.scraping && d.scraping.ada_log));
    if (d.scraping && d.scraping.ada_log) tampilKesehatan(d.scraping, null, document.getElementById('kesehatanSet'));
    infoOpini();
    document.getElementById('kartuLabel').classList.toggle('d-none', !pasangan.length);
    document.getElementById('kartuNilai').classList.toggle('d-none', !pasangan.length);
    tampilLabel(0);
    tampilEvaluasi();
  }

  const tokenTeks = s => (String(s || '').toLowerCase().match(/[a-z0-9+]+/g) || []);

  // Kata spesifikasi umum yang bukan pembeda barang — tidak disorot.
  const UMUM = new Set(['ssd', 'hdd', 'nvme', 'pcie', 'gen3', 'gen4', 'gen5', 'm', '2', 'm2', '2280', 'sata', 'internal',
                        'eksternal', 'external', 'original', 'garansi', 'resmi', 'inch', 'monitor', 'hz', 'ips', 'va', 'led']);
  function sorot(teks, acuan) {
    // Kata di listing yang tidak ada di nama barang disorot (angka/kode = tebal).
    const ada = new Set(tokenTeks(acuan));
    // Pecah teks MENTAH jadi kata/bukan-kata, lalu escape tiap potong (entitas HTML tidak terpotong).
    return String(teks || '').split(/([A-Za-z0-9+]+)/).map((w, i) => {
      if (i % 2 === 0) return escapeHtml(w);
      const k = w.toLowerCase();
      return ada.has(k) || UMUM.has(k) ? escapeHtml(w)
        : `<mark class="${/\d/.test(w) ? 'fw-bold' : 'bg-light'}">${escapeHtml(w)}</mark>`;
    }).join('');
  }

  function hitungLabel() {
    const h = { SAMA: 0, BEDA: 0, LEWATI: 0 };
    pasangan.forEach(p => { if (p.jawaban_manusia) h[p.jawaban_manusia]++; });
    return h;
  }

  const bedaAI = p => p.ai && ['SAMA', 'BEDA'].includes(p.jawaban_manusia) && p.ai.putusan !== p.jawaban_manusia;

  let pratinjauOpini = {};
  async function infoOpini(muatServer = true) {
    const n = pasangan.filter(p => p.ada_opini_ai).length;
    const beda = pasangan.filter(bedaAI).length;
    if (muatServer) pratinjauOpini = await (await fetch(`/mapping/uji/${setId}/opini-ai`)).json();
    const pr = pratinjauOpini;
    document.getElementById('infoOpini').innerHTML =
      `AI sudah menilai <b>${n}/${pasangan.length}</b> pasangan · beda pendapat dengan label Anda: <b>${beda}</b>` +
      (pr.ok && pr.panggilan ? `<div class="text-muted">Sisa: ${pr.pasangan} pasangan = ${pr.panggilan} panggilan (${escapeHtml(pr.model)})${
        pr.perkiraan_biaya ? ` · perkiraan ±Rp ${rp(pr.perkiraan_biaya)} (rata-rata Rp ${String(pr.rata_biaya_b).replace('.', ',')}/panggilan dari ${pr.n_contoh_biaya} panggilan B sebelumnya)` : ''}</div>` : '');
    document.getElementById('btnOpini').disabled = !(pr.ok && pr.panggilan);
    const opt = document.querySelector('#lSaring option[value="beda_ai"]');
    if (opt) opt.textContent = `Beda dengan AI (${beda})`;
  }

  async function opiniAI() {
    if (!setId) return;
    const pr = await (await fetch(`/mapping/uji/${setId}/opini-ai`)).json();
    if (!pr.ok || !pr.panggilan) { pesan(pr.error || 'Semua pasangan sudah dinilai AI.', 'info'); return; }
    if (!confirm(`Jalankan validasi AI: ${pr.panggilan} panggilan Prompt B untuk ${pr.pasangan} pasangan` +
                 (pr.perkiraan_biaya ? `, perkiraan ±Rp ${rp(pr.perkiraan_biaya)}` : '') + '?')) return;
    const d = await kirimJson(`/mapping/uji/${setId}/opini-ai`, {});
    if (!d.ok) { pesan(d.error || 'Gagal memulai.', 'danger'); return; }
    sambung(d.job_id, `Validasi AI set uji #${setId}`);
  }

  function tampilLabel(ke) {
    const saring = document.getElementById('lSaring').value;
    daftarTampil = pasangan.filter(p => saring === 'semua' ? true : saring === 'belum' ? !p.jawaban_manusia
                                        : saring === 'beda_ai' ? bedaAI(p) : p.jawaban_manusia === saring);
    posisi = Math.max(0, Math.min(ke, daftarTampil.length - 1));
    const h = hitungLabel();
    document.getElementById('infoSet').textContent =
      `set #${setId} · ${h.SAMA + h.BEDA}/${pasangan.length} dilabel (Sama ${h.SAMA} · Bukan ${h.BEDA}${h.LEWATI ? ` · Lewati ${h.LEWATI}` : ''})`;
    const el = document.getElementById('isiLabel');
    const p = daftarTampil[posisi];
    if (!p) { el.innerHTML = '<div class="text-center text-muted p-4">Tidak ada pasangan di saringan ini. Selesai? Lanjut ke Penilaian di bawah.</div>'; return; }
    const hilang = tokenTeks(p.produk).filter(w => !new Set(tokenTeks(`${p.judul} ${p.varian}`)).has(w));
    el.innerHTML = `
      <div class="d-flex justify-content-between small text-muted mb-2"><span>${posisi + 1} / ${daftarTampil.length} · ${escapeHtml(p.sheet)} · ${escapeHtml(p.toko)}</span>
        ${p.jawaban_manusia ? `<span>label saat ini: <b>${p.jawaban_manusia}</b>${p.peninjau ? ` (${escapeHtml(p.peninjau)})` : ''}</span>` : ''}</div>
      <div class="row g-3">
        <div class="col-md-5">
          <div class="text-muted small">Barang di template tim</div>
          <div class="fs-6 fw-semibold mb-2">${escapeHtml(p.produk)}</div>
          ${p.saudara.length ? `<div class="text-muted small">Saudara di sheet (barang lain, jangan tertukar):</div>
            <ul class="small mb-2 ps-3">${p.saudara.map(s => `<li>${escapeHtml(s)}</li>`).join('')}</ul>` : ''}
          <div class="small text-muted">Isi sel tim untuk toko ini: <b>${escapeHtml(p.harga_tim === null ? '—' : (/^\d+$/.test(p.harga_tim) ? rp(p.harga_tim) : p.harga_tim))}</b></div>
        </div>
        <div class="col-md-7">
          <div class="text-muted small">Listing di ${escapeHtml(p.toko)}</div>
          <div class="fs-6 mb-1">${sorot(p.judul, p.produk)}</div>
          ${p.varian ? `<div class="mb-1">Varian: <b>${sorot(p.varian, p.produk)}</b></div>` : ''}
          <div class="small mb-1">Harga ${p.harga ? rp(p.harga) : '—'}${p.stok !== null && p.stok !== undefined ? ` · stok ${p.stok}` : ''}
            · <a href="${escapeHtml(p.url || '#')}" target="_blank" rel="noopener">buka listing <i class="bi bi-box-arrow-up-right"></i></a></div>
          ${hilang.length ? `<div class="small text-danger">Kata barang yang tidak ada di listing: ${escapeHtml(hilang.join(', '))}</div>` : ''}
        </div>
      </div>
      ${p.ai ? `<div class="alert ${bedaAI(p) ? 'alert-warning' : 'alert-light border'} small mt-3 mb-0">
        <b>Jawaban Anda: ${p.jawaban_manusia}</b>${p.label_pertama && p.label_pertama !== p.jawaban_manusia ? ` (awalnya ${p.label_pertama})` : ''} ·
        <b>AI: ${escapeHtml(p.ai.putusan || '?')}</b> <span class="text-muted">(${escapeHtml(p.ai.model || '')})</span>
        ${p.ai.kutipan_bukti ? `<div>Bukti AI: “${escapeHtml(p.ai.kutipan_bukti)}”</div>` : ''}
        ${(p.ai.perbedaan || []).length ? `<div>Perbedaan menurut AI: ${escapeHtml(p.ai.perbedaan.join('; '))}</div>` : ''}
        ${bedaAI(p) ? '<div class="mt-1">Berbeda pendapat — lihat lagi listingnya. Tekan S/B untuk mempertahankan atau mengubah label (label lama tetap tercatat).</div>' : ''}
      </div>` : ''}
      <div class="d-flex flex-wrap gap-2 mt-3">
        <button class="btn btn-success" onclick="Mapping.label('SAMA')"><i class="bi bi-check-lg me-1"></i>Sama <kbd>S</kbd></button>
        <button class="btn btn-danger" onclick="Mapping.label('BEDA')"><i class="bi bi-x-lg me-1"></i>Bukan <kbd>B</kbd></button>
        <button class="btn btn-outline-secondary" onclick="Mapping.label('LEWATI')">Lewati / tidak yakin <kbd>L</kbd></button>
        <span class="ms-auto"></span>
        <button class="btn btn-outline-secondary btn-sm" onclick="Mapping.tampilLabel(${posisi - 1})">←</button>
        <button class="btn btn-outline-secondary btn-sm" onclick="Mapping.tampilLabel(${posisi + 1})">→</button>
      </div>`;
  }

  async function label(jawaban) {
    const p = daftarTampil[posisi];
    if (!p) return;
    const peninjau = document.getElementById('peninjau').value.trim();
    localStorage.setItem('mappingPeninjau', peninjau);
    const saring = document.getElementById('lSaring').value;
    const alasan = saring === 'beda_ai' ? 'cek ulang beda AI' : '';
    const d = await kirimJson('/mapping/uji/label', { pasangan_id: p.id, jawaban, peninjau, alasan });
    if (!d.ok) { pesan(d.error || 'Gagal menyimpan label.', 'danger'); return; }
    p.jawaban_manusia = jawaban; p.peninjau = peninjau;
    if (d.ai) { p.ai = d.ai; p.label_pertama = d.label_pertama; }
    if (p.ada_opini_ai) infoOpini(false);
    tampilLabel(saring === 'semua' ? posisi + 1 : posisi);
  }

  document.addEventListener('keydown', ev => {
    if (CFG.mode !== 'uji' || !daftarTampil.length || ['INPUT', 'TEXTAREA', 'SELECT'].includes(ev.target.tagName)) return;
    const k = ev.key.toLowerCase();
    if (k === 's') label('SAMA');
    else if (k === 'b') label('BEDA');
    else if (k === 'l') label('LEWATI');
    else if (ev.key === 'ArrowRight') tampilLabel(posisi + 1);
    else if (ev.key === 'ArrowLeft') tampilLabel(posisi - 1);
  });

  async function nilaiUji() {
    if (!setId) return;
    const model = document.getElementById('nModel').value.trim();
    const d = await kirimJson(`/mapping/uji/${setId}/nilai`, {
      pakai_ai: document.getElementById('nAi').checked, model,
      tarif_masuk_per_juta: document.getElementById('nTarifMasuk').value,
      tarif_keluar_per_juta: document.getElementById('nTarifKeluar').value });
    if (!d.ok) { pesan(d.error || 'Gagal memulai.', 'danger'); return; }
    sambung(d.job_id, `Nilai set uji #${setId}`);
  }

  function tampilEvaluasi() {
    const daftar = (CFG.evaluasi || []).filter(e => e.set_id === setId);
    const el = document.getElementById('isiNilai');
    if (!daftar.length) { el.innerHTML = '<div class="text-muted">Belum dinilai. Label dulu minimal 200 pasangan, lalu tekan "Nilai sekarang".</div>'; return; }
    el.innerHTML = `<table class="table table-sm mb-2"><thead class="table-light"><tr><th>#</th><th>Model</th><th class="text-end">Label</th>
        <th class="text-end">SAMA otomatis</th><th class="text-end">Presisi</th><th class="text-end">Salah SAMA</th>
        <th class="text-end">REVIEW</th><th class="text-end">Mirip-beda</th><th class="text-end">Biaya/100</th><th>Hasil</th></tr></thead><tbody>
      ${daftar.map(e => { const r = e.ringkasan || {}; return `<tr role="button" onclick="Mapping.detailEvaluasi(${e.id})">
        <td>${e.id}</td><td>${escapeHtml(e.model || '')}${e.pakai_ai ? '' : ' <span class="badge bg-light text-dark border">tanpa AI</span>'}</td>
        <td class="text-end">${r.n ?? '—'}</td><td class="text-end">${r.sama_otomatis ?? '—'}</td>
        <td class="text-end fw-semibold">${r.presisi_pct ?? '—'}%</td><td class="text-end ${r.salah_sama ? 'text-danger fw-bold' : ''}">${r.salah_sama ?? '—'}</td>
        <td class="text-end">${r.review_pct ?? '—'}%</td><td class="text-end">${r.mirip_beda ?? '—'}</td>
        <td class="text-end">${r.biaya_per_100 !== undefined ? 'Rp ' + rp(Math.round(r.biaya_per_100)) : '—'}</td>
        <td>${e.status !== 'selesai' ? escapeHtml(e.status) : r.lulus ? '<span class="badge bg-success">LULUS</span>' : '<span class="badge bg-warning text-dark">belum lulus</span>'}</td></tr>`; }).join('')}
      </tbody></table><div id="detailNilai"></div>`;
  }

  async function detailEvaluasi(eid) {
    const d = await (await fetch(`/mapping/uji/evaluasi/${eid}`)).json();
    if (!d.ok) return;
    const e = d.evaluasi, r = e.ringkasan || {};
    const salah = (e.detail || []).filter(x => (x.sistem === 'SAMA' && x.manusia === 'BEDA') || (x.sistem === 'BEDA' && x.manusia === 'SAMA'));
    const review = (e.detail || []).filter(x => x.sistem === 'REVIEW');
    const baris = x => `<tr><td>${escapeHtml(x.produk)}<div class="text-muted">${escapeHtml(x.toko)}</div></td>
      <td><a href="${escapeHtml(x.url || '#')}" target="_blank" rel="noopener">${escapeHtml((x.judul || '').slice(0, 90))}</a>${x.varian ? ` · ${escapeHtml(x.varian)}` : ''}</td>
      <td>${x.sistem} (${escapeHtml(x.langkah)})</td><td>${x.manusia}</td><td class="text-muted">${escapeHtml(x.alasan || '')}</td></tr>`;
    const syarat = Object.entries(r.syarat || {}).map(([k, v]) => `${v ? '✅' : '❌'} ${k.replace(/_/g, ' ')}`).join(' · ');
    document.getElementById('detailNilai').innerHTML = `
      <div class="mb-2">${syarat}</div>
      ${r.kesepakatan_ai_pct !== undefined && r.kesepakatan_ai_pct !== null ? `<div class="mb-2">Kesepakatan label Anda dengan validasi AI: <b>${String(r.kesepakatan_ai_pct).replace('.', ',')}%</b> dari ${r.kesepakatan_ai_n} pasangan (informasi, bukan syarat lulus).
        ${(r.label_diubah || []).length ? `<br>Label diubah setelah cek ulang: ${r.label_diubah.length} — ${r.label_diubah.map(x => `${escapeHtml(x.produk)} (${x.dari}→${x.ke})`).join('; ')}` : ''}</div>` : ''}
      <div class="mb-2 text-muted">Langkah: ${Object.entries(r.langkah || {}).map(([k, v]) => `${k} ${v}`).join(' · ')}
        · AI ${r.ai_panggilan || 0} panggilan (${r.ai_dari_cache || 0} cache, ${r.ai_tidak_valid || 0} JSON tidak valid) · biaya Rp ${rp(Math.round(r.biaya_ai || 0))}</div>
      <h6 class="mt-3">Salah (${salah.length})</h6>
      <table class="table table-sm small"><thead><tr><th>Barang</th><th>Listing</th><th>Sistem</th><th>Manusia</th><th>Alasan sistem</th></tr></thead>
        <tbody>${salah.map(baris).join('') || '<tr><td colspan="5" class="text-muted">Tidak ada.</td></tr>'}</tbody></table>
      <h6>REVIEW (${review.length}; sebenarnya Sama ${r.review_sebenarnya_sama ?? 0})</h6>
      <table class="table table-sm small"><thead><tr><th>Barang</th><th>Listing</th><th>Sistem</th><th>Manusia</th><th>Alasan sistem</th></tr></thead>
        <tbody>${review.map(baris).join('')}</tbody></table>`;
  }

  document.addEventListener('DOMContentLoaded', () => {
    const p = sessionStorage.getItem('mappingPesan');
    if (p) { sessionStorage.removeItem('mappingPesan'); pesan(p); }
    if (CFG.tab === 'sumber') muatBaris();
    if (CFG.tab === 'pengaturan') muatKoneksi();
    if (CFG.tab === 'jalankan') { isiBlok(); if (CFG.job_aktif) sambungJobAktif(); }
    if (CFG.tab === 'hasil') muatHasil('hasil');
    if (CFG.tab === 'review' && CFG.mode !== 'uji') muatHasil('review');
    if (CFG.tab === 'review' && CFG.mode === 'uji') {
      document.getElementById('peninjau').value = localStorage.getItem('mappingPeninjau') || '';
      document.getElementById('nModel').addEventListener('input', ev => {
        ['nTarifMasuk', 'nTarifKeluar'].forEach(i => document.getElementById(i).classList.toggle('d-none', !ev.target.value.trim()));
      });
      if (CFG.set_uji) pilihSet(CFG.set_uji);
      if (CFG.job_aktif) sambungJobAktif();
    }
  });

  return { unggah, aksi, hapus, saringMasalah, muatBaris, muatBarisTunda,
           unggahMaster, simpanAlias, simpanAliasJadwal,
           jawab, simpanAtur, simpanKoneksi, tesKoneksi,
           isiBlok, pratinjau, mulai, lanjut, stop, muatHasil, saringHasil, pilihProses,
           kumpulUji, pilihSet, tampilLabel, label, nilaiUji, detailEvaluasi, saringPerubahan, opiniAI,
           pilihBaris, pilihSemua, eksporPilihan };
})();

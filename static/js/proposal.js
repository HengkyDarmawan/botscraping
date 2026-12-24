/*
 * Editor Proposal AI: chat di kiri, draf yang bisa disunting di kanan.
 *
 * Server adalah satu-satunya sumber keadaan. Setiap suntingan mengirim HANYA
 * bagian yang berubah, dan setiap jawaban membawa keadaan lengkap untuk
 * digambar ulang, kecuali kolom yang sedang diketik.
 */
(() => {
  const el = id => document.getElementById(id);
  const URL_P = '/nxtg/proposal/' + window.PROPOSAL.id;
  const TERMIN = window.PROPOSAL_TERMIN;
  const LABEL = { klien: 'Klien', tim: 'Arahan Anda', ai: 'AI' };
  const PETUNJUK = {
    klien: 'Tempel chat atau komentar klien di sini. Gambar tangkapan layar juga bisa ditempel.',
    tim: 'Contoh: harga booking 4,5 juta, domain setahun 1,2 juta, buat bahasanya lebih santai',
  };
  let S = window.PROPOSAL;
  let gambar = [];
  let sibuk = false;

  const rupiah = n => 'Rp ' + Number(n || 0).toLocaleString('id-ID');
  const angka = s => Number(String(s).replace(/\D/g, '') || 0);

  async function kirim(jalur, isi) {
    let r;
    try {
      r = await fetch(URL_P + jalur, { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(isi) });
    } catch (e) {
      return { ok: false, error: 'Server tidak bisa dihubungi. Pastikan aplikasinya masih berjalan.' };
    }
    try { return await r.json(); } catch (e) { return { ok: false, error: `Server galat (${r.status}).` }; }
  }

  // ─── Teks ⇄ struktur ──────────────────────────────────────────────────────
  const lingkupTeks = l => l.map(g => [g.bagian, ...g.butir.map(b => '- ' + b)].filter(Boolean).join('\n')).join('\n');
  function lingkupBaca(t) {
    const hasil = [];
    t.split('\n').map(x => x.trim()).filter(Boolean).forEach(b => {
      if (/^[-•]/.test(b)) {
        if (!hasil.length) hasil.push({ bagian: '', butir: [] });
        hasil[hasil.length - 1].butir.push(b.replace(/^[-•]\s*/, ''));
      } else hasil.push({ bagian: b, butir: [] });
    });
    return hasil;
  }
  const tahapanTeks = l => l.map(t => `${t.nama} | ${t.hari} | ${t.hasil}`).join('\n');
  const tahapanBaca = t => t.split('\n').filter(x => x.trim()).map(b => {
    const [nama, hari, ...hasil] = b.split('|').map(x => x.trim());
    return { nama, hari: angka(hari || ''), hasil: hasil.join(' | ') };
  });

  // ─── Gambar layar ─────────────────────────────────────────────────────────
  const isi = (e, nilai) => { if (e !== document.activeElement) e.value = nilai || ''; };

  function gambarPesan() {
    const w = el('pesan');
    w.replaceChildren();
    if (!S.pesan.length) {
      const p = document.createElement('p');
      p.className = 'text-muted small';
      p.textContent = 'Tempel permintaan klien di bawah. AI memilih template, menyusun draf, dan menyiapkan pertanyaan balasan.';
      w.append(p);
    }
    S.pesan.forEach(m => {
      const g = document.createElement('div');
      g.className = 'pa-gelembung pa-' + m.dari;
      const d = document.createElement('div');
      d.className = 'pa-dari';
      d.textContent = LABEL[m.dari] + (m.biaya != null ? ` · sekitar ${rupiah(m.biaya)}` : '');
      g.append(d, document.createTextNode(m.teks));
      w.append(g);
    });
    w.scrollTop = w.scrollHeight;
  }

  function gambarTemuan() {
    const w = el('temuan');
    w.replaceChildren();
    const wajib = S.temuan.filter(t => t.tingkat === 'wajib').length;
    const kosong = !S.pesan.length && !S.draf.judul && !S.draf.item.length;
    if (kosong) {
      w.textContent = 'Draf masih kosong. Mulai dari chat.';
      el('buat').disabled = true;
      return;
    }
    if (!S.temuan.length) w.textContent = 'Tidak ada temuan. Tetap baca sekali sebelum dikirim.';
    S.temuan.forEach(t => {
      const b = document.createElement('div');
      b.className = 'small mb-1';
      const i = document.createElement('i');
      i.className = 'bi me-1 ' + (t.tingkat === 'wajib' ? 'bi-x-circle-fill text-danger' : 'bi-exclamation-circle text-warning');
      const s = document.createElement('strong');
      s.textContent = t.bagian + ': ';
      b.append(i, s, document.createTextNode(t.pesan));
      w.append(b);
    });
    el('buat').disabled = sibuk || wajib > 0;
    el('buat').title = wajib ? `${wajib} hal wajib belum selesai` : '';
  }

  function kolom(lebar, label, input) {
    const d = document.createElement('div');
    d.className = lebar;
    const l = document.createElement('label');
    l.className = 'small text-muted';
    l.textContent = label;
    input.id = 'x' + Math.random().toString(36).slice(2);
    l.htmlFor = input.id;
    d.append(l, input);
    return d;
  }
  function masukan(nilai, simpan, atribut = {}) {
    const i = document.createElement('input');
    i.className = 'form-control form-control-sm';
    i.value = nilai ?? '';
    Object.assign(i, atribut);
    i.onchange = () => simpan(i.value);
    return i;
  }

  function gambarItem(kunci) {
    const w = el(kunci);
    if (w.contains(document.activeElement) && document.activeElement.tagName === 'INPUT') return;
    w.replaceChildren();
    S.draf[kunci].forEach((x, n) => {
      const ubah = (perubahan) => {
        const baru = S.draf[kunci].map((y, m) => (m === n ? { ...y, ...perubahan } : y));
        simpan({ [kunci]: baru });
      };
      const usul = x.sumber === 'ai';
      const b = document.createElement('div');
      b.className = 'pa-item' + (usul ? ' usul' : '');
      const r = document.createElement('div');
      r.className = 'row g-2 align-items-end';
      const nama = masukan(x.deskripsi, v => {
        const p = window.PROPOSAL_KATALOG.find(y => y.nama === v);
        ubah(p ? { deskripsi: v, harga: p.harga, sumber: 'katalog', termasuk: false } : { deskripsi: v });
      });
      nama.setAttribute('list', 'katalog');
      r.append(kolom('col-md-6', 'Nama', nama),
        kolom('col-3 col-md-1', 'Jumlah', masukan(x.qty, v => ubah({ qty: angka(v) || 1 }), { inputMode: 'numeric' })),
        kolom('col-3 col-md-2', 'Satuan', masukan(x.satuan, v => ubah({ satuan: v }))),
        kolom('col-6 col-md-3', x.termasuk ? 'Harga (termasuk)' : 'Harga satuan', masukan(x.harga ? x.harga.toLocaleString('id-ID') : '',
          v => ubah({ harga: angka(v), sumber: 'tim', termasuk: false }), { inputMode: 'numeric', placeholder: x.termasuk ? 'Termasuk' : 'Belum diisi' })),
        kolom('col-md-7', 'Keterangan', masukan(x.keterangan, v => ubah({ keterangan: v }))));
      if (kunci === 'item') {
        const t = document.createElement('select');
        t.className = 'form-select form-select-sm';
        [['', 'Otomatis'], ...Object.entries(TERMIN).map(([k, v]) => [k, v.label])].forEach(([k, v]) => t.add(new Option(v, k, false, k === x.termin)));
        t.onchange = () => ubah({ termin: t.value });
        r.append(kolom('col-md-3', 'Pembayaran', t));
      }
      const aksi = document.createElement('div');
      aksi.className = 'col-auto ms-auto';
      const hapus = document.createElement('button');
      hapus.className = 'btn btn-sm btn-outline-danger';
      hapus.innerHTML = '<i class="bi bi-trash"></i>';
      hapus.setAttribute('aria-label', 'Hapus ' + x.deskripsi);
      hapus.onclick = () => simpan({ [kunci]: S.draf[kunci].filter((_, m) => m !== n) });
      aksi.append(hapus);
      r.append(aksi);
      b.append(r);
      if (usul) {
        const k = document.createElement('div');
        k.className = 'small mt-2 d-flex align-items-center gap-2';
        k.append('Harga ini usulan AI, tidak ada di katalog atau arahan Anda.');
        const ok = document.createElement('button');
        ok.className = 'btn btn-sm btn-warning';
        ok.innerHTML = '<i class="bi bi-check-lg me-1"></i>Harga benar';
        ok.onclick = () => ubah({ sumber: 'tim' });
        k.append(ok);
        b.append(k);
      }
      w.append(b);
    });
    if (!S.draf[kunci].length) {
      const p = document.createElement('div');
      p.className = 'small text-muted';
      p.textContent = kunci === 'item' ? 'Belum ada item.' : 'Tidak ada.';
      w.append(p);
    }
  }

  function gambarDraf() {
    const d = S.draf;
    document.querySelectorAll('[data-k]').forEach(e => isi(e, d[e.dataset.k]));
    document.querySelectorAll('[data-klien]').forEach(e => isi(e, d.klien[e.dataset.klien]));
    document.querySelectorAll('[data-daftar]').forEach(e => isi(e, d[e.dataset.daftar].join('\n')));
    isi(el('f_lingkup'), lingkupTeks(d.lingkup));
    isi(el('f_tahapan'), tahapanTeks(d.tahapan));
    isi(el('pesan_klien'), S.pesan_klien);
    gambarItem('item');
    gambarItem('opsi');
    el('templat').value = d.templat || '';
    el('total').textContent = S.total_teks;
    el('jadwal').textContent = S.jadwal.length > 1
      ? 'Pembayaran: ' + S.jadwal.map(j => `${j.label} ${j.nominal}`).join(', ') + '.' : '';
    el('status').value = S.status;
    el('nomor').textContent = S.nomor ? 'No. ' + S.nomor : 'Nomor terbit saat PDF dibuat';
    if (!el('diperiksa').value) el('diperiksa').value = S.diperiksa || '';
    const u = el('unduh');
    u.replaceChildren();
    [['pdf', 'Lihat PDF', S.pdf && S.pdf + '?lihat=1'], ['pdf', 'Unduh PDF', S.pdf], ['word', 'Unduh Word', S.docx]].forEach(([ikon, teks, url]) => {
      if (!url) return;
      const a = document.createElement('a');
      a.href = url;
      a.className = 'btn btn-sm btn-outline-primary me-2';
      a.innerHTML = `<i class="bi bi-file-earmark-${ikon} me-1"></i>${teks}`;
      if (teks === 'Lihat PDF') a.target = '_blank';
      u.append(a);
    });
    if (S.basi) {
      const s = document.createElement('span');
      s.className = 'small text-danger';
      s.textContent = 'Draf sudah berubah. Buat ulang PDF sebelum dikirim.';
      u.append(s);
    }
  }

  function terima(h) {
    S = { ...S, ...h };
    gambarPesan();
    gambarDraf();
    gambarTemuan();
  }

  // ─── Simpan suntingan: berurutan supaya yang lama tidak menimpa yang baru ─
  let antre = Promise.resolve();
  function simpan(draf, lain = {}) {
    if (draf) S.draf = { ...S.draf, ...draf, klien: { ...S.draf.klien, ...(draf.klien || {}) } };
    el('simpanStatus').textContent = 'Menyimpan…';
    antre = antre.then(async () => {
      const h = await kirim('/draf', { draf: draf || {}, ...lain });
      el('simpanStatus').textContent = h.ok ? 'Tersimpan' : h.error;
      el('simpanStatus').className = 'small ms-auto ' + (h.ok ? 'text-success' : 'text-danger');
      if (h.ok) terima(h);
    });
    return antre;
  }

  document.querySelectorAll('[data-k]').forEach(e => { e.onchange = () => simpan({ [e.dataset.k]: e.value }); });
  document.querySelectorAll('[data-klien]').forEach(e => { e.onchange = () => simpan({ klien: { [e.dataset.klien]: e.value } }); });
  document.querySelectorAll('[data-daftar]').forEach(e => { e.onchange = () => simpan({ [e.dataset.daftar]: e.value.split('\n') }); });
  el('f_lingkup').onchange = e => simpan({ lingkup: lingkupBaca(e.target.value) });
  el('f_tahapan').onchange = e => simpan({ tahapan: tahapanBaca(e.target.value) });
  el('pesan_klien').onchange = e => simpan(null, { pesan_klien: e.target.value });
  document.querySelectorAll('[data-tambah]').forEach(b => {
    b.onclick = () => simpan({ [b.dataset.tambah]: [...S.draf[b.dataset.tambah],
      { deskripsi: 'Item baru', keterangan: '', qty: 1, satuan: 'paket', harga: 0, termasuk: false, termin: '', sumber: '' }] });
  });

  // ─── Chat ─────────────────────────────────────────────────────────────────
  const dari = () => document.querySelector('input[name=dari]:checked').value;
  function pilihDari(nilai) {
    document.querySelector(`input[name=dari][value=${nilai}]`).checked = true;
    el('teks').placeholder = PETUNJUK[nilai];
  }
  document.querySelectorAll('input[name=dari]').forEach(r => { r.onchange = () => pilihDari(r.value); });

  function gambarLampiran() {
    el('gambar').replaceChildren(...gambar.map((g, n) => {
      const b = document.createElement('button');
      b.className = 'btn p-0 border-0';
      b.title = 'Klik untuk membuang gambar';
      b.setAttribute('aria-label', 'Buang gambar ' + (n + 1));
      const i = new Image();
      i.src = g;
      i.alt = '';
      b.append(i);
      b.onclick = () => { gambar.splice(n, 1); gambarLampiran(); };
      return b;
    }));
  }
  // Diperkecil di browser: cukup tajam untuk dibaca AI, hemat token dan bandwidth.
  async function tambahGambar(berkas) {
    for (const f of [...berkas].filter(x => x.type.startsWith('image/')).slice(0, 3 - gambar.length)) {
      const b = await createImageBitmap(f);
      const skala = Math.min(1, 1600 / Math.max(b.width, b.height));
      const c = document.createElement('canvas');
      c.width = Math.round(b.width * skala);
      c.height = Math.round(b.height * skala);
      c.getContext('2d').drawImage(b, 0, 0, c.width, c.height);
      gambar.push(c.toDataURL('image/jpeg', 0.85));
    }
    gambarLampiran();
  }
  el('pilihGambar').onclick = () => el('berkasGambar').click();
  el('berkasGambar').onchange = e => { tambahGambar(e.target.files); e.target.value = ''; };
  el('teks').addEventListener('paste', e => { if (e.clipboardData.files.length) { e.preventDefault(); tambahGambar(e.clipboardData.files); } });

  let jam = null;
  function setSibuk(ya, teks) {
    sibuk = ya;
    clearInterval(jam);
    if (ya && teks) {
      const mulai = Date.now();
      jam = setInterval(() => { el('kirim').lastChild.textContent = `${teks} ${Math.round((Date.now() - mulai) / 1000)} dtk`; }, 1000);
    }
    el('kirim').disabled = ya;
    el('kirim').innerHTML = ya && teks ? `<span class="spinner-border spinner-border-sm me-1"></span>${teks}` : '<i class="bi bi-send me-1"></i>Kirim ke AI';
    gambarTemuan();
  }

  el('kirim').onclick = async () => {
    const teks = el('teks').value.trim();
    el('galat').textContent = '';
    if (!teks && !gambar.length) { el('galat').textContent = 'Tempel permintaan klien atau tulis arahan dulu.'; return; }
    document.activeElement.blur();
    await antre;
    setSibuk(true, 'AI sedang menyusun…');
    const baru = !S.pesan.length;
    const h = await kirim('/chat', { dari: dari(), teks, gambar, templat: baru || el('templat').value !== S.draf.templat ? el('templat').value : '' });
    setSibuk(false);
    if (!h.ok) { el('galat').textContent = h.error; return; }      // teks tetap ada untuk dicoba lagi
    el('teks').value = '';
    gambar = [];
    gambarLampiran();
    terima(h);
    pilihDari('tim');
  };
  el('teks').addEventListener('keydown', e => { if (e.key === 'Enter' && (e.ctrlKey || e.metaKey) && !sibuk) el('kirim').click(); });
  el('templat').onchange = e => { if (S.pesan.length && e.target.value) simpan({ templat: e.target.value }); };

  el('salin').onclick = async () => {
    const t = el('pesan_klien');
    try { await navigator.clipboard.writeText(t.value); } catch (e) { t.select(); document.execCommand('copy'); }
    el('salin').innerHTML = '<i class="bi bi-check-lg me-1"></i>Tersalin';
    setTimeout(() => { el('salin').innerHTML = '<i class="bi bi-clipboard me-1"></i>Salin'; }, 1800);
  };

  // ─── Berkas & status ──────────────────────────────────────────────────────
  el('buat').onclick = async () => {
    await antre;
    const p = el('hasil');
    p.className = 'small mt-2';
    p.textContent = 'Membuat Word dan PDF…';
    setSibuk(true);
    const h = await kirim('/buat', { diperiksa: el('diperiksa').value, ttd: !!(el('ttd') && el('ttd').checked) });
    setSibuk(false);
    p.className = 'small mt-2 ' + (h.ok && !h.peringatan ? 'text-success' : 'text-danger');
    p.textContent = h.ok ? (h.peringatan || `Proposal ${h.nomor} jadi. Buka PDF-nya sebelum dikirim.`) : h.error;
    if (h.ok) terima(h);
  };
  el('status').onchange = async e => {
    const h = await kirim('/status', { status: e.target.value });
    const p = el('hasil');
    p.className = 'small mt-2 ' + (h.ok ? 'text-success' : 'text-danger');
    p.textContent = h.ok ? 'Status disimpan.' : h.error;
    if (h.ok) terima(h); else el('status').value = S.status;
  };

  pilihDari(S.pesan.length ? 'tim' : 'klien');
  terima({});
})();

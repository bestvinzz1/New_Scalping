# Dashboard ScalpingMonitor

## Menjalankan

Jalankan scanner seperti biasa. Setelah itu, buka terminal kedua di folder proyek dan jalankan:

```powershell
python -m streamlit run streamlit_app.py
```

Dashboard terbuka di `http://localhost:8501`. Scanner dan monitor live memakai database aktif `core/data/scalping.db`. Riwayat/performa juga membaca data arsip `data/scalping.db` bila file itu tersedia; tabel riwayat menandai asal database.

Halaman **Monitor live** memperbarui state scanner setiap 5 detik. Scanner sendiri mengambil scan baru setiap sekitar 12 detik, jadi tampilan berubah setelah hasil scan berikutnya tersimpan. Halaman performa dan backtest memperbarui data saat halaman dibuka ulang atau filter dijalankan.

Daftar aktif menampilkan hingga dua level Support dan Resistance fractal. Jika tidak ada fractal di bawah/atas harga sekarang, AFL menyediakan 52-week low/high sebagai fallback. Tabel juga menunjukkan jarak persentase dari harga terakhir ke Support/Resistance terdekat.

Jika Streamlit belum terpasang:

```powershell
python -m pip install -r requirements-dashboard.txt
```

## Universe saham dan fundamental Yahoo Finance

Halaman **Database pasar dan fundamental IDX** mengambil universe saham Indonesia
(.JK) melalui screener Yahoo Finance. Tombol **Perbarui universe dari Yahoo Finance**
mengganti daftar ticker aktif dengan seluruh saham yang dikembalikan Yahoo. Jumlah dan
kelengkapan data mengikuti cakupan Yahoo Finance; emiten atau pos laporan yang tidak
tersedia dari Yahoo tidak dapat ditampilkan. Rasio harian, laporan kuartalan, dan
laporan tahunan diambil dari Yahoo Finance.

Saat laporan kuartalan atau tahunan diambil, laporan tahunan FY tahun berjalan dibuat
sebagai **annualised**: jumlahkan nilai kuartal yang tersedia, lalu proyeksikan
berdasarkan jumlah kuartal yang telah berlalu. Laba rugi, arus kas, dan EPS merupakan
estimasi; aset, utang, dan ekuitas memakai saldo terakhir yang dilaporkan. Estimasi
ditandai `Annualised` dan tidak akan menimpa laporan FY aktual bila tersedia.
Nilai laporan ditampilkan dalam mata uang pelaporan Yahoo Finance (misalnya USD untuk
AADI), bukan otomatis dikonversi ke rupiah. Tombol **Ambil laporan keuangan dari Yahoo
Finance** pada detail emiten memperbarui satu saham; sinkronisasi massal memerlukan
permintaan tambahan per ticker dan dapat memakan waktu untuk universe besar.

Sinkronisasi melalui command line (universe Yahoo akan ditemukan otomatis bila belum
ada):

```powershell
python scripts/daily_sync.py --fund --statements --annual
```

## Data yang disimpan untuk evaluasi

- **Snapshot scan**: satu set data setiap putaran, termasuk semua kolom asli AmiBroker, waktu, ticker, harga, value, range, posisi saham, composite, Stock75/90/50, ATR, Haka/Haki, EXIT, close=high, apakah bar hari ini, serta status filter. Data mentah disimpan dalam bentuk terkompresi di SQLite agar aturan entry dapat diuji ulang.
- **Episode**: satu periode saham berada di filter. Episode dimulai saat `NEW_IN` atau `RE-ENTRY` dan selesai saat `OUT`; pemindaian berulang selama posisi tetap aktif masih satu episode. Entry ulang setelah OUT menjadi episode baru. Data mencakup harga/waktu/rank entry, harga/waktu EXIT, alasan keluar, return, durasi, serta max favorable/adverse move.
- **Forward checks**: harga setelah 1, 5, 10, 15, 30, dan 60 menit. Pengukuran memakai scan pertama setelah target waktu ketika harga tersedia.
- **Scan metadata**: jumlah baris, kandidat, posisi aktif, entry, re-entry, dan exit pada setiap putaran.

Tabel utamanya adalah `scan_runs`, `scan_observations`, `signal_events`, `signal_performance`, dan `screener_history`. CSV riwayat tetap dibuat sebagai ekspor spreadsheet; database adalah sumber data utama.

Snapshot mulai terkumpul setelah scanner dimulai ulang dengan versi kode ini. Buffer `data/_scan_buffer.csv` hanya berisi hasil scan terakhir dan tidak dapat dipakai untuk membuat snapshot masa lalu.

Halaman **Performa dan riwayat** menyediakan ringkasan per tanggal entry dan statistik seperti expectancy per episode, win rate, profit factor, rasio rata-rata menang/rugi, losing streak, serta drawdown proxy. Drawdown akun yang sebenarnya memerlukan modal dan ukuran posisi aktual; statistik return episode saat ini belum memasukkan keduanya maupun biaya transaksi.

Filter Value untuk entry baru: **lebih dari Rp5 miliar pada sesi 1 (09:00–12:00)** dan **lebih dari Rp10 miliar pada sesi 2 (13:00–16:15)**. Di luar dua sesi tersebut, scanner tidak menerima entry baru. Saham yang sudah aktif tetap diteruskan ke State Engine.
Filter tersebut adalah aturan scanner live; aturan BUY dan paper trade pada
halaman Robo Trading dijelaskan terpisah di bawah.

## Batas simulasi

Replay memakai harga yang terlihat pada waktu scan. Episode aktif yang belum menerima EXIT di akhir hari ditutup pada harga scan terakhir sebagai `SESSION_END`. Hasil belum memperhitungkan fee, pajak, spread, slippage, atau batas likuiditas order.

## Universe Top Gainer, sizing, dan exit paper trade

Halaman **Robo Trading & Position Sizing** membentuk ranking dari histori tabel
`daily_technical` di `data/market_data.db`: Top 50 return positif selama 21 sesi
ditandai `A`, 63 sesi `B`, dan 126 sesi `C`. Tag digabung, misalnya `AB`; tiap
horizon hanya dihitung bila tersedia cukup sesi historis. Ranking tersimpan di
`universe_rank_cache` dan diperbarui saat data EOD berubah.
Data historis OHLCV, nilai transaksi, MA8, ATR(14), dan range dihitung oleh
formula AmiBroker `TechnicalDaily.afl` lalu diimpor ke tabel `daily_technical`.
Untuk mengisi histori awal 252 bar, jalankan `python scripts/daily_sync.py --history`.
Eksplorasi harian biasa tetap mengambil bar terakhir; eksplorasi histori
menggunakan salinan sementara project AmiBroker agar tidak mengubah konfigurasi
APX yang digunakan untuk sinkronisasi harian.

Sebelum tampil sebagai kandidat, saham harus memiliki salah satu tag universe,
turnover harian minimal Rp2,5 miliar, dan daily range `(High - Low) / Low` atau
ATR(14) di atas 5%. Sinyal BUY juga mensyaratkan harga 0–3% di atas S1 dan R1
setidaknya 25% di atas harga. Sizing memakai risiko tetap 0,3% modal, stop loss
di S1, dan nilai posisi dibatasi 20% modal per saham. Tombol **Simulasi Buy**
membuka posisi paper secara manual; tidak ada order broker.

Posisi ditutup penuh saat menyentuh R1 (TP), menembus S1 (cut loss), atau harga
breakdown di bawah MA8 Daily (trailing stop). Data turnover, MA8 Daily, kode
universe, serta status transaksi disimpan pada database pasar dan tabel
`paper_trades`. MA8 Daily memerlukan delapan penutupan EOD; ranking 6 bulan
memerlukan setidaknya 127 sesi data historis.

## Robo Trading & Position Sizing V3

Menu **Robo Trading & Position Sizing V3** memakai database terpisah
`data/scalpingmonitor_v3.db` untuk ranking, sinyal, posisi, transaksi, dan
pengaturan. Scanner AmiBroker yang sudah berjalan tetap menjadi satu-satunya
exploration: observer V3 hanya membaca `scan_runs` dan `scan_observations`
dari `core/data/scalping.db` secara read-only. Observer dapat dinyalakan atau
dihentikan dari sidebar halaman V3 dan tidak membuat sesi COM baru.

Observer memeriksa snapshot setiap 2 detik secara default; ringkasan, kandidat,
dan posisi aktif menyegarkan tampilan setiap 5 detik. Ranking live dihitung dari
kolom RS yang ditambahkan ke output scanner untuk seluruh saham pada setiap scan,
tanpa membuka exploration kedua. Horizon yang dipakai adalah 1, 5, 21, 63, dan
126 sesi; A/B/C/D/E menandai Top 50 pada masing-masing horizon. Saham tanpa
kolom RS lengkap tidak diberi ranking. AmiBroker perlu setidaknya 127 bar per
saham dan benchmark IHSG agar horizon 6 bulan tersedia. Kolom EOD tambahan dari
`TechnicalDaily.afl` juga disalin ke basis data V3 saat technical sync berjalan.
Watchlist menyaring saham dengan estimasi nilai transaksi rata-rata 20 hari
minimal Rp3 miliar, dihitung sebagai `MA(Close, 20) * MA(Volume, 20)`.
Saham tanpa nilai rata-rata tersebut tidak ditampilkan. Kolom Risk : Reward ke
R1 memakai Last Price sebagai entry, S1 sebagai risiko, dan R1 sebagai reward:
`(Last Price - S1) : (R1 - Last Price)`. Contoh harga 1.000, S1 900, dan R1
1.300 ditampilkan sebagai `1 : 3.00`.

Kandidat paper BUY harus masuk Top 50 setidaknya satu horizon, memiliki Daily
Value minimal Rp2,5 miliar dan volatilitas range atau ATR di atas 5%, berada
0–3% dari S1, memiliki upside ke R1 minimal 25%, risiko harga maksimal 3%, dan
S1 bukan 52-week low. Stop awal berada dua tick IDX di bawah S1. Sizing
membatasi risiko hingga 0,3% modal, alokasi hingga 25% modal per saham, maksimal
8 posisi, serta memperhitungkan fee beli 0,15% dan fee jual 0,25%.

Pembelian selalu memerlukan konfirmasi manual dan hanya dicatat sebagai paper
trade; tidak ada integrasi broker. Pada 3R (default), sistem menjual sekitar 15%
posisi dalam satuan lot, lalu memindahkan stop ke break-even. Jika ukuran hanya
satu lot, seluruh saham dipertahankan dan stop tetap dipindahkan ke break-even
karena partial kurang dari satu lot tidak mungkin dilakukan. Sisa posisi keluar
saat harga menembus break-even atau saat Daily Close terkonfirmasi di bawah
MA8.

Data V3 tersimpan terpisah dari database scanner dan menu lama. Ranking tetap
kosong/incomplete sampai histori EOD serta benchmark yang cukup tersedia;
validasi kompilasi formula AFL/APX tetap memerlukan AmiBroker.

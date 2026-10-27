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

## Data yang disimpan untuk evaluasi

- **Snapshot scan**: satu set data setiap putaran, termasuk semua kolom asli AmiBroker, waktu, ticker, harga, value, range, posisi saham, composite, Stock75/90/50, ATR, Haka/Haki, EXIT, close=high, apakah bar hari ini, serta status filter. Data mentah disimpan dalam bentuk terkompresi di SQLite agar aturan entry dapat diuji ulang.
- **Episode**: satu periode saham berada di filter. Episode dimulai saat `NEW_IN` atau `RE-ENTRY` dan selesai saat `OUT`; pemindaian berulang selama posisi tetap aktif masih satu episode. Entry ulang setelah OUT menjadi episode baru. Data mencakup harga/waktu/rank entry, harga/waktu EXIT, alasan keluar, return, durasi, serta max favorable/adverse move.
- **Forward checks**: harga setelah 1, 5, 10, 15, 30, dan 60 menit. Pengukuran memakai scan pertama setelah target waktu ketika harga tersedia.
- **Scan metadata**: jumlah baris, kandidat, posisi aktif, entry, re-entry, dan exit pada setiap putaran.

Tabel utamanya adalah `scan_runs`, `scan_observations`, `signal_events`, `signal_performance`, dan `screener_history`. CSV riwayat tetap dibuat sebagai ekspor spreadsheet; database adalah sumber data utama.

Snapshot mulai terkumpul setelah scanner dimulai ulang dengan versi kode ini. Buffer `data/_scan_buffer.csv` hanya berisi hasil scan terakhir dan tidak dapat dipakai untuk membuat snapshot masa lalu.

Halaman **Performa dan riwayat** menyediakan ringkasan per tanggal entry dan statistik seperti expectancy per episode, win rate, profit factor, rasio rata-rata menang/rugi, losing streak, serta drawdown proxy. Drawdown akun yang sebenarnya memerlukan modal dan ukuran posisi aktual; statistik return episode saat ini belum memasukkan keduanya maupun biaya transaksi.

Filter Value untuk entry baru: **lebih dari Rp5 miliar pada sesi 1 (09:00–12:00)** dan **lebih dari Rp10 miliar pada sesi 2 (13:00–16:15)**. Di luar dua sesi tersebut, scanner tidak menerima entry baru. Saham yang sudah aktif tetap diteruskan ke State Engine.

## Batas simulasi

Replay memakai harga yang terlihat pada waktu scan. Episode aktif yang belum menerima EXIT di akhir hari ditutup pada harga scan terakhir sebagai `SESSION_END`. Hasil belum memperhitungkan fee, pajak, spread, slippage, atau batas likuiditas order.

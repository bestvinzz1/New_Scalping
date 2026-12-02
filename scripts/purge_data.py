"""
Script Manual / Utilitas: Auto Purge & Rekap Statistik Database
ScalpingMonitor (core/data/scalping.db)

Penggunaan:
    python scripts/purge_data.py --stats
    python scripts/purge_data.py --keep 3
    python scripts/purge_data.py --dry-run
    python scripts/purge_data.py --keep 3 --no-vacuum
"""

import argparse
import sys
from pathlib import Path

# Pastikan root direktori terdaftar di sys.path
BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from core.database import (
    DATABASE_FILE,
    get_daily_statistics_summary,
    purge_old_scan_data,
)


def main():
    parser = argparse.ArgumentParser(
        description="Mekanisme Auto-Purge Data Observasi Scanner & Rekap Statistik Harian"
    )
    parser.add_argument(
        "--stats",
        action="store_true",
        help="Tampilkan hasil ringkasan statistik sesi sore hari ini",
    )
    parser.add_argument(
        "--date",
        type=str,
        default=None,
        help="Tanggal target untuk statistik (format YYYY-MM-DD, default: hari ini)",
    )
    parser.add_argument(
        "--keep",
        type=int,
        default=3,
        help="Jumlah hari bursa terakhir yang dipertahankan (default: 3 hari)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Hanya cek tanggal dan jumlah baris data yang akan dipurge tanpa menghapus",
    )
    parser.add_argument(
        "--no-vacuum",
        action="store_true",
        help="Jangan jalankan VACUUM setelah purge (lebih cepat, namun file size belum mengecil)",
    )

    args = parser.parse_args()

    # 1. Tampilkan Statistik Sore
    print()
    stats = get_daily_statistics_summary(target_date=args.date)
    print(stats["console_report"])
    print()

    if args.stats and not (args.dry_run or "--keep" in sys.argv):
        return

    # 2. Cek atau Eksekusi Purge
    print("=" * 80)
    print(f"🧹 PEMERIKSAAN & PURGE DATA OBSERVASI SCANNER (> {args.keep} HARI)")
    print("=" * 80)

    if not DATABASE_FILE.exists():
        print(f"Database tidak ditemukan di: {DATABASE_FILE}")
        return

    file_size_gb = DATABASE_FILE.stat().st_size / (1024 ** 3)
    print(f"Lokasi Database : {DATABASE_FILE}")
    print(f"Ukuran Saat Ini : {file_size_gb:.2f} GB ({DATABASE_FILE.stat().st_size:,} bytes)")

    if args.dry_run:
        import sqlite3
        conn = sqlite3.connect(f"file:{DATABASE_FILE}?mode=ro", uri=True)
        c = conn.cursor()
        c.execute("""
            SELECT DISTINCT trade_date
            FROM scan_runs
            WHERE trade_date IS NOT NULL AND trade_date != ''
            ORDER BY trade_date DESC
        """)
        all_dates = [r[0] for r in c.fetchall()]
        conn.close()

        print(f"\nTotal tanggal bursa di database: {len(all_dates)} hari")
        print(f"Daftar tanggal: {all_dates}")

        if len(all_dates) <= args.keep:
            print(f"\n[DRY RUN] Hanya ada {len(all_dates)} hari (<= {args.keep}). Tidak ada yang akan dipurge.")
        else:
            kept = all_dates[:args.keep]
            purged = all_dates[args.keep:]
            print(f"\n[DRY RUN] Hari yang DIPERTAHANKAN ({args.keep} hari) : {kept}")
            print(f"[DRY RUN] Hari yang AKAN DI-PURGE ({len(purged)} hari) : {purged}")
            print(f"[DRY RUN] Mode dry-run aktif, tidak ada data yang dihapus.")
        return

    # Jalankan Auto Purge Sebenarnya
    print(f"\nMemulai proses pembersihan data lebih dari {args.keep} hari bursa...")
    run_vacuum = not args.no_vacuum
    res = purge_old_scan_data(days_to_keep=args.keep, run_vacuum=run_vacuum)

    if res["status"] == "SUCCESS":
        print(f"\n✅ PURGE BERHASIL!")
        print(f"• Hari yang dipurge   : {len(res['purged_dates'])} hari ({', '.join(res['purged_dates'])})")
        print(f"• Scan Runs terhapus  : {res['runs_deleted']:,} run")
        print(f"• Observasi terhapus  : {res['observations_deleted']:,} baris")
        print(f"• Ukuran Awal         : {res['initial_size_mb']:.1f} MB ({res['initial_size_mb'] / 1024:.2f} GB)")
        print(f"• Ukuran Akhir        : {res['final_size_mb']:.1f} MB ({res['final_size_mb'] / 1024:.2f} GB)")
        print(f"• Ruang Dibebaskan    : {res['freed_mb']:.1f} MB ({res['freed_mb'] / 1024:.2f} GB)")
    else:
        print(f"\nℹ️ {res.get('message', 'Tidak ada data yang dipurge.')}")

    print("=" * 80)


if __name__ == "__main__":
    main()

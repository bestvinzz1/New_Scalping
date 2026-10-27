
from datetime import datetime


class ScreeningService:
    """
    Screening saham di Python.

    Tugas:
    1. Menentukan saham baru yang lolos filter.
    2. Mempertahankan saham yang sudah aktif sampai EXIT = 1.
    3. Menghasilkan daftar alert Close = High.
    """

    def __init__(self):
        self.last_stats = {}

    @staticmethod
    def number(row, column, default=0.0):
        try:
            value = row.get(column, default)

            if value is None or str(value).strip() == "":
                return default

            return float(str(value).replace(",", "").strip())

        except (TypeError, ValueError):
            return default

    @classmethod
    def ticker(cls, row):
        return str(row.get("Ticker", "")).strip().upper()

    @classmethod
    def is_exit(cls, row):
        return cls.number(row, "EXIT") == 1

    @classmethod
    def is_close_high(cls, row):
        # Gunakan flag dari AFL jika tersedia.
        flag = cls.number(row, "ALERT Close=High", -1)

        if flag >= 0:
            return flag == 1

        # Fallback jika kolom alert tidak tersedia.
        close = cls.number(
            row,
            "Last Price",
            cls.number(row, "Close")
        )
        high = cls.number(row, "DEBUG Daily High")

        return close > 0 and high > 0 and round(close, 2) == round(high, 2)

    @classmethod
    def entry_conditions(cls, row):
        range_pct = cls.number(row, "Range %")
        stock_pct = cls.number(row, "Stock Position %")
        composite_pct = cls.number(row, "Composite %")
        close_high = cls.is_close_high(row)

        # Sesuai aturan screening: Range harus lebih dari 4%.
        if range_pct <= 4:
            return False

        # Dynamic filter.
        if composite_pct < 25:
            return stock_pct > 75

        if composite_pct < 50:
            return stock_pct > 90

        return close_high

    @staticmethod
    def value_threshold():
        now = datetime.now().astimezone()
        current_time = (
            now.hour * 10000
            + now.minute * 100
            + now.second
        )

        # Sesi 1: 09:00 sampai 12:00.
        if 90000 <= current_time <= 120000:
            return 5_000_000_000

        # Sesi 2: 13:00 sampai 16:15.
        if 130000 <= current_time <= 161500:
            return 10_000_000_000

        # Di luar jam screening, jangan masukkan saham baru.
        return float("inf")

    @classmethod
    def value_of(cls, row):
        # Value utama dari AFL adalah Rupiah, bukan Bio.
        if row.get("Value") not in (None, ""):
            return cls.number(row, "Value")

        # Fallback jika sumber hanya menyediakan Value (Bio).
        return cls.number(row, "Value (Bio)") * 1_000_000_000

    
    def process(self, rows, active_tickers=()):
        """
        Returns:
            state_rows: seluruh saham aktif + kandidat baru untuk StateEngine.update()
            close_high_rows: kandidat baru yang valid untuk alert Close = High

        Aturan:
        - Saham aktif selalu diteruskan ke State Engine.
        - EXIT hanya mengikuti sinyal EXIT = 1 dari AFL.
        - Kandidat baru harus lolos entry conditions dan Value.
        """

        active = {
            str(ticker).strip().upper()
            for ticker in active_tickers
        }

        threshold = self.value_threshold()

        state_rows = []
        close_high_rows = []

        total_rows = 0
        eligible_rows = 0
        active_rows = 0
        exit_rows = 0

        for source_row in rows:
            ticker = self.ticker(source_row)

            if not ticker:
                continue

            total_rows += 1

            row = dict(source_row)
            row["Ticker"] = ticker

            is_active = ticker in active
            exit_signal = self.is_exit(row)

            if is_active:
                # Saham aktif keluar dari monitor jika Value turun di bawah
                # batas yang diminta. Baris Value kosong tidak memicu exit.
                value_available = (
                    row.get("Value") not in (None, "")
                    or row.get("Value (Bio)") not in (None, "")
                )
                if value_available and self.value_of(row) < 5_000_000_000:
                    row["_force_exit"] = True
                    row["_exit_reason"] = "Value < Rp5 miliar"

                # Sinyal EXIT=1 dari AFL tetap diproses oleh State Engine.
                state_rows.append(row)
                active_rows += 1

                if exit_signal or row.get("_force_exit"):
                    exit_rows += 1

                continue

            # Saham baru harus memenuhi seluruh filter.
            value_ok = self.value_of(row) > threshold
            entry_ok = self.entry_conditions(row) and value_ok

            # EXIT dari AFL tidak boleh membuat saham baru masuk.
            if not entry_ok or exit_signal:
                continue

            state_rows.append(row)
            eligible_rows += 1

            if self.is_close_high(row):
                close_high_rows.append(row)

        self.last_stats = {
            "raw_rows": total_rows,
            "active_tickers": len(active),
            "active_rows_processed": active_rows,
            "exit_signals": exit_rows,
            "new_candidates": eligible_rows,
            "close_high_alerts": len(close_high_rows),
        }

        return state_rows, close_high_rows

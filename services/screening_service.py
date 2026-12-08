
from datetime import datetime
from pathlib import Path

from services.market_cap_filter import MarketCapFilter
from services.scalping_rules import compute_cmp_atr_ratio, compute_stk_atr_ratio


MAX_TODAY_PERCENT = 8.0
EXCLUDE_TICKERS_FILE = Path(__file__).resolve().parents[1] / "data" / "exclude_tickers.txt"


def load_exclude_tickers(file_path=None):
    """Load optional excluded tickers (e.g. FCA / 10% limit boards) from text file."""
    path = Path(file_path or EXCLUDE_TICKERS_FILE)
    if not path.exists():
        return set()
    excluded = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        cleaned = line.split("#", 1)[0].strip().upper()
        if cleaned:
            excluded.add(cleaned)
    return excluded


class ScreeningService:
    """
    Screening saham di Python.

    Tugas:
    1. Menentukan saham baru yang lolos filter.
    2. Mempertahankan saham yang sudah aktif sampai EXIT = 1.
    3. Menghasilkan daftar alert Close = High.
    """

    def __init__(self, market_cap_filter=None):
        self.last_stats = {}
        self.market_cap_filter = (
            market_cap_filter if market_cap_filter is not None else MarketCapFilter()
        )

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
        atr_pct = cls.number(row, "Volatility ATR %", cls.number(row, "ATR14 %", 0.0))
        if atr_pct < 4.0:
            return False

        stk_atr = compute_stk_atr_ratio(row)
        cmp_atr = compute_cmp_atr_ratio(row)
        if stk_atr is None or cmp_atr is None:
            return False

        if cmp_atr < 0.25:
            return stk_atr >= 0.375 - 1e-9

        return stk_atr >= (1.5 * cmp_atr) - 1e-9

    @classmethod
    def watchlist_entry_conditions(cls, row):
        """
        Aturan tambahan ScalpingFilter Watchlist untuk kandidat baru:
        1. Jika IHSG New Low (Low < Prev Low), harga saat ini wajib > Prev High (H-1).
        2. Harga saat ini wajib di atas MA8 dan MA13.
        3. Jika candle kemarin break low H-2 (Prev Low < Prev2 Low) -> Skip.
        4. Volume Surge vs VMA13 Prev berdasarkan Avg Value 13D:
           - < 10 Miliar  : >= 5.0x VMA13 Prev
           - 10-50 Miliar : >= 2.5x VMA13 Prev
           - > 50 Miliar  : >= 1.25x VMA13 Prev
        """
        last_price = cls.number(row, "Last Price", cls.number(row, "Close", 0.0))

        if last_price > 0:
            if cls.number(row, "IHSG New Low?", 0.0) == 1:
                prev_high = cls.number(row, "Prev High", 0.0)
                if prev_high > 0 and last_price <= prev_high:
                    return False

            ma8 = cls.number(row, "MA8 Daily", 0.0)
            ma13 = cls.number(row, "MA13 Daily", 0.0)
            if ma8 > 0 and last_price <= ma8:
                return False
            if ma13 > 0 and last_price <= ma13:
                return False

        prev_low = cls.number(row, "Prev Low", 0.0)
        prev2_low = cls.number(row, "Prev2 Low", 0.0)
        if prev_low > 0 and prev2_low > 0 and prev_low < prev2_low:
            return False

        vma13 = cls.number(row, "VMA13 Prev", 0.0)
        avg_13d = cls.avg_value_13d(row)
        if vma13 > 0 and avg_13d > 0:
            daily_vol = cls.number(row, "Daily Volume", cls.number(row, "Volume", 0.0))
            if avg_13d < 10_000_000_000:
                required_mult = 5.0
            elif avg_13d <= 50_000_000_000:
                required_mult = 2.5
            else:
                required_mult = 1.25
            if daily_vol < (required_mult * vma13):
                return False

        return True

    @staticmethod
    def current_hhmmss():
        now = datetime.now().astimezone()
        return now.hour * 10000 + now.minute * 100 + now.second

    @classmethod
    def is_market_session(cls):
        current_time = cls.current_hhmmss()
        return (90000 <= current_time <= 120000) or (133000 <= current_time <= 161500)

    @classmethod
    def avg_value_13d(cls, row):
        val = cls.number(row, "Avg Value 13D", 0.0)
        if val <= 0:
            val = cls.number(row, "Avg Value 30D", 0.0)
        return val

    @classmethod
    def passes_value_13d(cls, row):
        value = cls.value_of(row)
        avg_13d = cls.avg_value_13d(row)
        current_time = cls.current_hhmmss()
        if 90000 <= current_time <= 120000:
            return value > 3_000_000_000 or (
                value > 2_500_000_000 and avg_13d > 0 and value > avg_13d
            )
        if 133000 <= current_time <= 161500:
            return value > 10_000_000_000 or (
                value > 6_000_000_000 and avg_13d > 0 and value > avg_13d
            )
        return False

    @classmethod
    def is_value_2x_13d(cls, row):
        value = cls.value_of(row)
        avg_13d = cls.avg_value_13d(row)
        return avg_13d > 0 and value >= 2.0 * avg_13d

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
        - Penurunan Value tidak mengeluarkan saham yang sudah aktif.
        - EXIT hanya mengikuti sinyal EXIT = 1 dari AFL.
        - Kandidat baru harus lolos entry conditions dan Value.
        """

        active = {
            str(ticker).strip().upper()
            for ticker in active_tickers
        }

        in_session = self.is_market_session()
        excluded = load_exclude_tickers()

        # Jika ada saham (mis. papan FCA/jam berbeda) yang membaca CMP(ATR)=0 dari AmiBroker,
        # samakan Composite % dan CMP(ATR) dengan nilai pasar terbaru yang valid.
        valid_cmp_rows = [
            r for r in rows
            if (compute_cmp_atr_ratio(r) or 0.0) > 0
        ]
        market_cmp_atr = None
        market_comp_pct = None
        if valid_cmp_rows:
            sample_row = valid_cmp_rows[0]
            market_cmp_atr = compute_cmp_atr_ratio(sample_row)
            market_comp_pct = self.number(sample_row, "Composite %")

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
            if market_cmp_atr is not None and (compute_cmp_atr_ratio(row) or 0.0) <= 0:
                row["CMP(ATR)"] = market_cmp_atr
                if market_comp_pct is not None and self.number(row, "Composite %") <= 0:
                    row["Composite %"] = market_comp_pct

            is_active = ticker in active
            exit_signal = self.is_exit(row)

            if is_active:
                state_rows.append(row)
                active_rows += 1

                if exit_signal:
                    exit_rows += 1

                continue

            if ticker in excluded:
                continue

            close_high = self.is_close_high(row)

            # Saham baru harus memenuhi seluruh filter (Dynamic Candle + Value Sesi 1/2 + Watchlist Rules).
            value_ok = in_session and self.passes_value_13d(row)
            entry_ok = (
                self.entry_conditions(row)
                and value_ok
                and self.watchlist_entry_conditions(row)
            )

            # EXIT dari AFL tidak boleh membuat saham baru masuk.
            if not entry_ok or exit_signal:
                continue

            # Filter Market Cap >= 1 Triliun hanya untuk kandidat baru masuk Buy List.
            last_price = self.number(row, "Last Price", self.number(row, "Close", 0.0))
            if self.market_cap_filter is not None and not self.market_cap_filter.passes(
                ticker, last_price=last_price
            ):
                continue

            state_rows.append(row)
            eligible_rows += 1

            if close_high:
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

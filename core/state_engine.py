# ============================================================
# STATE ENGINE
# ============================================================

class StateEngine:

    # ========================================================
    # EXIT RULE
    #
    # OUT jika:
    #
    # Close < VWAP - 1%
    #
    # atau:
    #
    # Close < VWAP * 0.99
    # ========================================================

    EXIT_BUFFER = 0.01

    # ========================================================
    # INIT
    # ========================================================

    def __init__(self):

        # ----------------------------------------------------
        # Saham yang sedang ACTIVE
        # ----------------------------------------------------

        self.previous_map = {}

        # ----------------------------------------------------
        # Semua ticker yang pernah masuk scanner
        # ----------------------------------------------------

        self.seen_tickers = set()

        # ----------------------------------------------------
        # Ticker yang sudah benar-benar OUT
        # ----------------------------------------------------

        self.out_tickers = set()

    # ========================================================
    # NUMBER
    # ========================================================

    @staticmethod
    def _number(value, default=0.0):

        try:

            if value is None:
                return default

            text = str(value).strip()

            if not text:
                return default

            return float(
                text.replace(",", "")
            )

        except Exception:

            return default

    # ========================================================
    # TICKER
    # ========================================================

    @staticmethod
    def _ticker(row):

        return str(
            row.get(
                "Ticker",
                ""
            )
        ).strip().upper()

    # ========================================================
    # CLOSE
    # ========================================================

    def _close(self, row):

        return self._number(
            row.get(
                "Close",
                0
            )
        )

    # ========================================================
    # VWAP
    # ========================================================

    def _vwap(self, row):

        return self._number(
            row.get(
                "VWAP",
                0
            )
        )

    # ========================================================
    # VALUE
    # ========================================================

    def _value(self, row):

        return self._number(
            row.get(
                "Value (Bio)",
                0
            )
        )

    # ========================================================
    # EXIT LEVEL
    #
    # VWAP - 1%
    # ========================================================

    def _exit_level(self, row):

        vwap = self._vwap(row)

        if vwap <= 0:
            return 0.0

        return (
            vwap
            * (1.0 - self.EXIT_BUFFER)
        )

    # ========================================================
    # CHECK EXIT
    #
    # OUT hanya jika:
    #
    # Close < VWAP * 0.99
    #
    # Jadi kalau:
    #
    # Close = 100
    # VWAP  = 100
    #
    # Exit level = 99
    #
    # Close 100  -> ACTIVE
    # Close 99.5 -> ACTIVE
    # Close 99   -> ACTIVE
    # Close 98.9 -> OUT
    # ========================================================

    def _is_exit(self, row):

        close = self._close(row)

        exit_level = self._exit_level(row)

        if close <= 0:
            return False

        if exit_level <= 0:
            return False

        return close < exit_level

    # ========================================================
    # CHECK ENTRY
    #
    # Entry hanya jika Close >= VWAP
    # ========================================================

    def _is_entry(self, row):

        close = self._close(row)

        vwap = self._vwap(row)

        if close <= 0:
            return False

        if vwap <= 0:
            return False

        return close >= vwap

    # ========================================================
    # SORT BY VALUE
    # ========================================================

    def _sort_rows(self, rows):

        return sorted(
            rows,
            key=self._value,
            reverse=True
        )

    # ========================================================
    # UPDATE
    # ========================================================

    def update(self, rows):

        # ====================================================
        # CLEAN INPUT
        # ====================================================

        clean_rows = []

        for row in rows:

            ticker = self._ticker(row)

            if not ticker:
                continue

            row["Ticker"] = ticker

            clean_rows.append(row)

        # ====================================================
        # SORT
        # ====================================================

        clean_rows = self._sort_rows(
            clean_rows
        )

        # ====================================================
        # CURRENT MAP
        # ====================================================

        current_map = {}

        for row in clean_rows:

            ticker = self._ticker(row)

            current_map[ticker] = row

        # ====================================================
        # RESULT CONTAINERS
        # ====================================================

        current_rows = []

        new_in = []

        re_entry = []

        out = []

        # ====================================================
        # STEP 1
        #
        # PROCESS STOCK YANG SEBELUMNYA ACTIVE
        # ====================================================

        for ticker, previous_row in list(
            self.previous_map.items()
        ):

            current_row = current_map.get(
                ticker
            )

            # ------------------------------------------------
            # Kalau ticker tidak ada di exploration sekarang
            #
            # Jangan langsung OUT.
            #
            # Hilang dari hasil exploration bukan berarti
            # otomatis turun 1% di bawah VWAP.
            # ------------------------------------------------

            if current_row is None:

                current_rows.append(
                    previous_row
                )

                continue

            # ------------------------------------------------
            # UPDATE DATA TERBARU
            # ------------------------------------------------

            # ------------------------------------------------
            # CHECK EXIT
            # ------------------------------------------------

            if self._is_exit(
                current_row
            ):

                current_row[
                    "Exit Level"
                ] = self._exit_level(
                    current_row
                )

                out.append(
                    current_row
                )

                self.out_tickers.add(
                    ticker
                )

                continue

            # ------------------------------------------------
            # MASIH ACTIVE
            # ------------------------------------------------

            current_rows.append(
                current_row
            )

        # ====================================================
        # STEP 2
        #
        # PROCESS STOCK BARU DI CURRENT SCAN
        # ====================================================

        for ticker, row in current_map.items():

            # ------------------------------------------------
            # Sudah diproses sebagai existing
            # ------------------------------------------------

            if ticker in self.previous_map:

                continue

            # ------------------------------------------------
            # Tidak memenuhi entry
            # ------------------------------------------------

            if not self._is_entry(
                row
            ):

                continue

            # ------------------------------------------------
            # NEW IN
            # ------------------------------------------------

            if ticker not in self.seen_tickers:

                new_in.append(
                    row
                )

                current_rows.append(
                    row
                )

                continue

            # ------------------------------------------------
            # RE-ENTRY
            #
            # HANYA kalau sebelumnya memang sudah OUT.
            # ------------------------------------------------

            if ticker in self.out_tickers:

                re_entry.append(
                    row
                )

                self.out_tickers.discard(
                    ticker
                )

                current_rows.append(
                    row
                )

                continue

            # ------------------------------------------------
            # Pernah terlihat tetapi tidak OUT.
            #
            # Jangan kirim alert lagi.
            # ------------------------------------------------

            continue

        # ====================================================
        # STEP 3
        #
        # UPDATE SEEN TICKERS
        # ====================================================

        for row in current_rows:

            ticker = self._ticker(row)

            if ticker:

                self.seen_tickers.add(
                    ticker
                )

        # ====================================================
        # STEP 4
        #
        # BUILD ACTIVE MAP
        # ====================================================

        new_previous_map = {}

        for row in current_rows:

            ticker = self._ticker(row)

            if not ticker:
                continue

            new_previous_map[
                ticker
            ] = row

        self.previous_map = (
            new_previous_map
        )

        # ====================================================
        # STEP 5
        #
        # SORT CURRENT
        # ====================================================

        current_rows = self._sort_rows(
            current_rows
        )

        # ====================================================
        # STEP 6
        #
        # ASSIGN RANK
        # ====================================================

        for index, row in enumerate(
            current_rows,
            start=1
        ):

            row["_rank"] = index

        # ====================================================
        # STEP 7
        #
        # COPY RANK KE EVENT
        # ====================================================

        rank_map = {}

        for row in current_rows:

            ticker = self._ticker(row)

            rank_map[ticker] = row.get(
                "_rank",
                "-"
            )

        # ----------------------------------------------------
        # NEW IN
        # ----------------------------------------------------

        for row in new_in:

            ticker = self._ticker(row)

            row["_rank"] = rank_map.get(
                ticker,
                "-"
            )

        # ----------------------------------------------------
        # RE-ENTRY
        # ----------------------------------------------------

        for row in re_entry:

            ticker = self._ticker(row)

            row["_rank"] = rank_map.get(
                ticker,
                "-"
            )

        # ----------------------------------------------------
        # OUT
        #
        # Rank yang digunakan adalah rank terakhir
        # sebelum keluar jika tersedia.
        # ----------------------------------------------------

        for row in out:

            ticker = self._ticker(row)

            row["_rank"] = rank_map.get(
                ticker,
                row.get(
                    "_rank",
                    "-"
                )
            )

        # ====================================================
        # RETURN
        # ====================================================

        return {
            "current": current_rows,
            "new_in": new_in,
            "re_entry": re_entry,
            "out": out
        }
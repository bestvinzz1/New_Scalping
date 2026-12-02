# ============================================================
# STATE ENGINE
# ============================================================

from datetime import datetime


class StateEngine:

    # ========================================================
    # INIT
    # ========================================================

    def __init__(self):

        # Saham yang sedang aktif
        self.previous_map = {}

        # Saham yang pernah masuk sebelumnya
        self.seen_tickers = set()

        # Saham yang sudah pernah RE-ENTRY (maksimal 1x per hari)
        self.reentered_tickers = set()

    def reset(self):
        """
        Reset state filter scalping untuk sesi/hari baru atau saat pasar tutup.
        """
        self.previous_map.clear()
        self.seen_tickers.clear()
        self.reentered_tickers.clear()


    # ========================================================
    # NUMBER
    # ========================================================

    def _number(
        self,
        value,
        default=0.0
    ):

        try:

            if value is None:
                return default

            text = str(value).strip()

            if text == "":
                return default

            return float(
                text.replace(",", "")
            )

        except Exception:

            return default


    # ========================================================
    # VALUE
    # ========================================================

    def _value(
        self,
        row
    ):

        # Support format AFL lama / baru
        value = row.get(
            "Value (Bio)",
            row.get(
                "Value",
                0
            )
        )

        return self._number(
            value
        )


    # ========================================================
    # PRICE
    # ========================================================

    def _price(
        self,
        row
    ):

        # AFL sekarang menggunakan Last Price
        # tetapi tetap support Close jika diperlukan.

        return self._number(
            row.get(
                "Last Price",
                row.get(
                    "Close",
                    0
                )
            )
        )


    # ========================================================
    # EXIT FLAG
    # ========================================================

    def _is_exit(
        self,
        row
    ):

        if row.get("_force_exit"):
            return True

        exit_flag = self._number(
            row.get(
                "EXIT",
                0
            )
        )

        return exit_flag == 1


    # ========================================================
    # SORT
    # ========================================================

    def _sort_rows(
        self,
        rows
    ):

        rows = list(
            rows
        )

        rows.sort(
            key=self._value,
            reverse=True
        )

        return rows


    # ========================================================
    # CREATE ENTRY DATA
    # ========================================================

    def _create_entry_data(self, row):
    # Ambil harga terbaru pada saat NEW IN / RE-ENTRY
        entry_price = self._price(row)

        entry_time = (
            datetime.now()
            .astimezone()
            .isoformat(timespec="seconds")
        )

        return {
            "_entry_price": entry_price,
            "_entry_time": entry_time,
            "_highest_since_entry": entry_price,
            "_lowest_since_entry": entry_price,
        }


    # ========================================================
    # KEEP ENTRY DATA
    # ========================================================

    def _keep_entry_data(
        self,
        current_row,
        previous_row
    ):

        # ----------------------------------------------------
        # Entry Price
        # ----------------------------------------------------

        current_row[
            "_entry_price"
        ] = previous_row.get(
            "_entry_price",
            self._price(
                previous_row
            )
        )

        # ----------------------------------------------------
        # Entry Time
        # ----------------------------------------------------

        current_row[
            "_entry_time"
        ] = previous_row.get(
            "_entry_time",
            ""
        )

        current_row["_category"] = (
            previous_row.get("_category")
            or current_row.get("_category")
            or "Dynamic"
        )

        last_price = self._price(current_row)
        prev_high = self._number(previous_row.get("_highest_since_entry"), current_row["_entry_price"])
        prev_low = self._number(previous_row.get("_lowest_since_entry"), current_row["_entry_price"])
        if last_price and last_price > 0:
            current_row["_highest_since_entry"] = max(prev_high, last_price) if prev_high > 0 else last_price
            current_row["_lowest_since_entry"] = min(prev_low, last_price) if prev_low > 0 else last_price
        else:
            current_row["_highest_since_entry"] = prev_high
            current_row["_lowest_since_entry"] = prev_low

        return current_row


    # ========================================================
    # UPDATE
    # ========================================================

    def update(
        self,
        rows
    ):

        # ====================================================
        # SORT BY VALUE
        # ====================================================

        rows = self._sort_rows(
            rows
        )


        # ====================================================
        # BUILD CURRENT MAP
        # ====================================================

        current_map = {}

        for row in rows:

            ticker = str(
                row.get(
                    "Ticker",
                    ""
                )
            ).strip().upper()

            if not ticker:
                continue

            row["Ticker"] = ticker

            current_map[
                ticker
            ] = row


        # ====================================================
        # RESULT
        # ====================================================

        current_rows = []

        new_in = []

        re_entry = []

        out = []


        # ====================================================
        # 1. CHECK EXISTING ACTIVE STOCKS
        # ====================================================

        
        for ticker, previous_row in list(
            self.previous_map.items()
        ):

            current_row = current_map.get(ticker)

            # Saham tidak ada di hasil AFL.
            # Belum dianggap OUT.
            if current_row is None:
                previous_copy = previous_row.copy()
                previous_copy["_event"] = ""
                current_rows.append(previous_copy)
                continue

            # Periksa sinyal EXIT dari AFL.
            if self._is_exit(current_row):

                exit_row = current_row.copy()

                # Pertahankan harga entry sebelumnya.
                exit_row = self._keep_entry_data(
                    exit_row,
                    previous_row
                )

                # Simpan harga terbaru saat OUT.
                exit_row["_event_price"] = self._price(
                    current_row
                )

                # Tandai event OUT.
                exit_row["_event"] = "OUT"
                exit_row["_exit_reason"] = current_row.get("_exit_reason") or "EXIT=1"

                # Masukkan ke daftar event OUT.
                out.append(exit_row)

                # Jangan masukkan kembali ke daftar aktif.
                continue

            # Jika EXIT tidak aktif, saham tetap aktif.
            current_row = self._keep_entry_data(
                current_row,
                previous_row
            )

            current_row["_event"] = ""
            current_rows.append(current_row)



        # ====================================================
        # 2. CHECK NEW / RE-ENTRY
        # ====================================================

        for ticker, row in current_map.items():

            # ------------------------------------------------
            # SUDAH ADA DI ACTIVE LIST
            # ------------------------------------------------

            if ticker in self.previous_map:

                continue


            # ------------------------------------------------
            # EXIT ROW
            # ------------------------------------------------
            #
            # Saham yang belum pernah aktif tidak boleh
            # dianggap OUT.
            #
            # ------------------------------------------------

            if self._is_exit(
                row
            ):

                continue


            # ------------------------------------------------
            # ENTRY DATA BARU
            # ------------------------------------------------

            row = row.copy()

            entry_data =self._create_entry_data(
                    row
            )

            row.update(
                entry_data
            )
            row["_event_price"] = self._price(row)

            # ------------------------------------------------
            # NEW IN
            # ------------------------------------------------

            if ticker not in self.seen_tickers:

                row[
                    "_event"
                ] = "NEW IN"

                new_in.append(
                    row.copy()
                )


            # ------------------------------------------------
            # RE-ENTRY (Maksimal 1x per hari/sesi)
            # ------------------------------------------------

            else:
                if ticker in self.reentered_tickers:
                    continue

                entry_data = self._create_entry_data(
                    row
                )
                row.update(
                    entry_data
                )
                row[
                    "_event"
                ] = "RE-ENTRY"
                self.reentered_tickers.add(ticker)

                re_entry.append(
                    row.copy()
                )


            # ------------------------------------------------
            # ADD TO CURRENT
            # ------------------------------------------------

            current_rows.append(
                row
            )


        # ====================================================
        # 3. UPDATE SEEN TICKERS
        # ====================================================

        for row in current_rows:

            ticker = str(
                row.get(
                    "Ticker",
                    ""
                )
            ).strip().upper()

            if ticker:

                self.seen_tickers.add(
                    ticker
                )


        # ====================================================
        # 4. BUILD NEW ACTIVE MAP
        # ====================================================

        new_previous_map = {}

        for row in current_rows:

            ticker = str(
                row.get(
                    "Ticker",
                    ""
                )
            ).strip().upper()

            if not ticker:
                continue

            new_previous_map[
                ticker
            ] = row.copy()


        self.previous_map = (
            new_previous_map
        )


        # ====================================================
        # 5. SORT CURRENT
        # ====================================================

        current_rows = (
            self._sort_rows(
                current_rows
            )
        )


        # ====================================================
        # 6. RANK CURRENT
        # ====================================================

        for index, row in enumerate(
            current_rows,
            start=1
        ):

            row[
                "_rank"
            ] = index


        # ====================================================
        # 7. COPY RANK TO NEW / RE-ENTRY
        # ====================================================

        rank_map = {}

        for row in current_rows:

            ticker = str(
                row.get(
                    "Ticker",
                    ""
                )
            ).strip().upper()

            rank_map[
                ticker
            ] = row.get(
                "_rank",
                "-"
            )


        for row in new_in:

            ticker = str(
                row.get(
                    "Ticker",
                    ""
                )
            ).strip().upper()

            row[
                "_rank"
            ] = rank_map.get(
                ticker,
                "-"
            )


        for row in re_entry:

            ticker = str(
                row.get(
                    "Ticker",
                    ""
                )
            ).strip().upper()

            row[
                "_rank"
            ] = rank_map.get(
                ticker,
                "-"
            )


        # ====================================================
        # 8. OUT RANK
        # ====================================================

        for row in out:

            ticker = str(
                row.get(
                    "Ticker",
                    ""
                )
            ).strip().upper()

            previous_row = (
                self.previous_map.get(
                    ticker,
                    {}
                )
            )

            row[
                "_rank"
            ] = previous_row.get(
                "_rank",
                "-"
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

    def force_exit_tickers(self, tickers, latest_rows_by_ticker=None, reason="STOPLOSS_3PCT"):
        """Remove tickers from active Scalping Filter List (e.g. when Stoploss -3% is hit)."""
        latest_rows_by_ticker = latest_rows_by_ticker or {}
        forced_out = []
        for raw_ticker in tickers:
            ticker = str(raw_ticker).strip().upper()
            previous_row = self.previous_map.pop(ticker, None)
            if previous_row is None:
                continue
            current_row = latest_rows_by_ticker.get(ticker, previous_row).copy()
            current_row = self._keep_entry_data(current_row, previous_row)
            current_row["_event_price"] = self._price(current_row)
            current_row["_event"] = "OUT"
            current_row["_exit_reason"] = reason
            forced_out.append(current_row)
        return forced_out

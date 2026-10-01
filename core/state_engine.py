# ============================================================
# STATE ENGINE
# ============================================================


class StateEngine:

    # ========================================================
    # INIT
    # ========================================================

    def __init__(self):

        # Saham yang sedang aktif di Current List
        self.previous_map = {}

        # Saham yang pernah masuk sebelumnya
        self.seen_tickers = set()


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

        return self._number(
            row.get(
                "Value (Bio)",
                0
            )
        )


    # ========================================================
    # EXIT FLAG
    # ========================================================
    #
    # EXIT berasal langsung dari AFL.
    #
    # EXIT = 1
    # -> Stock Position < 50%
    #
    # Python TIDAK menghitung ulang exit level.
    #
    # ========================================================

    def _is_exit(
        self,
        row
    ):

        exit_flag = self._number(
            row.get(
                "EXIT",
                0
            )
        )

        return exit_flag == 1


    # ========================================================
    # ENTRY
    # ========================================================
    #
    # Row yang sampai ke Python sudah melewati Filter AFL.
    #
    # Karena AFL sekarang menggunakan:
    #
    # ScreenCondition OR ExitSignal
    #
    # maka kita harus membedakan:
    #
    # EXIT = 1
    #     -> jalur EXIT
    #
    # EXIT = 0
    #     -> jalur ENTRY / ACTIVE
    #
    # ========================================================

    def _is_entry(
        self,
        row
    ):

        return not self._is_exit(
            row
        )


    # ========================================================
    # SORT
    # ========================================================

    def _sort_rows(
        self,
        rows
    ):

        rows = list(rows)

        rows.sort(
            key=self._value,
            reverse=True
        )

        return rows


    # ========================================================
    # UPDATE
    # ========================================================

    def update(
        self,
        rows
    ):

        # ----------------------------------------------------
        # SORT BY VALUE
        # ----------------------------------------------------

        rows = self._sort_rows(
            rows
        )


        # ----------------------------------------------------
        # MAP CURRENT AFL RESULT
        # ----------------------------------------------------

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


        # ----------------------------------------------------
        # RESULT
        # ----------------------------------------------------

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

            current_row = current_map.get(
                ticker
            )


            # ------------------------------------------------
            # STOCK MASIH ADA DI HASIL AFL
            # ------------------------------------------------

            if current_row is not None:

                # --------------------------------------------
                # EXIT
                # --------------------------------------------

                if self._is_exit(
                    current_row
                ):

                    out.append(
                        current_row
                    )

                    continue


                # --------------------------------------------
                # MASIH ACTIVE
                # --------------------------------------------

                current_rows.append(
                    current_row
                )

                continue


            # ------------------------------------------------
            # STOCK TIDAK ADA DI HASIL AFL
            # ------------------------------------------------
            #
            # JANGAN langsung OUT.
            #
            # Karena row bisa hilang dari Exploration karena
            # filter AFL berubah.
            #
            # Exit hanya berdasarkan EXIT=1.
            #
            # ------------------------------------------------

            current_rows.append(
                previous_row
            )


        # ====================================================
        # 2. CHECK NEW STOCKS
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
            # Kalau saham belum pernah masuk Current List,
            # EXIT=1 tidak boleh dianggap sebagai OUT.
            #
            # ------------------------------------------------

            if self._is_exit(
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


            # ------------------------------------------------
            # RE-ENTRY
            # ------------------------------------------------

            else:

                re_entry.append(
                    row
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
            ] = row


        self.previous_map = (
            new_previous_map
        )


        # ====================================================
        # 5. SORT CURRENT
        # ====================================================

        current_rows = self._sort_rows(
            current_rows
        )


        # ====================================================
        # 6. RANK CURRENT
        # ====================================================

        for index, row in enumerate(
            current_rows,
            start=1
        ):

            row["_rank"] = index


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

            row["_rank"] = rank_map.get(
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

            row["_rank"] = rank_map.get(
                ticker,
                "-"
            )


        # ====================================================
        # 8. OUT RANK
        # ====================================================

        for row in out:

            row["_rank"] = "-"


        # ====================================================
        # 9. RETURN EVENTS
        # ====================================================

        return {

            "current":
                current_rows,

            "new_in":
                new_in,

            "re_entry":
                re_entry,

            "out":
                out
        }
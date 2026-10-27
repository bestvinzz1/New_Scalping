import json
import urllib.parse
import urllib.request


class TelegramAlert:

    # ==========================================================
    # INIT
    # ==========================================================

    def __init__(
        self,
        bot_token,
        chat_id
    ):

        self.bot_token = str(
            bot_token
        ).strip()

        self.chat_id = str(
            chat_id
        ).strip()
        self.last_filter_tickers = None
        self.sent_alerts = set()

        if not self.bot_token:

            raise ValueError(
                "TELEGRAM_BOT_TOKEN belum diisi."
            )

        if not self.chat_id:

            raise ValueError(
                "TELEGRAM_CHAT_ID belum diisi."
            )

        self.base_url = (
            f"https://api.telegram.org/bot"
            f"{self.bot_token}"
        )

        self.url = (
            f"{self.base_url}/sendMessage"
        )

    # ==========================================================
    # RESET
    # ==========================================================

    def reset(self):
        """
        Reset state alert Telegram untuk sesi pasar baru / pasar tutup.
        """
        self.last_filter_tickers = ()
        self.sent_alerts.clear()

    # ==========================================================
    # SEND MESSAGE
    # ==========================================================

    def send_message(
        self,
        message
    ):

        payload = urllib.parse.urlencode({
            "chat_id":
                self.chat_id,

            "text":
                message,

            "parse_mode":
                "HTML"
        }).encode(
            "utf-8"
        )

        request = urllib.request.Request(
            self.url,
            data=payload,
            method="POST"
        )

        try:

            with urllib.request.urlopen(
                request,
                timeout=10
            ) as response:

                result = json.loads(
                    response.read().decode(
                        "utf-8"
                    )
                )

            if result.get("ok"):

                return True

            print(
                "Telegram error:",
                result
            )

            return False

        except Exception as e:

            print(
                "Telegram connection error:",
                e
            )

            return False

    # ==========================================================
    # GET UPDATES
    # ==========================================================

    def get_updates(
        self
    ):

        url = (
            f"{self.base_url}/getUpdates"
        )

        request = urllib.request.Request(
            url,
            method="GET"
        )

        try:

            with urllib.request.urlopen(
                request,
                timeout=10
            ) as response:

                result = json.loads(
                    response.read().decode(
                        "utf-8"
                    )
                )

            if not result.get("ok"):

                print(
                    "Telegram getUpdates error:",
                    result
                )

                return []

            return result.get(
                "result",
                []
            )

        except Exception as e:

            print(
                "Telegram getUpdates connection error:",
                e
            )

            return []

    # ==========================================================
    # GET CHATS
    # ==========================================================

    def get_chats(
        self
    ):

        updates = self.get_updates()

        chats = {}

        for update in updates:

            message = (
                update.get("message")
                or
                update.get("edited_message")
                or
                update.get("channel_post")
            )

            if not message:
                continue

            chat = message.get(
                "chat",
                {}
            )

            chat_id = chat.get(
                "id"
            )

            if chat_id is None:
                continue

            chats[
                str(chat_id)
            ] = {

                "id":
                    chat_id,

                "title":
                    chat.get(
                        "title",
                        ""
                    ),

                "username":
                    chat.get(
                        "username",
                        ""
                    ),

                "type":
                    chat.get(
                        "type",
                        ""
                    )
            }

        return list(
            chats.values()
        )

    # ==========================================================
    # PRINT CHATS
    # ==========================================================

    def print_chats(
        self
    ):

        chats = self.get_chats()

        print()
        print(
            "=" * 70
        )

        print(
            "TELEGRAM CHATS"
        )

        print(
            "=" * 70
        )

        if not chats:

            print(
                "Tidak ada chat/group ditemukan."
            )

            print()

            print(
                "Pastikan:"
            )

            print(
                "1. Bot sudah masuk ke group."
            )

            print(
                "2. Kirim pesan di group."
            )

            print(
                "3. Jalankan fungsi ini lagi."
            )

            print()

            return

        for chat in chats:

            print(
                f"Name : "
                f"{chat.get('title') or chat.get('username') or '-'}"
            )

            print(
                f"ID   : "
                f"{chat.get('id')}"
            )

            print(
                f"Type : "
                f"{chat.get('type')}"
            )

            print(
                "-" * 70
            )

    # ==========================================================
    # NUMBER
    # ==========================================================

    @staticmethod
    def _number(
        value
    ):

        try:

            if (
                value is None
                or
                value == ""
            ):

                return 0.0

            return float(
                str(value)
                .replace(
                    ",",
                    ""
                )
                .strip()
            )

        except Exception:

            return 0.0

    # ==========================================================
    # FORMAT VALUE
    # ==========================================================

    @staticmethod
    def _format_value(
        value
    ):

        return (
            f"{value:,.2f}"
        )

    # ==========================================================
    # BUILD TABLE
    # ==========================================================

    # ==========================================================
    # BUILD EVENT TABLE
    # ==========================================================

    @staticmethod
    def _build_table(
        rows
    ):

        if not rows:
            return ""

        # ------------------------------------------------------
        # HEADER
        # ------------------------------------------------------

        header = (
            "TICK   ENTRY    TODAY     RANGE    STOCK    COMP"
        )

        separator = (
            "----------------------------------------------"
        )

        lines = [
            header,
            separator
        ]


        # ------------------------------------------------------
        # ROWS
        # ------------------------------------------------------

        for row in rows:

            ticker = str(
                row.get(
                    "Ticker",
                    ""
                )
            ).strip().upper()


            # --------------------------------------------------
            # ENTRY PRICE
            # --------------------------------------------------
            #
            # IMPORTANT:
            # Gunakan _entry_price dari State Engine.
            #
            # Jangan gunakan Last Price / Close.
            #
            # --------------------------------------------------

            
            event = str(
                row.get("_event", "")
            ).strip().upper()

            if event in ("OUT", "RE-ENTRY"):
                display_price = row.get(
                    "_event_price",
                    row.get(
                        "Last Price",
                        row.get("Close", 0)
                    )
                )
            else:
                display_price = row.get(
                    "_entry_price",
                    row.get(
                        "Last Price",
                        row.get("Close", 0)
                    )
                )

            entry_price = TelegramAlert._number(display_price)



            today = TelegramAlert._number(
                row.get(
                    "Today %",
                    0
                )
            )


            range_pct = TelegramAlert._number(
                row.get(
                    "Range %",
                    0
                )
            )


            stock_position = TelegramAlert._number(
                row.get(
                    "Stock Position %",
                    0
                )
            )


            composite = TelegramAlert._number(
                row.get(
                    "Composite %",
                    0
                )
            )




            # --------------------------------------------------
            # LIMIT TICKER
            # --------------------------------------------------

            ticker = ticker[:6]


            # --------------------------------------------------
            # NEW MARKER
            # --------------------------------------------------

            event = str(
                row.get(
                    "_event",
                    ""
                )
            ).upper()

            marker = (
                "🟢"
                if event in (
                    "NEW IN",
                    "RE-ENTRY"
                )
                else "  "
            )


            # --------------------------------------------------
            # TABLE ROW
            # --------------------------------------------------

            lines.append(
                f"{ticker:<6} "
                f"{entry_price:>8,.2f} "
                f"{today:>+7.2f}% "
                f"{range_pct:>7.2f}% "
                f"{stock_position:>7.2f}% "
                f"{composite:>7.2f}% "
                f"{marker:<2} "
            )


        return (
            "<pre>"
            +
            "\n".join(
                lines
            )
            +
            "</pre>"
        )


    # ==========================================================
    # FORMAT EVENT GROUP
    # ==========================================================

    @staticmethod
    def _format_section(
        title,
        rows
    ):

        if not rows:

            return ""

        table = (
            TelegramAlert._build_table(
                rows
            )
        )

        reasons = sorted({
            str(row.get("_exit_reason", "")).strip()
            for row in rows
            if str(row.get("_exit_reason", "")).strip()
        })
        reason_text = f"\nAlasan: {', '.join(reasons)}" if reasons else ""

        return (
            f"{title}\n"
            f"{table}"
            f"{reason_text}"
        )

        # ==========================================================
    # SEND FILTER
    # ==========================================================

    def send_filter(
        self,
        rows
    ):

        # ------------------------------------------------------
        # Tidak ada saham
        # ------------------------------------------------------

        if not rows:

            current_tickers = ()

            if (
                self.last_filter_tickers
                == current_tickers
            ):
                return

            self.last_filter_tickers = (
                current_tickers
            )

            self.send_message(
                "🔎 <b>SCALPING FILTER</b>\n\n"
                "Tidak ada saham yang masuk filter."
            )

            return

        # ------------------------------------------------------
        # NORMALIZE TICKER
        # ------------------------------------------------------

        clean_rows = []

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

            clean_rows.append(
                row
            )

        # ------------------------------------------------------
        # SORT BY VALUE
        # ------------------------------------------------------

        clean_rows.sort(
            key=lambda row:
                self._number(
                    row.get(
                        "Value (Bio)",
                        0
                    )
                ),
            reverse=True
        )

        # ------------------------------------------------------
        # CURRENT MEMBERSHIP
        #
        # Hanya ticker yang dibandingkan.
        #
        # Jadi perubahan harga setiap 5 detik
        # TIDAK menyebabkan Telegram spam.
        # ------------------------------------------------------

        current_tickers = tuple(
            sorted(
                {
                    row["Ticker"]
                    for row in clean_rows
                }
            )
        )

        # ------------------------------------------------------
        # FIRST SCAN
        # ------------------------------------------------------

        if self.last_filter_tickers is None:

            new_tickers = set()

        else:

            previous_tickers = set(
                self.last_filter_tickers
            )

            new_tickers = (
                set(current_tickers)
                - previous_tickers
            )

        # ------------------------------------------------------
        # LIST TIDAK BERUBAH
        # ------------------------------------------------------

        if (
            self.last_filter_tickers
            == current_tickers
        ):
            return

        # ------------------------------------------------------
        # UPDATE STATE
        # ------------------------------------------------------

        self.last_filter_tickers = (
            current_tickers
        )

        # ------------------------------------------------------
        # BUILD TABLE
        # ------------------------------------------------------

        header = (
            "TICKER    PRICE      TODAY     "
            "RANGE     STOCK     COMP"
        )

        separator = (
            "------------------------------ "
            "-------------------------------------"
        )

        lines = [
            header,
            separator
        ]

        for row in clean_rows:

            ticker = row.get(
                "Ticker",
                ""
            )

            entry_price = self._number(
                row.get(
                    "_entry_price",
                    row.get(
                        "Last Price",
                        (row.get("Close", 0))
                    )
                )
            )

            today = self._number(
                row.get(
                    "Today %",
                    0
                )
            )

            range_pct = self._number(
                row.get(
                    "Range %",
                    0
                )
            )

            stock_position = self._number(
                row.get(
                    "Stock Position %",
                    0
                )
            )

            composite = self._number(
                row.get(
                    "Composite %",
                    0
                )
            )


            marker = (
                "🟢"
                if ticker in new_tickers
                else "  "
            )

            lines.append(
                f"{ticker:<9} "
                f"{entry_price:>10,.2f} "
                f"{today:>+8.2f}% "
                f"{range_pct:>8.2f}% "
                f"{stock_position:>8.2f}% "
                f"{composite:>8.2f}% "
                f"{marker:<2} "
            )

        # ------------------------------------------------------
        # MESSAGE
        # ------------------------------------------------------

        message = (
            "🔎 <b>SCALPING FILTER</b>\n\n"
            "<pre>"
            +
            "\n".join(lines)
            +
            "</pre>"
        )

        # ------------------------------------------------------
        # NEW STOCK INFO
        # ------------------------------------------------------

        if new_tickers:

            message += (
                "\n\n"
                "🟢 <b>NEW</b> = baru masuk filter"
            )

        # ------------------------------------------------------
        # SEND
        # ------------------------------------------------------

        print()
        print(
            "Telegram Filter:",
            len(clean_rows),
            "stocks"
        )

        self.send_message(
            message
        )
    # ==========================================================
    # SEND EVENTS
    # ==========================================================

    def send_events(
        self,
        events
    ):

        sections = []

        # ------------------------------------------------------
        # NEW IN
        # ------------------------------------------------------

        new_in = events.get(
            "new_in",
            []
        )

        if new_in:

            sections.append(
                self._format_section(
                    "🟢 NEW IN",
                    new_in
                )
            )

        # ------------------------------------------------------
        # RE-ENTRY
        # ------------------------------------------------------

        re_entry = events.get(
            "re_entry",
            []
        )

        if re_entry:

            sections.append(
                self._format_section(
                    "🔵 RE-ENTRY",
                    re_entry
                )
            )

        # ------------------------------------------------------
        # OUT
        # ------------------------------------------------------

        out = events.get(
            "out",
            []
        )

        if out:

            sections.append(
                self._format_section(
                    "🔴 OUT",
                    out
                )
            )
        # ------------------------------------------------------
        # NOTHING
        # ------------------------------------------------------

        if not sections:

            return

        # ------------------------------------------------------
        # FINAL MESSAGE
        # ------------------------------------------------------

        message = (
            "🚨 <b>SCALPING ALERT</b>\n\n"
            +
            "\n\n".join(
                sections
            )
        )

        self.send_message(
            message
        )

            # ==========================================================
    # SEND CLOSE = HIGH ALERT
    # ==========================================================

    def send_close_high_alerts(
        self,
        rows
    ):

        alerts = []

        for row in rows:

            # --------------------------------------------------
            # CHECK ALERT FLAG DARI AFL
            # --------------------------------------------------

            try:

                alert_flag = float(
                    str(
                        row.get(
                            "ALERT Close=High",
                            0
                        )
                    )
                    .replace(",", "")
                    .strip()
                )

            except Exception:

                alert_flag = 0

            if alert_flag != 1:
                continue

            # --------------------------------------------------
            # BASIC DATA
            # --------------------------------------------------

            ticker = str(
                row.get(
                    "Ticker",
                    ""
                )
            ).strip().upper()

            if not ticker:
                continue

            close = self._number(
                row.get(
                    "Last Price",
                    row.get(
                        "Close",
                        0
                    )
                )
            )

            today = self._number(
                row.get(
                    "Today %",
                    0
                )
            )

            atr = self._number(
                row.get(
                    "Volatility ATR %",
                    0
                )
            )

            range_pct = self._number(
                row.get(
                    "Range %",
                    0
                )
            )

            stock_position = self._number(
                row.get(
                    "Stock Position %",
                    0
                )
            )

            composite = self._number(
                row.get(
                    "Composite %",
                    0
                )
            )

            # --------------------------------------------------
            # DATE
            # --------------------------------------------------

            date_time = str(
                row.get(
                    "Date/Time",
                    ""
                )
            ).strip()

            # --------------------------------------------------
            # DEDUP KEY
            #
            # Satu saham hanya dikirim sekali
            # untuk satu tanggal.
            # --------------------------------------------------

            alert_key = (
                ticker,
                date_time[:10]
            )

            if alert_key in self.sent_alerts:
                continue

            self.sent_alerts.add(
                alert_key
            )

            alerts.append({

                "Ticker":
                    ticker,

                "entry_price":
                    close,

                "Today %":
                    today,

                "ATR":
                    atr,

                "Range":
                    range_pct,

                "Stock Position":
                    stock_position,

                "Composite":
                    composite

            })

        # ------------------------------------------------------
        # TIDAK ADA ALERT
        # ------------------------------------------------------

        if not alerts:
            return

        # ------------------------------------------------------
        # BUILD MESSAGE
        # ------------------------------------------------------

        sections = []

        for alert in alerts:

            message = (
                "🚨 <b>CLOSE = HIGH</b>\n\n"

                f"<b>{alert['Ticker']}</b>\n"

                f"Price       : "
                f"{alert['entry_price']:,.2f}\n"

                f"Today %       : "
                f"{alert['Today %']:+.2f}%\n"

                f"Range       : "
                f"{alert['Range']:.2f}%\n"

                f"Stock Pos   : "
                f"{alert['Stock Position']:.2f}%\n"

                f"Composite   : "
                f"{alert['Composite']:.2f}%\n"

                f"ATR         : "
                f"{alert['ATR']:.2f}%"
            )

            sections.append(
                message
            )

        final_message = (
            "\n\n"
            .join(
                sections
            )
        )

        print()
        print(
            "Telegram Close=High alert:",
            len(alerts)
        )

        self.send_message(
            final_message
        )

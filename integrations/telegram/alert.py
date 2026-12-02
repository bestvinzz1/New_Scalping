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
            "TICK   ENTRY    AVG      TODAY     VAL(B)  STK(ATR) CMP(ATR) STATUS"
        )

        separator = (
            "-----------------------------------------------------------------------"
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

            avg_price = TelegramAlert._number(
                row.get("Avg Price", row.get("Median Price", 0))
            )


            today = TelegramAlert._number(
                row.get(
                    "Today %",
                    0
                )
            )

            stk_atr = TelegramAlert._number(
                row.get("STK(ATR)", 0)
            )
            cmp_atr = TelegramAlert._number(
                row.get("CMP(ATR)", 0)
            )
            raw_val = row.get("Value")
            val_bio = (
                TelegramAlert._number(raw_val) / 1_000_000_000
                if raw_val not in (None, "")
                else TelegramAlert._number(row.get("Value (Bio)", 0))
            )
            buy_status = str(row.get("_buy_status", row.get("BUY", "-")) or "-")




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
                f"{avg_price:>8,.2f} "
                f"{today:>+7.2f}% "
                f"{val_bio:>6.2f}B "
                f"{stk_atr:>7.2f}x "
                f"{cmp_atr:>7.2f}x "
                f"{buy_status:<6} "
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
        rows,
        buy_list_rows=None,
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
        # SORT BY TOP VALUE
        # ------------------------------------------------------

        clean_rows.sort(
            key=lambda row: (
                self._number(row.get("Value"))
                if row.get("Value") not in (None, "")
                else self._number(row.get("Value (Bio)", 0)) * 1_000_000_000
            ),
            reverse=True,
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
            "SAHAM    ENTRY    AVG      BOW           STATUS RANK"
        )

        separator = (
            "------------------------------------------------------"
        )

        lines = [
            header,
            separator
        ]

        buy_map = dict(buy_list_rows or {})

        for rank, row in enumerate(clean_rows, start=1):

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

            avg_price = self._number(
                row.get("Avg Price", row.get("Median Price", 0))
            )

            bow_text = str(row.get("_bow_range") or "-")

            if ticker in buy_map:
                status_text = "BOUGHT"
            else:
                status_text = str(row.get("_buy_status", row.get("BUY", "-")) or "-")

            ihsg_rank = self._number(row.get("_market_value_rank", 0))
            rank_display = int(ihsg_rank) if ihsg_rank > 0 else rank

            marker = (
                "🟢"
                if ticker in new_tickers
                else ""
            )

            lines.append(
                f"{ticker:<8} "
                f"{entry_price:>8,.0f} "
                f"{avg_price:>8,.2f} "
                f"{bow_text:<13} "
                f"{status_text:<6} "
                f"#{rank_display:<4}"
                f"{marker}"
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

        if buy_map:
            buy_lines = [
                "SAHAM    ENTRY    HIGH     LOW      LAST     P/L%    SL",
                "----------------------------------------------------------",
            ]
            for bt, bi in sorted(buy_map.items()):
                bp = self._number(bi.get("buy_price"))
                hi = self._number(bi.get("highest_since_buy") or bp)
                lo = self._number(bi.get("lowest_since_buy") or bp)
                lp = self._number(bi.get("last_price"))
                ret = self._number(bi.get("return_pct"))
                sl = self._number(bi.get("sl_price"))
                buy_lines.append(
                    f"{bt:<8} {bp:>8,.0f} {hi:>8,.0f} {lo:>8,.0f} {lp:>8,.0f} {ret:>+6.2f}% {sl:>6,.0f}"
                )
            message += "\n\n💼 <b>BUY LIST</b>\n<pre>" + "\n".join(buy_lines) + "</pre>"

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

    def send_buy_sell_events(self, buy_events):
        if not buy_events:
            return
        lines = []
        for item in buy_events.get("new_buys", []):
            lines.append(
                f"🟢 <b>BUY</b> {item.get('ticker')} @ {item.get('buy_price'):,.0f} "
                f"(BOW {item.get('bow_range', '-')}, SL {item.get('sl_price') or 0:,.0f})"
            )
        for item in buy_events.get("warnings", []):
            lines.append(
                f"⚠️ <b>WARNING SELL</b> {item.get('ticker')} @ {item.get('last_price'):,.0f} "
                f"({item.get('warning_status', '')})"
            )
        for item in buy_events.get("sells", []):
            ret = item.get("return_pct")
            ret_str = f"{ret:+.2f}%" if ret is not None else "-"
            lines.append(
                f"🔴 <b>{item.get('sell_reason', 'SELL')}</b> {item.get('ticker')} "
                f"@ {item.get('sell_price') or 0:,.0f} ({ret_str})"
            )
        if lines:
            self.send_message("💼 <b>BUY LIST UPDATE</b>\n" + "\n".join(lines))

    def send_haka_haki_events(self, events):
        if not events:
            return
        blocks = []
        for ev in events:
            sig = ev.get("signal_type", "")
            icon = "🟢" if sig == "HAKA_SPIKE" else "🔴"
            label = "HAKA SPIKE" if sig == "HAKA_SPIKE" else "HAKI SPIKE"
            val_pct = ev.get("val_15m_pct", ev.get("vol_15m_pct", 0))
            haka_bio = ev.get("haka_val_15m_bio", 0)
            haki_bio = ev.get("haki_val_15m_bio", 0)
            price_val = ev.get("price") or 0
            vol_surge = ev.get("vol_surge_ratio")
            surge_str = f" | Vol {vol_surge:.1f}x" if vol_surge is not None else ""
            blocks.append(
                f"{icon} <b>{ev.get('ticker')} ({label})</b>\n"
                f"Last Price : <b>{price_val:,.0f}</b>\n"
                f"Val5m    : <b>{val_pct:.1f}%</b> (+{ev.get('delta_value_bio', 0):.2f}B{surge_str})\n"
                f"Strength : <b>{ev.get('haka_now', 0):.1f}%</b> ({ev.get('delta_haka', 0):+.1f}%)\n"
                f"5m Flow  : Haka <b>{haka_bio:.2f}B</b> | Haki <b>{haki_bio:.2f}B</b>"
            )
        if blocks:
            self.send_message("📊 <b>HAKA/HAKI MONITOR</b>\n\n" + "\n\n".join(blocks))

    def send_value_2x_alerts(self, items):
        if not items:
            return
        blocks = []
        for item in items:
            val13_str = (
                f" ({item.get('val_ratio_13d'):.1f}x Avg13D)"
                if item.get("val_ratio_13d") is not None
                else ""
            )
            bar_ratio = item.get("bar_ratio")
            bar_ratio_str = f" | <b>{bar_ratio:.1f}x</b> MA13" if bar_ratio is not None else ""
            blocks.append(
                f"🔥 <b>{item.get('ticker')}</b> @ <b>{item.get('price') or 0:,.0f}</b>\n"
                f"Bar ({item.get('bar_slot', '-')}) : <b>{item.get('bar_lot', 0):,.1f}</b> lot "
                f"(<b>{item.get('bar_value_bio', 0):.2f}B</b>{bar_ratio_str})\n"
                f"MA13 (5m) : <b>{item.get('prev_ma13_lot', 0):,.1f} → {item.get('ma13_lot', 0):,.1f}</b> lot "
                f"(<b>{item.get('ma_ratio', 0):.1f}x</b>)\n"
                f"Daily Val : <b>{item.get('daily_value_bio', 0):.2f}B</b>{val13_str}"
            )
        if blocks:
            self.send_message("💰 <b>VOLUME SURGE</b>\n\n" + "\n\n".join(blocks))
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

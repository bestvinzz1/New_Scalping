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

    @staticmethod
    def _build_table(
        rows
    ):

        if not rows:

            return ""

        # ------------------------------------------------------
        # Header
        # ------------------------------------------------------

        header = (
            "TICK   CLOSE    VWAP     GAIN     VALUE     RANK"
        )

        separator = (
            "------ -------- -------- -------- --------- -----"
        )

        lines = [
            header,
            separator
        ]

        # ------------------------------------------------------
        # Rows
        # ------------------------------------------------------

        for row in rows:

            ticker = str(
                row.get(
                    "Ticker",
                    ""
                )
            ).strip().upper()

            close = TelegramAlert._number(
                row.get(
                    "Close"
                )
            )

            vwap = TelegramAlert._number(
                row.get(
                    "VWAP"
                )
            )

            gain = TelegramAlert._number(
                row.get(
                    "Daily Gain %"
                )
            )

            value = TelegramAlert._number(
                row.get(
                    "Value (Bio)"
                )
            )

            rank = str(
                row.get(
                    "_rank",
                    "-"
                )
            )

            # --------------------------------------------------
            # Limit ticker
            # --------------------------------------------------

            ticker = ticker[:6]

            lines.append(
                f"{ticker:<6} "
                f"{close:>8,.2f} "
                f"{vwap:>8,.2f} "
                f"{gain:>+7.2f}% "
                f"{value:>8,.2f} "
                f"{('#' + rank):>5}"
            )

        return (
            "<pre>"
            +
            "\n".join(lines)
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

        return (
            f"{title}\n"
            f"{table}"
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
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

    # ------------------------------------------------------
    # DEDUPLICATION
    # ------------------------------------------------------
    self.sent_alerts = set()
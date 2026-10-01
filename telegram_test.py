from config import (
    TELEGRAM_BOT_TOKEN,
    TELEGRAM_CHAT_ID,
)

from integrations.telegram.alert import TelegramAlert


def main():

    print("=" * 70)
    print("TELEGRAM SERVICE TEST")
    print("=" * 70)

    print()
    print("Creating Telegram connection...")

    telegram = TelegramAlert(
        TELEGRAM_BOT_TOKEN,
        TELEGRAM_CHAT_ID,
    )

    print("Telegram service : READY")
    print()

    message = (
        "🟢 SCALPING MONITOR TEST\n\n"
        "Telegram service berhasil terhubung.\n\n"
        "Status : OK"
    )

    print("Sending test message...")

    success = telegram.send_message(message)

    print()

    if success:

        print("=" * 70)
        print("TELEGRAM TEST : SUCCESS")
        print("=" * 70)

    else:

        print("=" * 70)
        print("TELEGRAM TEST : FAILED")
        print("=" * 70)


if __name__ == "__main__":
    main()
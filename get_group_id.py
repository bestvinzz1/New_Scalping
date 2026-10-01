from config import TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID
from integrations.telegram.alert import TelegramAlert


telegram = TelegramAlert(
    TELEGRAM_BOT_TOKEN,
    TELEGRAM_CHAT_ID
)

telegram.print_chats()
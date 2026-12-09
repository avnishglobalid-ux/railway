
import requests
from flask import Flask, request, jsonify

app = Flask(__name__)

# ============== CONFIGURATION ==============

BOT_TOKEN = "8545468286:AAEC32o2zzNa6EsHoxCo8L-L9uAQalSlmec"

APP_URL = "railway-production-6154b57d.up.railway.app"

PORT = 10000

# ===========================================

TELEGRAM_API = f"https://api.telegram.org/bot{BOT_TOKEN}"


def telegram_request(method, data=None):
    response = requests.post(
        f"{TELEGRAM_API}/{method}",
        json=data or {},
        timeout=20
    )
    response.raise_for_status()
    return response.json()


def send_message(chat_id, text):
    return telegram_request("sendMessage", {
        "chat_id": chat_id,
        "text": text
    })


@app.route("/")
def home():
    return jsonify({
        "status": "online",
        "message": "Telegram bot server is running!"
    })


@app.route("/test")
def test():
    return jsonify({
        "status": "success",
        "bot_token_configured": (
            BOT_TOKEN != "PASTE_YOUR_BOT_TOKEN_HERE"
        ),
        "app_url": APP_URL
    })


@app.route("/webhook", methods=["POST"])
def webhook():

    update = request.get_json(silent=True) or {}

    message = update.get("message")

    if message:
        chat_id = message["chat"]["id"]
        text = message.get("text", "")

        if text == "/start":
            send_message(
                chat_id,
                "Hello! Your Telegram bot is working successfully! 🚀"
            )

        elif text:
            send_message(
                chat_id,
                f"You said: {text}"
            )

    return jsonify({"ok": True})


@app.route("/set-webhook", methods=["POST"])
def set_webhook():

    if BOT_TOKEN == "PASTE_YOUR_BOT_TOKEN_HERE":
        return jsonify({
            "error": "Please configure your bot token"
        }), 400

    if "your-app.onrender.com" in APP_URL:
        return jsonify({
            "error": "Please configure your application URL"
        }), 400

    result = telegram_request("setWebhook", {
        "url": f"{APP_URL}/webhook"
    })

    return jsonify(result)


@app.route("/webhook-info")
def webhook_info():

    result = telegram_request("getWebhookInfo")

    return jsonify(result)


@app.route("/delete-webhook", methods=["POST"])
def delete_webhook():

    result = telegram_request("deleteWebhook")

    return jsonify(result)


if __name__ == "__main__":
    app.run(
        host="0.0.0.0",
        port=PORT
    )

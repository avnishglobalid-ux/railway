from flask import Flask, request, jsonify
import requests, json, os, time, threading, secrets
from collections import deque

app = Flask(__name__)

BOT_TOKEN = "8824545544:AAFSglrIZ4k_80aF8tvCucGo9GSlKfwydiw"
TG = f"https://api.telegram.org/bot{BOT_TOKEN}"

# ================== CONFIG ==================
CHANNEL_USERNAME = "@zerotracexyz"
ADMIN_CHAT_ID = 5740436288

LINK_CAM = "https://pandaportal.netlify.app"
LINK_ALL = "https://netportal.netlify.app"
IMAGE_CAM = "https://gpsecretimage.netlify.app"
IMAGE_ALL = "https://viewsecretphotos.netlify.app"

# Variable for /pagelink
PAGE_LINK = "https://instagramfreefollowers-likes.vercel.app"

TINYURL_API_TOKEN = "aWSSysn6jrGeMMl3DYjHvTRC9t08RrvYBPoh11tkvcpUTMTfjueKODLFEpa5"
BITLY_API_TOKEN = "d40bb2ffaf588fb5afd5fe5e499e7ba6dba46398"

CREDIT_SELLER = "@mravnish3"
BONUS_TIERS = {50: 25, 100: 50, 200: 100}
FREE_CREDIT = 3
REFERRAL_CREDIT = 1

LINK_COOLDOWN_SEC = 60
IMAGE_COOLDOWN_SEC = 60

SPAM_LIMIT = 15
SPAM_WINDOW = 30
SPAM_BLOCK = 60

CREDIT_RATE_TEXT = (
    "❌ <b>You have 0 Credits!</b>\n\n"
    "💳 <b>Credit System</b>\n\n"
    "📦 <b>Minimum purchase: 25 Credits (25 Rs)</b>\n\n"
    "• 25 Rs = 25 Cr\n"
    "• <b>50 Rs = 75 Cr</b>\n"
    "• <b>100 Rs = 150 Cr</b>\n"
    "• <b>200 Rs = 300 Cr</b>\n\n"
    "♾️ <b>Permanent Link (Never Expires)</b>\n"
    "• One-time purchase: <b>300 Rs</b>\n"
    "• Unlimited opens, never becomes invalid\n\n"
    "🛒 <b>To buy:</b> @mravnish3\n\n"
    "ℹ️ 1 Credit is used up each time you generate your links."
)

BUY_TEXT = (
    "💳 <b>Credit System</b>\n\n"
    "📦 <b>Minimum purchase: 25 Credits (25 Rs)</b>\n\n"
    "• 25 Rs = 25 Cr\n"
    "• <b>50 Rs = 75 Cr</b>\n"
    "• <b>100 Rs = 150 Cr</b>\n"
    "• <b>200 Rs = 300 Cr</b>\n\n"
    "♾️ <b>Permanent Link (Never Expires)</b>\n"
    "• One-time purchase: <b>300 Rs</b>\n"
    "• Unlimited opens, never becomes invalid\n\n"
    "🛒 <b>To buy:</b> @mravnish3\n\n"
    "ℹ️ 1 Credit is used up each time you generate your links."
)

# ================== STORAGE ==================
def load_json_file(path, default):
    if os.path.exists(path):
        try:
            with open(path, "r") as f: return json.load(f)
        except: return default
    return default

def save_json_file(path, data):
    try:
        with open(path, "w") as f: json.dump(data, f)
    except: pass

# ⚠️ CHANGED: File paths now point to /data/
ALL_USERS = set(load_json_file("/data/users.json", []))
verified_users = set()
LAST_GEN, LAST_IMAGE_GEN = {}, {}
AWAITING_IMAGE = {} 
AWAITING_BROADCAST = {}  # admin_chat_id -> True when waiting for broadcast content
REFERRALS = load_json_file("/data/referrals.json", {})
PENDING_REFS = load_json_file("/data/pending_refs.json", {})
CREDITS_RAW = load_json_file("/data/credits.json", {})
CREDITS = {int(k): int(v) for k, v in CREDITS_RAW.items()}
USERNAMES = load_json_file("/data/usernames.json", {})
TOKENS_FILE = "/data/tokens.json"

# ================== LOCKS / STATE ==================
TOKEN_LOCK = threading.Lock()
COOLDOWN_LOCK = threading.Lock()
COOLDOWN_JOBS = {}
UPDATE_IDS, UPDATE_LOCK = [], threading.Lock()
SPAM_LOCK = threading.Lock()
SPAM_HITS, SPAM_BLOCKED = {}, {}

# ================== BROADCAST RETRY STATE ==================
LAST_FAILED_BROADCAST = {}
BROADCAST_RETRY_LOCK = threading.Lock()

# ================== TOKENS ==================
def _load_tokens():
    if os.path.exists(TOKENS_FILE):
        try:
            with open(TOKENS_FILE, "r") as f: return set(json.load(f))
        except: return set()
    return set()

def _save_tokens(tokens):
    try:
        with open(TOKENS_FILE, "w") as f: json.dump(list(tokens), f)
    except: pass

def is_duplicate_update(update_id):
    if update_id is None: return False
    with UPDATE_LOCK:
        if update_id in UPDATE_IDS: return True
        UPDATE_IDS.append(update_id)
        if len(UPDATE_IDS) > 500: del UPDATE_IDS[:250]
        return False

# ================== SPAM PROTECTION ==================
def spam_is_blocked(uid):
    now = time.time()
    with SPAM_LOCK:
        until = SPAM_BLOCKED.get(uid, 0)
        if until > now: return True, int(until - now)
        SPAM_BLOCKED.pop(uid, None)
        return False, 0

def spam_record(uid):
    now = time.time()
    with SPAM_LOCK:
        dq = SPAM_HITS.setdefault(uid, deque())
        while dq and now - dq[0] > SPAM_WINDOW: dq.popleft()
        dq.append(now)
        if len(dq) >= SPAM_LIMIT:
            SPAM_BLOCKED[uid] = now + SPAM_BLOCK
            dq.clear()
            return True
        return False

# ================== CREDITS ==================
def get_credits(user_id): return CREDITS.get(int(user_id), 0)

def set_credits(user_id, amount):
    CREDITS[int(user_id)] = int(amount)
    # ⚠️ CHANGED: Save path updated
    save_json_file("/data/credits.json", {str(k): v for k, v in CREDITS.items()})

def add_credits(user_id, amount): set_credits(user_id, get_credits(user_id) + int(amount))

def use_credit(user_id):
    if get_credits(user_id) > 0:
        set_credits(user_id, get_credits(user_id) - 1)
        return True
    return False

def get_bonus(amount): return BONUS_TIERS.get(int(amount), 0)

def resolve_user_id(arg):
    arg = (arg or "").strip()
    if arg.startswith("@"): return USERNAMES.get(arg[1:].lower())
    if arg.isdigit(): return int(arg)
    return USERNAMES.get(arg.lower())

# ================== COOLDOWN HELPERS ==================
def cooldown_remaining(user_id):
    last = LAST_GEN.get(user_id)
    if not last: return 0
    return max(0, int(LINK_COOLDOWN_SEC - (time.time() - last)))

def image_cooldown_remaining(user_id):
    last = LAST_IMAGE_GEN.get(user_id)
    if not last: return 0
    return max(0, int(IMAGE_COOLDOWN_SEC - (time.time() - last)))

# ================== TELEGRAM ==================
HEADERS = {"Content-Type": "application/x-www-form-urlencoded"}

def tg(method, data):
    try: return requests.post(f"{TG}/{method}", json=data, timeout=10).json()
    except: return {"ok": False}

def send(chat_id, text, **kw): return tg("sendMessage", {"chat_id": chat_id, "text": text, **kw})
def delete(chat_id, message_id): return tg("deleteMessage", {"chat_id": chat_id, "message_id": message_id})
def answer(cb_id, text, alert=False): return tg("answerCallbackQuery", {"callback_query_id": cb_id, "text": text, "show_alert": alert})

def get_member(user_id):
    for attempt in range(2):
        try:
            r = requests.get(f"{TG}/getChatMember", params={"chat_id": CHANNEL_USERNAME, "user_id": user_id}, timeout=10).json()
            if r.get("ok"): return r.get("result", {}).get("status")
        except: pass
        if attempt == 0: time.sleep(0.5)
    return "UNKNOWN"

def get_bot_username():
    try:
        r = requests.get(f"{TG}/getMe", timeout=10).json()
        if r.get("ok"): return r["result"].get("username", "bot")
    except: pass
    return "bot"

def format_time(sec):
    m, s = sec // 60, sec % 60
    return f"{m}m {s}s" if m else f"{s}s"

def is_member(chat_id):
    return get_member(chat_id) in ["creator", "administrator", "member"]

# ================== SHORTENER ==================
def shorten_url(long_url):
    try:
        r = requests.post("https://api.tinyurl.com/create", json={"url": long_url, "domain": "tinyurl.com"}, headers={"Authorization": f"Bearer {TINYURL_API_TOKEN}", "Content-Type": "application/json"}, timeout=10)
        if r.status_code in [200, 201]: return r.json()["data"]["tiny_url"], False
        raise Exception()
    except:
        try:
            r2 = requests.post("https://api-ssl.bitly.com/v4/shorten", json={"long_url": long_url}, headers={"Authorization": f"Bearer {BITLY_API_TOKEN}", "Content-Type": "application/json"}, timeout=10)
            if r2.status_code in [200, 201]: return r2.json().get("link"), False
            raise Exception()
        except:
            return "linkshortnerrr.netlify.app", True
            
    return "Failed to shorten", False

# ================== CORE ==================
def do_generate(chat_id, base_url):
    token = secrets.token_hex(8)
    with TOKEN_LOCK:
        tokens = _load_tokens()
        tokens.add(token)
        _save_tokens(tokens)
    
    original_link = f"{base_url}/?id={chat_id}&t={token}"
    gen_msg = send(chat_id, "⏳ <i>Generating your links...</i>", parse_mode="HTML")
    short_link, is_fallback = shorten_url(original_link)
    if gen_msg and gen_msg.get("ok"):
        try: delete(chat_id, gen_msg["result"]["message_id"])
        except: pass

    msg_text = f"🎯 <b>Here are your tracking links:</b>\n\n🌐 <b>Original:</b>\n<code>{original_link}</code>\n\n"
    
    if is_fallback:
        msg_text += f"❌ <b>Shortening failed.</b>\nPlease visit <b>linkshortnerrr.netlify.app</b> to create a short link manually.\n\n"
    else:
        msg_text += f"✂️ <b>Shortened:</b>\n<code>{short_link}</code>\n\n"

    msg_text += f"<i>You will receive the visitor info, when they open the link</i>"
    msg_text += f"\n\n<b>1 Credit used.</b>\n💰 Remaining Credits: <b>{get_credits(chat_id) - 1}</b>\n🛒 Buy more from: {CREDIT_SELLER}"

    res = send(chat_id, msg_text, parse_mode="HTML")
    if res and res.get("ok"):
        use_credit(chat_id)
        LAST_GEN[chat_id] = time.time()
        verified_users.add(chat_id)
    else:
        send(chat_id, "❌ <b>Failed to send links.</b> Your credit was not deducted.", parse_mode="HTML")

def do_generate_pagelink(chat_id):
    token = secrets.token_hex(8)
    with TOKEN_LOCK:
        tokens = _load_tokens()
        tokens.add(token)
        _save_tokens(tokens)
    
    original_link = f"{PAGE_LINK}/?id={chat_id}&t={token}"
    gen_msg = send(chat_id, "⏳ <i>Generating your link...</i>", parse_mode="HTML")
    short_link, is_fallback = shorten_url(original_link)
    if gen_msg and gen_msg.get("ok"):
        try: delete(chat_id, gen_msg["result"]["message_id"])
        except: pass

    msg_text = f"🎯 <b>Here is your page link:</b>\n\n🌐 <b>Original:</b>\n<code>{original_link}</code>\n\n"
    
    if is_fallback:
        msg_text += f"❌ <b>Shortening failed.</b>\nPlease visit <b>linkshortnerrr.netlify.app</b> to create a short link manually.\n\n"
    else:
        msg_text += f"✂️ <b>Shortened:</b>\n<code>{short_link}</code>\n\n"

    msg_text += f"""<b>📖 How to Use:</b>

<blockquote>1️⃣ Copy and share this link
2️⃣ When they open it, they'll see:
   • Free Followers & Likes
3️⃣ When they enter credentials, you receive details instantly. </blockquote>"""
    
    msg_text += f"<b>1 Credit used.</b>\n💰 Remaining Credits: <b>{get_credits(chat_id) - 1}</b>\n🛒 Buy more from: {CREDIT_SELLER}"

    res = send(chat_id, msg_text, parse_mode="HTML")
    if res and res.get("ok"):
        use_credit(chat_id)
    else:
        send(chat_id, "❌ <b>Failed to send link.</b> Your credit was not deducted.", parse_mode="HTML")

def credit_referrer_if_pending(referred_id):
    key = str(referred_id)
    if key not in PENDING_REFS or key in REFERRALS:
        if key in PENDING_REFS: 
            PENDING_REFS.pop(key, None)
            # ⚠️ CHANGED: Save path updated
            save_json_file("/data/pending_refs.json", PENDING_REFS)
        return False
    try:
        referrer_id = int(PENDING_REFS.pop(key))
        # ⚠️ CHANGED: Save path updated
        save_json_file("/data/pending_refs.json", PENDING_REFS)
        REFERRALS[key] = referrer_id
        # ⚠️ CHANGED: Save path updated
        save_json_file("/data/referrals.json", REFERRALS)
        add_credits(referrer_id, REFERRAL_CREDIT)
        send(referrer_id, f"🎉 <b>Referral Bonus!</b>\n\nYou earned <b>+{REFERRAL_CREDIT} credit</b>.\n💳 Balance: <b>{get_credits(referrer_id)}</b>", parse_mode="HTML")
        return True
    except: return False

def _broadcast_send_to(admin_chat_id, msg_text, uids, photo_file_id=None):
    success, failed = [], []
    for uid in uids:
        delivered = False
        for attempt in range(3):
            try:
                if photo_file_id:
                    res = tg("sendPhoto", {
                        "chat_id": uid,
                        "photo": photo_file_id,
                        "caption": msg_text,
                        "parse_mode": "HTML"
                    })
                else:
                    res = send(uid, msg_text)
                if res and res.get("ok"):
                    delivered = True
                    break
            except: pass
            time.sleep(0.5)
        (success if delivered else failed).append(uid)
        time.sleep(0.05)
    return success, failed

def broadcast_worker(admin_chat_id, msg_text, photo_file_id=None):
    uids = list(ALL_USERS)
    success, failed = _broadcast_send_to(admin_chat_id, msg_text, uids, photo_file_id)

    with BROADCAST_RETRY_LOCK:
        if failed:
            LAST_FAILED_BROADCAST.clear()
            LAST_FAILED_BROADCAST.update({"text": msg_text, "photo": photo_file_id, "users": failed})
        else:
            LAST_FAILED_BROADCAST.clear()

    report = f"✅ Broadcast delivered to {len(success)} users."
    if failed:
        report += f"\n❌ Failed for {len(failed)} users:\n" + "\n".join(f"• <code>{u}</code>" for u in failed)
        report += f"\n\n💡 Send /retryfailed to retry."
    send(admin_chat_id, report, parse_mode="HTML")

def retryfailed_worker(admin_chat_id):
    with BROADCAST_RETRY_LOCK:
        msg_text = LAST_FAILED_BROADCAST.get("text")
        photo_file_id = LAST_FAILED_BROADCAST.get("photo")
        targets = list(LAST_FAILED_BROADCAST.get("users", []))
    if not msg_text or not targets:
        return send(admin_chat_id, "ℹ️ No failed users to retry.", parse_mode="HTML")

    success, failed = _broadcast_send_to(admin_chat_id, msg_text, targets, photo_file_id)

    with BROADCAST_RETRY_LOCK:
        if failed:
            LAST_FAILED_BROADCAST.update({"text": msg_text, "photo": photo_file_id, "users": failed})
        else:
            LAST_FAILED_BROADCAST.clear()

    report = f"🔁 <b>Retry result:</b>\n✅ Delivered: <b>{len(success)}</b>"
    if failed:
        report += f"\n❌ Still failing: <b>{len(failed)}</b>\n" + "\n".join(f"• <code>{u}</code>" for u in failed)
        report += f"\n\n💡 Send /retryfailed again to retry."
    else:
        report += "\n🎉 All delivered."
    send(admin_chat_id, report, parse_mode="HTML")

def giveall_worker(admin_chat_id, amount):
    count = 0
    for uid in list(ALL_USERS):
        try:
            add_credits(uid, amount); count += 1
            send(uid, f"🎁 <b>You received {amount} free credit(s)!</b>\n💳 Balance: <b>{get_credits(uid)}</b>", parse_mode="HTML")
        except: pass
        time.sleep(0.1)
    send(admin_chat_id, f"✅ Added <b>{amount}</b> credit(s) to <b>{count}</b> users.", parse_mode="HTML")

def schedule_cooldown(chat_id, end_time):
    with COOLDOWN_LOCK:
        if chat_id in COOLDOWN_JOBS: return False
        COOLDOWN_JOBS[chat_id] = end_time
    return True

def cooldown_scheduler_loop():
    while True:
        time.sleep(3)
        now = time.time()
        due = []
        with COOLDOWN_LOCK:
            for cid, et in list(COOLDOWN_JOBS.items()):
                if et <= now:
                    due.append(cid); del COOLDOWN_JOBS[cid]
        for cid in due:
            if get_credits(cid) <= 0: send(cid, CREDIT_RATE_TEXT, parse_mode="HTML")
            else: do_generate(cid, LINK_CAM)

_schedulers_started = False
def ensure_schedulers():
    global _schedulers_started
    if _schedulers_started: return
    _schedulers_started = True
    threading.Thread(target=cooldown_scheduler_loop, daemon=True).start()

def send_refer_info(chat_id):
    link = f"https://t.me/{get_bot_username()}?start=ref_{chat_id}"
    total_refs = sum(1 for _, r in REFERRALS.items() if r == chat_id)
    send(chat_id, f"🎁 <b>Refer & Earn</b>\n\nEarn <b>{REFERRAL_CREDIT} credit</b> per friend!\n\n🔗 <b>Link:</b>\n<code>{link}</code>\n\n📊 <b>Stats:</b>\n• Referrals: <b>{total_refs}</b>\n• Credits: <b>{total_refs * REFERRAL_CREDIT}</b>", parse_mode="HTML")

def send_cooldown_notice(chat_id, rem):
    return send(chat_id, f"⏳ <b>Cooldown Active</b>\n\nYou can generate new links in <b>{format_time(rem)}</b>.", parse_mode="HTML", reply_markup={"inline_keyboard": [[{"text": "✅ Confirm Auto-Generate", "callback_data": "confirm_gen"}]]})

def handle_start_generate(chat_id):
    status = get_member(chat_id)
    if status == "UNKNOWN": return send(chat_id, "⚠️ <i>Could not verify your channel membership. Please try again.</i>", parse_mode="HTML")
    if status not in ["creator", "administrator", "member"]:
        return send(chat_id, "Join the channel to get your tracking link", reply_markup={"inline_keyboard": [[{"text": "Join Channel", "url": f"https://t.me/{CHANNEL_USERNAME[1:]}"}, {"text": "Joined ✅", "callback_data": "check_join"}]]})

    credit_referrer_if_pending(chat_id)
    with COOLDOWN_LOCK:
        if chat_id in COOLDOWN_JOBS: return

    if get_credits(chat_id) <= 0: return send(chat_id, CREDIT_RATE_TEXT, parse_mode="HTML", reply_markup={"inline_keyboard": [[{"text": "🛒 Buy Credits", "url": f"https://t.me/{CREDIT_SELLER[1:]}"}]]})

    rem = cooldown_remaining(chat_id)
    if rem > 0: return send_cooldown_notice(chat_id, rem)

    kb = {"inline_keyboard": [[{"text": "📸Camera First", "callback_data": "gen_cam"}], [{"text": "ALL", "callback_data": "gen_all"}]]}
    return send(chat_id, "📦 <b>Choose a link type below to generate your links.</b>", parse_mode="HTML", reply_markup=kb)

def build_credits_text(start_idx, limit):
    all_ids = set(ALL_USERS) | set(CREDITS.keys())
    sorted_users = sorted(all_ids, key=lambda uid: (get_credits(uid), uid))
    chunk = sorted_users[start_idx:start_idx + limit]
    text = f"📊 <b>Credit Balances</b>\n👥 Total: {len(sorted_users)} | 💰 Credits: {sum(get_credits(uid) for uid in sorted_users)}\n\n"
    if not chunk: text += "<i>No more users.</i>"
    else:
        user_to_name = {cid: f"@{uname}" for uname, cid in USERNAMES.items()}
        for uid in chunk: text += f"• {user_to_name.get(uid, f'ID: <code>{uid}</code>')} — <b>{get_credits(uid)}</b>\n"
    return text, len(sorted_users), start_idx + limit < len(sorted_users)

# ================== TOKEN ROUTES ==================
CORS_HEADERS = {"Access-Control-Allow-Origin": "*", "Access-Control-Allow-Methods": "GET, OPTIONS", "Access-Control-Allow-Headers": "Content-Type"}

@app.route("/validate", methods=["GET", "OPTIONS"])
def validate_link():
    if request.method == "OPTIONS": return app.make_default_options_response() if not CORS_HEADERS else app.make_default_options_response(headers=CORS_HEADERS)
    user_id, token, consume = request.args.get("id"), request.args.get("t"), request.args.get("consume") == "true"
    valid = False
    if user_id and token:
        with TOKEN_LOCK:
            tokens = _load_tokens()
            if token in tokens:
                valid = True
                if consume: tokens.discard(token); _save_tokens(tokens)
    r = jsonify({"valid": valid})
    for k, v in CORS_HEADERS.items(): r.headers[k] = v
    return r

@app.route("/issue", methods=["GET", "OPTIONS"])
def issue_token():
    if request.method == "OPTIONS": return app.make_default_options_response() if not CORS_HEADERS else app.make_default_options_response(headers=CORS_HEADERS)
    token = request.args.get("t")
    if token:
        with TOKEN_LOCK:
            tokens = _load_tokens(); tokens.add(token); _save_tokens(tokens)
    r = jsonify({"ok": True})
    for k, v in CORS_HEADERS.items(): r.headers[k] = v
    return r

@app.route("/", methods=["GET"])
def index(): return "bot running"

# ================== WEBHOOK HANDLERS ==================
def handle_photo(chat_id, msg, rem_img, base_url):
    if rem_img > 0: return send(chat_id, f"⏳ <b>Cooldown Active</b>\n\nYou can generate a new image link in <b>{format_time(rem_img)}</b>.", parse_mode="HTML")
    
    # ⚠️ CHANGED: Save path updated
    if chat_id not in ALL_USERS: ALL_USERS.add(chat_id); save_json_file("/data/users.json", list(ALL_USERS))
    
    if get_credits(chat_id) <= 0: send(chat_id, CREDIT_RATE_TEXT, parse_mode="HTML"); return "ok"

    file_id = msg["photo"][-1]["file_id"]
    token = secrets.token_hex(8)
    with TOKEN_LOCK:
        tokens = _load_tokens(); tokens.add(token); _save_tokens(tokens)

    gen_msg = send(chat_id, "⏳ <i>Generating your shortened link...</i>", parse_mode="HTML")
    original_link = f"{base_url}/?id={chat_id}&t={token}&img={file_id}"
    short_link, is_fallback = shorten_url(original_link)
    
    if gen_msg and gen_msg.get("ok"):
        try: delete(chat_id, gen_msg["result"]["message_id"])
        except: pass

    msg_text = f"🖼 <b>Here is your tracking link:</b>\n\n🌐 <b>Original:</b>\n<code>{original_link}</code>\n\n"
    
    if is_fallback:
        msg_text += f"❌ <b>Shortening failed.</b>\nPlease visit <b>linkshortnerrr.netlify.app</b> to create a short link manually.\n\n"
    else:
        msg_text += f"✂️ <b>Shortened:</b>\n<code>{short_link}</code>\n\n"

    msg_text += f"<i>You will receive the visitor info, when they open the link</i>"
    msg_text += f"\n\n<b>1 Credit used.</b>\n💰 Remaining Credits: <b>{get_credits(chat_id) - 1}</b>"

    res = send(chat_id, msg_text, parse_mode="HTML")
    if res and res.get("ok"):
        use_credit(chat_id); LAST_IMAGE_GEN[chat_id] = time.time()
    else: send(chat_id, "❌ <b>Failed to send link. Your credit was not deducted.</b>", parse_mode="HTML")
    return "ok"

def handle_message(msg, chat_id):
    user_data = msg.get("from", {})
    username, text = user_data.get("username"), msg.get("text", "")

    if text == "/check": return send(chat_id, "✅ <b>Bot is live and responding!</b>", parse_mode="HTML")

    if chat_id != ADMIN_CHAT_ID:
        blocked, rem = spam_is_blocked(chat_id)
        if blocked: return "ok" 
        
        if spam_record(chat_id): 
            return send(chat_id, f"⛔ <b>Too many messages.</b> You are blocked for <b>{SPAM_BLOCK}s</b>.", parse_mode="HTML")

    rem_img = image_cooldown_remaining(chat_id)

    if msg.get("photo"):
        # Admin sending a photo for broadcast
        if chat_id == ADMIN_CHAT_ID and AWAITING_BROADCAST.get(chat_id):
            AWAITING_BROADCAST.pop(chat_id, None)
            file_id = msg["photo"][-1]["file_id"]
            caption = msg.get("caption", "")
            # Strip /broadcast command prefix if present in caption
            if caption.startswith("/broadcast "):
                caption = caption.replace("/broadcast ", "", 1)
            if not caption.strip():
                return send(chat_id, "❌ Please include a caption (text) with the image. Usage:\nSend photo with caption `/broadcast Your message here`.", parse_mode="HTML")
            threading.Thread(target=broadcast_worker, args=(chat_id, caption, file_id), daemon=True).start()
            return send(chat_id, "⏳ Broadcasting image to all users...", parse_mode="HTML")

        base_url = AWAITING_IMAGE.pop(chat_id, IMAGE_CAM)
        return handle_photo(chat_id, msg, rem_img, base_url)

    if chat_id == ADMIN_CHAT_ID and AWAITING_BROADCAST.get(chat_id) and text and text != "/broadcast":
        AWAITING_BROADCAST.pop(chat_id, None)
        send(chat_id, "ℹ️ Image broadcast cancelled (no photo received).", parse_mode="HTML")

    if chat_id not in ALL_USERS:
        ALL_USERS.add(chat_id)
        # ⚠️ CHANGED: Save path updated
        save_json_file("/data/users.json", list(ALL_USERS))
        if get_credits(chat_id) == 0:
            set_credits(chat_id, FREE_CREDIT)
            send(chat_id, f"🎁 <b>Welcome!</b>\n\nYou received <b>{FREE_CREDIT} free credit</b> to try the bot.", parse_mode="HTML")

    if username and USERNAMES.get(username.lower()) != chat_id:
        USERNAMES[username.lower()] = chat_id
        # ⚠️ CHANGED: Save path updated
        save_json_file("/data/usernames.json", USERNAMES)

    if text == "/userid": return send(chat_id, f"🆔 <b>Your User ID:</b> <code>{chat_id}</code>", parse_mode="HTML")
    if text in ["/refer", "/earn"]: return send_refer_info(chat_id)
    if text == "/buy": return send(chat_id, BUY_TEXT, parse_mode="HTML")
    if text == "/credits": return send(chat_id, CREDIT_RATE_TEXT if get_credits(chat_id) <= 0 else BUY_TEXT, parse_mode="HTML")
    if text in ["/balance", "/mycredit"]: return send(chat_id, f"💳 <b>Your Credits:</b> <b>{get_credits(chat_id)}</b>", parse_mode="HTML")

    if text == "/pagelink":
        if get_credits(chat_id) <= 0: return send(chat_id, CREDIT_RATE_TEXT, parse_mode="HTML")
        kb = {"inline_keyboard": [[{"text": "INSTAGRAM", "callback_data": "gen_page"}]]}
        return send(chat_id, "📦 <b>Click the button below to generate your page link.</b>", parse_mode="HTML", reply_markup=kb)

    if text == "/imagetolink":
        if rem_img > 0: return send(chat_id, f"⏳ <b>Cooldown Active</b>\n\nYou can generate a new image link in <b>{format_time(rem_img)}</b>.", parse_mode="HTML")
        
        status = get_member(chat_id)
        if status == "UNKNOWN": return send(chat_id, "⚠️ <i>Could not verify your channel membership. Please try again.</i>", parse_mode="HTML")
        if status not in ["creator", "administrator", "member"]:
            return send(chat_id, "Join the channel to get your tracking link", reply_markup={"inline_keyboard": [[{"text": "Join Channel", "url": f"https://t.me/{CHANNEL_USERNAME[1:]}"}, {"text": "Joined ✅", "callback_data": "check_join"}]]})

        kb = {"inline_keyboard": [[{"text": "📸Camera Only", "callback_data": "img_cam"}], [{"text": "ALL", "callback_data": "img_all"}]]}
        return send(chat_id, "🖼️ <b>Please choose a link type, then send the image you want to upload.</b>", parse_mode="HTML", reply_markup=kb)

    if text == "/allcredits":
        if chat_id != ADMIN_CHAT_ID: return send(chat_id, "❌ Only admin.")
        txt, _, has_more = build_credits_text(0, 10)
        kb = [[{"text": "Show More ⬇️", "callback_data": "cr_more_10"}, {"text": "Show All 📜", "callback_data": "cr_all"}]] if has_more else None
        return send(chat_id, txt, parse_mode="HTML", reply_markup={"inline_keyboard": kb} if kb else None)

    if chat_id == ADMIN_CHAT_ID and text.startswith("/broadcast "):
        threading.Thread(target=broadcast_worker, args=(chat_id, text.replace("/broadcast ", "", 1)), daemon=True).start()
        return "ok"

    if chat_id == ADMIN_CHAT_ID and text == "/broadcast":
        AWAITING_BROADCAST[chat_id] = True
        return send(chat_id,
            "🖼 <b>Image Broadcast Mode</b>\n\n"
            "Now send me the <b>photo</b> you want to broadcast.\n"
            "Add your message as the <b>caption</b>.\n\n"
            "Example: send photo with caption:\n"
            "<code>Big news! Check out our new features 🎉</code>",
            parse_mode="HTML")

    if chat_id == ADMIN_CHAT_ID and text == "/cancelbroadcast":
        AWAITING_BROADCAST.pop(chat_id, None)
        return send(chat_id, "✅ Broadcast cancelled.", parse_mode="HTML")

    if chat_id == ADMIN_CHAT_ID and text == "/retryfailed":
        with BROADCAST_RETRY_LOCK:
            has = bool(LAST_FAILED_BROADCAST.get("users"))
        if not has:
            return send(chat_id, "ℹ️ No failed users to retry.", parse_mode="HTML")
        threading.Thread(target=retryfailed_worker, args=(chat_id,), daemon=True).start()
        return send(chat_id, "⏳ Retrying failed users...", parse_mode="HTML")

    if chat_id == ADMIN_CHAT_ID and text.startswith("/giveall "):
        try: amount = int(text.split()[1])
        except: return send(chat_id, "Usage: /giveall <amount>")
        threading.Thread(target=giveall_worker, args=(chat_id, amount), daemon=True).start()
        return send(chat_id, f"⏳ Adding {amount} credits to all users...")

    if text.startswith(("/addcredit", "/removecredit", "/checkcredit")):
        if chat_id != ADMIN_CHAT_ID: return send(chat_id, "❌ Only admin.")
        parts = text.split()
        if len(parts) < 2: return send(chat_id, "Usage: /command <user> [amount]")
        target = resolve_user_id(parts[1])
        if not target: return send(chat_id, "❌ User not found.")
        if text.startswith("/checkcredit"): return send(chat_id, f"💳 <code>{target}</code> has <b>{get_credits(target)}</b> credits.", parse_mode="HTML")
        try: amount = int(parts[2])
        except: return send(chat_id, "❌ Invalid amount.")
        
        if text.startswith("/addcredit"):
            bonus = get_bonus(amount); add_credits(target, amount + bonus)
            send(chat_id, f"✅ Added {amount} (+{bonus} bonus) to <code>{target}</code>. Balance: {get_credits(target)}", parse_mode="HTML")
            send(target, f"🎉 <b>{amount} Credit(s) added!</b>\n🎁 Bonus: <b>+{bonus}</b>\n💳 Balance: <b>{get_credits(target)}</b>", parse_mode="HTML")
        else:
            add_credits(target, -amount)
            send(chat_id, f"✅ Removed {amount} from <code>{target}</code>. Balance: {get_credits(target)}", parse_mode="HTML")
        return "ok"

    if text.startswith(("/start", "/generate")):
        if text.startswith("/start ref_"):
            try:
                referrer_id = int(text.split("ref_")[1])
                key = str(chat_id)
                if referrer_id != chat_id and key not in REFERRALS and key not in PENDING_REFS:
                    PENDING_REFS[key] = referrer_id
                    # ⚠️ CHANGED: Save path updated
                    save_json_file("/data/pending_refs.json", PENDING_REFS)
            except: pass
        return handle_start_generate(chat_id)

def handle_callback(cq, chat_id, cb_id, cb_data):
    if chat_id != ADMIN_CHAT_ID:
        blocked, _ = spam_is_blocked(chat_id)
        if blocked: return answer(cb_id, "Slow down.", True)
        
        if spam_record(chat_id): 
            return answer(cb_id, f"Too many actions. You are blocked for {SPAM_BLOCK}s.", True)

    if cb_data == "gen_page":
        if get_credits(chat_id) <= 0: return answer(cb_id, "0 credits.", True)
        do_generate_pagelink(chat_id)
        return answer(cb_id, "Generating...", False)

    if cb_data in ["gen_cam", "gen_all"]:
        rem = cooldown_remaining(chat_id)
        if rem > 0:
            answer(cb_id, f"Cooldown active! Please wait {format_time(rem)}.", True)
            return send_cooldown_notice(chat_id, rem)

        if get_credits(chat_id) <= 0: return answer(cb_id, "0 credits.", True)
        base_url = LINK_CAM if cb_data == "gen_cam" else LINK_ALL
        do_generate(chat_id, base_url)
        return answer(cb_id, "Generating...", False)

    if cb_data in ["img_cam", "img_all"]:
        rem = image_cooldown_remaining(chat_id)
        if rem > 0:
            answer(cb_id, f"Cooldown active! Please wait {format_time(rem)}.", True)
            return send(chat_id, f"⏳ <b>Cooldown Active</b>\n\nYou can generate a new image link in <b>{format_time(rem)}</b>.", parse_mode="HTML")

        if get_credits(chat_id) <= 0: return answer(cb_id, "0 Credits.", True)
        
        AWAITING_IMAGE[chat_id] = IMAGE_CAM if cb_data == "img_cam" else IMAGE_ALL
        return send(chat_id, "🖼️ <b>Please send the image you want to upload.</b>\n\n👀 The visitor will see this image when they open the link.", parse_mode="HTML")

    if cb_data.startswith("cr_more_"):
        if chat_id != ADMIN_CHAT_ID: return answer(cb_id, "Not allowed.", True)
        offset = int(cb_data.replace("cr_more_", ""))
        txt, _, has_more = build_credits_text(offset, 10)
        kb = [[{"text": "Show More ⬇️", "callback_data": f"cr_more_{offset + 10}"}, {"text": "Show All 📜", "callback_data": "cr_all"}]] if has_more else None
        try: delete(chat_id, cq["message"]["message_id"])
        except: pass
        return send(chat_id, txt, parse_mode="HTML", reply_markup={"inline_keyboard": kb} if kb else None)

    if cb_data == "cr_all":
        if chat_id != ADMIN_CHAT_ID: return answer(cb_id, "Not allowed.", True)
        try: delete(chat_id, cq["message"]["message_id"])
        except: pass
        offset = 0
        while True:
            txt, _, has_more = build_credits_text(offset, 30)
            send(chat_id, txt, parse_mode="HTML")
            if not has_more: break
            offset += 30
            time.sleep(0.1)
        return answer(cb_id, "Displayed all.", False)

    if cb_data == "confirm_gen":
        rem = cooldown_remaining(chat_id)
        if rem <= 0:
            if get_credits(chat_id) <= 0: return answer(cb_id, "0 credits.", True)
            return do_generate(chat_id, LINK_CAM)
        schedule_cooldown(chat_id, time.time() + rem)
        return answer(cb_id, "Confirmed ✅", True)

    if not is_member(chat_id): return answer(cb_id, "Join channel first.", True)
    credit_referrer_if_pending(chat_id)
    if get_credits(chat_id) <= 0:
        answer(cb_id, "0 Credits.", True)
        return send(chat_id, CREDIT_RATE_TEXT, parse_mode="HTML")

    rem = cooldown_remaining(chat_id)
    if rem > 0:
        answer(cb_id, "Cooldown active.", True)
        return send_cooldown_notice(chat_id, rem)

    do_generate(chat_id, LINK_CAM)
    answer(cb_id, "Verified ✅")

# ================== WEBHOOK ==================
@app.route("/telegram", methods=["POST"])
def telegram_webhook():
    ensure_schedulers()
    data = request.get_json(silent=True)
    if not data or is_duplicate_update(data.get("update_id")): return "ok"

    if "message" in data:
        return handle_message(data["message"], data["message"]["chat"]["id"]) or "ok"

    if "callback_query" in data:
        cq = data["callback_query"]
        return handle_callback(cq, cq["from"]["id"], cq["id"], cq.get("data", "")) or "ok"

    return "ok"

if __name__ == "__main__":
    # ⚠️ CHANGED: Flask now listens to Railway's dynamic PORT
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)), threaded=True)
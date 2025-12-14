import os
import json
import random
import psycopg2
from datetime import datetime, timedelta
from telegram import Update, ReplyKeyboardMarkup, KeyboardButton, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import Application, CommandHandler, MessageHandler, CallbackQueryHandler, filters, ContextTypes

DATABASE_URL = os.getenv('DATABASE_URL')
ADMIN_ID = 8026163028

# Global dictionary to store pending withdrawal approvals
pending_approvals = {}

def generate_unique_id():
    return str(random.randint(10000000, 99999999))

def get_db_connection():
    return psycopg2.connect(DATABASE_URL)

def init_user(user_id, first_name, last_name, username, referred_by=None):
    conn = get_db_connection()
    cur = conn.cursor()
    
    # Check if user already exists
    cur.execute("SELECT user_id FROM users WHERE user_id = %s", (user_id,))
    exists = cur.fetchone() is not None
    
    if not exists and referred_by:
        cur.execute(
            """
            INSERT INTO users (user_id, first_name, last_name, username, referred_by)
            VALUES (%s, %s, %s, %s, %s)
            """,
            (user_id, first_name, last_name, username, referred_by)
        )
        # Give 1 BDT to referrer
        cur.execute(
            "UPDATE users SET balance = balance + 1.0 WHERE user_id = %s",
            (referred_by,)
        )
        # Track referral earning
        cur.execute(
            """
            INSERT INTO referral_earnings (referrer_id, referred_user_id, amount)
            VALUES (%s, %s, 1.0)
            """,
            (referred_by, user_id)
        )
    else:
        cur.execute(
            """
            INSERT INTO users (user_id, first_name, last_name, username)
            VALUES (%s, %s, %s, %s)
            ON CONFLICT (user_id) DO UPDATE
            SET first_name = EXCLUDED.first_name,
                last_name = EXCLUDED.last_name,
                username = EXCLUDED.username
            """,
            (user_id, first_name, last_name, username)
        )
    
    conn.commit()
    cur.close()
    conn.close()
    
    return exists is False and referred_by is not None

def get_user_balance(user_id):
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("SELECT balance FROM users WHERE user_id = %s", (user_id,))
    result = cur.fetchone()
    cur.close()
    conn.close()
    return result[0] if result else 0.00

def update_balance(user_id, amount):
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute(
        "UPDATE users SET balance = balance + %s WHERE user_id = %s",
        (amount, user_id)
    )
    conn.commit()
    cur.close()
    conn.close()

def can_claim_bonus(user_id):
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("SELECT last_bonus_claim FROM users WHERE user_id = %s", (user_id,))
    result = cur.fetchone()
    cur.close()
    conn.close()
    
    if not result or not result[0]:
        return True
    
    last_claim = result[0]
    return datetime.now() - last_claim >= timedelta(hours=24)

def claim_bonus(user_id):
    bonus_amount = round(random.uniform(0.1, 0.5), 2)
    
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute(
        "UPDATE users SET balance = balance + %s, last_bonus_claim = %s WHERE user_id = %s",
        (bonus_amount, datetime.now(), user_id)
    )
    conn.commit()
    cur.close()
    conn.close()
    
    return bonus_amount

def get_available_tasks(user_id):
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute(
        """
        SELECT t.id, t.title, t.instructions, t.link, t.reward
        FROM tasks t
        WHERE t.is_active = true
        AND t.id NOT IN (
            SELECT task_id FROM user_task_completions WHERE user_id = %s
        )
        ORDER BY t.id
        """,
        (user_id,)
    )
    tasks = cur.fetchall()
    cur.close()
    conn.close()
    return tasks

def get_total_available_tasks(user_id):
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute(
        """
        SELECT COUNT(*) FROM tasks t
        WHERE t.is_active = true
        AND t.id NOT IN (
            SELECT task_id FROM user_task_completions WHERE user_id = %s
        )
        """,
        (user_id,)
    )
    count = cur.fetchone()[0]
    cur.close()
    conn.close()
    return count

def get_task_by_id(task_id):
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute(
        "SELECT id, title, instructions, link, reward FROM tasks WHERE id = %s AND is_active = true",
        (task_id,)
    )
    task = cur.fetchone()
    cur.close()
    conn.close()
    return task

def get_task_by_id_admin(task_id):
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute(
        "SELECT id, title, instructions, link, reward, unique_id, is_active FROM tasks WHERE id = %s",
        (task_id,)
    )
    task = cur.fetchone()
    cur.close()
    conn.close()
    return task

def has_completed_task(user_id, task_id):
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute(
        "SELECT id FROM user_task_completions WHERE user_id = %s AND task_id = %s",
        (user_id, task_id)
    )
    result = cur.fetchone()
    cur.close()
    conn.close()
    return result is not None

def complete_task(user_id, task_id):
    task = get_task_by_id(task_id)
    if not task:
        return None, 0
    
    if has_completed_task(user_id, task_id):
        return None, 0
    
    reward = task[4]
    
    conn = get_db_connection()
    cur = conn.cursor()
    
    cur.execute(
        "INSERT INTO user_task_completions (user_id, task_id) VALUES (%s, %s)",
        (user_id, task_id)
    )
    
    cur.execute(
        "UPDATE users SET balance = balance + %s WHERE user_id = %s",
        (reward, user_id)
    )
    
    conn.commit()
    cur.close()
    conn.close()
    
    return task[1], reward

def get_referral_count(user_id):
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("SELECT COUNT(*) FROM users WHERE referred_by = %s", (user_id,))
    count = cur.fetchone()[0]
    cur.close()
    conn.close()
    return count

def get_recent_referrals(user_id, limit=5):
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute(
        """
        SELECT u.first_name, u.username, re.earned_at, re.amount
        FROM referral_earnings re
        JOIN users u ON re.referred_user_id = u.user_id
        WHERE re.referrer_id = %s
        ORDER BY re.earned_at DESC
        LIMIT %s
        """,
        (user_id, limit)
    )
    referrals = cur.fetchall()
    cur.close()
    conn.close()
    return referrals

def get_bot_stats():
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("SELECT COUNT(*) FROM users")
    total_users = cur.fetchone()[0]
    cur.execute("SELECT COALESCE(SUM(balance), 0) FROM users")
    total_balance = cur.fetchone()[0]
    cur.execute("SELECT COUNT(*) FROM tasks WHERE is_active = true")
    active_tasks = cur.fetchone()[0]
    cur.execute("SELECT COUNT(*) FROM user_task_completions")
    completed_tasks = cur.fetchone()[0]
    cur.execute("SELECT COUNT(*) FROM referral_earnings")
    total_referrals = cur.fetchone()[0]
    cur.close()
    conn.close()
    return {
        'total_users': total_users,
        'total_balance': total_balance,
        'active_tasks': active_tasks,
        'completed_tasks': completed_tasks,
        'total_referrals': total_referrals
    }

def add_task_to_db(title, instructions, link, reward=0.5):
    unique_id = generate_unique_id()
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute(
        """
        INSERT INTO tasks (title, instructions, link, reward, unique_id, is_active)
        VALUES (%s, %s, %s, %s, %s, true)
        RETURNING id
        """,
        (title, instructions, link, reward, unique_id)
    )
    task_id = cur.fetchone()[0]
    conn.commit()
    cur.close()
    conn.close()
    return unique_id

def get_all_tasks_paginated(page=0, per_page=10):
    conn = get_db_connection()
    cur = conn.cursor()
    offset = page * per_page
    cur.execute(
        """
        SELECT unique_id, title, is_active FROM tasks
        ORDER BY id DESC
        LIMIT %s OFFSET %s
        """,
        (per_page, offset)
    )
    tasks = cur.fetchall()
    cur.execute("SELECT COUNT(*) FROM tasks")
    total = cur.fetchone()[0]
    cur.close()
    conn.close()
    return tasks, total

def remove_task_by_unique_id(unique_id):
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("SELECT id, title FROM tasks WHERE unique_id = %s", (unique_id,))
    task = cur.fetchone()
    if not task:
        cur.close()
        conn.close()
        return None
    cur.execute("DELETE FROM tasks WHERE unique_id = %s", (unique_id,))
    conn.commit()
    cur.close()
    conn.close()
    return task[1]

def ensure_withdrawal_channels_table():
    pass

def ensure_withdrawal_requests_table():
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("""
        CREATE TABLE IF NOT EXISTS withdrawal_requests (
            id SERIAL PRIMARY KEY,
            user_id BIGINT NOT NULL,
            amount DECIMAL(10, 2) NOT NULL,
            payment_method VARCHAR(100) NOT NULL,
            payment_number VARCHAR(100) NOT NULL,
            status VARCHAR(20) DEFAULT 'pending',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    conn.commit()
    cur.close()
    conn.close()

def get_all_withdrawal_channels():
    ensure_withdrawal_channels_table()
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("SELECT id, channel_name, channel_info FROM withdrawal_channels ORDER BY id")
    channels = cur.fetchall()
    cur.close()
    conn.close()
    return channels

def add_withdrawal_channel(channel_username, channel_id):
    ensure_withdrawal_channels_table()
    conn = get_db_connection()
    cur = conn.cursor()
    try:
        channel_info = json.dumps({"id": channel_id})
        cur.execute(
            "INSERT INTO withdrawal_channels (channel_name, channel_info) VALUES (%s, %s)",
            (channel_username, channel_info)
        )
        conn.commit()
        cur.close()
        conn.close()
        return True
    except:
        cur.close()
        conn.close()
        return False

def get_first_withdrawal_channel():
    ensure_withdrawal_channels_table()
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("SELECT channel_info FROM withdrawal_channels ORDER BY id LIMIT 1")
    result = cur.fetchone()
    cur.close()
    conn.close()
    if result:
        try:
            channel_data = json.loads(result[0])
            return channel_data.get("id")
        except:
            return None
    return None

def create_withdrawal_request(user_id, amount, payment_method, payment_number):
    ensure_withdrawal_requests_table()
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute(
        """
        INSERT INTO withdrawal_requests (user_id, amount, payment_method, payment_number)
        VALUES (%s, %s, %s, %s)
        RETURNING id
        """,
        (user_id, amount, payment_method, payment_number)
    )
    request_id = cur.fetchone()[0]
    cur.execute(
        "UPDATE users SET balance = balance - %s WHERE user_id = %s",
        (amount, user_id)
    )
    conn.commit()
    cur.close()
    conn.close()
    return request_id

def get_user_withdrawal_history(user_id):
    ensure_withdrawal_requests_table()
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute(
        """
        SELECT id, amount, payment_method, payment_number, status, created_at 
        FROM withdrawal_requests 
        WHERE user_id = %s 
        ORDER BY created_at DESC 
        LIMIT 10
        """,
        (user_id,)
    )
    history = cur.fetchall()
    cur.close()
    conn.close()
    return history

def approve_withdrawal_request(request_id):
    ensure_withdrawal_requests_table()
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute(
        "UPDATE withdrawal_requests SET status = 'approved' WHERE id = %s RETURNING user_id, amount",
        (request_id,)
    )
    result = cur.fetchone()
    conn.commit()
    cur.close()
    conn.close()
    return result

def delete_withdrawal_channel(channel_id):
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("SELECT channel_name FROM withdrawal_channels WHERE id = %s", (channel_id,))
    result = cur.fetchone()
    if not result:
        cur.close()
        conn.close()
        return None
    cur.execute("DELETE FROM withdrawal_channels WHERE id = %s", (channel_id,))
    conn.commit()
    cur.close()
    conn.close()
    return result[0]

def get_main_keyboard():
    keyboard = [
        [KeyboardButton("🏠 Start"), KeyboardButton("📋 Task")],
        [KeyboardButton("🎁 Daily Bonus"), KeyboardButton("💰 Balance")],
        [KeyboardButton("🔗 Referral"), KeyboardButton("📞 Helpline")]
    ]
    return ReplyKeyboardMarkup(keyboard, resize_keyboard=True)

def get_balance_keyboard():
    keyboard = [
        [KeyboardButton("💸 Withdraw")],
        [KeyboardButton("📜 Withdrawal History")],
        [KeyboardButton("🔙 Back")]
    ]
    return ReplyKeyboardMarkup(keyboard, resize_keyboard=True)

def get_task_keyboard():
    keyboard = [
        [KeyboardButton("🔙 Back to Menu")]
    ]
    return ReplyKeyboardMarkup(keyboard, resize_keyboard=True)

def get_admin_keyboard():
    keyboard = [
        [KeyboardButton("📊 State"), KeyboardButton("📋 Task List")],
        [KeyboardButton("💳 Withdrawal Request")],
        [KeyboardButton("🔙 Exit Admin")]
    ]
    return ReplyKeyboardMarkup(keyboard, resize_keyboard=True)

def get_admin_task_input_keyboard():
    keyboard = [
        [KeyboardButton("❌ Cancel")]
    ]
    return ReplyKeyboardMarkup(keyboard, resize_keyboard=True)

def get_task_list_keyboard():
    keyboard = [
        [KeyboardButton("➕ Add Task"), KeyboardButton("🗑 Remove Task")],
        [KeyboardButton("✅ Validate"), KeyboardButton("🔙 Back")]
    ]
    return ReplyKeyboardMarkup(keyboard, resize_keyboard=True)

def get_back_button_keyboard():
    keyboard = [
        [KeyboardButton("🔙 Back")]
    ]
    return ReplyKeyboardMarkup(keyboard, resize_keyboard=True)

def get_validate_input_keyboard():
    keyboard = [
        [KeyboardButton("❌ Cancel")]
    ]
    return ReplyKeyboardMarkup(keyboard, resize_keyboard=True)

def get_withdrawal_channels_keyboard():
    keyboard = [
        [KeyboardButton("➕ Add Channel"), KeyboardButton("🔙 Back")]
    ]
    return ReplyKeyboardMarkup(keyboard, resize_keyboard=True)

def get_withdrawal_add_channel_keyboard():
    keyboard = [
        [KeyboardButton("❌ Cancel")]
    ]
    return ReplyKeyboardMarkup(keyboard, resize_keyboard=True)

def get_withdrawal_back_button_keyboard():
    keyboard = [
        [KeyboardButton("🔙 Back")]
    ]
    return ReplyKeyboardMarkup(keyboard, resize_keyboard=True)

def get_payment_method_keyboard():
    keyboard = [
        [KeyboardButton("📱 Bkash"), KeyboardButton("💳 Nagad")],
        [KeyboardButton("🚀 Rocket")],
        [KeyboardButton("🔙 Back")]
    ]
    return ReplyKeyboardMarkup(keyboard, resize_keyboard=True)

def get_state_keyboard():
    keyboard = [
        [KeyboardButton("➕ Add Balance"), KeyboardButton("➖ Reduce Balance")],
        [KeyboardButton("🔙 Back")]
    ]
    return ReplyKeyboardMarkup(keyboard, resize_keyboard=True)

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    referred_by = None
    
    # Check if there's a referral code in the deep link
    if context.args:
        try:
            referred_by = int(context.args[0])
        except (ValueError, IndexError):
            pass
    
    is_new_referral = init_user(user.id, user.first_name, user.last_name, user.username, referred_by)
    
    welcome_message = f"""
👋 Welcome {user.first_name}!

📝 Your Information:
First Name: {user.first_name or 'N/A'}
Last Name: {user.last_name or 'N/A'}
Username: @{user.username or 'N/A'}
Telegram ID: {user.id}

Use the buttons below to navigate the bot.
"""
    
    await update.message.reply_text(
        welcome_message,
        reply_markup=get_main_keyboard()
    )
    
    if is_new_referral:
        await update.message.reply_text(
            f"🎉 You were referred to this bot!\n\nYour referrer earned 1 BDT for bringing you here!\n\nNow you can also start earning by referring others. Click the Referral button to share your link!"
        )

async def show_tasks(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    tasks = get_available_tasks(user.id)
    total_tasks = get_total_available_tasks(user.id)
    
    if not tasks:
        await update.message.reply_text(
            "📋 **No Tasks Available**\n\nআপনি সব টাস্ক সম্পূর্ণ করেছেন! নতুন টাস্কের জন্য অপেক্ষা করুন।",
            reply_markup=get_main_keyboard(),
            parse_mode='Markdown'
        )
        return
    
    task = tasks[0]
    task_id, title, instructions, link, reward = task
    
    context.user_data['current_task_id'] = task_id
    
    message = f"""📋 **Available Tasks: {total_tasks}**

━━━━━━━━━━━━━━━━━━━━
📌 **Task Title:** {title}

💰 **Reward:** {reward} BDT

📝 **Instructions:**
{instructions}

━━━━━━━━━━━━━━━━━━━━"""

    inline_keyboard = [[InlineKeyboardButton("🔗 Open Task Link", url=link)]]
    
    await update.message.reply_text(
        message,
        reply_markup=InlineKeyboardMarkup(inline_keyboard),
        parse_mode='Markdown'
    )
    
    await update.message.reply_text(
        "📸 টাস্ক সম্পূর্ণ করার পর এখানে স্ক্রিনশট পাঠান।",
        reply_markup=get_task_keyboard()
    )

async def show_referral(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    referral_count = get_referral_count(user.id)
    
    # Build referral link - user can click /start with their user_id
    referral_link = f"https://t.me/TEST_A7_bot?start={user.id}"
    
    message = f"""🔗 Your Referral Program

📌 Your Referral Link:
{referral_link}

👥 People Referred: {referral_count}
💰 Total Earnings: {referral_count} BDT (1 BDT per referral)

How it works:
1. Share your referral link with friends
2. When they click and start the bot, you get 1 BDT instantly!
3. No limits - earn as much as you want!"""
    
    recent = get_recent_referrals(user.id, 5)
    if recent:
        message += "\n\n📋 Recent Referrals:"
        for name, username, earned_at, amount in recent:
            time_str = earned_at.strftime("%d %b %H:%M") if earned_at else "N/A"
            message += f"\n  • {name or username or 'User'} - +{amount} BDT ({time_str})"
    
    await update.message.reply_text(
        message,
        reply_markup=get_main_keyboard()
    )

async def handle_photo(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    init_user(user.id, user.first_name, user.last_name, user.username)
    
    task_id = context.user_data.get('current_task_id')
    
    if not task_id:
        await update.message.reply_text(
            "⚠️ কোনো টাস্ক সিলেক্ট করা হয়নি। প্রথমে 📋 Task বাটনে ক্লিক করুন।",
            reply_markup=get_main_keyboard()
        )
        return
    
    if has_completed_task(user.id, task_id):
        await update.message.reply_text(
            "⚠️ আপনি এই টাস্ক ইতিমধ্যে সম্পূর্ণ করেছেন!",
            reply_markup=get_main_keyboard()
        )
        context.user_data['current_task_id'] = None
        return
    
    task_title, reward = complete_task(user.id, task_id)
    
    if task_title:
        new_balance = get_user_balance(user.id)
        context.user_data['current_task_id'] = None
        
        await update.message.reply_text(
            f"✅ টাস্ক সম্পূর্ণ!\n\n📌 Task: {task_title}\n💰 Reward: {reward} BDT added!\n\n💵 New Balance: {new_balance} BDT",
            reply_markup=get_main_keyboard()
        )
    else:
        await update.message.reply_text(
            "❌ কিছু সমস্যা হয়েছে। আবার চেষ্টা করুন।",
            reply_markup=get_main_keyboard()
        )

async def handle_withdrawal_reply(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Dedicated handler for withdrawal approval replies"""
    # Use effective_message to handle both regular messages and channel posts
    msg = update.effective_message
    
    # Only process messages with replies
    if not msg or not msg.text or not msg.reply_to_message:
        return False
    
    replied_msg_id = msg.reply_to_message.message_id
    text = msg.text
    
    print(f"\n=== WITHDRAWAL REPLY DETECTION ===")
    print(f"Message ID replying to: {replied_msg_id}")
    print(f"Message text: {text}")
    print(f"Chat ID: {msg.chat_id}")
    print(f"Pending approvals keys: {list(pending_approvals.keys())}")
    print(f"Pending approvals data: {pending_approvals}")
    
    # Find matching pending approval
    for approval_key, approval_data in list(pending_approvals.items()):
        stored_msg_id = approval_data.get('message_id')
        print(f"Comparing: {replied_msg_id} == {stored_msg_id} ? {replied_msg_id == stored_msg_id}")
        
        if stored_msg_id == replied_msg_id:
            print(f"✅ MATCH FOUND! Approval key: {approval_key}")
            
            try:
                # Send notification to user
                notification_message = f"""✅ আপনার টাকা পাঠানো হয়েছে!

━━━━━━━━━━━━━━━━━━━━
💰 পরিমাণ: {approval_data['amount']} BDT
🔑 রিকোয়েস্ট ID: {approval_data['request_id']}
📝 নোট: {text}
━━━━━━━━━━━━━━━━━━━━"""
                
                print(f"Sending notification to user {approval_data['user_id']}")
                await context.bot.send_message(
                    chat_id=approval_data['user_id'],
                    text=notification_message
                )
                print(f"✅ Notification sent to user {approval_data['user_id']}")
                
                # Edit the original request message to add approval status (keep all original info)
                try:
                    original_msg_id = approval_data.get('original_message_id')
                    original_text = approval_data.get('original_message_text', '')
                    if original_msg_id:
                        # Just append approval status to original message
                        approved_text = f"""{original_text}

✅ **APPROVED**"""
                        
                        await context.bot.edit_message_text(
                            chat_id=approval_data['channel_id'],
                            message_id=original_msg_id,
                            text=approved_text
                        )
                        print(f"✅ Original request message updated to show approval")
                except Exception as e:
                    print(f"⚠️ Could not edit original message: {str(e)}")
                
                # Reply in channel that notification was sent
                await msg.reply_text("✅ নোটিফিকেশন ব্যবহারকারীকে পাঠানো হয়েছে!")
                print(f"✅ Confirmation message sent in channel")
                
                # Remove from pending approvals
                del pending_approvals[approval_key]
                print(f"✅ Approval removed from pending list")
                print(f"=== WITHDRAWAL REPLY COMPLETE ===\n")
                
                return True
                
            except Exception as e:
                print(f"❌ Error: {str(e)}")
                await msg.reply_text(f"❌ Error: {str(e)}")
                return True
    
    print(f"❌ No matching approval found for message ID {replied_msg_id}")
    print(f"=== WITHDRAWAL REPLY END ===\n")
    return False

async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    # Use effective_message to handle both regular messages and channel posts
    msg = update.effective_message
    
    # Debug log for all incoming messages
    print(f"DEBUG handle_message: update.message={update.message is not None}, update.channel_post={update.channel_post is not None}, effective_message={msg is not None}")
    
    # Safety check for message
    if not msg or not msg.text:
        return
    
    user = update.effective_user
    text = msg.text
    
    print(f"DEBUG: Received message: '{text[:50]}...' from user: {user.id if user else 'None'}")
    
    # Try to handle as withdrawal reply first (works for channel posts too)
    if msg.reply_to_message:
        print(f"DEBUG: This is a reply to message ID: {msg.reply_to_message.message_id}")
        if await handle_withdrawal_reply(update, context):
            return
    
    # For channel posts without reply, just return (don't process as regular commands)
    if update.channel_post:
        print(f"DEBUG: Channel post without reply, ignoring")
        return
    
    # Regular message handling needs user
    if not user:
        return
    
    init_user(user.id, user.first_name, user.last_name, user.username)
    
    if text == "🏠 Start":
        welcome_message = f"""
👋 Welcome {user.first_name}!

📝 Your Information:
First Name: {user.first_name or 'N/A'}
Last Name: {user.last_name or 'N/A'}
Username: @{user.username or 'N/A'}
Telegram ID: {user.id}

Use the buttons below to navigate the bot.
"""
        await update.message.reply_text(
            welcome_message,
            reply_markup=get_main_keyboard()
        )
    
    elif text == "📋 Task":
        await show_tasks(update, context)
    
    elif text == "🎁 Daily Bonus":
        if can_claim_bonus(user.id):
            bonus = claim_bonus(user.id)
            new_balance = get_user_balance(user.id)
            await update.message.reply_text(
                f"🎉 Congratulations!\n\nYou claimed {bonus} BDT as daily bonus!\n💰 New Balance: {new_balance} BDT\n\n⏰ Come back in 24 hours to claim again!",
                reply_markup=get_main_keyboard()
            )
        else:
            await update.message.reply_text(
                "⏰ Already Claimed!\n\nYou've already claimed your daily bonus.\n\nPlease wait 24 hours before claiming again.",
                reply_markup=get_main_keyboard()
            )
    
    elif text == "💰 Balance":
        balance = get_user_balance(user.id)
        await update.message.reply_text(
            f"💰 Your Balance\n\nAvailable Balance: {balance} BDT",
            reply_markup=get_balance_keyboard()
        )
    
    elif text == "💸 Withdraw":
        channel_id = get_first_withdrawal_channel()
        if not channel_id:
            await update.message.reply_text(
                "💸 Withdrawal\n\n❌ Withdrawal is currently unavailable. Please contact admin.",
                reply_markup=get_balance_keyboard()
            )
            return
        
        balance = get_user_balance(user.id)
        context.user_data['withdraw_state'] = 'waiting_payment_method'
        await update.message.reply_text(
            f"💸 Withdrawal\n\nYour balance: {balance} BDT\n\nSelect payment method:",
            reply_markup=get_payment_method_keyboard()
        )
    
    elif text == "📜 Withdrawal History":
        history = get_user_withdrawal_history(user.id)
        if not history:
            await update.message.reply_text(
                "📜 Withdrawal History\n\nNo withdrawal requests found.",
                reply_markup=get_balance_keyboard()
            )
        else:
            message = "📜 Withdrawal History\n\n"
            for req_id, amount, method, number, status, created_at in history:
                status_emoji = "⏳" if status == "pending" else "✅" if status == "approved" else "❌"
                message += f"{status_emoji} #{req_id} | {amount} BDT | {method}\n📅 {created_at.strftime('%Y-%m-%d %H:%M')}\n\n"
            await update.message.reply_text(message, reply_markup=get_balance_keyboard())
    
    elif text == "🔗 Referral":
        await show_referral(update, context)
    
    elif text in ["🔙 Back", "🔙 Back to Menu"] and not (user.id == ADMIN_ID and (context.user_data.get('in_task_list') or context.user_data.get('viewing_task_details') or context.user_data.get('viewing_withdrawal_channels') or context.user_data.get('viewing_state'))):
        context.user_data['current_task_id'] = None
        await update.message.reply_text(
            "🔙 Returning to main menu...",
            reply_markup=get_main_keyboard()
        )
    
    elif text == "📞 Helpline":
        await update.message.reply_text(
            "📞 Helpline\n\nNeed help? Contact us on Telegram:\n\n📱 Telegram: @sshoaibbusiness1\n\nWe're here to help you!",
            reply_markup=get_main_keyboard()
        )
    
    # Admin buttons
    elif text == "📊 State" and user.id == ADMIN_ID:
        stats = get_bot_stats()
        message = f"""📊 Bot Statistics

👥 Total Users: {stats['total_users']}
💰 Total Balance: {stats['total_balance']} BDT
📋 Active Tasks: {stats['active_tasks']}
✅ Completed Tasks: {stats['completed_tasks']}
🔗 Total Referrals: {stats['total_referrals']}"""
        context.user_data['viewing_state'] = True
        await update.message.reply_text(message, reply_markup=get_state_keyboard())
    
    elif text == "➕ Add Balance" and user.id == ADMIN_ID and context.user_data.get('viewing_state'):
        context.user_data['balance_operation'] = 'add'
        context.user_data['viewing_state'] = False
        await update.message.reply_text(
            "➕ Add Balance\n\nEnter user's Telegram ID:",
            reply_markup=get_admin_task_input_keyboard()
        )
    
    elif text == "➖ Reduce Balance" and user.id == ADMIN_ID and context.user_data.get('viewing_state'):
        context.user_data['balance_operation'] = 'reduce'
        context.user_data['viewing_state'] = False
        await update.message.reply_text(
            "➖ Reduce Balance\n\nEnter user's Telegram ID:",
            reply_markup=get_admin_task_input_keyboard()
        )
    
    elif text == "🔙 Back" and user.id == ADMIN_ID and context.user_data.get('viewing_state'):
        context.user_data['viewing_state'] = False
        await update.message.reply_text(
            "🔐 Admin Panel\n\nWelcome to the admin panel. Use the buttons below:",
            reply_markup=get_admin_keyboard()
        )
    
    elif text == "➕ Add Task" and user.id == ADMIN_ID:
        context.user_data['admin_state'] = 'waiting_task_title'
        await update.message.reply_text(
            "📝 Add New Task\n\nStep 1/4: Enter Task Title:",
            reply_markup=get_admin_task_input_keyboard()
        )
    
    elif text == "📋 Task List" and user.id == ADMIN_ID:
        await show_admin_task_list(update, context, page=0)
    
    elif text == "🗑 Remove Task" and user.id == ADMIN_ID:
        context.user_data['admin_state'] = 'waiting_remove_id'
        await update.message.reply_text(
            "🗑 Remove Task\n\nEnter the 8-digit unique ID of the task to remove:",
            reply_markup=get_admin_task_input_keyboard()
        )
    
    elif text == "🔙 Exit Admin" and user.id == ADMIN_ID:
        context.user_data['admin_state'] = None
        await update.message.reply_text(
            "👋 Exiting admin panel...",
            reply_markup=get_main_keyboard()
        )
    
    elif text == "❌ Cancel" and user.id == ADMIN_ID and not context.user_data.get('withdraw_state'):
        context.user_data['admin_state'] = None
        context.user_data['new_task_title'] = None
        context.user_data['new_task_instructions'] = None
        context.user_data['new_task_link'] = None
        await update.message.reply_text(
            "❌ Operation cancelled.",
            reply_markup=get_admin_keyboard()
        )
    
    elif text in ["📱 Bkash", "💳 Nagad", "🚀 Rocket"] and context.user_data.get('withdraw_state') == 'waiting_payment_method':
        payment_methods = {
            "📱 Bkash": "Bkash",
            "💳 Nagad": "Nagad",
            "🚀 Rocket": "Rocket"
        }
        context.user_data['withdraw_method'] = payment_methods.get(text)
        context.user_data['withdraw_state'] = 'waiting_withdraw_amount'
        await update.message.reply_text(
            f"💸 Withdrawal\n\n💳 Payment Method: {payment_methods.get(text)}\n\nEnter amount to withdraw:",
            reply_markup=get_admin_task_input_keyboard()
        )
    
    elif text == "🔙 Back" and context.user_data.get('withdraw_state') == 'waiting_payment_method':
        context.user_data['withdraw_state'] = None
        context.user_data['withdraw_method'] = None
        await update.message.reply_text(
            "🔙 Returning to Balance menu...",
            reply_markup=get_balance_keyboard()
        )
    
    elif text == "❌ Cancel" and context.user_data.get('withdraw_state'):
        context.user_data['withdraw_state'] = None
        context.user_data['withdraw_amount'] = None
        context.user_data['withdraw_method'] = None
        await update.message.reply_text(
            "❌ Withdrawal cancelled.",
            reply_markup=get_balance_keyboard()
        )
    
    elif text == "✅ Validate" and user.id == ADMIN_ID:
        context.user_data['admin_state'] = 'waiting_unique_id_for_details'
        await update.message.reply_text(
            "📌 Enter the 8-digit unique ID to view task details:",
            reply_markup=get_validate_input_keyboard()
        )
    
    elif text == "🔙 Back" and user.id == ADMIN_ID and context.user_data.get('in_task_list'):
        context.user_data['in_task_list'] = False
        await update.message.reply_text(
            "🔐 Admin Panel\n\nWelcome to the admin panel. Use the buttons below:",
            reply_markup=get_admin_keyboard()
        )
    
    elif text == "🔙 Back" and user.id == ADMIN_ID and context.user_data.get('viewing_task_details'):
        context.user_data['viewing_task_details'] = False
        await show_admin_task_list(update, context, page=0)
    
    elif text == "💳 Withdrawal Request" and user.id == ADMIN_ID:
        channels = get_all_withdrawal_channels()
        if not channels:
            message = "💳 Withdrawal Request Channels\n\n❌ No channels configured yet."
        else:
            message = "💳 Withdrawal Request Channels\n\n"
            for db_id, channel_name, channel_info in channels:
                try:
                    channel_data = json.loads(channel_info)
                    channel_id = channel_data.get("id", "N/A")
                except:
                    channel_id = "N/A"
                message += f"🔹 ID: {db_id}\n📌 Username: {channel_name}\n🆔 Channel ID: {channel_id}\n\n"
        
        context.user_data['viewing_withdrawal_channels'] = True
        await update.message.reply_text(
            message,
            reply_markup=get_withdrawal_channels_keyboard()
        )
    
    elif text == "➕ Add Channel" and user.id == ADMIN_ID and context.user_data.get('viewing_withdrawal_channels'):
        context.user_data['admin_state'] = 'waiting_channel_username'
        context.user_data['viewing_withdrawal_channels'] = False
        await update.message.reply_text(
            "➕ Add Withdrawal Channel\n\nEnter channel/group username (e.g., @channelname):\n\n⚠️ Important: Bot must be admin in this channel!",
            reply_markup=get_withdrawal_add_channel_keyboard()
        )
    
    elif text == "🔙 Back" and user.id == ADMIN_ID and context.user_data.get('viewing_withdrawal_channels'):
        context.user_data['viewing_withdrawal_channels'] = False
        await update.message.reply_text(
            "🔐 Admin Panel\n\nWelcome to the admin panel. Use the buttons below:",
            reply_markup=get_admin_keyboard()
        )
    
    # Handle admin input states
    elif user.id == ADMIN_ID and context.user_data.get('admin_state'):
        admin_state = context.user_data.get('admin_state')
        
        if admin_state == 'waiting_channel_username':
            channel_username = text.strip()
            if not channel_username.startswith('@'):
                channel_username = '@' + channel_username
            
            try:
                chat = await context.bot.get_chat(channel_username)
                channel_id = chat.id
                success = add_withdrawal_channel(channel_username, channel_id)
                context.user_data['admin_state'] = None
                
                if success:
                    await update.message.reply_text(
                        f"✅ Channel added successfully!\n\n📌 Username: {channel_username}\n🆔 Channel ID: {channel_id}",
                        reply_markup=get_admin_keyboard()
                    )
                else:
                    await update.message.reply_text(
                        "❌ Error adding channel. Channel might already exist.",
                        reply_markup=get_admin_keyboard()
                    )
            except Exception as e:
                context.user_data['admin_state'] = None
                await update.message.reply_text(
                    f"❌ Error: Could not find channel '{channel_username}'\n\nMake sure:\n1. The username is correct\n2. Bot is a member/admin of the channel",
                    reply_markup=get_admin_keyboard()
                )
        
        elif admin_state == 'waiting_unique_id_for_details':
            unique_id = text.strip()
            conn = get_db_connection()
            cur = conn.cursor()
            cur.execute("SELECT id, title, instructions, link, reward, is_active FROM tasks WHERE unique_id = %s", (unique_id,))
            task = cur.fetchone()
            cur.close()
            conn.close()
            
            if task:
                task_id, title, instructions, link, reward, is_active = task
                status = "✅ Active" if is_active else "❌ Inactive"
                message = f"""📌 Task Details

━━━━━━━━━━━━━━━━━━━━
🆔 ID: `{unique_id}`
📝 Title: {title}
💰 Reward: {reward} BDT
📊 Status: {status}

📋 Instructions:
{instructions}

🔗 Link: {link}
━━━━━━━━━━━━━━━━━━━━"""
                
                context.user_data['viewing_task_details'] = True
                
                await update.message.reply_text(
                    message,
                    reply_markup=get_back_button_keyboard(),
                    parse_mode='Markdown'
                )
            else:
                await update.message.reply_text(
                    f"❌ Task not found with ID: {unique_id}\n\nEnter a valid 8-digit ID:",
                    reply_markup=get_validate_input_keyboard()
                )
        
        elif admin_state == 'waiting_task_title':
            context.user_data['new_task_title'] = text
            context.user_data['admin_state'] = 'waiting_task_instructions'
            await update.message.reply_text(
                "Step 2/4: Enter Task Instructions (in Bengali):",
                reply_markup=get_admin_task_input_keyboard()
            )
        
        elif admin_state == 'waiting_task_instructions':
            context.user_data['new_task_instructions'] = text
            context.user_data['admin_state'] = 'waiting_task_link'
            await update.message.reply_text(
                "Step 3/4: Enter Task Link:",
                reply_markup=get_admin_task_input_keyboard()
            )
        
        elif admin_state == 'waiting_task_link':
            context.user_data['new_task_link'] = text
            context.user_data['admin_state'] = 'waiting_task_reward'
            await update.message.reply_text(
                "Step 4/4: Enter Task Reward (BDT):",
                reply_markup=get_admin_task_input_keyboard()
            )
        
        elif admin_state == 'waiting_task_reward':
            try:
                reward = float(text)
                title = context.user_data.get('new_task_title')
                instructions = context.user_data.get('new_task_instructions')
                link = context.user_data.get('new_task_link')
                
                unique_id = add_task_to_db(title, instructions, link, reward)
                
                context.user_data['admin_state'] = None
                context.user_data['new_task_title'] = None
                context.user_data['new_task_instructions'] = None
                context.user_data['new_task_link'] = None
                
                await update.message.reply_text(
                    f"✅ Task Added Successfully!\n\n📌 Title: {title}\n🆔 Unique ID: {unique_id}\n💰 Reward: {reward} BDT",
                    reply_markup=get_admin_keyboard()
                )
            except ValueError:
                await update.message.reply_text(
                    "❌ Invalid reward amount. Please enter a number:",
                    reply_markup=get_admin_task_input_keyboard()
                )
        
        elif admin_state == 'waiting_remove_id':
            unique_id = text.strip()
            task_title = remove_task_by_unique_id(unique_id)
            context.user_data['admin_state'] = None
            
            if task_title:
                await update.message.reply_text(
                    f"✅ Task Removed!\n\n📌 Title: {task_title}\n🆔 ID: {unique_id}",
                    reply_markup=get_admin_keyboard()
                )
            else:
                await update.message.reply_text(
                    f"❌ Task not found with ID: {unique_id}",
                    reply_markup=get_admin_task_input_keyboard()
                )
    
    elif context.user_data.get('balance_operation'):
        balance_op = context.user_data.get('balance_operation')
        balance_op_step = context.user_data.get('balance_op_step')
        
        if not balance_op_step:
            # First step: get user ID
            try:
                target_user_id = int(text.strip())
                context.user_data['balance_op_user_id'] = target_user_id
                context.user_data['balance_op_step'] = 'waiting_amount'
                
                operation_name = "Add Balance" if balance_op == 'add' else "Reduce Balance"
                await update.message.reply_text(
                    f"{operation_name}\n\nEnter amount (BDT):",
                    reply_markup=get_admin_task_input_keyboard()
                )
            except ValueError:
                await update.message.reply_text(
                    "❌ Invalid Telegram ID. Please enter a valid number:",
                    reply_markup=get_admin_task_input_keyboard()
                )
        
        elif balance_op_step == 'waiting_amount':
            # Second step: get amount and process
            try:
                amount = float(text.strip())
                target_user_id = context.user_data.get('balance_op_user_id')
                
                if amount <= 0:
                    await update.message.reply_text(
                        "❌ Amount must be greater than 0. Please enter a valid amount:",
                        reply_markup=get_admin_task_input_keyboard()
                    )
                    return
                
                if balance_op == 'add':
                    update_balance(target_user_id, amount)
                    operation_symbol = "➕"
                    operation_text = "added to"
                else:
                    update_balance(target_user_id, -amount)
                    operation_symbol = "➖"
                    operation_text = "reduced from"
                
                # Reset balance operation state
                context.user_data['balance_operation'] = None
                context.user_data['balance_op_step'] = None
                context.user_data['balance_op_user_id'] = None
                
                await update.message.reply_text(
                    f"{operation_symbol} Balance Successfully {operation_text.capitalize()}!\n\n🆔 User ID: {target_user_id}\n💰 Amount: {amount} BDT",
                    reply_markup=get_admin_keyboard()
                )
            except ValueError:
                await update.message.reply_text(
                    "❌ Invalid amount. Please enter a valid number:",
                    reply_markup=get_admin_task_input_keyboard()
                )
    
    elif context.user_data.get('withdraw_state'):
        withdraw_state = context.user_data.get('withdraw_state')
        
        if withdraw_state == 'waiting_withdraw_amount':
            try:
                amount = float(text)
                balance = get_user_balance(user.id)
                min_withdraw = 10.0
                
                if amount < min_withdraw:
                    await update.message.reply_text(
                        f"❌ Minimum withdrawal is {min_withdraw} BDT. Enter a valid amount:",
                        reply_markup=get_admin_task_input_keyboard()
                    )
                elif amount > balance:
                    await update.message.reply_text(
                        f"❌ Insufficient balance! Your balance: {balance} BDT. Enter a valid amount:",
                        reply_markup=get_admin_task_input_keyboard()
                    )
                else:
                    context.user_data['withdraw_amount'] = amount
                    context.user_data['withdraw_state'] = 'waiting_payment_number'
                    method = context.user_data.get('withdraw_method', 'Bkash')
                    await update.message.reply_text(
                        f"📱 Enter your {method} number:",
                        reply_markup=get_admin_task_input_keyboard()
                    )
            except ValueError:
                await update.message.reply_text(
                    "❌ Invalid amount. Please enter a number:",
                    reply_markup=get_admin_task_input_keyboard()
                )
        
        elif withdraw_state == 'waiting_payment_number':
            payment_number = text.strip()
            amount = context.user_data.get('withdraw_amount')
            method = context.user_data.get('withdraw_method')
            
            request_id = create_withdrawal_request(user.id, amount, method, payment_number)
            
            channel_id = get_first_withdrawal_channel()
            if channel_id:
                try:
                    keyboard = InlineKeyboardMarkup([
                        [InlineKeyboardButton("✅ Approve", callback_data=f"approve_withdrawal_{request_id}")]
                    ])
                    await context.bot.send_message(
                        chat_id=channel_id,
                        text=f"💸 New Withdrawal Request\n\n👤 User: {user.first_name}\n🆔 User ID:\n`{user.id}`\n\n💰 Amount:\n`{amount} BDT`\n\n💳 Method: {method}\n\n📱 Payment Number:\n`{payment_number}`\n\n🔑 Request ID: {request_id}",
                        parse_mode='Markdown',
                        reply_markup=keyboard
                    )
                except:
                    pass
            
            context.user_data['withdraw_state'] = None
            context.user_data['withdraw_amount'] = None
            context.user_data['withdraw_method'] = None
            
            await update.message.reply_text(
                f"✅ Withdrawal Request Submitted!\n\n💰 Amount: {amount} BDT\n💳 Method: {method}\n🔑 Request ID: {request_id}\n\n⏳ Your request will be processed soon.",
                reply_markup=get_balance_keyboard()
            )
    
    else:
        await update.message.reply_text(
            "Please use the buttons below to navigate.",
            reply_markup=get_main_keyboard()
        )

async def panel_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    if user.id != ADMIN_ID:
        await update.message.reply_text("❌ You are not authorized to access this panel.")
        return
    
    await update.message.reply_text(
        "🔐 Admin Panel\n\nWelcome to the admin panel. Use the buttons below:",
        reply_markup=get_admin_keyboard()
    )

async def show_admin_task_list(update: Update, context: ContextTypes.DEFAULT_TYPE, page=0):
    tasks, total = get_all_tasks_paginated(page, 10)
    
    if not tasks:
        await update.message.reply_text(
            "📋 No tasks found.",
            reply_markup=get_admin_keyboard()
        )
        return
    
    message = f"📋 Task List\n\n"
    
    for unique_id, title, is_active in tasks:
        status = "✅" if is_active else "❌"
        message += f"{status} `{unique_id}` - {title}\n"
    
    message += f"\n📊 Total: {total} tasks"
    
    context.user_data['in_task_list'] = True
    
    await update.message.reply_text(
        message,
        reply_markup=get_task_list_keyboard(),
        parse_mode='Markdown'
    )

async def handle_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    user = query.from_user
    
    # Admin authorization check
    if user.id != ADMIN_ID:
        await query.answer("❌ You are not authorized!", show_alert=True)
        return
    
    # Handle withdrawal approval
    if query.data.startswith("approve_withdrawal_"):
        request_id = int(query.data.split("_")[2])
        result = approve_withdrawal_request(request_id)
        
        if result:
            user_id, amount = result
            
            # Send instruction message to channel
            instruction_message = f"""✅ রিকোয়েস্ট ID {request_id} অনুমোদিত!

📝 এই মেসেজে রিপ্লাই করে নোটিফিকেশন টেক্সট লিখুন:

💡 যেকোনো টেক্সট পাঠান:
• টেক্সট: "Bkash e patano hoise, 2 hours e receive hobe"
• শুধু নম্বর: "123456"
• যেকোনো কিছু লিখুন!"""
            
            try:
                sent_message = await context.bot.send_message(
                    chat_id=query.message.chat_id,
                    text=instruction_message
                )
                
                # Store approval data with both original request message ID and instruction message ID
                approval_key = f"req_{request_id}"
                pending_approvals[approval_key] = {
                    'request_id': request_id,
                    'user_id': user_id,
                    'amount': amount,
                    'channel_id': query.message.chat_id,
                    'original_message_id': query.message.message_id,  # Original request message with Approve button
                    'original_message_text': query.message.text,  # Original message content to preserve
                    'message_id': sent_message.message_id  # Instruction message that will be replied to
                }
                
                print(f"DEBUG CALLBACK: Stored approval - Key: {approval_key}, Message ID: {sent_message.message_id}, User ID: {user_id}, Amount: {amount}")
                print(f"DEBUG CALLBACK: Current pending_approvals: {pending_approvals}")
                
                await query.answer("✅ অনুমোদিত! চ্যানেলে দেখুন।", show_alert=True)
            except Exception as e:
                print(f"DEBUG CALLBACK ERROR: {str(e)}")
                await query.answer(f"❌ Error: {str(e)}", show_alert=True)
        else:
            await query.answer("❌ Error approving withdrawal", show_alert=True)

def main():
    BOT_TOKEN = os.getenv('BOT_TOKEN')
    
    if not BOT_TOKEN:
        print("Error: BOT_TOKEN environment variable not set!")
        print("Please set your Telegram Bot Token using the Secrets tab.")
        return
    
    ensure_withdrawal_channels_table()
    ensure_withdrawal_requests_table()
    
    application = Application.builder().token(BOT_TOKEN).build()
    
    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("panel", panel_command))
    application.add_handler(CallbackQueryHandler(handle_callback))
    application.add_handler(MessageHandler(filters.PHOTO, handle_photo))
    # Handle both regular text messages AND channel posts
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))
    application.add_handler(MessageHandler(filters.UpdateType.CHANNEL_POST & filters.TEXT, handle_message))
    
    print("Bot is running...")
    application.run_polling()

if __name__ == '__main__':
    main()

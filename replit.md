# Telegram Bot Project

## Overview
This is a Telegram bot built with Python using the python-telegram-bot library. The bot features reply keyboard buttons for easy navigation and user interaction with task completion, balance management, and withdrawal system.

## Features
- **Start Button**: Displays welcome message with user's first name, last name, username, and Telegram ID
- **Task Button**: Shows available tasks with title, instructions, link button, and reward. Users send screenshots to complete tasks and earn rewards
- **Daily Bonus Button**: Users can claim random bonus (0.1-0.5 BDT) once every 24 hours
- **Balance Button**: Shows available balance with withdrawal system supporting Bkash, Nagad, and Rocket payment methods
- **Referral Button**: Shows user's referral link and tracks referrals. Each person who joins via the link rewards the referrer with 1 BDT
- **Helpline Button**: Contact via Telegram @sshoaibbusiness1
- **Admin Panel**: Task management (add/remove tasks), withdrawal channel management, and bot statistics

## Project Structure
- `bot.py`: Main bot application with all handlers and logic (~1435 lines)
- Database: PostgreSQL with tables for users, tasks, completions, and withdrawal management

## Database Schema
- **users**: Stores user information, balance, and last bonus claim timestamp
- **tasks**: Stores task details (title, instructions, link, reward, is_active)
- **user_task_completions**: Tracks which tasks users have completed
- **withdrawal_channels**: Stores withdrawal channel info (username and channel ID in JSON format)
- **withdrawal_requests**: Tracks withdrawal requests with status (pending/approved/rejected)
- **referral_earnings**: Tracks referral bonuses and earnings

## Withdrawal Feature - FULLY WORKING (Dec 14, 2025)
Complete withdrawal approval workflow:
1. User requests withdrawal (amount, payment method, account number)
2. Bot sends request to admin channel with "✅ Approve" button
3. Admin clicks Approve button
4. Bot sends instruction message: "Reply to this message with notification text"
5. Admin replies to instruction message in channel
6. Bot DETECTS the reply (uses effective_message for channel posts)
7. Bot sends user DM notification with approval + admin's text
8. Bot edits original request message to append "✅ **APPROVED**" (preserves all original text)
9. Bot replies in channel "নোটিফিকেশন পাঠানো হয়েছে"

## Admin Panel Features
- **State**: View bot statistics + manage user balances (add/reduce balance for any user by Telegram ID)
- **Task List**: Paginated task viewing with options to add/remove/validate tasks within the list view
- **Withdrawal Request**: Manage withdrawal channels (add/remove channels for payment processing)
- **Navigation**: Dedicated back buttons that properly return to admin panel instead of user menu

## Bug Fixes Applied (Dec 14, 2025 - LATEST)
### Withdrawal Approval Reply Detection (FINAL FIX)
- **Issue**: Admin replies in channel were not being detected - bot was only listening to `update.message` which is `None` for channel posts
- **Solution**: 
  1. Use `update.effective_message` instead of `update.message` to handle both regular messages AND channel posts
  2. Register separate handler: `MessageHandler(filters.UpdateType.CHANNEL_POST & filters.TEXT, handle_message)`
  3. Store BOTH original request message ID (with button) and instruction message ID (for reply detection)
  4. When reply detected, edit original message to append "✅ **APPROVED**" (preserves all original info)
  
- **Code Changes**:
  - Line 698-701: Use `msg = update.effective_message` instead of `update.message`
  - Line 1399: Store `original_message_text` to preserve original content
  - Line 748-750: Append only "✅ **APPROVED**" to original message text instead of replacing it

### Previous Fixes (Earlier Dec 14):
1. Database Schema Mismatch: Fixed withdrawal channel queries (channel_name, channel_info columns)
2. Back Button Navigation: Fixed priority issues in admin panels
3. UI Organization: Moved Add/Remove Task buttons into task list view
4. Payment Method Selection: Implemented button-based selection (Bkash, Nagad, Rocket)
5. Channel Post Handling: Added handler for channel posts in message processing

## Setup
1. Get your Telegram Bot Token from [@BotFather](https://t.me/botfather)
2. Add the token to the Secrets tab as `BOT_TOKEN`
3. Set up PostgreSQL database (Replit provided or external)
4. Configure withdrawal channels via admin panel
5. Run the bot with `python bot.py`

## Recent Changes
- 2025-12-14 (FINAL): Withdrawal approval process fully working - detects channel post replies, updates original message with APPROVED status (preserves all info), notifies user
- 2025-12-14: Fixed channel post detection using `update.effective_message` and separate CHANNEL_POST handler
- 2025-12-14: Original request message now appends "✅ **APPROVED**" instead of replacing content
- 2025-12-14: Admin approval flow: Click button → Instruction message → Admin reply → Auto-detect → User notified → Message updated
- Earlier: Database, navigation, payment method, balance management fixes

## Dependencies
- python-telegram-bot[ext]: Telegram Bot API wrapper
- psycopg2-binary: PostgreSQL database adapter
- json: Built-in for channel info JSON handling

## Notes
- LSP warnings (202 diagnostics) are from Telegram library type annotations and don't affect runtime
- Bot runs continuously and handles all user interactions through button-based navigation
- All user balances and transactions are persistent in PostgreSQL
- Withdrawal approval process now fully functional with channel post detection and message editing

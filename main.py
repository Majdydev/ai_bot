#!/usr/bin/env python3
"""
Random Media Bot
A Telegram bot that sends random images from images/ folder and random videos from videos/ folder.
Includes payment system for unlimited access.
"""

import os
import random
import logging
import sqlite3
from datetime import datetime
from typing import Optional
from dotenv import load_dotenv

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup, LabeledPrice, PreCheckoutQuery
from telegram.ext import Application, CommandHandler, CallbackQueryHandler, ContextTypes, PreCheckoutQueryHandler, MessageHandler
from telegram.ext import filters
from telegram.constants import ParseMode

# Load environment variables
load_dotenv()

# Enable logging
logging.basicConfig(
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    level=logging.INFO
)
logger = logging.getLogger(__name__)

class UserManager:
    def __init__(self, db_path: str = "users.db"):
        self.db_path = db_path
        self.init_database()
    
    def init_database(self):
        """Initialize user tracking database."""
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS users (
                    user_id INTEGER PRIMARY KEY,
                    username TEXT,
                    first_name TEXT,
                    images_used INTEGER DEFAULT 0,
                    videos_used INTEGER DEFAULT 0,
                    is_premium BOOLEAN DEFAULT 0,
                    premium_until TEXT,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                    last_activity TEXT DEFAULT CURRENT_TIMESTAMP
                )
            """)
            conn.commit()
    
    def get_user(self, user_id: int, username: Optional[str] = None, first_name: Optional[str] = None):
        """Get or create user record."""
        with sqlite3.connect(self.db_path) as conn:
            # Try to get existing user
            user = conn.execute(
                "SELECT * FROM users WHERE user_id = ?", (user_id,)
            ).fetchone()
            
            if not user:
                # Create new user
                conn.execute("""
                    INSERT INTO users (user_id, username, first_name)
                    VALUES (?, ?, ?)
                """, (user_id, username, first_name))
                conn.commit()
                user = conn.execute(
                    "SELECT * FROM users WHERE user_id = ?", (user_id,)
                ).fetchone()
            
            return {
                'user_id': user[0],
                'username': user[1],
                'first_name': user[2],
                'images_used': user[3],
                'videos_used': user[4],
                'is_premium': bool(user[5]),
                'premium_until': user[6],
                'created_at': user[7],
                'last_activity': user[8]
            }
    
    def can_use_service(self, user_id: int, service_type: str):
        """Check if user can use image or video service."""
        user = self.get_user(user_id)
        
        if user['is_premium']:
            return True, user
        
        if service_type == 'image':
            return user['images_used'] < 2, user
        elif service_type == 'video':
            return user['videos_used'] < 2, user
        
        return False, user
    
    def use_service(self, user_id: int, service_type: str):
        """Record service usage."""
        with sqlite3.connect(self.db_path) as conn:
            if service_type == 'image':
                conn.execute(
                    "UPDATE users SET images_used = images_used + 1, last_activity = CURRENT_TIMESTAMP WHERE user_id = ?",
                    (user_id,)
                )
            elif service_type == 'video':
                conn.execute(
                    "UPDATE users SET videos_used = videos_used + 1, last_activity = CURRENT_TIMESTAMP WHERE user_id = ?",
                    (user_id,)
                )
            conn.commit()
    
    def make_premium(self, user_id: int):
        """Make user premium (unlimited access)."""
        with sqlite3.connect(self.db_path) as conn:
            conn.execute(
                "UPDATE users SET is_premium = 1 WHERE user_id = ?",
                (user_id,)
            )
            conn.commit()
    
    def get_user_stats(self, user_id: int):
        """Get user usage statistics."""
        user = self.get_user(user_id)
        return {
            'images_remaining': max(0, 2 - user['images_used']) if not user['is_premium'] else '∞',
            'videos_remaining': max(0, 2 - user['videos_used']) if not user['is_premium'] else '∞',
            'is_premium': user['is_premium']
        }

class RandomMediaBot:
    def __init__(self, token: str):
        self.token = token
        self.images_folder = "images"
        self.videos_folder = "videos"
        self.user_manager = UserManager()
        
        # Supported image and video extensions
        self.image_extensions = ('.jpg', '.jpeg', '.png', '.gif', '.bmp', '.webp')
        self.video_extensions = ('.mp4', '.avi', '.mkv', '.mov', '.wmv', '.flv', '.webm')
        
    def get_random_image(self):
        """Get a random image file from the images folder."""
        if not os.path.exists(self.images_folder):
            return None
            
        image_files = [
            f for f in os.listdir(self.images_folder) 
            if f.lower().endswith(self.image_extensions)
        ]
        
        if not image_files:
            return None
            
        return os.path.join(self.images_folder, random.choice(image_files))
    
    def get_random_video(self):
        """Get a random video file from the videos folder."""
        if not os.path.exists(self.videos_folder):
            logger.warning(f"Videos folder '{self.videos_folder}' does not exist")
            return None
            
        try:
            video_files = [
                f for f in os.listdir(self.videos_folder) 
                if f.lower().endswith(self.video_extensions)
            ]
            
            if not video_files:
                logger.info(f"No video files found in '{self.videos_folder}' folder")
                return None
                
            selected_video = random.choice(video_files)
            video_path = os.path.join(self.videos_folder, selected_video)
            logger.info(f"Selected video: {video_path}")
            return video_path
        except Exception as e:
            logger.error(f"Error accessing videos folder: {e}")
            return None
    
    def get_media_counts(self):
        """Get count of available media files."""
        image_count = 0
        video_count = 0
        
        if os.path.exists(self.images_folder):
            image_count = len([
                f for f in os.listdir(self.images_folder) 
                if f.lower().endswith(self.image_extensions)
            ])
        
        if os.path.exists(self.videos_folder):
            video_count = len([
                f for f in os.listdir(self.videos_folder) 
                if f.lower().endswith(self.video_extensions)
            ])
        
        return image_count, video_count

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Send a message when the command /start is issued."""
    if not update.message:
        return
        
    bot = context.bot_data.get('bot_instance')
    if not bot:
        await update.message.reply_text("❌ Bot not properly initialized!")
        return
    
    # Get user info
    user = update.effective_user
    if not user:
        await update.message.reply_text("❌ Unable to identify user!")
        return
        
    user_data = bot.user_manager.get_user(user.id, user.username, user.first_name)
    user_stats = bot.user_manager.get_user_stats(user.id)
        
    image_count, video_count = bot.get_media_counts()
    
    # Premium status message
    premium_status = "🌟 *PREMIUM USER* - Unlimited Access!" if user_stats['is_premium'] else "🆓 *FREE USER*"
    
    welcome_text = (
        f"🎉 *Welcome to Random Media Bot!* 🎉\\n\\n"
        f"🤖 I'm your personal media assistant ready to entertain you with random content!\\n\\n"
        f"� *Your Status:* {premium_status}\\n\\n"
        f"📊 *Your Usage:*\\n"
        f"🖼️ Images: {2 - user_data['images_used']}/{2} remaining ({user_stats['images_remaining']} left)\\n"
        f"🎥 Videos: {2 - user_data['videos_used']}/{2} remaining ({user_stats['videos_remaining']} left)\\n\\n"
        f"📁 *Available Media:*\\n"
        f"�️ Total Images: *{image_count}* files\\n"
        f"🎥 Total Videos: *{video_count}* files\\n\\n"
        f"🎯 *What would you like to do?*\\n"
        f"Choose from the options below! 👇"
    )
    
    # Create keyboard based on user status
    keyboard = [
        [
            InlineKeyboardButton("🖼️ Random Image", callback_data='random_image'),
            InlineKeyboardButton("🎥 Random Video", callback_data='random_video')
        ],
        [
            InlineKeyboardButton("📊 View Statistics", callback_data='stats'),
            InlineKeyboardButton("🔄 Refresh Menu", callback_data='refresh')
        ]
    ]
    
    # Add premium upgrade button for free users
    if not user_stats['is_premium']:
        keyboard.append([
            InlineKeyboardButton("⭐ Upgrade to Premium - 50 Stars", callback_data='upgrade_premium')
        ])
    
    keyboard.extend([
        [
            InlineKeyboardButton("ℹ️ Help & Info", callback_data='help'),
            InlineKeyboardButton("⚙️ Settings", callback_data='settings')
        ]
    ])
    
    reply_markup = InlineKeyboardMarkup(keyboard)
    
    await update.message.reply_text(
        welcome_text,
        parse_mode=ParseMode.MARKDOWN,
        reply_markup=reply_markup
    )

async def send_random_image(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Send a random image."""
    if not update.message:
        return
        
    bot = context.bot_data.get('bot_instance')
    if not bot:
        await update.message.reply_text("❌ Bot not properly initialized!")
        return
    
    # Check user limits
    user = update.effective_user
    if not user:
        await update.message.reply_text("❌ Unable to identify user!")
        return
    
    can_use, user_data = bot.user_manager.can_use_service(user.id, 'image')
    
    if not can_use:
        # User has reached limit
        keyboard = [
            [InlineKeyboardButton("⭐ Upgrade to Premium - 50 Stars", callback_data='upgrade_premium')],
            [InlineKeyboardButton("🔙 Back to Menu", callback_data='back_to_menu')]
        ]
        reply_markup = InlineKeyboardMarkup(keyboard)
        
        await update.message.reply_text(
            f"🚫 *Image Limit Reached!*\\n\\n"
            f"You've used all {user_data['images_used']}/2 free images.\\n\\n"
            f"💎 *Upgrade to Premium* for unlimited access to all images and videos!\\n"
            f"⭐ Only 50 Telegram Stars - One-time payment",
            parse_mode=ParseMode.MARKDOWN,
            reply_markup=reply_markup
        )
        return
    
    image_path = bot.get_random_image()
    
    if image_path and os.path.exists(image_path):
        try:
            # Send quick loading message for images
            loading_message = await update.message.reply_text(
                f"🖼️ *Preparing image...*\\n"
                f"📁 File: {os.path.basename(image_path)}\\n"
                f"⏳ Loading...",
                parse_mode=ParseMode.MARKDOWN
            )
            
            # Record usage
            bot.user_manager.use_service(user.id, 'image')
            user_stats = bot.user_manager.get_user_stats(user.id)
            
            with open(image_path, 'rb') as photo:
                filename = os.path.basename(image_path)
                await update.message.reply_photo(
                    photo=photo,
                    caption=f"🖼️ Random image: *{filename}*\\n📊 Images remaining: {user_stats['images_remaining']}",
                    parse_mode=ParseMode.MARKDOWN
                )
            
            # Delete loading message after successful upload
            try:
                await loading_message.delete()
            except:
                pass  # Ignore if message already deleted
                
            logger.info(f"Sent image: {image_path} to user {user.id}")
        except Exception as e:
            logger.error(f"Error sending image {image_path}: {e}")
            await update.message.reply_text(
                "❌ Sorry, there was an error sending the image."
            )
    else:
        await update.message.reply_text(
            "❌ No images found in the images folder!"
        )

async def send_random_video(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Send a random video."""
    if not update.message:
        return
        
    bot = context.bot_data.get('bot_instance')
    if not bot:
        await update.message.reply_text("❌ Bot not properly initialized!")
        return

    user = update.effective_user
    if not user:
        return
    
    # Check user limits
    can_use, user_data = bot.user_manager.can_use_service(user.id, 'video')
    
    if not can_use:
        # User has reached limit
        keyboard = [
            [InlineKeyboardButton("⭐ Upgrade to Premium - 50 Stars", callback_data='upgrade_premium')],
            [InlineKeyboardButton("🔙 Back to Menu", callback_data='back_to_menu')]
        ]
        reply_markup = InlineKeyboardMarkup(keyboard)
        
        await update.message.reply_text(
            f"🚫 *Video Limit Reached!*\\n\\n"
            f"You've used all {user_data['videos_used']}/2 free videos.\\n\\n"
            f"💎 *Upgrade to Premium* for unlimited access to all images and videos!\\n"
            f"⭐ Only 50 Telegram Stars - One-time payment",
            parse_mode=ParseMode.MARKDOWN,
            reply_markup=reply_markup
        )
        return
    
    video_path = bot.get_random_video()
    
    if video_path and os.path.exists(video_path):
        try:
            # Check file size (Telegram limit is 50MB)
            file_size = os.path.getsize(video_path)
            if file_size > 50 * 1024 * 1024:  # 50MB
                await update.message.reply_text(
                    f"❌ Video file is too large ({file_size / (1024*1024):.1f}MB). Telegram limit is 50MB."
                )
                return
            
            # Send loading message
            loading_message = await update.message.reply_text(
                f"📤 *Preparing video...*\\n"
                f"📁 File: {os.path.basename(video_path)}\\n"
                f"📊 Size: {file_size / (1024*1024):.1f}MB\\n"
                f"⏳ Please wait...",
                parse_mode=ParseMode.MARKDOWN
            )
            
            # Send "typing" action to show bot is processing
            if update.effective_chat:
                await context.bot.send_chat_action(
                    chat_id=update.effective_chat.id,
                    action='upload_video'
                )
            
            with open(video_path, 'rb') as video:
                filename = os.path.basename(video_path)
                await update.message.reply_video(
                    video=video,
                    caption=f"🎥 Random video: *{filename}*\\n📁 Size: {file_size / (1024*1024):.1f}MB",
                    parse_mode=ParseMode.MARKDOWN,
                    read_timeout=60,
                    write_timeout=60
                )
            
            # Delete loading message after successful upload
            try:
                await loading_message.delete()
            except:
                pass  # Ignore if message already deleted
                
            # Track usage for non-premium users
            bot.user_manager.use_service(user.id, 'video')
            logger.info(f"Sent video: {video_path} ({file_size / (1024*1024):.1f}MB)")
        except Exception as e:
            logger.error(f"Error sending video {video_path}: {e}")
            await update.message.reply_text(
                "❌ Sorry, there was an error sending the video."
            )
    else:
        await update.message.reply_text(
            "❌ No videos found in the videos folder!"
        )

async def show_stats(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Show media statistics."""
    if not update.message:
        return
        
    bot = context.bot_data.get('bot_instance')
    if not bot:
        await update.message.reply_text("❌ Bot not properly initialized!")
        return
        
    image_count, video_count = bot.get_media_counts()
    
    stats_text = (
        f"📊 *Media Statistics*\\n\\n"
        f"🖼️ Images: {image_count}\\n"
        f"🎥 Videos: {video_count}\\n"
        f"📁 Total files: {image_count + video_count}"
    )
    
    await update.message.reply_text(
        stats_text,
        parse_mode=ParseMode.MARKDOWN
    )

async def button_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle button callbacks."""
    query = update.callback_query
    if not query:
        return
        
    await query.answer()
    
    if query.data == 'random_image':
        await send_random_image_callback(query, context)
    elif query.data == 'random_video':
        await send_random_video_callback(query, context)
    elif query.data == 'stats':
        await show_stats_callback(query, context)
    elif query.data == 'refresh':
        await refresh_menu_callback(query, context)
    elif query.data == 'help':
        await show_help_callback(query, context)
    elif query.data == 'settings':
        await show_settings_callback(query, context)
    elif query.data == 'upgrade_premium':
        await upgrade_premium_callback(query, context)
    elif query.data == 'back_to_menu':
        await back_to_menu_callback(query, context)

async def send_random_image_callback(query, context):
    """Send random image via callback."""
    if not query or not query.message:
        return
        
    bot = context.bot_data.get('bot_instance')
    if not bot:
        await query.message.reply_text("❌ Bot not properly initialized!")
        return
    
    # Check user limits
    user = query.from_user
    if not user:
        await query.message.reply_text("❌ Unable to identify user!")
        return
    
    can_use, user_data = bot.user_manager.can_use_service(user.id, 'image')
    
    if not can_use:
        # User has reached limit
        keyboard = [
            [InlineKeyboardButton("⭐ Upgrade to Premium - $2.99", callback_data='upgrade_premium')],
            [InlineKeyboardButton("🔙 Back to Menu", callback_data='back_to_menu')]
        ]
        reply_markup = InlineKeyboardMarkup(keyboard)
        
        await query.message.reply_text(
            f"🚫 *Image Limit Reached!*\\n\\n"
            f"You've used all {user_data['images_used']}/2 free images.\\n\\n"
            f"💎 *Upgrade to Premium* for unlimited access to all images and videos!\\n"
            f"💰 Only $2.99 - One-time payment",
            parse_mode=ParseMode.MARKDOWN,
            reply_markup=reply_markup
        )
        return
    
    image_path = bot.get_random_image()
    
    if image_path and os.path.exists(image_path):
        try:
            # Record usage
            bot.user_manager.use_service(user.id, 'image')
            user_stats = bot.user_manager.get_user_stats(user.id)
            
            with open(image_path, 'rb') as photo:
                filename = os.path.basename(image_path)
                
                # Create keyboard with back button
                keyboard = [
                    [
                        InlineKeyboardButton("🖼️ Another Image", callback_data='random_image'),
                        InlineKeyboardButton("🎥 Random Video", callback_data='random_video')
                    ],
                    [InlineKeyboardButton("🔙 Back to Menu", callback_data='back_to_menu')]
                ]
                reply_markup = InlineKeyboardMarkup(keyboard)
                
                await query.message.reply_photo(
                    photo=photo,
                    caption=f"🖼️ Random image: *{filename}*\\n📊 Images remaining: {user_stats['images_remaining']}",
                    parse_mode=ParseMode.MARKDOWN,
                    reply_markup=reply_markup
                )
            logger.info(f"Sent image via callback: {image_path} to user {user.id}")
        except Exception as e:
            logger.error(f"Error sending image via callback {image_path}: {e}")
            keyboard = [[InlineKeyboardButton("🔙 Back to Menu", callback_data='back_to_menu')]]
            reply_markup = InlineKeyboardMarkup(keyboard)
            await query.message.reply_text(
                "❌ Sorry, there was an error sending the image.",
                reply_markup=reply_markup
            )
    else:
        keyboard = [[InlineKeyboardButton("🔙 Back to Menu", callback_data='back_to_menu')]]
        reply_markup = InlineKeyboardMarkup(keyboard)
        await query.message.reply_text(
            "❌ No images found in the images folder!",
            reply_markup=reply_markup
        )

async def send_random_video_callback(query, context):
    """Send random video via callback."""
    if not query or not query.message:
        return
        
    bot = context.bot_data.get('bot_instance')
    if not bot:
        await query.message.reply_text("❌ Bot not properly initialized!")
        return

    user = query.from_user
    if not user:
        return
    
    # Check user limits
    can_use, user_data = bot.user_manager.can_use_service(user.id, 'video')
    
    if not can_use:
        # User has reached limit
        keyboard = [
            [InlineKeyboardButton("⭐ Upgrade to Premium - 50 Stars", callback_data='upgrade_premium')],
            [InlineKeyboardButton("🔙 Back to Menu", callback_data='back_to_menu')]
        ]
        reply_markup = InlineKeyboardMarkup(keyboard)
        
        await query.message.reply_text(
            f"🚫 *Video Limit Reached!*\\n\\n"
            f"You've used all {user_data['videos_used']}/2 free videos.\\n\\n"
            f"💎 *Upgrade to Premium* for unlimited access to all images and videos!\\n"
            f"⭐ Only 50 Telegram Stars - One-time payment",
            parse_mode=ParseMode.MARKDOWN,
            reply_markup=reply_markup
        )
        return
    
    video_path = bot.get_random_video()
    
    if video_path and os.path.exists(video_path):
        try:
            # Check file size (Telegram limit is 50MB)
            file_size = os.path.getsize(video_path)
            if file_size > 50 * 1024 * 1024:  # 50MB
                keyboard = [[InlineKeyboardButton("🔙 Back to Menu", callback_data='back_to_menu')]]
                reply_markup = InlineKeyboardMarkup(keyboard)
                await query.message.reply_text(
                    f"❌ Video file is too large ({file_size / (1024*1024):.1f}MB). Telegram limit is 50MB.",
                    reply_markup=reply_markup
                )
                return
            
            # Send loading message
            loading_message = await query.message.reply_text(
                f"📤 *Preparing video...*\\n"
                f"📁 File: {os.path.basename(video_path)}\\n"
                f"📊 Size: {file_size / (1024*1024):.1f}MB\\n"
                f"⏳ Please wait...",
                parse_mode=ParseMode.MARKDOWN
            )
            
            # Send "typing" action to show bot is processing
            await context.bot.send_chat_action(
                chat_id=query.message.chat_id,
                action='upload_video'
            )
            
            with open(video_path, 'rb') as video:
                filename = os.path.basename(video_path)
                
                # Create keyboard with back button
                keyboard = [
                    [
                        InlineKeyboardButton("🎥 Another Video", callback_data='random_video'),
                        InlineKeyboardButton("🖼️ Random Image", callback_data='random_image')
                    ],
                    [InlineKeyboardButton("🔙 Back to Menu", callback_data='back_to_menu')]
                ]
                reply_markup = InlineKeyboardMarkup(keyboard)
                
                await query.message.reply_video(
                    video=video,
                    caption=f"🎥 Random video: *{filename}*\\n📁 Size: {file_size / (1024*1024):.1f}MB",
                    parse_mode=ParseMode.MARKDOWN,
                    reply_markup=reply_markup,
                    read_timeout=60,
                    write_timeout=60
                )
            
            # Delete loading message after successful upload
            try:
                await loading_message.delete()
            except:
                pass  # Ignore if message already deleted
                
            # Track usage for non-premium users
            bot.user_manager.use_service(user.id, 'video')
            logger.info(f"Sent video via callback: {video_path} ({file_size / (1024*1024):.1f}MB)")
        except Exception as e:
            logger.error(f"Error sending video via callback {video_path}: {e}")
            keyboard = [[InlineKeyboardButton("🔙 Back to Menu", callback_data='back_to_menu')]]
            reply_markup = InlineKeyboardMarkup(keyboard)
            await query.message.reply_text(
                "❌ Sorry, there was an error sending the video.",
                reply_markup=reply_markup
            )
    else:
        keyboard = [[InlineKeyboardButton("🔙 Back to Menu", callback_data='back_to_menu')]]
        reply_markup = InlineKeyboardMarkup(keyboard)
        await query.message.reply_text(
            "❌ No videos found in the videos folder!",
            reply_markup=reply_markup
        )

async def show_stats_callback(query, context):
    """Show stats via callback."""
    if not query or not query.message:
        return
        
    bot = context.bot_data.get('bot_instance')
    if not bot:
        await query.message.reply_text("❌ Bot not properly initialized!")
        return
        
    image_count, video_count = bot.get_media_counts()
    
    stats_text = (
        f"📊 *Media Statistics*\\n\\n"
        f"🖼️ Images: *{image_count}* files\\n"
        f"🎥 Videos: *{video_count}* files\\n"
        f"📁 Total: *{image_count + video_count}* files\\n\\n"
        f"💾 All media is stored locally and ready to serve!"
    )
    
    keyboard = [
        [InlineKeyboardButton("🔙 Back to Menu", callback_data='back_to_menu')]
    ]
    reply_markup = InlineKeyboardMarkup(keyboard)
    
    await query.edit_message_text(
        stats_text,
        parse_mode=ParseMode.MARKDOWN,
        reply_markup=reply_markup
    )

async def refresh_menu_callback(query, context):
    """Refresh the main menu."""
    if not query or not query.message:
        return
        
    bot = context.bot_data.get('bot_instance')
    if not bot:
        await query.message.reply_text("❌ Bot not properly initialized!")
        return
        
    image_count, video_count = bot.get_media_counts()
    
    welcome_text = (
        f"🔄 *Menu Refreshed!*\\n\\n"
        f"📊 *Updated Collection:*\\n"
        f"🖼️ Images: *{image_count}* files\\n"
        f"🎥 Videos: *{video_count}* files\\n"
        f"📁 Total: *{image_count + video_count}* media files\\n\\n"
        f"🎯 *What would you like to do?*"
    )
    
    keyboard = [
        [
            InlineKeyboardButton("🖼️ Random Image", callback_data='random_image'),
            InlineKeyboardButton("🎥 Random Video", callback_data='random_video')
        ],
        [
            InlineKeyboardButton("📊 View Statistics", callback_data='stats'),
            InlineKeyboardButton("🔄 Refresh Menu", callback_data='refresh')
        ],
        [
            InlineKeyboardButton("ℹ️ Help & Info", callback_data='help'),
            InlineKeyboardButton("⚙️ Settings", callback_data='settings')
        ]
    ]
    reply_markup = InlineKeyboardMarkup(keyboard)
    
    await query.edit_message_text(
        welcome_text,
        parse_mode=ParseMode.MARKDOWN,
        reply_markup=reply_markup
    )

async def show_help_callback(query, context):
    """Show help information."""
    if not query or not query.message:
        return
    
    help_text = (
        f"ℹ️ *Help & Information*\\n\\n"
        f"🤖 *About This Bot:*\\n"
        f"I'm a Random Media Bot that serves images and videos from local folders.\\n\\n"
        f"🎮 *Available Commands:*\\n"
        f"• `/start` - Show main menu\\n"
        f"• `/image` - Get random image\\n"
        f"• `/video` - Get random video\\n"
        f"• `/stats` - View statistics\\n\\n"
        f"🎯 *Button Functions:*\\n"
        f"• 🖼️ Random Image - Sends a random image\\n"
        f"• 🎥 Random Video - Sends a random video\\n"
        f"• 📊 Statistics - Shows file counts\\n"
        f"• 🔄 Refresh - Updates the menu\\n"
        f"• ⚙️ Settings - Bot configuration\\n\\n"
        f"📋 *Supported Formats:*\\n"
        f"Images: jpg, png, gif, bmp, webp\\n"
        f"Videos: mp4, avi, mkv, mov, wmv, flv\\n\\n"
        f"💡 *Tips:*\\n"
        f"• Videos larger than 50MB cannot be sent\\n"
        f"• Bot shows upload progress for large files"
    )
    
    keyboard = [
        [InlineKeyboardButton("🔙 Back to Menu", callback_data='back_to_menu')]
    ]
    reply_markup = InlineKeyboardMarkup(keyboard)
    
    await query.edit_message_text(
        help_text,
        parse_mode=ParseMode.MARKDOWN,
        reply_markup=reply_markup
    )

async def show_settings_callback(query, context):
    """Show settings menu."""
    if not query or not query.message:
        return
        
    bot = context.bot_data.get('bot_instance')
    if not bot:
        await query.message.reply_text("❌ Bot not properly initialized!")
        return
    
    settings_text = (
        f"⚙️ *Bot Settings*\\n\\n"
        f"🔧 *Current Configuration:*\\n"
        f"📁 Images Folder: `{bot.images_folder}/`\\n"
        f"📁 Videos Folder: `{bot.videos_folder}/`\\n\\n"
        f"📋 *Supported Extensions:*\\n"
        f"🖼️ Images: {', '.join(bot.image_extensions)}\\n"
        f"🎥 Videos: {', '.join(bot.video_extensions)}\\n\\n"
        f"⚡ *Performance Settings:*\\n"
        f"📤 Max Video Size: 50MB\\n"
        f"⏱️ Upload Timeout: 60 seconds\\n\\n"
        f"ℹ️ *Note:* Settings are currently read-only."
    )
    
    keyboard = [
        [InlineKeyboardButton("🔙 Back to Menu", callback_data='back_to_menu')]
    ]
    reply_markup = InlineKeyboardMarkup(keyboard)
    
    await query.edit_message_text(
        settings_text,
        parse_mode=ParseMode.MARKDOWN,
        reply_markup=reply_markup
    )

async def back_to_menu_callback(query, context):
    """Go back to main menu."""
    if not query or not query.message:
        return
        
    bot = context.bot_data.get('bot_instance')
    if not bot:
        await query.message.reply_text("❌ Bot not properly initialized!")
        return
        
    image_count, video_count = bot.get_media_counts()
    
    welcome_text = (
        f"🎉 *Welcome to Random Media Bot!* 🎉\\n\\n"
        f"🤖 I'm your personal media assistant ready to entertain you with random content!\\n\\n"
        f"📊 *Current Collection:*\\n"
        f"🖼️ Images: *{image_count}* files\\n"
        f"🎥 Videos: *{video_count}* files\\n"
        f"📁 Total: *{image_count + video_count}* media files\\n\\n"
        f"🎯 *What would you like to do?*\\n"
        f"Choose from the options below! 👇"
    )
    
    keyboard = [
        [
            InlineKeyboardButton("🖼️ Random Image", callback_data='random_image'),
            InlineKeyboardButton("🎥 Random Video", callback_data='random_video')
        ],
        [
            InlineKeyboardButton("📊 View Statistics", callback_data='stats'),
            InlineKeyboardButton("🔄 Refresh Menu", callback_data='refresh')
        ],
        [
            InlineKeyboardButton("ℹ️ Help & Info", callback_data='help'),
            InlineKeyboardButton("⚙️ Settings", callback_data='settings')
        ]
    ]
    reply_markup = InlineKeyboardMarkup(keyboard)
    
    # Send new message instead of editing (to avoid BadRequest error)
    await query.message.reply_text(
        welcome_text,
        parse_mode=ParseMode.MARKDOWN,
        reply_markup=reply_markup
    )

async def upgrade_premium_callback(query, context):
    """Handle premium upgrade request using Telegram Stars."""
    if not query or not query.message:
        return
    
    user = query.from_user
    if not user:
        return
    
    title = "🌟 Premium Access - Random Media Bot"
    description = (
        "🚀 Unlock unlimited access to all images and videos! "
        "✨ No more limits - enjoy endless entertainment with premium access."
    )
    payload = f"premium_upgrade_{user.id}"
    prices = [LabeledPrice("Premium Access", 50)]  # 50 Stars (~$0.50)
    
    try:
        await context.bot.send_invoice(
            chat_id=query.message.chat_id,
            title=title,
            description=description,
            payload=payload,
            provider_token="",  # Empty for Stars
            currency="XTR",  # Telegram Stars currency
            prices=prices,
            start_parameter="premium_upgrade"
        )
        
        await query.answer("⭐ Payment invoice sent! Pay with Telegram Stars.")
        
    except Exception as e:
        logger.error(f"Error sending Stars payment invoice: {e}")
        await query.message.reply_text(
            "❌ Sorry, there was an error processing your payment request. Please try again later."
        )

async def precheckout_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle pre-checkout query."""
    query = update.pre_checkout_query
    if not query:
        return
    
    # Check if payload is correct
    if query.invoice_payload.startswith("premium_upgrade_"):
        await query.answer(ok=True)
    else:
        await query.answer(ok=False, error_message="Something went wrong...")

async def successful_payment_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle successful Stars payment."""
    if not update.message:
        return
        
    payment = update.message.successful_payment
    if not payment:
        return
    
    user = update.effective_user
    if not user:
        return
    
    # Verify payment payload
    if payment.invoice_payload.startswith("premium_upgrade_"):
        # Make user premium
        bot = context.bot_data.get('bot_instance')
        if bot:
            bot.user_manager.make_premium(user.id)
            
            keyboard = [
                [InlineKeyboardButton("🎉 Start Using Premium", callback_data='back_to_menu')]
            ]
            reply_markup = InlineKeyboardMarkup(keyboard)
            
            await update.message.reply_text(
                f"🎉 *Payment Successful!*\\n\\n"
                f"🌟 Welcome to Premium! You now have unlimited access to all images and videos.\\n\\n"
                f"⭐ Payment Details:\\n"
                f"• Amount: {payment.total_amount} Telegram Stars\\n"
                f"• Transaction ID: `{payment.telegram_payment_charge_id}`\\n\\n"
                f"✨ Enjoy unlimited entertainment!",
                parse_mode=ParseMode.MARKDOWN,
                reply_markup=reply_markup
            )
            
            logger.info(f"User {user.id} upgraded to premium with Stars. Payment: {payment.telegram_payment_charge_id}")
        else:
            await update.message.reply_text("❌ Error processing premium upgrade.")
    
    else:
        await update.message.reply_text("❌ Unknown payment received.")

def main():
    """Start the bot."""
    # Get bot token from environment
    bot_token = os.getenv('BOT_TOKEN')
    
    if not bot_token:
        logger.error("BOT_TOKEN environment variable not found!")
        return
    
    # Create bot instance
    bot = RandomMediaBot(bot_token)
    image_count, video_count = bot.get_media_counts()
    
    logger.info(f"Starting Random Media Bot...")
    logger.info(f"Available media - Images: {image_count}, Videos: {video_count}")
    
    # Create application
    application = Application.builder().token(bot_token).build()
    
    # Store bot instance in application context
    application.bot_data['bot_instance'] = bot
    
    # Add handlers
    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("image", send_random_image))
    application.add_handler(CommandHandler("video", send_random_video))
    application.add_handler(CommandHandler("stats", show_stats))
    application.add_handler(CallbackQueryHandler(button_callback))
    application.add_handler(PreCheckoutQueryHandler(precheckout_callback))
    application.add_handler(MessageHandler(filters.SUCCESSFUL_PAYMENT, successful_payment_callback))
    
    # Run the bot
    logger.info("Bot is running...")
    application.run_polling(allowed_updates=Update.ALL_TYPES)

if __name__ == '__main__':
    main()
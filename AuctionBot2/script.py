# Update the Discord Auction Bot with increased starting balance to 10 lakh (1,000,000)
# Modify the bot configuration

# Create updated bot code with 10 lakh starting balance
updated_bot_code = '''
import discord
from discord.ext import commands, tasks
import sqlite3
import asyncio
import datetime
import aiohttp
import os
from typing import Dict, List, Optional, Union
import json
import re

# Bot configuration - UPDATED TO 10 LAKH
STARTING_BALANCE = 1000000  # 10 lakh (1 million)
MIN_BID_INCREMENT = 1000     # Increased to 1000 for larger amounts
DEFAULT_AUCTION_DURATION = 60  # minutes
MIN_IMAGES_REQUIRED = 3

class AuctionBot(commands.Bot):
    def __init__(self):
        intents = discord.Intents.default()
        intents.message_content = True
        intents.guilds = True
        intents.members = True
        
        super().__init__(
            command_prefix='!auction ',
            intents=intents,
            help_command=None
        )
        
        # Initialize database
        self.init_database()
        
        # Start background tasks
        self.check_auctions.start()
    
    def init_database(self):
        """Initialize the SQLite database"""
        self.db_path = 'auction_bot.db'
        
        # Create database schema
        schema_sql = """
        -- Users table to store user information and starting money (10 LAKH)
        CREATE TABLE IF NOT EXISTS users (
            user_id TEXT PRIMARY KEY,
            username TEXT NOT NULL,
            balance INTEGER DEFAULT 1000000,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        -- People table to store information about people being auctioned
        CREATE TABLE IF NOT EXISTS people (
            person_id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            description TEXT,
            base_price INTEGER NOT NULL,
            created_by TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (created_by) REFERENCES users(user_id)
        );

        -- Person images table to store the required 3+ images per person
        CREATE TABLE IF NOT EXISTS person_images (
            image_id INTEGER PRIMARY KEY AUTOINCREMENT,
            person_id INTEGER NOT NULL,
            image_url TEXT NOT NULL,
            image_order INTEGER NOT NULL,
            uploaded_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (person_id) REFERENCES people(person_id)
        );

        -- Auctions table to track active and completed auctions
        CREATE TABLE IF NOT EXISTS auctions (
            auction_id INTEGER PRIMARY KEY AUTOINCREMENT,
            person_id INTEGER NOT NULL,
            seller_id TEXT NOT NULL,
            starting_price INTEGER NOT NULL,
            current_price INTEGER,
            current_bidder_id TEXT,
            status TEXT DEFAULT 'active',
            start_time TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            end_time TIMESTAMP,
            duration_minutes INTEGER DEFAULT 60,
            guild_id TEXT NOT NULL,
            channel_id TEXT NOT NULL,
            FOREIGN KEY (person_id) REFERENCES people(person_id),
            FOREIGN KEY (seller_id) REFERENCES users(user_id),
            FOREIGN KEY (current_bidder_id) REFERENCES users(user_id)
        );

        -- Bids table to track all bids placed
        CREATE TABLE IF NOT EXISTS bids (
            bid_id INTEGER PRIMARY KEY AUTOINCREMENT,
            auction_id INTEGER NOT NULL,
            bidder_id TEXT NOT NULL,
            amount INTEGER NOT NULL,
            timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (auction_id) REFERENCES auctions(auction_id),
            FOREIGN KEY (bidder_id) REFERENCES users(user_id)
        );

        -- Ownership table to track who owns which people after auctions
        CREATE TABLE IF NOT EXISTS ownership (
            ownership_id INTEGER PRIMARY KEY AUTOINCREMENT,
            person_id INTEGER NOT NULL,
            owner_id TEXT NOT NULL,
            acquired_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            purchase_price INTEGER,
            acquisition_type TEXT,
            FOREIGN KEY (person_id) REFERENCES people(person_id),
            FOREIGN KEY (owner_id) REFERENCES users(user_id)
        );

        -- Trade offers table for post-auction trading
        CREATE TABLE IF NOT EXISTS trade_offers (
            offer_id INTEGER PRIMARY KEY AUTOINCREMENT,
            offerer_id TEXT NOT NULL,
            recipient_id TEXT NOT NULL,
            offered_person_id INTEGER,
            requested_person_id INTEGER,
            offered_money INTEGER DEFAULT 0,
            requested_money INTEGER DEFAULT 0,
            status TEXT DEFAULT 'pending',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            expires_at TIMESTAMP,
            FOREIGN KEY (offerer_id) REFERENCES users(user_id),
            FOREIGN KEY (recipient_id) REFERENCES users(user_id),
            FOREIGN KEY (offered_person_id) REFERENCES people(person_id),
            FOREIGN KEY (requested_person_id) REFERENCES people(person_id)
        );

        -- Transaction log for all money movements
        CREATE TABLE IF NOT EXISTS transactions (
            transaction_id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id TEXT NOT NULL,
            amount INTEGER NOT NULL,
            transaction_type TEXT NOT NULL,
            reference_id INTEGER,
            description TEXT,
            timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (user_id) REFERENCES users(user_id)
        );
        """
        
        conn = sqlite3.connect(self.db_path)
        conn.executescript(schema_sql)
        conn.commit()
        conn.close()
    
    def get_db_connection(self):
        """Get database connection"""
        return sqlite3.connect(self.db_path)
    
    async def ensure_user_exists(self, user: discord.User):
        """Ensure user exists in database with starting balance"""
        conn = self.get_db_connection()
        cursor = conn.cursor()
        
        cursor.execute(
            'SELECT user_id FROM users WHERE user_id = ?',
            (str(user.id),)
        )
        
        if not cursor.fetchone():
            cursor.execute(
                'INSERT INTO users (user_id, username, balance) VALUES (?, ?, ?)',
                (str(user.id), user.display_name, STARTING_BALANCE)
            )
            
            # Log starting money transaction
            cursor.execute(
                'INSERT INTO transactions (user_id, amount, transaction_type, description) VALUES (?, ?, ?, ?)',
                (str(user.id), STARTING_BALANCE, 'starting_money', 'Initial balance - 10 Lakh')
            )
            
            conn.commit()
        
        conn.close()
    
    async def get_user_balance(self, user_id: str) -> int:
        """Get user's current balance"""
        conn = self.get_db_connection()
        cursor = conn.cursor()
        
        cursor.execute('SELECT balance FROM users WHERE user_id = ?', (user_id,))
        result = cursor.fetchone()
        conn.close()
        
        return result[0] if result else 0
    
    def format_currency(self, amount: int) -> str:
        """Format currency in Indian format (lakhs/crores)"""
        if amount >= 10000000:  # 1 crore
            return f"₹ {amount/10000000:.2f} Cr"
        elif amount >= 100000:  # 1 lakh
            return f"₹ {amount/100000:.2f} L"
        else:
            return f"₹ {amount:,}"
    
    async def update_user_balance(self, user_id: str, amount: int, transaction_type: str, description: str = '', reference_id: int = None):
        """Update user balance and log transaction"""
        conn = self.get_db_connection()
        cursor = conn.cursor()
        
        cursor.execute(
            'UPDATE users SET balance = balance + ? WHERE user_id = ?',
            (amount, user_id)
        )
        
        cursor.execute(
            'INSERT INTO transactions (user_id, amount, transaction_type, reference_id, description) VALUES (?, ?, ?, ?, ?)',
            (user_id, amount, transaction_type, reference_id, description)
        )
        
        conn.commit()
        conn.close()
    
    @tasks.loop(minutes=1)
    async def check_auctions(self):
        """Background task to check for ended auctions"""
        conn = self.get_db_connection()
        cursor = conn.cursor()
        
        # Find expired auctions
        cursor.execute(
            """SELECT auction_id, person_id, seller_id, current_bidder_id, current_price, 
                      guild_id, channel_id, end_time
               FROM auctions 
               WHERE status = 'active' AND datetime(end_time) <= datetime('now')"""
        )
        
        expired_auctions = cursor.fetchall()
        
        for auction in expired_auctions:
            auction_id, person_id, seller_id, winner_id, final_price, guild_id, channel_id, end_time = auction
            
            try:
                guild = self.get_guild(int(guild_id))
                channel = guild.get_channel(int(channel_id))
                
                if winner_id and final_price:
                    # Auction had winner
                    await self.process_auction_win(auction_id, person_id, seller_id, winner_id, final_price)
                    
                    # Get person details
                    cursor.execute('SELECT name FROM people WHERE person_id = ?', (person_id,))
                    person_name = cursor.fetchone()[0]
                    
                    embed = discord.Embed(
                        title="🎉 Auction Ended!",
                        description=f"**{person_name}** has been won!",
                        color=0x00ff00,
                        timestamp=datetime.datetime.now()
                    )
                    
                    winner = await self.fetch_user(int(winner_id))
                    seller = await self.fetch_user(int(seller_id))
                    
                    embed.add_field(name="Winner", value=winner.mention, inline=True)
                    embed.add_field(name="Final Price", value=self.format_currency(final_price), inline=True)
                    embed.add_field(name="Seller", value=seller.mention, inline=True)
                    
                    await channel.send(embed=embed)
                    
                else:
                    # No bids - auction failed
                    cursor.execute(
                        'UPDATE auctions SET status = "no_bids" WHERE auction_id = ?',
                        (auction_id,)
                    )
                    
                    cursor.execute('SELECT name FROM people WHERE person_id = ?', (person_id,))
                    person_name = cursor.fetchone()[0]
                    
                    embed = discord.Embed(
                        title="❌ Auction Ended",
                        description=f"**{person_name}** received no bids.",
                        color=0xff0000,
                        timestamp=datetime.datetime.now()
                    )
                    
                    await channel.send(embed=embed)
                
            except Exception as e:
                print(f"Error processing ended auction {auction_id}: {e}")
        
        conn.commit()
        conn.close()
    
    async def process_auction_win(self, auction_id: int, person_id: int, seller_id: str, winner_id: str, final_price: int):
        """Process auction completion"""
        conn = self.get_db_connection()
        cursor = conn.cursor()
        
        # Transfer money from winner to seller
        await self.update_user_balance(winner_id, -final_price, 'auction_payment', f'Won auction #{auction_id}', auction_id)
        await self.update_user_balance(seller_id, final_price, 'auction_sale', f'Sold in auction #{auction_id}', auction_id)
        
        # Transfer ownership
        cursor.execute(
            'INSERT INTO ownership (person_id, owner_id, purchase_price, acquisition_type) VALUES (?, ?, ?, ?)',
            (person_id, winner_id, final_price, 'auction')
        )
        
        # Mark auction as completed
        cursor.execute(
            'UPDATE auctions SET status = "completed" WHERE auction_id = ?',
            (auction_id,)
        )
        
        conn.commit()
        conn.close()
'''

print("✅ Updated Bot Code with 10 Lakh Starting Balance!")
print(f"\nKey Changes Made:")
print(f"- Starting Balance: ₹10,00,000 (10 Lakh)")
print(f"- Min Bid Increment: ₹1,000 (suitable for larger amounts)")
print(f"- Added Indian currency formatting")
print(f"- Updated transaction descriptions")

# Save the updated main bot file
with open('discord_auction_bot_10lakh.py', 'w') as f:
    f.write(updated_bot_code)

print(f"\n💰 Bot saved as: discord_auction_bot_10lakh.py")
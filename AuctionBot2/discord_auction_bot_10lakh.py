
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
from dotenv import load_dotenv
load_dotenv()

SYSTEM_ACCOUNT_ID = "0"  # System account ID

def ensure_system_account_exists(bot):
    """Make sure system account exists in database"""
    conn = bot.get_db_connection()
    cursor = conn.cursor()
    cursor.execute("INSERT OR IGNORE INTO users (user_id, username, balance) VALUES (?, ?, ?)", 
                   (SYSTEM_ACCOUNT_ID, "System", 0))
    conn.commit()
    conn.close()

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
            print(f"DEBUG: auction_id={auction_id}, person_id={person_id}, seller_id={seller_id}, winner_id={winner_id}, final_price={final_price}, guild_id={guild_id}, channel_id={channel_id}, end_time={end_time}")
            
            if guild_id is None or channel_id is None:
                print(f"ERROR: Auction {auction_id} has missing guild or channel ID. Skipping.")
                continue  # Skip this auction

            guild = self.get_guild(int(guild_id))
            channel = guild.get_channel(int(channel_id))
    
            


            try:
                guild = self.get_guild(int(guild_id))
                channel = guild.get_channel(int(channel_id))

                if winner_id is not None and final_price is not None:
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
                    if winner_id is None or str(winner_id).lower() == 'none':
                        print(f"DEBUG ERROR: winner_id is None for auction {auction_id}")
                        # skip, continue, or handle as failed auction
                        continue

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
        await self.update_user_balance(SYSTEM_ACCOUNT_ID, final_price, 'auction_sale', f'Sold in auction #{auction_id}', auction_id)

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
        
async def weekly_distribution_task(bot):
    while True:
        try:
            await asyncio.sleep(7 * 24 * 3600)  # wait one week

            conn = bot.get_db_connection()
            cursor = conn.cursor()

            cursor.execute("SELECT balance FROM users WHERE user_id = ?", (SYSTEM_ACCOUNT_ID,))
            system_balance = cursor.fetchone()[0]

            cursor.execute("SELECT COUNT(DISTINCT owner_id) FROM ownership")
            owners_count = cursor.fetchone()

            if owners_count > 0 and system_balance > 0:
                share = system_balance // owners_count

                if share > 0:
                    cursor.execute('''
                        UPDATE users
                        SET balance = balance + ?
                        WHERE user_id IN (SELECT DISTINCT owner_id FROM ownership)
                    ''', (share,))

                    cursor.execute('''
                        UPDATE users
                        SET balance = balance - ?
                        WHERE user_id = ?
                    ''', (share * owners_count, SYSTEM_ACCOUNT_ID))

                    conn.commit()
                    print(f"Distributed {share} to {owners_count} owners from system pool.")

            conn.close()

        except Exception as e:
            print(f"Weekly distribution error: {e}")
            await asyncio.sleep(3600)  # wait an hour before retrying on error


# Slash Commands Implementation
class AuctionCommands(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @discord.app_commands.command(name="view_person", description="View detailed information about a person")
    @discord.app_commands.describe(person_id="ID of the person to view")
    async def view_person(self, interaction: discord.Interaction, person_id: int):
        await interaction.response.defer()

        conn = self.bot.get_db_connection()
        cursor = conn.cursor()

        cursor.execute(
          "SELECT name, description, base_price, created_by FROM people WHERE person_id = ?",
        (person_id,)
        )
        person = cursor.fetchone()

        if not person:
            await interaction.followup.send("❌ Person not found!")
            return

        name, description, base_price, created_by = person

        embed = discord.Embed(title=name, description=description, color=discord.Color.blue())
        embed.add_field(name="Base Price", value=f"${base_price}", inline=False)
        embed.add_field(name="Created By", value=f"<@{created_by}>", inline=False)

        await interaction.followup.send(embed=embed)
        
    @discord.app_commands.command(name="system_pool", description="Check the current money in the system pool")
    async def system_pool(self, interaction: discord.Interaction):
     await interaction.response.defer()
     conn = self.bot.get_db_connection()
     cursor = conn.cursor()
     cursor.execute("SELECT balance FROM users WHERE user_id = ?", ("0",))  # System account ID
     row = cursor.fetchone()
     conn.close()

     balance = row[0] if row else 0

     embed = discord.Embed(
        title="💎 System Pool Balance",
        description=f"The communal auction pool currently holds: ₹{balance:,}",
        color=0x3498db
    )
     await interaction.followup.send(embed=embed)

        
    @discord.app_commands.command(name="view_person_images", description="Show all uploaded images for a person")
    @discord.app_commands.describe(person_id="ID of the person")
    async def view_person_images(self, interaction: discord.Interaction, person_id: int):
     await interaction.response.defer()
     try:
        conn = self.bot.get_db_connection()
        cursor = conn.cursor()
        cursor.execute(
            'SELECT image_url FROM person_images WHERE person_id = ? ORDER BY image_order',
            (person_id,)
        )
        images = [row[0] for row in cursor.fetchall()]
        conn.close()
     except Exception as e:
        await interaction.followup.send(f"⚠️ Database error: {e}")
        return
     if not images:
        await interaction.followup.send("❌ No images found for this person.")
        return
     embeds = []
     for idx, img_url in enumerate(images, 1):
        embed = discord.Embed(
            title=f"Person {person_id} - Image {idx}",
            color=0x3498db
        )
        embed.set_image(url=img_url)
        embeds.append(embed)
    # Send images in chunks of 10 embeds max per message
     for i in range(0, len(embeds), 10):
        await interaction.followup.send(embeds=embeds[i:i+10])

        
    @discord.app_commands.command(name="sold_person", description="Show details of a sold person: buyer, price, name, and description")
    @discord.app_commands.describe(person_id="ID of the sold person")
    async def sold_person(self, interaction: discord.Interaction, person_id: int):
     await interaction.response.defer()
     conn = self.bot.get_db_connection()
     cursor = conn.cursor()

    # Get the person’s details
     cursor.execute('SELECT name, description FROM people WHERE person_id = ?', (person_id,))
     person = cursor.fetchone()

     if not person:
        conn.close()
        await interaction.followup.send(f"No person found with ID {person_id}.")
        return
     name, description = person

    # Get sale info and buyer details
     cursor.execute('''
        SELECT o.owner_id, o.purchase_price, u.username
        FROM ownership o
        JOIN users u ON o.owner_id = u.user_id
        WHERE o.person_id = ? AND o.purchase_price IS NOT NULL
        ORDER BY o.acquired_at DESC
        LIMIT 1
    ''', (person_id,))
     sale = cursor.fetchone()
     conn.close()

     if not sale:
        await interaction.followup.send(f"No sale record found for person ID {person_id}.")
        return

     buyer_id, price, buyer_name = sale
     price_display = f"₹{price:,}"
     embed = discord.Embed(
        title=f"Sold Person Details (ID: {person_id})",
        description=f"**Name:** {name}\n**Description:** {description}",
        color=0x2ecc71
    )
     embed.add_field(name="Buyer", value=f"{buyer_name} (ID: {buyer_id})", inline=True)
     embed.add_field(name="Price", value=price_display, inline=True)

     await interaction.followup.send(embed=embed)

        
    
    
    @discord.app_commands.command(name="start_trade", description="Start a trade offer with another user")
    @discord.app_commands.describe(
    recipient="The user you want to trade with",
    offered_person_id="ID of the person you offer",
    requested_person_id="ID of the person you want",
    offered_money="Money you offer (optional)",
    requested_money="Money you want (optional)"
)
    async def start_trade(
    self,
    interaction: discord.Interaction,
    recipient: discord.User,
    offered_person_id: int = None,
    requested_person_id: int = None,
    offered_money: int = 0,
    requested_money: int = 0
):
     await interaction.response.defer()

     if recipient.id == interaction.user.id:
        await interaction.followup.send("❌ You cannot trade with yourself!")
        return

     if not offered_person_id and not offered_money:
        await interaction.followup.send("❌ You must offer at least a person or money.")
        return

     if not requested_person_id and not requested_money:
        await interaction.followup.send("❌ You must request at least a person or money.")
        return

     conn = self.bot.get_db_connection()
     cursor = conn.cursor()

    # Check ownership for offered person
     if offered_person_id:
        cursor.execute("SELECT owner_id FROM ownership WHERE person_id = ?", (offered_person_id,))
        row = cursor.fetchone()
        if not row or row[0] != str(interaction.user.id):
            await interaction.followup.send("❌ You don't own the person you want to offer.")
            conn.close()
            return

    # Check ownership for requested person
     if requested_person_id:
        cursor.execute("SELECT owner_id FROM ownership WHERE person_id = ?", (requested_person_id,))
        row = cursor.fetchone()
        if not row or row[0] != str(recipient.id):
            await interaction.followup.send("❌ The recipient doesn't own the person you want.")
            conn.close()
            return

    # Check offered money balance
     if offered_money > 0:
        cursor.execute("SELECT balance FROM users WHERE user_id = ?", (str(interaction.user.id),))
        row = cursor.fetchone()
        if not row or row[0] < offered_money:
            await interaction.followup.send("❌ You don't have enough balance to offer that money.")
            conn.close()
            return

    # Insert trade offer
     cursor.execute('''
        INSERT INTO trade_offers (
            offerer_id, recipient_id,
            offered_person_id, requested_person_id,
            offered_money, requested_money,
            status
        ) VALUES (?, ?, ?, ?, ?, ?, ?)
    ''', (
        str(interaction.user.id), str(recipient.id),
        offered_person_id, requested_person_id,
        offered_money, requested_money,
        "pending"
    ))
     conn.commit()
     offer_id = cursor.lastrowid
     conn.close()

     await interaction.followup.send(f"✅ Trade offer #{offer_id} sent to {recipient.name}.")

    @discord.app_commands.command(name="accept_trade", description="Accept a trade offer")
    @discord.app_commands.describe(offer_id="ID of the trade offer to accept")
    async def accept_trade(self, interaction: discord.Interaction, offer_id: int):
     await interaction.response.defer()
     user_id = str(interaction.user.id)
     conn = self.bot.get_db_connection()
     cursor = conn.cursor()
     cursor.execute('SELECT offerer_id, recipient_id, offered_person_id, requested_person_id, offered_money, requested_money, status FROM trade_offers WHERE offer_id = ?', (offer_id,))
     trade = cursor.fetchone()
     if not trade:
        await interaction.followup.send("❌ Trade offer not found!")
        conn.close()
        return
     offerer_id, recipient_id, offered_pid, requested_pid, offered_money, requested_money, status = trade
     if user_id != recipient_id:
        await interaction.followup.send("❌ You are not the recipient of this trade!")
        conn.close()
        return
     if status != "pending":
        await interaction.followup.send("❌ This trade has already been accepted or rejected.")
        conn.close()
        return

    # Verify ownership before transfer
     cursor.execute('SELECT owner_id FROM ownership WHERE person_id = ?', (offered_pid,))
     owned_by_offerer = cursor.fetchone()
     cursor.execute('SELECT owner_id FROM ownership WHERE person_id = ?', (requested_pid,))
     owned_by_recipient = cursor.fetchone()
     if (offered_pid and (not owned_by_offerer or owned_by_offerer[0] != offerer_id)) or \
       (requested_pid and (not owned_by_recipient or owned_by_recipient != recipient_id)):
        await interaction.followup.send("❌ Ownership mismatch detected. Trade cannot proceed.")
        conn.close()
        return

    # Check balances
     if offered_money > 0:
        cursor.execute("SELECT balance FROM users WHERE user_id = ?", (offerer_id,))
        offerer_balance = cursor.fetchone()
        if not offerer_balance or offerer_balance[0] < offered_money:
            await interaction.followup.send(f"❌ Offerer does not have sufficient balance.")
            conn.close()
            return
     if requested_money > 0:
        cursor.execute("SELECT balance FROM users WHERE user_id = ?", (recipient_id,))
        recipient_balance = cursor.fetchone()
        if not recipient_balance or recipient_balance[0] < requested_money:
            await interaction.followup.send(f"❌ You don't have enough balance to complete the trade.")
            conn.close()
            return

    # Perform ownership exchange
     if offered_pid:
        cursor.execute("UPDATE ownership SET owner_id = ? WHERE person_id = ?", (recipient_id, offered_pid))
     if requested_pid:
        cursor.execute("UPDATE ownership SET owner_id = ? WHERE person_id = ?", (offerer_id, requested_pid))

    # Perform money exchange
     if offered_money > 0:
        cursor.execute("UPDATE users SET balance = balance - ? WHERE user_id = ?", (offered_money, offerer_id))
        cursor.execute("UPDATE users SET balance = balance + ? WHERE user_id = ?", (offered_money, recipient_id))
     if requested_money > 0:
        cursor.execute("UPDATE users SET balance = balance - ? WHERE user_id = ?", (requested_money, recipient_id))
        cursor.execute("UPDATE users SET balance = balance + ? WHERE user_id = ?", (requested_money, offerer_id))

    # Mark trade as completed
     cursor.execute('UPDATE trade_offers SET status = "completed" WHERE offer_id = ?', (offer_id,))
     conn.commit()
     conn.close()

     await interaction.followup.send(f"✅ Trade #{offer_id} accepted and completed!")

    @discord.app_commands.command(name="reject_trade", description="Reject a trade offer")
    @discord.app_commands.describe(offer_id="ID of the trade offer to reject")
    async def reject_trade(self, interaction: discord.Interaction, offer_id: int):
     await interaction.response.defer()
     user_id = str(interaction.user.id)
     conn = self.bot.get_db_connection()
     cursor = conn.cursor()
     cursor.execute('SELECT recipient_id, status FROM trade_offers WHERE offer_id = ?', (offer_id,))
     trade = cursor.fetchone()
     if not trade:
        await interaction.followup.send("❌ Trade offer not found!")
        conn.close()
        return
     recipient_id, status = trade
     if user_id != recipient_id:
        await interaction.followup.send("❌ You are not the recipient of this trade!")
        conn.close()
        return
     if status != "pending":
        await interaction.followup.send("❌ This trade has already been completed or rejected.")
        conn.close()
        return
     cursor.execute('UPDATE trade_offers SET status = "rejected" WHERE offer_id = ?', (offer_id,))
     conn.commit()
     conn.close()
     await interaction.followup.send(f"❌ Trade #{offer_id} rejected.")
    

   

    @discord.app_commands.command(name="create_person", description="Create a new person for auction")
    @discord.app_commands.describe(
        name="Name of the person",
        description="Description of the person", 
        base_price="Starting auction price",
        image1="First image (required)",
        image2="Second image (required)",
        image3="Third image (required)",
        image4="Fourth image (optional)",
        image5="Fifth image (optional)"
    )
    async def create_person(
        self, 
        interaction: discord.Interaction,
        name: str,
        base_price: int,
        description: str,
        image1: discord.Attachment,
        image2: discord.Attachment,
        image3: discord.Attachment,
        image4: discord.Attachment = None,
        image5: discord.Attachment = None
    ):
        await interaction.response.defer()
        await self.bot.ensure_user_exists(interaction.user)

        if base_price <= 0:
            await interaction.followup.send("❌ Base price must be positive!")
            return

        # Validate images
        images = [image1, image2, image3]
        if image4: images.append(image4)
        if image5: images.append(image5)

        for img in images:
            if not any(img.filename.lower().endswith(ext) for ext in ['.png', '.jpg', '.jpeg', '.gif']):
                await interaction.followup.send(f"❌ {img.filename} is not a valid image file!")
                return

        # Create person in database
        conn = self.bot.get_db_connection()
        cursor = conn.cursor()

        cursor.execute(
            'INSERT INTO people (name, description, base_price, created_by) VALUES (?, ?, ?, ?)',
            (name, description, base_price, str(interaction.user.id))
        )
        person_id = cursor.lastrowid

        # Store image URLs
        for i, img in enumerate(images):
            cursor.execute(
                'INSERT INTO person_images (person_id, image_url, image_order) VALUES (?, ?, ?)',
                (person_id, img.url, i + 1)
            )

        conn.commit()
        conn.close()

        embed = discord.Embed(
            title="✅ Person Created!",
            description=f"**{name}** has been created and is ready for auction!",
            color=0x00ff00
        )
        embed.add_field(name="Base Price", value=self.bot.format_currency(base_price), inline=True)
        embed.add_field(name="Images", value=f"📸 {len(images)} images", inline=True)
        embed.set_thumbnail(url=image1.url)
        embed.set_footer(text=f"Person ID: {person_id}")

        await interaction.followup.send(embed=embed)

    @discord.app_commands.command(name="start_auction", description="Start an auction for a person")
    @discord.app_commands.describe(
        person_id="ID of the person to auction",
        duration="Auction duration in minutes (default: 60)"
    )
    async def start_auction(self, interaction: discord.Interaction, person_id: int, duration: int = 60):
        await interaction.response.defer()
        await self.bot.ensure_user_exists(interaction.user)

        conn = self.bot.get_db_connection()
        cursor = conn.cursor()
        guild_id = str(interaction.guild_id)
        channel_id = str(interaction.channel_id)


        # Check if person exists and user owns it or created it
        cursor.execute(
            """SELECT p.name, p.description, p.base_price, p.created_by,
                      o.owner_id
               FROM people p
               LEFT JOIN ownership o ON p.person_id = o.person_id
               WHERE p.person_id = ?""",
            (person_id,)
        )
        result = cursor.fetchone()

        if not result:
            await interaction.followup.send("❌ Person not found!")
            return

        name, description, base_price, created_by, current_owner = result

        # Check ownership
        user_can_auction = (
            str(interaction.user.id) == created_by or 
            str(interaction.user.id) == current_owner
        )

        if not user_can_auction:
            await interaction.followup.send("❌ You don't own this person!")
            return

        # Check for existing active auction
        cursor.execute(
            'SELECT auction_id FROM auctions WHERE person_id = ? AND status = "active"',
            (person_id,)
        )
        if cursor.fetchone():
            await interaction.followup.send("❌ This person is already being auctioned!")
            return

        # Create auction
        end_time = datetime.datetime.now() + datetime.timedelta(minutes=duration)
        cursor.execute(
            """INSERT INTO auctions 
               (person_id, seller_id, starting_price, current_price, duration_minutes, end_time, guild_id, channel_id)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (person_id, str(interaction.user.id), base_price, base_price, duration, 
             end_time, str(interaction.guild_id), str(interaction.channel_id))
        )
        auction_id = cursor.lastrowid

        # Get images
        cursor.execute(
            'SELECT image_url FROM person_images WHERE person_id = ? ORDER BY image_order',
            (person_id,)
        )
        images = [row[0] for row in cursor.fetchall()]

        conn.commit()
        conn.close()

        embed = discord.Embed(
            title="🔥 NEW AUCTION STARTED!",
            description=f"**{name}** is now up for auction!",
            color=0xff6b6b,
            timestamp=end_time
        )
        embed.add_field(name="Description", value=description, inline=False)
        embed.add_field(name="Starting Price", value=self.bot.format_currency(base_price), inline=True)
        embed.add_field(name="Current Bid", value=self.bot.format_currency(base_price), inline=True)
        embed.add_field(name="Duration", value=f"⏰ {duration} minutes", inline=True)
        embed.add_field(name="Auction ID", value=f"#{auction_id}", inline=True)
        embed.add_field(name="How to Bid", value=f"Use `/bid {auction_id} <amount>`", inline=False)

        if images:
            embed.set_image(url=images[0])
            if len(images) > 1:
                embed.add_field(name="Additional Images", value=f"📸 {len(images)-1} more images available", inline=True)

        embed.set_footer(text=f"Ends at • Auction #{auction_id}")

        await interaction.followup.send(embed=embed)

    @discord.app_commands.command(name="bid", description="Place a bid on an auction")
    @discord.app_commands.describe(
        auction_id="ID of the auction",
        amount="Bid amount"
    )
    async def place_bid(self, interaction: discord.Interaction, auction_id: int, amount: int):
        await interaction.response.defer()
        await self.bot.ensure_user_exists(interaction.user)

        conn = self.bot.get_db_connection()
        cursor = conn.cursor()

        # Get auction details
        cursor.execute(
            """SELECT a.current_price, a.current_bidder_id, a.status, a.seller_id,
                      p.name, a.end_time
               FROM auctions a
               JOIN people p ON a.person_id = p.person_id
               WHERE a.auction_id = ?""",
            (auction_id,)
        )
        result = cursor.fetchone()

        if not result:
            await interaction.followup.send("❌ Auction not found!")
            return

        current_price, current_bidder_id, status, seller_id, person_name, end_time = result

        if status != 'active':
            await interaction.followup.send("❌ This auction is not active!")
            return

        if str(interaction.user.id) == seller_id:
            await interaction.followup.send("❌ You cannot bid on your own auction!")
            return

        if amount <= current_price:
            await interaction.followup.send(f"❌ Bid must be higher than current price of {self.bot.format_currency(current_price)}!")
            return

        if amount < current_price + MIN_BID_INCREMENT:
            await interaction.followup.send(f"❌ Minimum bid increment is {self.bot.format_currency(MIN_BID_INCREMENT)}!")
            return

        # Check user balance
        user_balance = await self.bot.get_user_balance(str(interaction.user.id))
        if user_balance < amount:
            await interaction.followup.send(f"❌ Insufficient funds! You have {self.bot.format_currency(user_balance)}")
            return

        # Place bid
        cursor.execute(
            'INSERT INTO bids (auction_id, bidder_id, amount) VALUES (?, ?, ?)',
            (auction_id, str(interaction.user.id), amount)
        )

        cursor.execute(
            'UPDATE auctions SET current_price = ?, current_bidder_id = ? WHERE auction_id = ?',
            (amount, str(interaction.user.id), auction_id)
        )

        conn.commit()
        conn.close()

        embed = discord.Embed(
            title="🔨 NEW BID PLACED!",
            description=f"**{interaction.user.display_name}** bid on **{person_name}**",
            color=0x00ff00
        )
        embed.add_field(name="Auction ID", value=f"#{auction_id}", inline=True)
        embed.add_field(name="Bid Amount", value=self.bot.format_currency(amount), inline=True)
        embed.add_field(name="Previous Bid", value=self.bot.format_currency(current_price), inline=True)

        # Calculate time remaining
        try:
            end_datetime = datetime.datetime.fromisoformat(end_time.replace('Z', '+00:00').replace(' ', 'T'))
            time_remaining = end_datetime - datetime.datetime.now()
            if time_remaining.total_seconds() > 0:
                hours, remainder = divmod(int(time_remaining.total_seconds()), 3600)
                minutes, _ = divmod(remainder, 60)
                embed.add_field(name="Time Remaining", value=f"⏰ {hours}h {minutes}m", inline=True)
        except:
            pass

        await interaction.followup.send(embed=embed)

    @discord.app_commands.command(name="balance", description="Check your current balance")
    async def balance(self, interaction: discord.Interaction):
        await self.bot.ensure_user_exists(interaction.user)

        balance = await self.bot.get_user_balance(str(interaction.user.id))

        embed = discord.Embed(
            title="💰 Your Balance",
            description=f"**{interaction.user.display_name}**",
            color=0x3498db
        )
        embed.add_field(name="Current Balance", value=self.bot.format_currency(balance), inline=True)
        embed.set_thumbnail(url=interaction.user.display_avatar.url)

        # Fun facts about their balance
        if balance >= 10000000:  # 1 crore
            embed.add_field(name="Status", value="🏆 Crorepati!", inline=True)
        elif balance >= 1000000:  # 10 lakh+
            embed.add_field(name="Status", value="💎 Lakhpati!", inline=True)
        else:
            embed.add_field(name="Status", value="🌟 Building wealth!", inline=True)

        await interaction.response.send_message(embed=embed)

    @discord.app_commands.command(name="active_auctions", description="View all active auctions")
    async def active_auctions(self, interaction: discord.Interaction):
        await interaction.response.defer()

        conn = self.bot.get_db_connection()
        cursor = conn.cursor()

        cursor.execute(
            """SELECT a.auction_id, p.name, a.current_price, a.end_time,
                      u.username as seller_name, cb.username as bidder_name
               FROM auctions a
               JOIN people p ON a.person_id = p.person_id
               JOIN users u ON a.seller_id = u.user_id
               LEFT JOIN users cb ON a.current_bidder_id = cb.user_id
               WHERE a.status = 'active'
               ORDER BY a.end_time ASC""")

        auctions = cursor.fetchall()
        conn.close()

        if not auctions:
            embed = discord.Embed(
                title="🔍 Active Auctions",
                description="No active auctions at the moment. Use `/create_person` and `/start_auction` to get started!",
                color=0x95a5a6
            )
            await interaction.followup.send(embed=embed)
            return

        embed = discord.Embed(
            title="🔥 Active Auctions",
            description=f"{len(auctions)} auctions currently active",
            color=0xe67e22
        )

        for auction_id, name, current_price, end_time, seller_name, bidder_name in auctions[:10]:
            try:
                end_datetime = datetime.datetime.fromisoformat(end_time.replace('Z', '+00:00').replace(' ', 'T'))
                time_remaining = end_datetime - datetime.datetime.now()

                if time_remaining.total_seconds() > 0:
                    hours, remainder = divmod(int(time_remaining.total_seconds()), 3600)
                    minutes, _ = divmod(remainder, 60)
                    time_text = f"⏰ {hours}h {minutes}m"
                else:
                    time_text = "⏰ Ending soon"
            except:
                time_text = "⏰ Unknown"

            current_bidder = bidder_name if bidder_name else "No bids yet"

            embed.add_field(
                name=f"#{auction_id}: {name}",
                value=f"{self.bot.format_currency(current_price)} • {current_bidder}\n{time_text} • Seller: {seller_name}",
                inline=False
            )

        if len(auctions) > 10:
            embed.set_footer(text=f"Showing 10 of {len(auctions)} active auctions")

        await interaction.followup.send(embed=embed)

    @discord.app_commands.command(name="my_collection", description="View your owned people")
    async def my_collection(self, interaction: discord.Interaction):
        await interaction.response.defer()
        await self.bot.ensure_user_exists(interaction.user)

        conn = self.bot.get_db_connection()
        cursor = conn.cursor()

        cursor.execute(
            """SELECT p.person_id, p.name, p.description, o.purchase_price, o.acquisition_type
               FROM people p
               JOIN ownership o ON p.person_id = o.person_id
               WHERE o.owner_id = ?
               ORDER BY o.acquired_at DESC""",
            (str(interaction.user.id),)
        )

        owned_people = cursor.fetchall()
        conn.close()

        if not owned_people:
            embed = discord.Embed(
                title="📦 Your Collection",
                description="You don't own any people yet. Participate in auctions to start collecting!",
                color=0x95a5a6
            )
            await interaction.followup.send(embed=embed)
            return

        # Calculate total value
        total_value = sum(price if price else 0 for _, _, _, price, _ in owned_people)

        embed = discord.Embed(
            title="📦 Your Collection",
            description=f"**{interaction.user.display_name}** owns {len(owned_people)} people",
            color=0x9b59b6
        )

        embed.add_field(name="Total Collection Value", value=self.bot.format_currency(total_value), inline=True)

        for person_id, name, description, price, acquisition_type in owned_people[:10]:  # Limit to 10 for embed
            price_text = self.bot.format_currency(price) if price else "Free"
            embed.add_field(
                name=f"{name} (ID: {person_id})",
                value=f"{description[:50]}{'...' if len(description) > 50 else ''}\n{price_text} • {acquisition_type.title()}",
                inline=False
            )

        if len(owned_people) > 10:
            embed.set_footer(text=f"Showing 10 of {len(owned_people)} owned people")

        await interaction.followup.send(embed=embed)

    @discord.app_commands.command(name="leaderboard", description="View the richest users")
    async def leaderboard(self, interaction: discord.Interaction):
        await interaction.response.defer()

        conn = self.bot.get_db_connection()
        cursor = conn.cursor()

        cursor.execute(
            'SELECT username, balance FROM users ORDER BY balance DESC LIMIT 10'
        )
        top_users = cursor.fetchall()
        conn.close()

        if not top_users:
            await interaction.followup.send("❌ No users found!")
            return

        embed = discord.Embed(
            title="💎 Wealth Leaderboard",
            description="Top 10 richest users",
            color=0xf1c40f
        )

        medals = ["🥇", "🥈", "🥉"] + ["💰"] * 7

        for i, (username, balance) in enumerate(top_users):
            status = ""
            if balance >= 10000000:  # 1 crore
                status = " (Crorepati!)"
            elif balance >= 1000000:  # 10 lakh
                status = " (Lakhpati!)"

            embed.add_field(
                name=f"{medals[i]} #{i+1}: {username}{status}",
                value=f"Balance: {self.bot.format_currency(balance)}",
                inline=False
            )

        await interaction.followup.send(embed=embed)

    @discord.app_commands.command(name="help", description="Show all available commands")
    async def help_command(self, interaction: discord.Interaction):
        embed = discord.Embed(
            title="🤖 Auction Bot Help - 10 Lakh Edition",
            description="Welcome to the Discord Auction Bot with ₹10 Lakh starting balance! Here are all available commands:",
            color=0x3498db
        )

        commands_info = {
            "**👥 Person Management**": [
                "`/create_person` - Create a new person with 3+ images",
                "`/view_person <id>` - View detailed person information",
                "`/my_collection` - View your owned people"
            ],
            "**🔥 Auctions**": [
                "`/start_auction <person_id>` - Start an auction",
                "`/bid <auction_id> <amount>` - Place a bid",
                "`/active_auctions` - View all active auctions"
            ],
            "**💰 Economy**": [
                "`/balance` - Check your balance",
                "`/leaderboard` - View wealth rankings"
            ],
            "**ℹ️ Information**": [
                "`/help` - Show this help message"
            ]
        }

        for category, commands in commands_info.items():
            embed.add_field(
                name=category,
                value="\n".join(commands),
                inline=False
            )

        embed.set_footer(text="💡 Everyone starts with ₹10 Lakh | Minimum bid increment: ₹1,000")

        await interaction.response.send_message(embed=embed)

# Bot startup and main execution
async def main():
    # Create bot instance
    bot = AuctionBot()

    # Add cogs
    await bot.add_cog(AuctionCommands(bot))

    # Event handlers
    @bot.event
    async def on_ready():
        print(f'{bot.user} has connected to Discord!')
        print(f'Bot is in {len(bot.guilds)} guilds')
        print(f'Starting balance: ₹10,00,000 (10 Lakh)')
        
        ensure_system_account_exists(bot)
        
        bot.loop.create_task(weekly_distribution_task(bot))

        # Sync commands
        try:
            synced = await bot.tree.sync()
            print(f'Synced {len(synced)} command(s)')
        except Exception as e:
            print(f'Failed to sync commands: {e}')

    @bot.event
    async def on_guild_join(guild):
        print(f'Joined guild: {guild.name} (id: {guild.id})')

    @bot.event
    async def on_member_join(member):
        # Welcome new members with balance info
        try:
            embed = discord.Embed(
                title="🎉 Welcome to the Auction Server!",
                description=f"Welcome **{member.display_name}**! You've been given ₹10 Lakh to start bidding!",
                color=0x00ff00
            )
            embed.add_field(name="Getting Started", value="Use `/help` to see all commands", inline=True)
            embed.add_field(name="Your Balance", value="₹10,00,000", inline=True)

            await member.send(embed=embed)
        except:
            pass  # User has DMs disabled

    # Error handling
    @bot.tree.error
    async def on_app_command_error(interaction: discord.Interaction, error: discord.app_commands.AppCommandError):
        if isinstance(error, discord.app_commands.CommandOnCooldown):
            await interaction.response.send_message(f"Command on cooldown. Try again in {error.retry_after:.2f} seconds.", ephemeral=True)
        else:
            print(f'Error in {interaction.command}: {error}')
            if not interaction.response.is_done():
                await interaction.response.send_message("An error occurred while processing your command.", ephemeral=True)

    # Start the bot
    await bot.start(os.getenv('DISCORD_BOT_TOKEN'))

if __name__ == '__main__':
    import asyncio
    asyncio.run(main())

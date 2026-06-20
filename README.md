# AuctionBot

A Discord bot for running a server-wide auction and trading economy. Members start with a virtual balance, create "people" (listings) with images and a description, put them up for timed auctions, bid against each other in real time, and trade directly. Everything is tracked in a local SQLite database, with a leaderboard to see who's built up the most wealth.

Built with [discord.py](https://discordpy.readthedocs.io/) using slash commands and embeds.

## Features

- **Auctions** — list an item ("person") with 3+ images and a description, then start a timed auction others can bid on
- **Bidding** — minimum-increment bidding with live updates and automatic winner payout when the timer ends
- **Direct trading** — offer, accept, or reject trades with another user
- **Economy** — every member starts with a configurable balance; a weekly distribution task and a leaderboard track standings
- **Collections** — view everything a user currently owns and its total value
- **Slash command help menu** with categorized commands

## Commands

| Command | Description |
|---|---|
| `/create_person` | Create a new listing with a name, description, base price, and 3–5 images |
| `/view_person <id>` | View details for a listing |
| `/view_person_images <id>` | View all images uploaded for a listing |
| `/my_collection` | View everything you currently own |
| `/start_auction <person_id>` | Start a timed auction for one of your listings |
| `/active_auctions` | View all auctions currently running |
| `/bid <auction_id> <amount>` | Place a bid on an active auction |
| `/sold_person <id>` | View the final sale details of a completed auction |
| `/start_trade` | Offer a direct trade to another user |
| `/accept_trade` / `/reject_trade` | Respond to a pending trade offer |
| `/balance` | Check your current balance |
| `/leaderboard` | View the richest users on the server |
| `/system_pool` | Check how much currency is in the system pool |
| `/help` | Show all available commands in Discord |

## Tech stack

- Python 3.10+
- [discord.py](https://discordpy.readthedocs.io/) (slash commands, embeds, background tasks)
- SQLite (via the standard library `sqlite3`)
- `python-dotenv` for environment configuration

## Getting started

### 1. Clone the repo

```bash
git clone https://github.com/Rubenjoe/AuctionBot.git
cd AuctionBot/bot
```

### 2. Install dependencies

```bash
pip install -r requirements.txt
```

### 3. Create a Discord bot

1. Go to the [Discord Developer Portal](https://discord.com/developers/applications) and create a new application
2. Under **Bot**, add a bot user and copy its token
3. Under **Bot → Privileged Gateway Intents**, enable `Message Content Intent`, `Server Members Intent`
4. Under **OAuth2 → URL Generator**, select the `bot` and `applications.commands` scopes, plus the permissions your server needs (Send Messages, Embed Links, Attach Files, Manage Roles if used for moderation), then use the generated URL to invite the bot to your server

### 4. Configure environment variables

Copy the example file and fill in your bot token:

```bash
cp ../.env.example .env
```

```env
DISCORD_BOT_TOKEN=your_bot_token_here
STARTING_BALANCE=1000000
MIN_BID_INCREMENT=1000
DEFAULT_AUCTION_DURATION=60
```

> **Never commit your `.env` file.** It's already covered by `.gitignore`, but double-check before pushing.

### 5. Run the bot

```bash
python bot.py
```

On first run, the bot creates `auction_bot.db` automatically and syncs its slash commands with Discord.

## Project structure

```
AuctionBot/
├── bot/
│   ├── bot.py              # Main bot: commands, events, database logic
│   └── requirements.txt    # Python dependencies
├── .env.example             # Environment variable template
├── .gitignore
├── LICENSE
└── README.md
```

## Notes

- The database file (`auction_bot.db`) is created locally and is **not** committed to the repo — back it up yourself if you want to preserve auction history.
- Currency is currently formatted in Indian Rupees (₹) with lakh/crore conventions; adjust `format_currency` in `bot.py` if you'd like a different currency format.
- This was built as a learning project around Discord's API, slash commands, and SQLite — contributions and forks for other currency/game formats are welcome.

## License

This project is licensed under the MIT License — see [LICENSE](LICENSE) for details.

# Plex Wrapped

A Spotify Wrapped style yearly recap for your Plex server, built from your Tautulli history.

One Python script. No Docker, no installs, no database. It makes one swipeable, phone-friendly HTML page per user that you can text to family and friends.

![Plex Wrapped cards](screenshots/collage.png)

## What's in a recap

**TV and movies**
- Total watch time, with a comparison to last year
- TV vs. movie split
- Your #1 show and top 5 shows
- Your biggest single-day binge
- Top movies (only ones you actually finished)
- Peak hour of the day and your biggest day of the week
- Month by month and year over year charts
- A viewing personality

**Music (Plexamp)** with `--music`
- Total minutes, #1 artist, top artists and top songs
- The same time charts and a listening personality

## Requirements

- Python 3.8 or newer (standard library only)
- Tautulli, plus its API key (Tautulli > Settings > Web Interface > API)

## Usage

```bash
# TV and movies, every user, current year
python3 plex_wrapped.py --url http://192.168.1.10:8181 --apikey YOUR_KEY

# a specific year and specific users
python3 plex_wrapped.py --url http://192.168.1.10:8181 --apikey YOUR_KEY --year 2025 --users alice,bob

# Plexamp recap, leaving out sleep music
python3 plex_wrapped.py --url http://192.168.1.10:8181 --apikey YOUR_KEY --music --exclude-artists "Enya" --night-cutoff 22
```

Pages are written to `./wrapped/<user>.html`. Open them in any browser, or host them anywhere that serves static files.

| Option | What it does |
|---|---|
| `--year` | Year to recap (default: this year) |
| `--users` | Comma list of usernames or friendly names (default: everyone) |
| `--music` | Music recap instead of TV and movies |
| `--exclude-artists` | Comma list of artists to leave out |
| `--night-cutoff` | Music only: drop plays from this hour until 5 AM (e.g. `22`) |
| `--tz` | Time zone, e.g. `America/Chicago` (default: the machine's) |
| `--json` | Read a saved `get_history` JSON file instead of calling the API |
| `--out` | Output folder (default: `wrapped`) |

## How the numbers are cleaned up

- Video plays under 5 minutes are ignored (trailers, accidental clicks)
- Songs played under 30 seconds are ignored (skips)
- Live TV sessions over 4 hours are ignored (a TV left on overnight)
- A movie counts as watched at 70% or more

You can change these at the top of the script.

## Credit

Built with help from Claude. If you want a full app with Plex logins and a live dashboard, check out [Rewindarr](https://github.com/RaunoT/plex-rewind).

## License

MIT

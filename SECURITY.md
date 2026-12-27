# Security and privacy

## Report a problem

Please do not open a public issue for a security problem. Use
[**Report a vulnerability**](https://github.com/LiangDej/Project179/security/advisories/new) on the Security tab.
If that is not available, open an issue that only asks for a private contact, with no details.

One person maintains this project in their spare time. Only the latest version gets fixes.

## Where your data is

| Data | Location | In git |
|---|---|---|
| Garmin email and password | `~/.config/garmin-coach/.env`, plain text, readable by your user account | Never |
| Garmin session token | `~/.config/garmin-coach/` | Never |
| Profile, races, plan, runs, sleep, HRV, notes | `GarminRawData/`, in files listed in `.gitignore` | Never |

- The tools connect to Garmin, to OpenWeather if you add an API key, and to Open-Meteo when you run `set_home.py` (it receives only the city). The project has no server or analytics of its own.
- Your AI agent reads the tool output, so that data goes to your AI provider under its terms.
- If the project folder is in a synced drive (Google Drive, iCloud, Dropbox), your training data syncs there too. The login file does not.

## If your password leaks

Change it at Garmin first, then delete `~/.config/garmin-coach/` and set up the login again. Removing a file from git
does not remove it from the history.

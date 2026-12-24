# last30days — Deep Research Skill

External skill: [mvanhorn/last30days-skill](https://github.com/mvanhorn/last30days-skill)

## What it does
Research any topic across 10+ platforms (Reddit, X, YouTube, TikTok, Instagram, Hacker News, Polymarket, Bluesky, Truth Social, web) from the last 30 days. AI synthesizes findings into grounded, cited briefings.

## Installation
This is third-party code, so no profile installs it without your consent. Pick it in the
interactive installer menu, or pass the flag:
```bash
bash install.sh --profile=full --allow-external-skills
```
On Windows with PowerShell:
```powershell
.\install.ps1 -InstallProfile full -AllowExternalSkills
```
The installer checks out a pinned, reviewed commit.

## Required API keys
- `SCRAPECREATORS_API_KEY` (required — covers Reddit, TikTok, Instagram)

## Optional API keys
- `OPENAI_API_KEY` — synthesis quality
- `XAI_API_KEY` — X/Twitter search via Grok
- `BRAVE_API_KEY` — web search
- `OPENROUTER_API_KEY` or `PARALLEL_API_KEY` — alternative web search
- `BSKY_HANDLE` + `BSKY_APP_PASSWORD` — Bluesky
- `TRUTHSOCIAL_TOKEN` — Truth Social

## Usage
```
/last30days Claude Code tips
/last30days best project management tools --quick
/last30days X vs Y (comparison mode)
```

## Triggers
last30, last30days, research, deep research, what's trending, what people say about

## Version
The installer pins one commit. A newer upstream version is code you have not reviewed:
read the changes before updating the checkout by hand.

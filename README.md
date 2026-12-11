# 🏒 Tims NHL Hockey Challenge — AI Picks Helper

A mobile-first web app and automated Python analytics pipeline built to help you make smarter daily picks for the **Tim Hortons NHL Hockey Challenge**. 

Instead of guessing from raw season goal totals, this tool pulls the live 3-tier player pools each day, evaluates every eligible skater using 2026–2027 NHL game logs, MoneyPuck expected-goals (`ixG`) data, confirmed starting goalies, and consensus sportsbook Anytime Goalscorer odds, and publishes a clean, phone-friendly picks page automatically via GitHub Pages.

---

## 📱 How to Use the Mobile Web App

Open the live GitHub Pages link on your phone to view tonight's ranked picks:

* **Play Now Tab:** Displays your **Optimal 3-Pick Locked Lineup** (the `#1` ranked player from each tier) at the top, followed by the full **Top 3 options** for Tiers 1, 2, and 3.
* **Tier 1 / Tier 2 / Tier 3 Tabs:** Filter down to a single tier to compare the top 3 candidates head-to-head.
* **Streak Ring (Top Right):** Shows the combined mathematical probability that **at least one** of your three `#1` picks scores tonight to keep your streak alive.
* **Tap-to-Expand Stat Cards:** Tap any player card to expand or collapse their full breakdown, including expected goals (`ixG/G`), shot volume (`SOG/G`), shooting percentage (`SH%` vs. `xSH%`), time on ice (`TOI` and recent `L5` delta), opposing starting goalie `GAA`, and line deployment.

> **iPhone / Android Tip:** Open the link in Safari (iOS) or Chrome (Android) and tap **Share → Add to Home Screen** to pin it like a native app.

---

## 🏷️ Status & Matchup Emoji Guide

Players are automatically tagged when they hit key statistical thresholds:

| Emoji | Meaning | What Triggers It |
| :---: | :--- | :--- |
| **🔥** | **Hot Streak** | 2+ game goal streak, 3+ goals in their last 5 games, or averaging `4.0+` shots on goal per game over their last 5. |
| **❗** | **Tough Matchup** | Facing a stingy defense or an elite starting goalie (`+0.40 GSAx/60` or better) that suppresses expected scoring by `10%+`. |
| **🎯** | **Soft Defense** | Facing a leaky defense/goalie combination (`3.45+` team GAA or `1.12x+` matchup boost). |
| **📈** | **Due to Score** | Positive regression candidate whose actual shooting % is trailing their expected shooting % (`xSH%`) or whose `ixG/G` significantly outpaces actual goals. |

---

## 📊 Data Sources

The pipeline combines five live data streams on every run:

1. **Daily 3-Tier Pools & Lines:** Scraped via headless Chromium from `hockeychallengehelper.com` (with automatic fallback to tonight's active NHL rosters if helper tables are mid-refresh).
2. **2026–2027 NHL Official API:** Live daily schedules, Home/Away matchups, official team `GAA`, player headshots, team logos, and Last-5 / Last-10 game logs (`TOI`, `SOG`, goals, streaks).
3. **MoneyPuck Advanced Stats:** Individual Expected Goals (`ixG`), High-Danger Shots, 5-on-4 Power Play `TOI` and `ixG`, team 5v5 `xGA/60`, 4v5 Penalty Kill `xGA/60`, and goalie Goals Saved Above Expected (`GSAx/60`).
4. **DailyFaceoff:** Projected and confirmed starting goalies for tonight's slate.
5. **The Odds API *(Optional)*:** US sportsbook consensus for `player_goal_scorer_anytime` and `player_shots_on_goal` props.

---

## 🧠 How the Ranking Model Works

Because the Tim

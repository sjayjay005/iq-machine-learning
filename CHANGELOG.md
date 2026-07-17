# Changelog

All notable changes to this project are documented here.  
Format follows [Keep a Changelog](https://keepachangelog.com/en/1.0.0/).

## [Unreleased]

### Added
- `iqoption_startup_project/` — full trading application with CLI, Bollinger Bands strategy, and Martingale simulator
- `docs/strategies/` — strategy reference documentation (Bollinger Bands and Martingale)
- `CONTRIBUTING.md` — contribution guidelines
- SMS verification support in the API connection flow
- Automatic OTC market fallback (e.g., `EURUSD` → `EURUSD-OTC`) in `buy()`, `buy_digital_spot()`, `buy_by_raw_expirations()`

### Changed
- Bollinger Bands strategy: adaptive parameters based on market volatility; scoring-based signal generation (0–10 scale); multi-method trend detection
- Project structure reorganised into proper Python packages with separated concerns
- Root `README.md` rewritten as a single coherent document

### Removed
- Stale development notes and internal restructuring logs
- Loose test and debug scripts from the project root
- Stale instrument data files (`ACTIVE_CODE.txt`, `instrument.txt`)

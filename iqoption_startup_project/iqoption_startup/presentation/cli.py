"""
IQ Option trading CLI: run a strategy session in the terminal or launch the
web dashboard.
"""
import logging

from ..strategies.bollinger_bands import run_strategy as run_bollinger_bands_strategy

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler("iqoption_api.log"),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

MARKET_MENU = {
    "1": ("otc", "OTC (always available)"),
    "2": ("blitz", "Blitz/Turbo (OTC assets, 1-min trades)"),
    "3": ("digital", "Digital Options (OTC assets, fixed expiry)"),
    "4": ("forex", "Forex/Regular (non-OTC, Mon-Fri only)"),
}


def _pick_market_type():
    print("\n=== Select Market Type ===")
    for key, (_, label) in MARKET_MENU.items():
        print(f"{key}. {label}")
    choice = input("\nEnter market type (1-4): ").strip()
    if choice not in MARKET_MENU:
        print("Invalid selection. Defaulting to OTC.")
        return "otc"
    return MARKET_MENU[choice][0]


def main():
    """Main entry point for the IQ Option trading CLI."""
    print("\n=== IQ Option Trading ===")
    print("1. Run Bollinger Bands strategy (live account/practice)")
    print("2. Run Bollinger Bands strategy (demo simulation, no credentials)")
    print("3. Launch web dashboard")
    print("4. Exit")

    choice = input("\nEnter your choice (1-4): ").strip()

    if choice == "1":
        run_bollinger_bands_strategy(_pick_market_type())
    elif choice == "2":
        run_bollinger_bands_strategy(_pick_market_type(), demo=True)
    elif choice == "3":
        from .web.server import serve
        serve()
    elif choice == "4":
        print("Exiting...")
    else:
        print("Invalid choice")


if __name__ == "__main__":
    main()

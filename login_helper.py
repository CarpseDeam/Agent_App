import subprocess
import sys
from pathlib import Path

import yaml


def get_chrome_path() -> str:
    possible_paths = [
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        Path.home() / "AppData" / "Local" / "Google" / "Chrome" / "Application" / "chrome.exe",
    ]
    
    for path in possible_paths:
        p = Path(path)
        if p.exists():
            return str(p)
    
    return "chrome"


def main():
    config_path = Path("config/settings.yaml")
    with open(config_path) as f:
        settings = yaml.safe_load(f)
    
    user_data_dir = Path(settings["browser"]["user_data_dir"]).resolve()
    user_data_dir.mkdir(parents=True, exist_ok=True)
    
    chrome_path = get_chrome_path()
    
    print("=" * 60)
    print("LOGIN HELPER")
    print("=" * 60)
    print(f"\nOpening Chrome with profile: {user_data_dir}")
    print("\nInstructions:")
    print("  1. Log into LinkedIn (linkedin.com)")
    print("  2. Log into Indeed (indeed.com)")
    print("  3. Log into any other job sites you want to use")
    print("  4. Close Chrome when done")
    print("\nYour login sessions will be saved to the profile.")
    print("The agent will use these sessions automatically.")
    print("=" * 60)
    
    args = [
        chrome_path,
        f"--user-data-dir={user_data_dir}",
        "--no-first-run",
        "--no-default-browser-check",
        "https://www.linkedin.com/login",
    ]
    
    try:
        process = subprocess.Popen(args)
        process.wait()
        print("\nChrome closed. Your sessions are saved.")
        print("You can now run the agent with: python run.py")
    except FileNotFoundError:
        print(f"\nCould not find Chrome at: {chrome_path}")
        print("Please install Chrome or update the path in this script.")
        sys.exit(1)
    except KeyboardInterrupt:
        print("\nInterrupted.")


if __name__ == "__main__":
    main()

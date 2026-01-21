import signal
import sys
from pathlib import Path

from loguru import logger
import yaml

from src.main import JobHuntingAgent


def setup_logging() -> None:
    settings_path = Path("config/settings.yaml")
    if settings_path.exists():
        with open(settings_path) as f:
            settings = yaml.safe_load(f)
            log_config = settings.get("logging", {})
    else:
        log_config = {}

    logger.remove()

    log_level = log_config.get("level", "INFO")
    logger.add(
        sys.stderr,
        level=log_level,
        format="<green>{time:YYYY-MM-DD HH:mm:ss}</green> | <level>{level: <8}</level> | <cyan>{name}</cyan>:<cyan>{function}</cyan>:<cyan>{line}</cyan> - <level>{message}</level>",
    )

    log_file = log_config.get("file", "data/agent.log")
    rotation = log_config.get("rotation", "10 MB")
    retention = log_config.get("retention", "7 days")

    Path(log_file).parent.mkdir(parents=True, exist_ok=True)

    logger.add(
        log_file,
        level=log_level,
        rotation=rotation,
        retention=retention,
        format="{time:YYYY-MM-DD HH:mm:ss} | {level: <8} | {name}:{function}:{line} - {message}",
    )

    logger.info("Logging configured")


def main() -> None:
    setup_logging()
    logger.info("Starting Job Hunting Agent")

    agent = JobHuntingAgent()

    def signal_handler(signum, frame):
        logger.info("Shutdown signal received")
        agent._is_running = False
        agent._on_quit()

    signal.signal(signal.SIGINT, signal_handler)
    signal.signal(signal.SIGTERM, signal_handler)

    try:
        agent.run()
    except KeyboardInterrupt:
        logger.info("Keyboard interrupt received")
    except Exception as e:
        logger.exception(f"Fatal error: {e}")
        sys.exit(1)

    logger.info("Job Hunting Agent stopped")


if __name__ == "__main__":
    main()

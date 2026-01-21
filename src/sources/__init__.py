from .base import JobSource
from .linkedin import LinkedInSource
# from .indeed import IndeedSource  # Disabled: CAPTCHA blocking
from .hiringcafe import HiringCafeSource
from .dice import DiceSource

__all__ = [
    "JobSource",
    "LinkedInSource",
    # "IndeedSource",  # Disabled: CAPTCHA blocking
    "HiringCafeSource",
    "DiceSource",
]

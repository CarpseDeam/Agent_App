from playwright.async_api import Page


STEALTH_SCRIPTS = """
Object.defineProperty(navigator, 'webdriver', {
    get: () => undefined
});

Object.defineProperty(navigator, 'plugins', {
    get: () => [1, 2, 3, 4, 5]
});

Object.defineProperty(navigator, 'languages', {
    get: () => ['en-US', 'en']
});

window.chrome = {
    runtime: {}
};

const originalQuery = window.navigator.permissions.query;
window.navigator.permissions.query = (parameters) => (
    parameters.name === 'notifications' ?
        Promise.resolve({ state: Notification.permission }) :
        originalQuery(parameters)
);

Object.defineProperty(navigator, 'platform', {
    get: () => 'Win32'
});

Object.defineProperty(navigator, 'productSub', {
    get: () => '20030107'
});

Object.defineProperty(navigator, 'vendor', {
    get: () => 'Google Inc.'
});
"""


async def apply_stealth(page: Page) -> None:
    await page.add_init_script(STEALTH_SCRIPTS)


async def apply_stealth_to_context(context) -> None:
    await context.add_init_script(STEALTH_SCRIPTS)

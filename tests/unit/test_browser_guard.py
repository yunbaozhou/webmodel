"""A browser event that arrives for an object the driver already disposed must not fail the next, unrelated call."""
import asyncio

from playwright.async_api import Error, async_playwright

from webmodel import analyzer as A

LATE = "Object with guid response@0123 was not bound in the connection"


def test_a_late_event_for_a_disposed_object_is_dropped_and_other_errors_are_kept():
    class Conn:
        seen = None

        def _on_event_listener_error(self, e):
            self.seen = e

    class Holder:
        pass

    browser, conn = Holder(), Conn()
    browser._impl_obj = Holder()
    browser._impl_obj._connection = conn
    assert A.tolerate_late_events(browser) is True
    conn._on_event_listener_error(Error(LATE))
    assert conn.seen is None
    other = Error("a listener of ours raised")
    conn._on_event_listener_error(other)
    assert conn.seen is other
    assert A.tolerate_late_events(object()) is False


def test_with_the_real_driver_the_next_call_still_works():
    async def go():
        async with async_playwright() as pw:
            browser = await A.launch(pw, True, None)             # the browser the service itself starts
            page = await browser.new_page()
            conn = browser._impl_obj._connection
            conn._on_event_listener_error(Error(LATE))          # what the driver does when such an event arrives
            try:
                await page.title()
                unguarded_fails = False
            except Error:
                unguarded_fails = True
            assert A.tolerate_late_events(browser) is True
            conn._on_event_listener_error(Error(LATE))
            title = await page.title()                          # raised before the guard, see above
            await browser.close()
            return unguarded_fails, title

    unguarded_fails, title = asyncio.run(go())
    assert unguarded_fails, "the driver no longer raises a listener error on the next call: the guard may be obsolete"
    assert title == ""
